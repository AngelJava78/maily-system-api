"""Suspensión por falta de pago y cancelación del plan: el inicio de cada cobro, el historial de
cancelaciones y la bandeja de salida del aviso a Usuarios.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-29

Reproduce `specs/015-account-suspension-cancellation/contracts/database-schema.sql`:

- `subscription_charges.initiated_at`: el instante en que el servicio registró el cobro, con su reloj
  (la gracia de 72 h depende de él, FR-003). Las filas existentes toman su `created_at`.
- `subscription_cancellations`: las solicitudes de cancelación de cada organización (FR-013), con a lo sumo
  una vigente (índice único parcial).
- `account_access_notifications`: lo último que se calculó para Usuarios por organización y si ya lo
  confirmó (FR-014, FR-015).

Las dos tablas empiezan vacías. Los disparadores reutilizan la función `set_updated_at()` de la migración
0001, así que el `downgrade` no la borra.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | Sequence[str] | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""
    # [spec 015 FR-003, research R2] El instante de inicio de cada cobro, con el reloj del servicio.
    op.add_column(
        "subscription_charges", sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("UPDATE subscription_charges SET initiated_at = created_at")
    op.alter_column(
        "subscription_charges",
        "initiated_at",
        nullable=False,
        server_default=sa.text("CURRENT_TIMESTAMP"),
    )

    # [spec 015 FR-007 a FR-013] El historial de solicitudes de cancelación.
    op.create_table(
        "subscription_cancellations",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("subscription_periods.organization_id"),
            nullable=False,
        ),
        sa.Column("requested_by", sa.Uuid()),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancels_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(500)),
        sa.Column("outcome", sa.String(10), nullable=False, server_default=sa.text("'active'")),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.Uuid()),
        *_timestamps(),
        # Como en 0001, la convención de nombres antepone `subscription_cancellations_` a cada CHECK.
        sa.CheckConstraint("outcome IN ('active', 'resumed', 'paid')", name="outcome_check"),
        sa.CheckConstraint("cancels_at >= requested_at", name="cancels_at_check"),
        sa.CheckConstraint(
            "reason IS NULL OR char_length(reason) BETWEEN 1 AND 500", name="reason_check"
        ),
        sa.CheckConstraint(
            "(outcome = 'active' AND resolved_at IS NULL AND resolved_by IS NULL) "
            "OR (outcome = 'resumed' AND resolved_at IS NOT NULL) "
            "OR (outcome = 'paid' AND resolved_at IS NOT NULL AND resolved_by IS NULL)",
            name="resolution_check",
        ),
    )
    # [spec 015 FR-010] A lo sumo una cancelación vigente por organización.
    op.create_index(
        "subscription_cancellations_active_key",
        "subscription_cancellations",
        ["organization_id"],
        unique=True,
        postgresql_where=sa.text("outcome = 'active'"),
    )
    op.create_index(
        "subscription_cancellations_organization_idx",
        "subscription_cancellations",
        ["organization_id", "requested_at"],
    )
    op.execute(
        """
        CREATE TRIGGER subscription_cancellations_set_updated_at
            BEFORE UPDATE ON subscription_cancellations
            FOR EACH ROW EXECUTE FUNCTION set_updated_at()
        """
    )

    # [spec 015 FR-014, FR-015] La bandeja de salida del aviso a Usuarios: una fila por organización.
    op.create_table(
        "account_access_notifications",
        sa.Column(
            "organization_id",
            sa.Uuid(),
            sa.ForeignKey("subscription_periods.organization_id"),
            primary_key=True,
        ),
        sa.Column("read_only_from", sa.DateTime(timezone=True)),
        sa.Column("blocked_from", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(20)),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default=sa.text("'pending'")),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.CheckConstraint(
            "reason IS NULL OR reason IN ('non_payment', 'cancelled')", name="reason_check"
        ),
        sa.CheckConstraint(
            "((read_only_from IS NULL AND blocked_from IS NULL) = (reason IS NULL)) "
            "AND (read_only_from IS NULL OR blocked_from IS NULL OR read_only_from <= blocked_from)",
            name="dates_check",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed') AND ((status = 'confirmed') = (confirmed_at IS NOT NULL))",
            name="status_check",
        ),
        sa.CheckConstraint("attempts >= 0", name="attempts_check"),
    )
    op.create_index(
        "account_access_notifications_pending_idx",
        "account_access_notifications",
        ["last_attempt_at"],
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.execute(
        """
        CREATE TRIGGER account_access_notifications_set_updated_at
            BEFORE UPDATE ON account_access_notifications
            FOR EACH ROW EXECUTE FUNCTION set_updated_at()
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("account_access_notifications")
    op.drop_table("subscription_cancellations")
    op.drop_column("subscription_charges", "initiated_at")
