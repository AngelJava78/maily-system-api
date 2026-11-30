from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base


class NotificationStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"


class AccountAccessNotification(Base):
    """What this service last computed for the users API about one organization (spec 015, FR-014).

    The outbox of the notification: one row per organization with the last values (`read_only_from`,
    `blocked_from`, `reason` and the instant they were computed) and whether the users API confirmed them.
    It only holds what this service itself computed, never data of another API (Principle IX). It must
    match migration 0013.
    """

    __tablename__ = "account_access_notifications"
    __table_args__ = (
        CheckConstraint("reason IS NULL OR reason IN ('non_payment', 'cancelled')", name="reason_check"),
        CheckConstraint(
            "((read_only_from IS NULL AND blocked_from IS NULL) = (reason IS NULL)) "
            "AND (read_only_from IS NULL OR blocked_from IS NULL OR read_only_from <= blocked_from)",
            name="dates_check",
        ),
        CheckConstraint(
            "status IN ('pending', 'confirmed') AND ((status = 'confirmed') = (confirmed_at IS NOT NULL))",
            name="status_check",
        ),
        CheckConstraint("attempts >= 0", name="attempts_check"),
        # The retries only read the pending ones, the least recently tried first.
        Index(
            "account_access_notifications_pending_idx",
            "last_attempt_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    # The organization of the clinics API, which is the `tenant_id` of the users API.
    organization_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("subscription_periods.organization_id"), primary_key=True
    )
    read_only_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    blocked_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(String(20))
    # The clock of the service when these values were computed: it only changes when they change.
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'pending'"))
    # Failed deliveries since the last computation.
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
    # Kept by the `account_access_notifications_set_updated_at` trigger on every UPDATE.
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP")
    )
