# Tasks: Todo plan incluye Personal

**Input**: Design documents from `/specs/017-staff-always-included/`
**Prerequisites**: plan.md, research.md, data-model.md, contracts/staff-always-included.md, quickstart.md

Las pruebas van antes del código en cada historia. Las dos historias tocan archivos distintos (`[P]` entre ellas).

## Phase 1: Setup

- [X] T001 Versión 4.2.0 → 4.3.0 en `pyproject.toml`, `src/__init__.py` y `uv.lock` (si la registra) (FR-006)

## Phase 2: Foundational

- [X] T002 Prueba en `tests/unit/test_clinic_modules.py`: `STAFF_KEY == "staff"` y `ALWAYS_INCLUDED_KEYS ==
  frozenset({"patients", "staff"})`
- [X] T003 `src/clinic_modules.py`: `STAFF_KEY` y `ALWAYS_INCLUDED_KEYS`, con el docstring de las dos claves
  garantizadas (spec 017)

## Phase 3: User Story 1 - Ningún plan puede quedar sin Personal (Priority: P1)

**Goal**: alta y edición de módulos siempre dejan `patients` y `staff`; solo las demás claves van a la API de
usuarios.

**Independent Test**: `tests/unit/test_subscription_service.py` con dobles.

- [X] T004 [US1] Ajustar en `tests/unit/test_subscription_service.py` las pruebas que esperan `[patients]` o
  `[patients, …]` tras un alta o una edición para que incluyan `staff`, y agregar: alta sin módulos →
  `["patients", "staff"]` sin consultar la API de usuarios; alta que excluye `staff` lo conserva; edición que no
  manda `staff` lo conserva; una solicitud con solo `staff` no consulta la API de usuarios; `staff` repetido se
  guarda una vez
- [X] T005 [US1] `src/services/subscription_service.py` › `_resolve_modules`: `wanted = requested |
  ALWAYS_INCLUDED_KEYS`; `extra = wanted - ALWAYS_INCLUDED_KEYS`; sin `extra`, `sorted(ALWAYS_INCLUDED_KEYS)` sin
  llamar a la API de usuarios (FR-001 a FR-003)
- [X] T006 [US1] Textos del contrato (FR-005): `src/dtos/subscription.py` (`module_keys` de la respuesta, del alta y
  de la edición), `src/routers/subscriptions.py` (descripciones del alta y de la edición), `src/main.py`, comentario
  de `src/models/subscription.py`
- [X] T007 [US1] Colección `tests/postman/collections/MailySoft-System-Suscripciones.postman_collection.json`: la
  prueba de «patients siempre incluido» también espera `staff`

## Phase 4: User Story 2 - Los planes que ya existen reciben Personal (Priority: P1)

**Goal**: la migración 0014 agrega `staff` a cada plan que no lo tenga.

**Independent Test**: `tests/integration/test_migrations.py` contra PostgreSQL real.

- [X] T008 [P] [US2] Prueba en `tests/integration/test_migrations.py`: con planes (uno sin `staff`, uno con `staff`,
  uno Eliminado sin `staff`) en 0013, `upgrade` a 0014 deja `staff` en los tres sin cambiar sus otros módulos ni
  duplicar; aplicar la sentencia otra vez no cambia nada; `downgrade` a 0013 no quita filas
- [X] T009 [US2] `alembic/versions/0014_staff_always_included.py` (revisa 0013): `INSERT INTO subscription_modules
  (subscription_id, module_key) SELECT id, 'staff' FROM subscriptions ON CONFLICT DO NOTHING`; `downgrade` sin
  efecto, con la razón (research R3)
- [X] T010 [US2] `project-definition/DATA_SCHEMA.md` y `project-definition/create_database.sql`: el comentario de
  `subscription_modules` dice que el servicio garantiza `patients` y `staff`, marcado `[spec 017-staff-always-included]`

## Phase 5: Polish

- [X] T011 Puertas: `uv run pytest` (rápido) y, con `docker compose up -d db`, `uv run pytest -m ""` (completo).
  El proyecto no tiene linter configurado.

  **Resultado (2026-12-11)**: rápido, 1 956 pasan. Completo: 3 335 pasan; en la primera corrida fallaron 6 pruebas
  de contrato de `tests/contract/test_subscriptions_api.py` que esperaban planes sin `staff` (alta, alta mínima,
  `patients` siempre incluido, módulos sin dependencias y dos ediciones); se ajustaron y pasan las 114 de ese
  archivo. También se ajustaron a 4.3.0 las pruebas que fijan la versión (`test_main.py`,
  `test_health_settings.py`, `test_openapi_contract.py`, `test_dashboard_openapi.py`).
- [X] T012 README: la regla de `module_keys` dice `patients` y `staff`
- [X] T013 Verificación con los ambientes compartidos (quickstart), después de V53 en Azure dev con el OK de la
  persona responsable

  **Resultado (2026-12-11)**: los pasos 1 a 3 pasan.
  - Paso 1: V53 se aplicó en Azure dev con el OK de la persona responsable («V53: 3 plan(es) recibieron el modulo
    staff»), y este servicio corre la versión 4.3.0 en 8001.
  - Paso 2: la API pública (8006) trae `staff` en los 7 planes, y cada plan conserva sus demás módulos.
  - Paso 3: en el Frontend (8080), Jorge Salas (Dueño, plan Luna) ve Personal en Mi consultorio, con «Doctores
    1 de 1», «Asistentes 0 de 1» y el botón «Dar de alta».

  - Paso 4 (mismo día, con T008 de la spec 030 del Backoffice): en la edición de Luna, «Personal» está marcado y
    bloqueado. Al guardar sin tocar nada, el Backoffice avisa «No había cambios que guardar.» y no envía ninguna
    escritura. Al volver a pedirlo a esta API, Luna sigue con `staff`. Que una edición real conserve `staff` lo
    cubren las pruebas de contrato de `tests/contract/test_subscriptions_api.py` (T011).

## Dependencies & Execution Order

- Setup (T001) → Foundational (T002–T003) → US1 (T004–T007) y US2 (T008–T010) → Polish.
- US2 solo depende de la fase 1 en el código; en cada ambiente es lo que corrige los planes existentes.

## Implementation Strategy

Las dos historias son P1 y pequeñas: se entregan juntas en un solo PR. La corrección visible para el Dueño llega
con la migración (US2); la regla (US1) evita que vuelva a pasar.
