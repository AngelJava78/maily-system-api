"""Todo plan cuesta más que 0.00: las restricciones de `monthly_price` y `annual_price` pasan de
`>= 0` a `> 0`.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-28

[spec 016-positive-plan-prices] No modifica ningún precio (FR-005): si algún plan, en cualquier
estatus, tiene un precio de 0 o menor, se detiene sin cambiar nada y nombra cada plan, para que
quien opera decida su precio. Conserva los nombres de las dos restricciones.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | Sequence[str] | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "subscriptions"
_COLUMNS = ("monthly_price", "annual_price")


def _replace_checks(operator: str) -> None:
    for column in _COLUMNS:
        # The naming convention turns "<column>_check" into "subscriptions_<column>_check" on create;
        # `op.f` marks the full name as final so the drop does not prefix it a second time.
        op.drop_constraint(op.f(f"{_TABLE}_{column}_check"), _TABLE, type_="check")
        op.create_check_constraint(f"{column}_check", _TABLE, f"{column} {operator} 0")


def upgrade() -> None:
    """Upgrade schema."""
    offending = (
        op.get_bind()
        .execute(
            sa.text(
                "SELECT id, name FROM subscriptions "
                "WHERE monthly_price <= 0 OR annual_price <= 0 ORDER BY id"
            )
        )
        .all()
    )
    if offending:
        listed = ", ".join(f"{plan_id} «{name}»" for plan_id, name in offending)
        raise RuntimeError(
            "No se aplicó la migración 0012: estos planes tienen un precio de 0 o menor y hay que "
            f"ponerles un precio mayor que 0 antes de aplicarla: {listed}."
        )
    _replace_checks(">")


def downgrade() -> None:
    """Downgrade schema."""
    _replace_checks(">=")
