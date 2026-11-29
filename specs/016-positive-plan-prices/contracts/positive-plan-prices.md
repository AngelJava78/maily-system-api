# Contrato: lo que cambia con «todo plan cuesta más que 0.00»

Solo se listan las diferencias con el contrato publicado (specs 001, 004 y 010). Ningún endpoint, campo o
permiso es nuevo.

## Catálogo: `POST /api/v1/subscriptions` y `PATCH /api/v1/subscriptions/{subscription_id}`

- `monthly_price` y `annual_price`: importes de **0.01** a 99 999 999.99 con hasta dos decimales (antes,
  desde 0). Se describen así en el OpenAPI.
- Un precio de 0 («0», «0.00», `0`) o negativo responde **422** con el formato de siempre: el campo
  (`monthly_price` o `annual_price`), el código `invalid` y el mensaje:
  - «El precio mensual debe ser un importe de 0,01 a 99 999 999,99 con hasta dos decimales.»
  - «El precio anual debe ser un importe de 0,01 a 99 999 999,99 con hasta dos decimales.»
- Al editar, solo se valida el precio que se envía; los demás datos se editan como hoy.

## Periodo: `GET /api/v1/subscription-periods/{organization_id}`

- `state`: `trial` | `current` | `overdue`. **Ya no existe `no_charge`.**
- `payment_due_at`: fecha ISO 8601 en UTC, **nunca `null`**.
- `days_remaining`: entero con signo, **nunca `null`**.
- `amount`: siempre mayor que «0.00».

## Iniciar el pago: `POST /api/v1/subscription-periods/{organization_id}/payments`

- **Ya no existe el 409 `nothing_to_charge`.** El 409 que queda es `organization_subscription_not_found`
  (el plan de la organización no existe en el catálogo), sin cambios.

## Consumidores

- Frontend `039-positive-plan-prices`: deja de aceptar `no_charge` y de manejar `nothing_to_charge`.
- Backoffice `028-positive-plan-prices`: valida el mismo rango antes de enviar.
- La API pública (`maily-public-api`) solo lee el catálogo: no cambia.
