"""Todo plan incluye Personal: cada plan que no tiene el módulo `staff` lo recibe (spec 017).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11

Desde la spec 017 el servicio garantiza `staff` en todo plan, igual que `patients`
(`SubscriptionService._resolve_modules`). Esta migración lleva esa regla a los planes que ya existen: agrega
una fila `(id, 'staff')` en `subscription_modules` a cada plan que no la tenga, en cualquier estatus.

Impacto en datos existentes (Principio VII): ningún otro módulo cambia. Es idempotente (la llave primaria es
`(subscription_id, module_key)`), así que aplicarla dos veces, o junto con `V53` de mailySoft-DB en la misma
base, no hace nada la segunda vez. El `downgrade` no quita filas: no hay forma de saber qué planes ya tenían
`staff` antes de esta migración (research R3).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | Sequence[str] | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute(
        sa.text(
            "INSERT INTO subscription_modules (subscription_id, module_key) "
            "SELECT id, 'staff' FROM subscriptions "
            "ON CONFLICT (subscription_id, module_key) DO NOTHING"
        )
    )


def downgrade() -> None:
    """Downgrade schema: no-op on purpose (see the module docstring)."""
