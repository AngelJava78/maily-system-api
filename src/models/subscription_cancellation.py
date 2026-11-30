from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base

# Name of the unique partial index, as PostgreSQL reports it in `UniqueViolationError.constraint_name`.
CANCELLATION_ACTIVE_KEY = "subscription_cancellations_active_key"


class CancellationOutcome(StrEnum):
    """How a cancellation request ended (spec 015, FR-013): still in force, resumed or ended by a payment."""

    ACTIVE = "active"
    RESUMED = "resumed"
    PAID = "paid"


class SubscriptionCancellation(Base):
    """A request of the owner to cancel the plan of an organization (spec 015, FR-007 to FR-013).

    The history is kept: every request is one row and at most one is in force (`active`) per organization.
    An `active` cancellation is scheduled until `cancels_at` and in effect from then on: that difference is
    computed, never written (FR-017). It must match migration 0013.
    """

    __tablename__ = "subscription_cancellations"
    __table_args__ = (
        CheckConstraint("outcome IN ('active', 'resumed', 'paid')", name="outcome_check"),
        CheckConstraint("cancels_at >= requested_at", name="cancels_at_check"),
        CheckConstraint("reason IS NULL OR char_length(reason) BETWEEN 1 AND 500", name="reason_check"),
        CheckConstraint(
            "(outcome = 'active' AND resolved_at IS NULL AND resolved_by IS NULL) "
            "OR (outcome = 'resumed' AND resolved_at IS NOT NULL) "
            "OR (outcome = 'paid' AND resolved_at IS NOT NULL AND resolved_by IS NULL)",
            name="resolution_check",
        ),
        # At most one cancellation in force per organization (FR-010): it decides two simultaneous requests.
        Index(
            CANCELLATION_ACTIVE_KEY,
            "organization_id",
            unique=True,
            postgresql_where=text("outcome = 'active'"),
        ),
        Index("subscription_cancellations_organization_idx", "organization_id", "requested_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("subscription_periods.organization_id")
    )
    # The user of the users API who asked for it (`user.id` of `/authorization/me`); NULL if not reported.
    requested_by: Mapped[UUID | None] = mapped_column(Uuid)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # FR-008: the effective payment date if it is in the future; otherwise the instant of the request.
    cancels_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Without its outer spaces, 1 to 500 characters; NULL without a reason.
    reason: Mapped[str | None] = mapped_column(String(500))
    outcome: Mapped[str] = mapped_column(String(10), server_default=text("'active'"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Who resumed it (only when `resumed`).
    resolved_by: Mapped[UUID | None] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    # Kept by the `subscription_cancellations_set_updated_at` trigger on every UPDATE.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
