# Implementation Plan: Todo plan cuesta más que 0.00

**Branch**: `016-positive-plan-prices` | **Date**: 2026-11-28 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/016-positive-plan-prices/spec.md`

## Summary

Dos cambios que salen de la misma regla («el precio de cualquier plan debe ser mayor que 0»):
(1) el catálogo (`POST`/`PATCH /api/v1/subscriptions`) rechaza con 422 un precio mensual o anual de 0 o
menor, y la base lo impide con dos `CHECK (… > 0)` que pone una migración nueva (0012), la cual se
detiene sin tocar nada si encuentra un plan con precio de 0 ([research](research.md) R1-R3); (2) el
periodo (spec 010) pierde el estado `no_charge`, sus valores nulos y el 409 `nothing_to_charge`: el
estado es `trial`/`current`/`overdue`, y `payment_due_at` y `days_remaining` siempre vienen (R4-R6). Los
ambientes compartidos reciben la restricción con una migración de Flyway en mailySoft-DB (R7). Es un
cambio que quita casos: sin permisos, endpoints ni variables de entorno nuevos.

## Technical Context

**Language/Version**: Python 3.14+ (igual que el resto del servicio)

**Primary Dependencies**: las del proyecto, sin dependencias nuevas.

**Storage**: PostgreSQL 17; migración `0012_positive_plan_prices.py`: verifica que ningún plan tenga un
precio de 0 o menor y reemplaza `subscriptions_monthly_price_check` y `subscriptions_annual_price_check`
(`>= 0`) por `> 0`; reversible. En mailySoft-DB, `V20__system_positive_plan_prices.sql` con el mismo efecto.

**Testing**: pytest + pytest-asyncio + httpx. Nivel rápido: DTO (`gt=0` y mensaje), Service con dobles
(sin `no_charge`, sin `NothingToChargeError`), reglas de cálculo (`period_state` con tres estados).
Nivel lento: migración 0012 contra PostgreSQL real (restricción activa, se detiene con un plan de
precio 0), contrato HTTP del catálogo (422 con 0) y del periodo (siempre con fecha), OpenAPI (sin
`no_charge`, sin `nothing_to_charge`, campos no nulos). Postman/Newman: las colecciones de Suscripciones,
Manual y Periodos dejan de usar precios de 0 y el escenario sin cobro. `/speckit-implement` corre el
nivel rápido y, porque la feature se integra a `main`, también el lento (`-m ""`) si la base de pruebas
está disponible.

**Target Platform**: igual que el resto del servicio (contenedor Linux, Docker Compose).

**Project Type**: web-service

**Performance Goals**: sin efecto medible; se quitan ramas de código.

**Constraints**: la migración nunca modifica precios (FR-005); el mensaje de precio inválido dice el rango
nuevo (FR-003); el 409 de un plan fuera del catálogo no cambia (FR-008); la restricción va antes que el
código sin `no_charge` en cada ambiente (FR-011); Azure dev se migra a mano y solo con el OK de la
persona responsable.

**Scale/Scope**: 1 migración de Alembic y 1 de Flyway (otro repositorio); módulos de `src/`:
`dtos/subscription.py`, `messages.py`, `models/subscription.py`, `services/billing_rules.py`,
`services/subscription_period_service.py`, `dtos/subscription_period.py`, `routers/subscription_periods.py`,
`routers/subscriptions.py` (descripciones), `exceptions.py`, `main.py`; `project-definition/`
(`create_database.sql`, `DATA_SCHEMA.md`); `README.md`; pruebas que hoy crean planes de 0 o esperan
`no_charge`; 3 colecciones de Postman.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principio / regla | Evaluación inicial | Tras diseño (Fase 1) |
|---|---|---|
| I. Capas estrictas y código en `src/` | ✅ | ✅ La regla del precio vive en el DTO de entrada (formato) y en la base (restricción); el cálculo del estado sigue en `billing_rules` y el Service deja de tener el caso de importe 0 |
| II. Modelos ≠ DTOs | ✅ | ✅ El `CheckConstraint` cambia en el modelo y el `gt=0` en los DTOs de entrada, por separado |
| III. Asincronía | ✅ | ✅ Sin cambio |
| IV. OpenAPI y REST | ✅ | ✅ El contrato publicado se ajusta: estado con tres valores, `payment_due_at`/`days_remaining` no nulos, sin `nothing_to_charge`, precios «mayores que 0»; es un cambio que quita valores, acordado con el único consumidor (Frontend, spec 039) |
| V. Pruebas pytest | ✅ | ✅ Rápido y lento ajustados; Postman actualizado en la misma feature |
| VI. Migraciones Alembic | ✅ | ✅ Migración 0012 reversible (`downgrade` vuelve a `>= 0`); no modifica datos; `DATA_SCHEMA.md` y `create_database.sql` actualizados |
| VII. Idioma | ✅ | ✅ Identificadores en inglés; documentos, mensajes y OpenAPI en español |
| VIII. Control de acceso delegado | ✅ | ✅ Sin cambio de permisos |
| IX. Integraciones | ✅ | ✅ Sin cambio: Pagos ya exigía importes mayores que 0 |

Sin desviaciones: «Complexity Tracking» queda vacío.

## Ajustes a las pruebas existentes

| Archivo | Ajuste | Por qué |
|---|---|---|
| `tests/unit/test_subscription_dtos.py` | El 0 pasa de los casos válidos a los inválidos; se prueba 0.01 | FR-001 |
| `tests/unit/test_error_messages.py` | Mensajes de precio inválido con el rango nuevo | FR-003 |
| `tests/unit/test_billing_rules.py` | Sin los casos `no_charge`; `period_state` ya no recibe el importe | FR-006 |
| `tests/unit/test_subscription_period_service.py`, `tests/unit/fakes.py`, `tests/billing_support.py`, `tests/helpers.py` | Los planes de 0.00 se quitan o pasan a tener precio; sin pruebas de `no_charge` ni de `NothingToChargeError` | FR-006 a FR-009 |
| `tests/unit/test_subscription_period_dtos.py` | `payment_due_at`/`days_remaining` obligatorios; sin `no_charge` | FR-007 |
| `tests/contract/test_subscriptions_api.py` | Crear/editar con precio 0 → 422 | FR-001, FR-002 |
| `tests/contract/test_subscription_periods_api.py`, `..._degradation.py`, `..._openapi.py` | Sin escenarios de 0.00; el OpenAPI no admite `no_charge` ni `nothing_to_charge` | FR-006 a FR-010 |
| `tests/integration/test_plan_terms.py`, `test_subscriptions_constraints.py`, `test_migrations.py` | Sin planes de 0; la restricción rechaza 0; la 0012 sube, baja y se detiene con un precio 0 | FR-004, FR-005 |
| `tests/postman/collections/*.json` | Sin precios de 0 ni el escenario sin cobro | FR-010 |

## Documentación y despliegue

- `README.md` y la descripción de la API (`src/main.py`): sin `no_charge` ni precios de 0.
- `project-definition/create_database.sql` y `DATA_SCHEMA.md`: las dos restricciones dicen `> 0`.
- mailySoft-DB: `migrations/versioned/V20__system_positive_plan_prices.sql` (R7). Azure dev no se toca
  sin el OK de la persona responsable.
- Sin cambios: `.env.example`, `docker-compose.yml`.

## Project Structure

### Documentation (this feature)

```text
specs/016-positive-plan-prices/
├── plan.md                        # Este archivo
├── research.md                    # Fase 0: decisiones R1-R8
├── data-model.md                  # Fase 1: restricciones y estado del periodo
├── quickstart.md                  # Fase 1: cómo comprobarlo
├── contracts/
│   └── positive-plan-prices.md    # Lo que cambia del contrato publicado
└── tasks.md                       # Fase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
alembic/versions/
└── 0012_positive_plan_prices.py          # verifica datos y cambia las dos CHECK a > 0

src/
├── dtos/subscription.py                  # gt=0 y descripciones de los precios
├── dtos/subscription_period.py           # estado con tres valores; fechas no nulas
├── messages.py                           # rango nuevo; sin NOTHING_TO_CHARGE_MESSAGE
├── models/subscription.py                # CheckConstraint > 0
├── exceptions.py                         # sin NothingToChargeError
├── services/billing_rules.py             # period_state sin no_charge
├── services/subscription_period_service.py
├── routers/subscription_periods.py       # ejemplos, errores y descripciones
├── routers/subscriptions.py              # descripciones de los precios
└── main.py                               # descripción de la API

project-definition/{create_database.sql,DATA_SCHEMA.md}
README.md
tests/…                                    # ver «Ajustes a las pruebas existentes»
```

**Structure Decision**: el proyecto único de siempre (`src/` y `tests/`), sin carpetas nuevas.

## Trazabilidad de requisitos

| Requisito | Dónde se cumple | Dónde se prueba |
|---|---|---|
| FR-001, FR-002 | `dtos/subscription.py` (`gt=0` en crear y editar) | `test_subscription_dtos.py`, `test_subscriptions_api.py` |
| FR-003 | `messages.py` (`_PRICE_INVALID_MESSAGE`, `_ANNUAL_PRICE_INVALID_MESSAGE`) | `test_error_messages.py`, `test_subscriptions_api.py` |
| FR-004 | `models/subscription.py`, migración 0012 | `test_subscriptions_constraints.py`, `test_migrations.py` |
| FR-005 | Migración 0012 (verificación previa) | `test_migrations.py` |
| FR-006 | `services/billing_rules.py`, `dtos/subscription_period.py` | `test_billing_rules.py`, `test_subscription_periods_openapi.py` |
| FR-007 | `dtos/subscription_period.py`, `services/subscription_period_service.py` | `test_subscription_period_dtos.py`, `test_subscription_periods_api.py` |
| FR-008, FR-009 | `services/subscription_period_service.py`, `exceptions.py`, `routers/subscription_periods.py` | `test_subscription_period_service.py`, `test_subscription_periods_openapi.py` |
| FR-010 | `README.md`, `main.py`, routers, colecciones de Postman | `test_subscription_periods_openapi.py`, revisión |
| FR-011 | Orden de despliegue (quickstart, V20 de mailySoft-DB) | Revisión |

## Complexity Tracking

Sin desviaciones de la constitución que justificar.
