# Contrato publicado: estado de la cuenta, cancelar y reanudar

Nombres acordados con Frontend 038 y Usuarios 025 (no se renombran). Todo bajo `/api/v1`, etiqueta
`subscription-periods`, esquema de seguridad `BearerAuth`, extensión `x-required-permission`. Errores con el
formato uniforme (`code`, `message` y, en validaciones, `errors`). Fechas ISO 8601 en UTC con `Z`. Las
respuestas 200 llevan `Cache-Control: no-store`. Versión publicada: `4.2.0`.

## Matriz «operación → permiso» (filas nuevas)

| operationId | Método y ruta | Permiso | Cómo se comprueba |
|---|---|---|---|
| `create_subscription_cancellation` | `POST /api/v1/subscription-periods/{organization_id}/cancellation` | `subscription_periods:write` | `GET /api/v1/authorization/me` (research R5) |
| `delete_subscription_cancellation` | `DELETE /api/v1/subscription-periods/{organization_id}/cancellation` | `subscription_periods:write` | `GET /api/v1/authorization/me` |

Las filas existentes no cambian (`get_subscription_period`: `subscription_periods:read` con `/check`).

## `SubscriptionPeriodRead` (la consulta, cancelar y reanudar)

Los nueve campos de la spec 010 (`state`, `trial_ends_at`, `payment_due_at`, `days_remaining`,
`subscription`, `billing_period`, `amount`, `currency`, `payment_in_progress`) **más**:

| Campo | Tipo | Significado |
|---|---|---|
| `account_status` | `"active"` \| `"suspended"` \| `"cancelled"` | Estado de la cuenta ahora (FR-001, FR-004, FR-009). |
| `access` | `"full"` \| `"read_only"` \| `"blocked"` | Acceso que Usuarios aplica ahora. |
| `read_only_from` | fecha \| `null` | Desde cuándo la cuenta es de solo lectura (puede estar en el futuro). |
| `blocked_from` | fecha \| `null` | Desde cuándo la cuenta no tiene acceso. |
| `cancels_at` | fecha \| `null` | Fecha de efecto de la cancelación vigente; `null` sin cancelación vigente. |
| `cancellation_reason` | texto \| `null` | Motivo de la cancelación vigente; `null` sin cancelación o sin motivo. |

Las quince claves siempre están. En esta versión `read_only_from` y `blocked_from` siempre traen valor
(toda organización tiene fecha de pago). Con una cancelación vigente, `read_only_from` = `blocked_from` =
`cancels_at`.

Ejemplo (al corriente, fecha de pago 2026-12-01T18:00:00Z, sin cancelación):

```json
{
  "state": "current", "trial_ends_at": null, "payment_due_at": "2026-12-01T18:00:00Z",
  "days_remaining": 11, "subscription": {"id": 3, "name": "Plan Individual"},
  "billing_period": "monthly", "amount": "499.00", "currency": "MXN", "payment_in_progress": false,
  "account_status": "active", "access": "full",
  "read_only_from": "2026-12-01T18:00:00Z", "blocked_from": "2027-01-01T18:00:00Z",
  "cancels_at": null, "cancellation_reason": null
}
```

## `GET /api/v1/subscription-periods/{organization_id}` (cambia de forma compatible)

Igual que en la spec 010 (permiso `subscription_periods:read`; 200, 401, 403, 404, 409, 422, 503) con los
seis campos nuevos. Además, si los valores para Usuarios cambiaron, los registra y los avisa (sin que la
respuesta dependa de Usuarios).

## `POST /api/v1/subscription-periods/{organization_id}/cancellation`

Cuerpo **opcional** (`application/json`):

```json
{"reason": "Cerramos la clínica"}
```

- `reason`: opcional, texto de 1 a 500 caracteres sin contar los espacios de los extremos (se guarda sin
  ellos), o `null`. Ningún otro campo.

| Estado | Cuándo | Cuerpo |
|---|---|---|
| **200** | Cancelación nueva **o** ya había una programada (se devuelve la misma, sin cambiar su fecha ni su motivo). | `SubscriptionPeriodRead` |
| 401 | Sin token, vencido o no válido (`unauthenticated`, `token_expired`, `invalid_token`). | error |
| 403 | Sin `subscription_periods:write` (`permission_denied`) o con cambio de contraseña pendiente (`password_change_required`). | error |
| 404 | La organización no existe o no es de la persona (`organization_not_found`). | error |
| 409 | `already_cancelled`: la cuenta ya es `cancelled` (para volver tiene que pagar); `organization_subscription_not_found`: el plan de la organización no está en el catálogo. | error |
| 422 | `organization_id` no es un UUID, o el cuerpo no es válido (`validation_error`, con `errors[]` por campo). | error |
| 500 | Fallo inesperado (`internal_error`). | error |
| 503 | Usuarios (`authorization_unavailable`) o Clínicas (`organization_check_unavailable`) no respondieron: no se hizo nada. | error |

Reglas: `cancels_at` = `D'` si está en el futuro (lo pagado o la prueba aún no terminan); si no, el
instante de la solicitud y la cuenta queda `cancelled`/`blocked` de inmediato. `D' = max(D,
ACCOUNT_RESTRICTIONS_START_AT)`.

## `DELETE /api/v1/subscription-periods/{organization_id}/cancellation`

Sin cuerpo.

| Estado | Cuándo | Cuerpo |
|---|---|---|
| **200** | Reanudó la cancelación programada, **o** no había ninguna (no cambia nada). | `SubscriptionPeriodRead` |
| 409 | `already_cancelled`: la cancelación ya surtió efecto; `organization_subscription_not_found`. | error |
| 401, 403, 404, 422, 500, 503 | Como en `POST`. | error |

## Código de error nuevo

| Código | Estado | Mensaje (español) |
|---|---|---|
| `already_cancelled` | 409 | «La cuenta ya está cancelada. Para volver a usarla, realice su pago.» |

Mensajes de validación nuevos (recurso `subscription-periods`):

| Campo, tipo | Mensaje |
|---|---|
| `reason`, vacío o largo | «El motivo de la cancelación debe tener de 1 a 500 caracteres.» |
| `reason`, no es texto | «El motivo de la cancelación debe ser un texto.» |

El catálogo pasa de 28 a 29 códigos.

## Precedencia

1. Identidad (401) → 2. permiso (403, o 503 si Usuarios no responde) → 3. formato del identificador o del
cuerpo (422; un cuerpo ilegible es la excepción aceptada y responde 422 aun sin token) → 4. Dueño en Clínicas
(404 o 503) → 5. reglas de negocio (409).
