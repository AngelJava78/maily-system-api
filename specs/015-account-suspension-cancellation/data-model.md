# Data Model: Suspensión por falta de pago y cancelación del plan

Diferencias con el esquema vigente (migraciones 0001 a 0012): **una columna nueva** en
`subscription_charges` y **dos tablas nuevas**. Ninguna otra tabla cambia. Migración:
`alembic/versions/0013_account_suspension_cancellation.py` (reversible). SQL exacto:
[contracts/database-schema.sql](contracts/database-schema.sql).

## 1. `subscription_charges.initiated_at` (columna nueva)

| Columna | Tipo | Regla |
|---|---|---|
| `initiated_at` | `timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP` | El instante en que el Service registró el cobro, con su reloj inyectable. Las filas existentes se rellenan con su `created_at`. |

Uso: la gracia de 72 h (FR-003) existe si hay un cobro `pending` con `initiated_at < D'` (research R2).

## 2. `subscription_cancellations` (tabla nueva)

Historial de las solicitudes de cancelación (FR-013). Como máximo **una vigente** por organización.

| Columna | Tipo | Regla |
|---|---|---|
| `id` | `uuid PK DEFAULT gen_random_uuid()` | |
| `organization_id` | `uuid NOT NULL REFERENCES subscription_periods(organization_id)` | La organización (referencia, como en la spec 010). |
| `requested_by` | `uuid NULL` | El usuario de Usuarios que la pidió (`user.id` de `/authorization/me`); `NULL` si Usuarios no lo informó. |
| `requested_at` | `timestamptz NOT NULL` | Reloj del Service. |
| `cancels_at` | `timestamptz NOT NULL` | Fecha de efecto (FR-008, con `D'`): `D'` si está en el futuro, si no `requested_at`. `CHECK (cancels_at >= requested_at)`. |
| `reason` | `varchar(500) NULL` | Motivo ya sin espacios en los extremos; `CHECK (reason IS NULL OR char_length(reason) BETWEEN 1 AND 500)`. |
| `outcome` | `varchar(10) NOT NULL DEFAULT 'active'` | `active` (vigente, programada o en efecto), `resumed` (reanudada antes de su fecha) o `paid` (un pago la terminó). |
| `resolved_at` | `timestamptz NULL` | Cuándo terminó; `NULL` si y solo si `outcome = 'active'`. |
| `resolved_by` | `uuid NULL` | Quién la reanudó; `NULL` salvo en `resumed` (y en `resumed` puede ser `NULL` si Usuarios no informó el usuario). |
| `created_at`, `updated_at` | `timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP` | `updated_at` lo mantiene el disparador `subscription_cancellations_set_updated_at` (función `set_updated_at()` de la 0001). |

Restricciones e índices:

- `subscription_cancellations_outcome_check`: `outcome IN ('active', 'resumed', 'paid')`.
- `subscription_cancellations_resolution_check`: `(outcome = 'active' AND resolved_at IS NULL AND resolved_by IS NULL) OR (outcome = 'resumed' AND resolved_at IS NOT NULL) OR (outcome = 'paid' AND resolved_at IS NOT NULL AND resolved_by IS NULL)`.
- `subscription_cancellations_cancels_at_check`, `subscription_cancellations_reason_check` (arriba).
- `subscription_cancellations_active_key`: índice **único parcial** `(organization_id) WHERE outcome = 'active'`.
- `subscription_cancellations_organization_idx`: `(organization_id, requested_at)`.

Transiciones:

```text
(no hay) --POST cancelación--> active
active --DELETE antes de cancels_at--> resumed      (resolved_at, resolved_by)
active --cobro aplicado (cualquier momento)--> paid (resolved_at; misma transacción que mueve paid_until)
active, reloj >= cancels_at  ==> la cuenta es cancelled (no se escribe nada: es cálculo)
```

## 3. `account_access_notifications` (tabla nueva)

La bandeja de salida del aviso a Usuarios (FR-014, FR-015): lo último calculado por organización y si
Usuarios ya lo confirmó.

| Columna | Tipo | Regla |
|---|---|---|
| `organization_id` | `uuid PK REFERENCES subscription_periods(organization_id)` | Es el `tenant_id` de Usuarios. |
| `read_only_from` | `timestamptz NULL` | |
| `blocked_from` | `timestamptz NULL` | |
| `reason` | `varchar(20) NULL` | `non_payment` o `cancelled`. |
| `computed_at` | `timestamptz NOT NULL` | Instante (reloj del Service) en que se calcularon esos valores; solo cambia cuando cambian. |
| `status` | `varchar(10) NOT NULL DEFAULT 'pending'` | `pending` o `confirmed`. |
| `attempts` | `integer NOT NULL DEFAULT 0` | Envíos fallidos desde el último cálculo (`>= 0`). |
| `last_attempt_at` | `timestamptz NULL` | Último envío (con éxito o no). |
| `confirmed_at` | `timestamptz NULL` | `NOT NULL` si y solo si `status = 'confirmed'`. |
| `created_at`, `updated_at` | `timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP` | Disparador `account_access_notifications_set_updated_at`. |

Restricciones e índices:

- `account_access_notifications_reason_check`: `reason IS NULL OR reason IN ('non_payment', 'cancelled')`.
- `account_access_notifications_dates_check`: `(read_only_from IS NULL AND blocked_from IS NULL) = (reason IS NULL)` y `read_only_from IS NULL OR blocked_from IS NULL OR read_only_from <= blocked_from` (las reglas de FR-003 de la spec 025 de Usuarios).
- `account_access_notifications_status_check`: `status IN ('pending', 'confirmed') AND (status = 'confirmed') = (confirmed_at IS NOT NULL)`.
- `account_access_notifications_attempts_check`: `attempts >= 0`.
- `account_access_notifications_pending_idx`: `(last_attempt_at) WHERE status = 'pending'`.

Ciclo de vida: `record` (inserta o reemplaza **solo si** los valores cambian y el `computed_at` guardado no es
posterior; el `computed_at` guardado siempre crece, al menos un microsegundo, porque Usuarios ignora un aviso
que no es posterior al que tiene; queda `pending`, `attempts = 0`) → `confirm(computed_at)` (pasa a `confirmed` solo si el `computed_at` sigue
siendo el enviado) o `fail(computed_at)` (`attempts + 1`, `last_attempt_at`).

## 4. Estado de la cuenta (calculado, no se guarda)

Entradas: `now` (reloj), `D` (fecha del siguiente pago, spec 010), `E` (`ACCOUNT_RESTRICTIONS_START_AT`), los
`initiated_at` de los cobros `pending` tras la conciliación y la cancelación vigente (si hay).

```text
D' = max(D, E)                                                     (FR-018, research R3)
con cancelación vigente (cancels_at = C):
    read_only_from = blocked_from = C ; reason = cancelled
    now >= C  -> cancelled / blocked          ; si no -> active / full          (FR-009)
sin cancelación:
    read_only_from = D' + 72 h si existe initiated_at < D' en un cobro pending; si no D'   (FR-003)
    blocked_from   = add_months(D', 1)                                          (FR-030 de la 010)
    reason = non_payment
    now < read_only_from -> active / full
    read_only_from <= now < blocked_from -> suspended / read_only
    now >= blocked_from -> suspended / blocked                                   (FR-004)
fecha de efecto de una cancelación nueva: D' si D' > now; si no now          (FR-008)
```

## 5. DTOs

- `SubscriptionPeriodRead` (salida de la consulta, de cancelar y de reanudar): los nueve campos de la spec
  010 más `account_status` (`active`|`suspended`|`cancelled`), `access` (`full`|`read_only`|`blocked`),
  `read_only_from`, `blocked_from`, `cancels_at` y `cancellation_reason` (los cuatro últimos anulables). Las
  fechas en UTC con `Z`. Las quince claves siempre están.
- `SubscriptionCancellationCreate` (entrada de cancelar, opcional): `reason: str | None` (1 a 500 caracteres
  tras quitar los espacios de los extremos), `extra="forbid"`.

## 6. Objetos del Service (no se guardan)

- `AccountAccess` (`account_rules`): `account_status`, `access`, `read_only_from`, `blocked_from`, `reason`.
- `PeriodView` gana `account_status`, `access`, `read_only_from`, `blocked_from`, `cancels_at`,
  `cancellation_reason`.

## 7. Configuración

| Variable | Obligatoria | Por omisión | Regla |
|---|---|---|---|
| `ACCOUNT_RESTRICTIONS_START_AT` | **Sí** | — | ISO 8601 con zona; se guarda en UTC. Sin ella o no válida, no arranca. |
| `ACCOUNT_STATUS_JOB_ENABLED` | No | `true` | Booleano. |
| `ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS` | No | `21600` | Entero de 60 a 86400. |
| `ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS` | No | `300` | Entero de 10 a 86400. |
| `AUTH0_DOMAIN` | No (todas o ninguna) | — | Nombre de host (sin esquema). |
| `AUTH0_AUDIENCE` | No (todas o ninguna) | — | La audiencia del API de la plataforma. |
| `AUTH0_M2M_CLIENT_ID` | No (todas o ninguna) | — | |
| `AUTH0_M2M_CLIENT_SECRET` | No (todas o ninguna) | — | Secreto: nunca se registra. |
| `AUTH0_M2M_TIMEOUT_SECONDS` | No | `5` | Mayor que 0 y hasta 30. |

Se reutilizan `USERS_API_BASE_URL`/`USERS_API_TIMEOUT_SECONDS` (aviso), `CLINICS_API_BASE_URL` (listado),
`PAYMENTS_API_BASE_URL` y `PAGOS_API_SERVICE_TOKEN` (verificación de cobros en el recálculo).
