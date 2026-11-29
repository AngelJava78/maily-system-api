-- =============================================================================================
-- [spec 015-account-suspension-cancellation] Cambios de esquema (migración Alembic 0013,
-- `alembic/versions/0013_account_suspension_cancellation.py`). Requiere las migraciones 0001 (función
-- set_updated_at) y 0009 a 0011 (subscription_periods y subscription_charges).
--
-- Para mailySoft-DB: este es el SQL exacto que aplica la 0013; el V__ correspondiente debe tener el mismo
-- efecto (en Azure dev la base se migra a mano y conviene que sea idempotente: `IF NOT EXISTS`).
-- =============================================================================================

-- 1. Instante de inicio de cada cobro, con el reloj del servicio (research R2). Las filas existentes
--    toman su created_at.
ALTER TABLE subscription_charges ADD COLUMN initiated_at timestamptz;
UPDATE subscription_charges SET initiated_at = created_at;
ALTER TABLE subscription_charges ALTER COLUMN initiated_at SET NOT NULL;
ALTER TABLE subscription_charges ALTER COLUMN initiated_at SET DEFAULT CURRENT_TIMESTAMP;

-- 2. Historial de solicitudes de cancelación (FR-007 a FR-013). Como máximo una vigente por organización.
CREATE TABLE subscription_cancellations (
	id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
	organization_id uuid NOT NULL REFERENCES subscription_periods (organization_id),
	requested_by uuid, -- user.id de Usuarios (/authorization/me); NULL si no lo informó
	requested_at timestamptz NOT NULL,
	cancels_at timestamptz NOT NULL, -- FR-008: D' si está en el futuro; si no, requested_at
	reason varchar(500), -- motivo sin espacios en los extremos
	outcome varchar(10) NOT NULL DEFAULT 'active', -- active | resumed | paid
	resolved_at timestamptz,
	resolved_by uuid, -- quién la reanudó (solo outcome = 'resumed')
	created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
	updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
	CONSTRAINT subscription_cancellations_outcome_check CHECK (outcome IN ('active', 'resumed', 'paid')),
	CONSTRAINT subscription_cancellations_cancels_at_check CHECK (cancels_at >= requested_at),
	CONSTRAINT subscription_cancellations_reason_check
		CHECK (reason IS NULL OR char_length(reason) BETWEEN 1 AND 500),
	CONSTRAINT subscription_cancellations_resolution_check CHECK (
		(outcome = 'active' AND resolved_at IS NULL AND resolved_by IS NULL)
		OR (outcome = 'resumed' AND resolved_at IS NOT NULL)
		OR (outcome = 'paid' AND resolved_at IS NOT NULL AND resolved_by IS NULL)
	)
);

CREATE UNIQUE INDEX subscription_cancellations_active_key
	ON subscription_cancellations (organization_id) WHERE outcome = 'active';
CREATE INDEX subscription_cancellations_organization_idx
	ON subscription_cancellations (organization_id, requested_at);

CREATE TRIGGER subscription_cancellations_set_updated_at
	BEFORE UPDATE ON subscription_cancellations
	FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- 3. Lo último que se calculó para Usuarios por organización y si ya lo confirmó (FR-014, FR-015).
CREATE TABLE account_access_notifications (
	organization_id uuid PRIMARY KEY REFERENCES subscription_periods (organization_id), -- = tenant_id de Usuarios
	read_only_from timestamptz,
	blocked_from timestamptz,
	reason varchar(20), -- non_payment | cancelled
	computed_at timestamptz NOT NULL, -- solo cambia cuando cambian los valores
	status varchar(10) NOT NULL DEFAULT 'pending', -- pending | confirmed
	attempts integer NOT NULL DEFAULT 0,
	last_attempt_at timestamptz,
	confirmed_at timestamptz,
	created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
	updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
	CONSTRAINT account_access_notifications_reason_check
		CHECK (reason IS NULL OR reason IN ('non_payment', 'cancelled')),
	CONSTRAINT account_access_notifications_dates_check CHECK (
		((read_only_from IS NULL AND blocked_from IS NULL) = (reason IS NULL))
		AND (read_only_from IS NULL OR blocked_from IS NULL OR read_only_from <= blocked_from)
	),
	CONSTRAINT account_access_notifications_status_check CHECK (
		status IN ('pending', 'confirmed') AND ((status = 'confirmed') = (confirmed_at IS NOT NULL))
	),
	CONSTRAINT account_access_notifications_attempts_check CHECK (attempts >= 0)
);

CREATE INDEX account_access_notifications_pending_idx
	ON account_access_notifications (last_attempt_at NULLS FIRST) WHERE status = 'pending';

CREATE TRIGGER account_access_notifications_set_updated_at
	BEFORE UPDATE ON account_access_notifications
	FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- Reversa (downgrade de la 0013):
--   DROP TABLE account_access_notifications;
--   DROP TABLE subscription_cancellations;
--   ALTER TABLE subscription_charges DROP COLUMN initiated_at;
