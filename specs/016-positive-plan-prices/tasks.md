# Tasks: Todo plan cuesta más que 0.00

**Input**: Design documents from `/specs/016-positive-plan-prices/`
**Prerequisites**: plan.md, research.md, data-model.md, contracts/positive-plan-prices.md, quickstart.md

Las historias 1 (catálogo) y 2 (periodo) tocan archivos distintos y se pueden hacer en paralelo (`[P]`
entre ellas); dentro de cada historia las tareas comparten archivos y van en orden. La historia 3 (la
migración) es la base de las otras dos en cada ambiente, pero en el código solo depende de la fase 1.

## Phase 1: Setup

- [X] T001 Crear `alembic/versions/0012_positive_plan_prices.py` (revisa 0011): en `upgrade`, consultar
  `SELECT id, name FROM subscriptions WHERE monthly_price <= 0 OR annual_price <= 0 ORDER BY id`; si hay
  filas, lanzar un error que nombre `id` y `name` de cada una sin cambiar nada; si no, reemplazar
  `subscriptions_monthly_price_check` y `subscriptions_annual_price_check` por `CHECK (… > 0)` con los
  mismos nombres. `downgrade` vuelve a `>= 0` (research R3)
- [X] T002 Cambiar los dos `CheckConstraint` de `src/models/subscription.py` a `> 0`, con su comentario de
  procedencia (spec 016)
- [X] T003 Reflejar las restricciones `> 0` en `project-definition/create_database.sql` y
  `project-definition/DATA_SCHEMA.md`, marcadas `[spec 016-positive-plan-prices]`

## Phase 2: Foundational

Sin tareas: no hay piezas compartidas entre las historias más allá de la fase 1.

## Phase 3: User Story 1 - El catálogo no acepta un precio de 0 (Priority: P1)

**Goal**: crear o editar un plan con precio mensual o anual de 0 o menor responde 422 con el mensaje del
rango nuevo; la base tampoco lo acepta.

**Independent Test**: crear y editar planes con 0, 0.00, negativos, 0.01 y 99 999 999.99 (FR-001 a
FR-004).

- [X] T004 [P] [US1] En `src/dtos/subscription.py`, `monthly_price` y `annual_price` de
  `SubscriptionCreate` y `SubscriptionUpdate` pasan de `ge=0` a `gt=0`, y sus descripciones dicen «de 0.01
  a 99999999.99»
- [X] T005 [US1] En `src/messages.py`, `_PRICE_INVALID_MESSAGE` y `_ANNUAL_PRICE_INVALID_MESSAGE` dicen
  «de 0,01 a 99 999 999,99» (research R2)
- [X] T006 [US1] Revisar las descripciones de precio en `src/routers/subscriptions.py` y ajustarlas si
  mencionan 0 como válido (revisado: no lo mencionaban; no cambian)
- [X] T007 [US1] `tests/unit/test_subscription_dtos.py`: el 0 (`0`, `"0"`, `"0.00"`) pasa a los casos
  inválidos en crear y editar; `0.01` es válido
- [X] T008 [US1] `tests/unit/test_error_messages.py`: los mensajes de precio inválido con el rango nuevo
- [X] T009 [US1] `tests/contract/test_subscriptions_api.py`: crear con precio mensual o anual 0 → 422 con
  el campo y el mensaje; editar a 0 → 422 sin cambios; el caso que hoy acepta `"0.00"` pasa a `"0.01"`
- [X] T010 [US1] `tests/integration/test_subscriptions_constraints.py`: la base rechaza un precio mensual o
  anual de 0; `tests/integration/test_plan_terms.py` deja de insertar un plan de 0

## Phase 4: User Story 2 - Todo periodo tiene fecha de pago (Priority: P1)

**Goal**: el estado del periodo es `trial`/`current`/`overdue`, `payment_due_at` y `days_remaining`
siempre vienen, y no existe `nothing_to_charge`.

**Independent Test**: consultar periodos en prueba, al corriente y vencidos, y revisar el OpenAPI (FR-006
a FR-010).

- [X] T011 [P] [US2] `src/services/billing_rules.py`: `PeriodState` sin `no_charge`; `period_state` deja de
  recibir el importe (research R4)
- [X] T012 [US2] `src/services/subscription_period_service.py`: quitar el `if context.amount == 0` de
  `start_payment` y el caso `no_charge` al armar la vista; actualizar las llamadas a `period_state`
- [X] T013 [US2] `src/exceptions.py` y `src/messages.py`: quitar `NothingToChargeError` y
  `NOTHING_TO_CHARGE_MESSAGE` (y su registro en los manejadores de errores, si lo tiene)
- [X] T014 [US2] `src/dtos/subscription_period.py`: `PeriodStateName` con tres valores;
  `payment_due_at: datetime` y `days_remaining: int` obligatorios; descripciones sin `no_charge`
- [X] T015 [US2] `src/routers/subscription_periods.py`: quitar el ejemplo `no_charge`, el ejemplo
  `sin_cobro` del 409 (el 409 queda como «plan fuera del catálogo») y las menciones en las descripciones
- [X] T016 [US2] `tests/unit/test_billing_rules.py`, `tests/unit/test_billing_messages.py`,
  `tests/unit/test_subscription_period_dtos.py` y `tests/unit/test_subscription_period_service.py`: quitar
  los casos de importe 0 y de `no_charge`/`NothingToChargeError`; los planes de 0.00 de los dobles pasan a
  tener precio o se quitan; las fechas del periodo son obligatorias
- [X] T017 [US2] `tests/contract/test_subscription_periods_api.py`,
  `tests/contract/test_subscription_periods_degradation.py` y
  `tests/contract/test_subscription_periods_openapi.py`: sin escenarios de 0.00; el OpenAPI no admite
  `no_charge` ni `nothing_to_charge` y `payment_due_at`/`days_remaining` no son nulos

## Phase 5: User Story 3 - El cambio de la base no toca precios (Priority: P2)

**Goal**: la 0012 activa las restricciones sin modificar precios y se detiene si hay un plan de 0.

**Independent Test**: subir y bajar la migración con precios positivos; subirla con un plan de 0 (FR-005).

- [X] T018 [US3] `tests/integration/test_migrations.py` (o una prueba nueva junto a ella): la 0012 sube y
  baja; con un plan de precio 0 se detiene, nombra el plan y deja la restricción vieja
- [X] T019 [US3] mailySoft-DB (otro repositorio, rama propia desde `main`):
  `migrations/versioned/V25__system_positive_plan_prices.sql` con el mismo efecto que la 0012 en un bloque
  `DO` que se detiene y nombra los planes con precio de 0 (research R7)

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T020 [P] `README.md` y `src/main.py`: sin `no_charge` ni precios de 0 (FR-010)
- [X] T021 [P] `tests/postman/collections/MailySoft-System-Periodos.postman_collection.json`: quitar el plan
  «sin cobro», sus organizaciones, la consulta `no_charge` y el 409 `nothing_to_charge`, y lo que dependa
  de sus variables
- [X] T022 Buscar en `src/`, `tests/`, `README.md` y `project-definition/` cualquier `no_charge`,
  `nothing_to_charge`, `NothingToCharge` o precio de 0 restante
- [X] T023 Correr `uv run pytest` (rápido) y, con `docker compose up -d db`, `uv run pytest -m ""`
  (completo). El proyecto no tiene linter configurado (ni ruff ni otro en `pyproject.toml`), así que no
  hay un paso de lint.

## Dependencies & Execution Order

- Fase 1 antes que todo: el modelo y la migración definen la restricción que prueban US1 y US3.
- US1 (T004-T010) y US2 (T011-T017) son independientes entre sí.
- US3 (T018-T019) solo depende de la fase 1.
- Fase 6 al final: la búsqueda y la puerta de calidad cubren todo.

## Parallel Example

```text
T004 (dtos/subscription.py) ‖ T011 (billing_rules.py) ‖ T020 (README.md, main.py)
```

## Implementation Strategy

Las tres historias son pequeñas y salen de la misma regla; se entregan juntas en un solo incremento, con
la restricción de la base (US3) desplegada antes que el código en cada ambiente (FR-011).
