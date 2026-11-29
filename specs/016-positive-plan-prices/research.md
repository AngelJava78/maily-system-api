# Research: Todo plan cuesta más que 0.00

Decisiones de la Fase 0. No quedaron puntos «NEEDS CLARIFICATION»: la persona responsable fijó la regla
(ver «Clarifications» de la spec) y lo demás se decidió con la opción recomendada.

## R1. Dónde vive la regla del precio

- **Decision**: `gt=0` (en lugar de `ge=0`) en `monthly_price` y `annual_price` de `SubscriptionCreate` y
  `SubscriptionUpdate`. El error de Pydantic `greater_than` ya se traduce al código de campo `invalid`
  (`error_handlers.py`), así que el 422 conserva su formato y solo cambia el texto (R2).
- **Rationale**: es la misma capa que hoy rechaza un precio negativo; no hace falta lógica nueva.
- **Alternatives considered**: validar en el Service (duplicaría la validación de formato); un tipo
  `PositiveMoney` compartido (más cambio del necesario para dos campos).

## R2. Mensaje del precio inválido

- **Decision**: «El precio mensual debe ser un importe de 0,01 a 99 999 999,99 con hasta dos
  decimales.» y su par para el anual (hoy dicen «de 0 a 99 999 999,99»). Se conserva la forma actual del
  mensaje (coma decimal) y solo cambia el mínimo.
- **Rationale**: FR-003 pide decir el rango nuevo; cambiar solo el número evita tocar el resto del texto.
- **Alternatives considered**: un mensaje propio para el 0 («no puede ser 0»): un segundo texto para la
  misma regla de rango.

## R3. Restricción en la base y datos existentes

- **Decision**: migración 0012: (a) consulta los planes con `monthly_price <= 0 OR annual_price <= 0`; si
  hay alguno, lanza un error que nombra `id` y `name` de cada uno y no cambia nada; (b) si no hay,
  reemplaza las dos restricciones `CHECK (… >= 0)` por `CHECK (… > 0)` con los mismos nombres. El
  `downgrade` vuelve a `>= 0`.
- **Rationale**: FR-004 y FR-005: nunca decidir un precio en silencio. Conservar los nombres evita tocar
  las pruebas que los citan.
- **Alternatives considered**: poner 0.01 a los planes con 0 (decide un precio comercial); `NOT VALID`
  (deja datos que contradicen la regla).

## R4. Estado del periodo sin `no_charge`

- **Decision**: `PeriodState` = `trial` | `current` | `overdue`; `period_state` deja de recibir el
  importe. `payment_due_at` y `days_remaining` pasan a ser obligatorios en `SubscriptionPeriodRead` y se
  calculan siempre.
- **Rationale**: FR-006/FR-007. Sin el importe, la regla es solo de fechas, como el resto de la spec 010.
- **Alternatives considered**: dejar `no_charge` en el tipo sin usarlo (contrato que miente).

## R5. Iniciar el pago sin «nada que cobrar»

- **Decision**: se quitan `NothingToChargeError`, `NOTHING_TO_CHARGE_MESSAGE` y el ejemplo `sin_cobro`
  del 409; el 409 queda solo para `organization_subscription_not_found`.
- **Rationale**: FR-008.
- **Alternatives considered**: ninguna razonable.

## R6. ¿Qué pasa si aun así llega un importe de 0?

- **Decision**: no hay una rama propia (FR-009). Con la restricción de R3 no puede existir; si una base
  sin la restricción tuviera un plan de 0, el periodo se calcula con sus fechas y Pagos rechazaría un
  pago de 0 (ya exige `amount > 0`), lo que se informa como hoy cualquier falla de Pagos.
- **Rationale**: no conservar código para un caso que la base impide.
- **Alternatives considered**: un 409 nuevo «plan sin precio» (vuelve a abrir el caso que se quita).

## R7. Ambientes compartidos

- **Decision**: mailySoft-DB recibe `V25__system_positive_plan_prices.sql` (V24 es la última en `main` al implementar; al planear era V19 y se corrigió) con
  el mismo efecto que la 0012, en un bloque `DO` que se detiene y nombra los planes con precio de 0. Azure
  dev no tiene `alembic_version` y se migra a mano: el V25 se aplica allí solo con el OK de la persona
  responsable. En Azure dev hay 7 planes y ninguno con precio de 0 (consulta de solo lectura del
  2026-11-28).
- **Rationale**: es el repositorio que administra la estructura de la base compartida (su README).
- **Alternatives considered**: solo la 0012 (no llega a la base compartida).

## R8. Orden de despliegue

- **Decision**: primero la restricción (V25/0012), después o junto con ella el código sin `no_charge`
  (FR-011). Si el código sale antes, nada se rompe mientras no exista un plan de 0 (no hay ninguno).
- **Rationale**: la restricción es la garantía de la que depende R4-R6.
- **Alternatives considered**: ninguna.
