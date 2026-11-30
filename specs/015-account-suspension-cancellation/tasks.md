---

description: "Task list for spec 015: suspensión por falta de pago y cancelación del plan"
---

# Tasks: Suspensión por falta de pago y cancelación del plan

**Input**: Design documents from `/specs/015-account-suspension-cancellation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: la constitución (Principio V) exige pruebas para toda funcionalidad: cada historia lleva sus
pruebas. `/speckit-implement` corre el nivel rápido (`uv run pytest`); como esta feature la integra quien
coordina, también se corre el nivel lento (`uv run pytest -m ""`) contra la base de Docker (puerto 5434).

**Organization**: tareas agrupadas por historia de usuario (spec.md) para implementarlas y probarlas por
separado.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: se puede hacer en paralelo (otro archivo, sin dependencias pendientes)
- **[Story]**: historia a la que pertenece (US1, US2, US3, US4)

## Path Conventions

Proyecto único: `src/`, `tests/`, `alembic/` en la raíz del repositorio.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: versión, configuración y vocabulario compartido.

- [X] T001 Subir la versión `4.1.0` → `4.2.0` en `src/__init__.py`, `pyproject.toml` y `uv.lock`, y los literales de `tests/unit/test_main.py`, `tests/unit/test_health_settings.py`, `tests/contract/test_openapi_contract.py` y `tests/contract/test_dashboard_openapi.py` (ajuste A3)
- [X] T002 Añadir `AccountStatusSettings` (`ACCOUNT_RESTRICTIONS_START_AT` obligatoria, ISO 8601 con zona y en UTC; `ACCOUNT_STATUS_JOB_ENABLED` = `true`; `ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS` = 21600, entero de 60 a 86400; `ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS` = 300, entero de 10 a 86400) y `ServiceIdentitySettings` (`AUTH0_DOMAIN`, `AUTH0_AUDIENCE`, `AUTH0_M2M_CLIENT_ID`, `AUTH0_M2M_CLIENT_SECRET` opcionales y de todo o nada; `AUTH0_M2M_TIMEOUT_SECONDS` = 5, mayor que 0 y hasta 30) con sus `get_*` cacheados y `service_identity_from(...)` (lanza `InvalidSettingsError` con las que faltan) en `src/config.py`
- [X] T003 Añadir `ErrorCode.ALREADY_CANCELLED`, su mensaje «La cuenta ya está cancelada. Para volver a usarla, realice su pago.» y los mensajes de validación de `reason` en el bloque `subscription-periods` en `src/messages.py`; `AccountAlreadyCancelledError` (409) en `src/exceptions.py`; ajustar a 29 códigos `tests/unit/test_error_messages.py`, `tests/unit/test_billing_messages.py`, `tests/unit/test_dashboard_messages.py`, `tests/unit/test_health_messages.py`, `tests/contract/test_openapi_contract.py` y `tests/contract/test_dashboard_openapi.py` (ajuste A2)
- [X] T004 Fixture `autouse` en `tests/conftest.py`: definir `ACCOUNT_RESTRICTIONS_START_AT=2020-01-01T00:00:00Z`, `ACCOUNT_STATUS_JOB_ENABLED=false`, borrar `AUTH0_*`, no leer `.env` en las configuraciones nuevas y limpiar sus cachés (ajuste A6)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: esquema, modelos, reglas puras y representación ampliada que usan todas las historias.

**⚠️ CRITICAL**: ninguna historia empieza antes de terminar esta fase.

- [X] T005 Migración `alembic/versions/0013_account_suspension_cancellation.py` con exactamente el SQL de `specs/015-account-suspension-cancellation/contracts/database-schema.sql` (columna `subscription_charges.initiated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP` rellenada desde `created_at`; tablas `subscription_cancellations` y `account_access_notifications` con sus CHECK, índices y disparadores) y `downgrade` reversible
- [X] T006 [P] Modelo `SubscriptionCancellation` en `src/models/subscription_cancellation.py` (`outcome IN ('active','resumed','paid')`, `reason` de 1 a 500, índice único parcial `subscription_cancellations_active_key`) y `AccountAccessNotification` en `src/models/account_access_notification.py` (`reason IN ('non_payment','cancelled')`, `status IN ('pending','confirmed')`, `attempts >= 0`); exportarlos en `src/models/__init__.py`
- [X] T007 [P] Columna `initiated_at` en `src/models/subscription_charge.py` y `CHARGE_COLUMNS` en `tests/unit/test_billing_design_rules.py` (ajuste A5)
- [X] T008 [P] Reglas puras en `src/services/account_rules.py`: `GRACE = 72 h`, `effective_due_at(D, E) = max(D, E)`, `non_payment_dates(D', grace)`, `cancellation_effective_at(D', now)`, `account_access(now, due, restrictions_start_at, pending_initiated, cancels_at) -> AccountAccess` (data-model §4)
- [X] T009 [P] Pruebas de las reglas con las fechas de la spec (D = 2026-12-01T18:00:00Z; gracia 2026-12-04T18:00:00Z; bloqueo 2027-01-01T18:00:00Z; cobro iniciado antes/después de D; cancelación programada y en efecto; entrada en vigor en el futuro y en el pasado; fin de mes) en `tests/unit/test_account_rules.py`
- [X] T010 Ampliar `SubscriptionPeriodRead` con `account_status`, `access`, `read_only_from`, `blocked_from`, `cancels_at` y `cancellation_reason` (los cuatro últimos anulables; quince claves siempre presentes; «quince campos siempre están presentes» en la descripción) y crear `SubscriptionCancellationCreate` (`reason` de 1 a 500 caracteres sin los espacios de los extremos o `null`, `extra="forbid"`) en `src/dtos/subscription_period.py`; ajustar las claves exactas en `tests/unit/test_subscription_period_dtos.py`, `tests/contract/test_subscription_periods_openapi.py` y `tests/contract/test_subscription_periods_api.py` (ajuste A4)
- [X] T011 Repository de periodos en `src/repositories/subscription_period_repository.py`: `add_charge(initiated_at=...)`, `get_active_cancellation`, `create_cancellation` (devuelve la vigente si otra solicitud ganó la carrera), `resume_cancellation`, `apply_charge` termina la vigente con `paid` en la misma transacción, `list_organization_ids` (paginado) y `charges_pending_initiated` si hace falta
- [X] T012 [P] Repository de la bandeja en `src/repositories/account_access_notification_repository.py`: `get`, `record` (inserta o reemplaza solo si cambian los valores y el `computed_at` nuevo es mayor; queda `pending`), `confirm(organization_id, computed_at, at)` y `fail(organization_id, computed_at, at)` con compare-and-swap, `list_pending(limit)`
- [X] T013 Dobles en `tests/billing_support.py` (cancelaciones e `initiated_at` en `FakePeriodRepository`; `make_world` con entrada en vigor y Notifier) y `tests/account_support.py` (bandeja en memoria, token y Usuarios dobles) (ajuste A7)
- [X] T014 Pruebas de los Repositories contra PostgreSQL 17 (`initiated_at`, una sola vigente con solicitudes simultáneas, `paid` al aplicar, compare-and-swap de la bandeja) en `tests/integration/test_account_status_repositories.py` y de la migración (sube, baja, rellena `initiated_at`) en `tests/integration/test_account_status_migration.py`

**Checkpoint**: esquema y reglas listos.

---

## Phase 3: User Story 1 - Una cuenta que no paga queda Suspendida y después sin acceso (Priority: P1) 🎯 MVP

**Goal**: la consulta calcula `active`/`suspended` y el acceso con la gracia de 72 h y la entrada en vigor;
las fechas llegan a Usuarios en el momento y se reintentan; un recálculo periódico cubre a las
organizaciones que nadie consulta.

**Independent Test**: con reloj controlado, consultar antes, en, 3 días y un mes después de la fecha de pago,
con y sin cobro en proceso, y comprobar el estado y lo que recibió Usuarios (simulación).

### Tests for User Story 1

- [X] T015 [P] [US1] Service con dobles (escenarios 1-8 de US1; entrada en vigor; aviso solo cuando cambian los valores; un aviso fallido no rompe la consulta) en `tests/unit/test_account_status_service.py`
- [X] T016 [P] [US1] Notifier con dobles (registra, envía, confirma por `computed_at`, falla y reintenta; sin identidad de servicio queda pendiente) en `tests/unit/test_account_access_notifier.py`
- [X] T017 [P] [US1] Proveedor del token (caché hasta 60 s antes de vencer, una sola petición concurrente, fallas → no disponible, nunca registra el secreto) en `tests/unit/test_service_identity.py`
- [X] T018 [P] [US1] Clientes contra simulaciones: `put_account_access` (204, 401, 403, 422, 500, red, tiempo agotado, redirección) y `list_organization_ids` (páginas, cuerpo inesperado, 403) en `tests/unit/test_account_access_client.py`
- [X] T019 [P] [US1] Recálculo y tarea con dobles (crea registros que faltan, concilia como servicio, avisa lo que cambió, aísla fallas por organización, Clínicas caída no detiene a las conocidas, la tarea se apaga limpia) en `tests/unit/test_account_status_job.py`
- [X] T020 [P] [US1] Configuración y arranque (variable obligatoria, todo o nada de `AUTH0_*`, advertencia sin identidad, mensajes sin valores) en `tests/unit/test_account_status_config.py`

### Implementation for User Story 1

- [X] T021 [P] [US1] `ServiceTokenProvider` (Auth0 client credentials, caché en memoria, `asyncio.Lock`) y `ServiceIdentityUnavailable` en `src/integrations/service_identity.py` y `src/integrations/errors.py`
- [X] T022 [P] [US1] `UsersApiClient.put_account_access(...)` y `CallerAccess.user_id` (lectura tolerante de `user.id`) en `src/integrations/users_api.py`; `AccountAccessNotAccepted` en `src/integrations/errors.py`
- [X] T023 [P] [US1] `ClinicsApiClient.list_organization_ids(token)` (`GET /api/v1/organizations?page&limit=100`, validación estricta, tope de 1000 páginas) en `src/integrations/clinics_api.py`
- [X] T024 [US1] `AccountAccessNotifier` (`sync(organization_id, access)`, `retry_pending(limit)`) en `src/services/account_access_notifier.py`
- [X] T025 [US1] En `src/services/subscription_period_service.py`: registrar `initiated_at` con el reloj, calcular `AccountAccess` (cobros pendientes tras la conciliación, cancelación vigente, `E`), devolverlo en `PeriodView`, avisar tras la consulta y tras iniciar un pago, y `refresh_as_service(organization_id)`/`ensure_period_as_service(...)` para el recálculo (Pagos con `get_payment_as_service`)
- [X] T026 [US1] `AccountStatusRecalculation` (un ciclo: listar en Clínicas con el token de servicio, crear registros que faltan, recalcular cada periodo y avisar) en `src/services/account_status_recalculation.py` y `AccountStatusJob` (dos cadencias, cancelable) en `src/services/account_status_job.py`
- [X] T027 [US1] Composición en `src/dependencies.py` (Notifier por petición, Service con entrada en vigor y Notifier, funciones del ciclo con sesiones propias) y en `src/main.py` (cargar y validar las configuraciones nuevas, advertencia sin identidad de servicio, proveedor del token en `app.state`, arrancar y detener la tarea)
- [X] T028 [US1] Simulaciones: `PUT /api/v1/tenants/{tenant_id}/account-access` con `/__test__/account-access` y fallas en `tests/stubs/users_api/app.py`; `GET /api/v1/organizations` (listado) en `tests/stubs/clinics_api/app.py` (ajuste A10)
- [X] T029 [US1] Contrato HTTP de la consulta ampliada (campos nuevos, gracia, entrada en vigor, aviso a la simulación de Usuarios) en `tests/contract/test_account_cancellation_api.py`; vaciar las tablas nuevas en las fixtures `api`/`billing_api` de `tests/conftest.py`

**Checkpoint**: US1 funciona y se prueba sola.

---

## Phase 4: User Story 2 - El Dueño cancela su plan y puede arrepentirse (Priority: P1)

**Goal**: `POST`/`DELETE …/cancellation` con las reglas de FR-007 a FR-011 y FR-013.

**Independent Test**: cancelar una organización al corriente, otra en prueba y otra vencida; reanudar antes
de la fecha; dejar pasar la fecha; comprobar `cancels_at`, el estado y lo que recibió Usuarios.

### Tests for User Story 2

- [X] T030 [P] [US2] Service con dobles (escenarios 1-7 de US2, motivo, quién la pidió, 409 `already_cancelled` al cancelar y al reanudar, reanudar sin cancelación es no-op, aviso `cancelled` y vuelta a `non_payment`) en `tests/unit/test_account_status_service.py`
- [X] T031 [P] [US2] Contrato HTTP (200 en las dos, idempotencia, cuerpo inválido 422, 409, representación) en `tests/contract/test_account_cancellation_api.py`
- [X] T032 [P] [US2] Control de acceso (401, 403 sin permiso y con cambio de contraseña, 404, 422 del identificador después del acceso, 503 de Usuarios y de Clínicas, nada cambia) en `tests/contract/test_account_cancellation_access_control.py`

### Implementation for User Story 2

- [X] T033 [US2] `cancel(token, organization_id, requested_by, reason)` y `resume(token, organization_id, resolved_by)` en `src/services/subscription_period_service.py`
- [X] T034 [US2] Operaciones `create_subscription_cancellation` y `delete_subscription_cancellation` (`require_caller(SUBSCRIPTION_PERIODS_WRITE)` + `protected_caller`, 200, `Cache-Control: no-store`, documentación en español con 401/403/404/409/422/500/503) en `src/routers/subscription_periods.py`
- [X] T035 [US2] Matriz de permisos en `tests/contract/test_permission_coverage.py` (`EXPECTED_PERMISSIONS`, `ME_BASED_OPERATIONS`, `snapshot` con las tablas nuevas) (ajuste A1)

**Checkpoint**: US1 y US2 funcionan.

---

## Phase 5: User Story 3 - Una cuenta Cancelada vuelve pagando (Priority: P1)

**Goal**: un cobro aplicado termina cualquier cancelación con `paid` y la cuenta sigue FR-003 con la nueva
fecha.

**Independent Test**: con una cuenta `cancelled`, iniciar y aprobar un pago y comprobar `active`/`full`, el
importe del plan vigente y que el periodo empieza en la aprobación.

- [X] T036 [P] [US3] Service con dobles (escenarios 1-4 de US3, incluida la cancelación programada con un cobro anterior) en `tests/unit/test_account_status_service.py`
- [X] T037 [P] [US3] Contrato HTTP: pagar una cuenta cancelada y una con cancelación programada en `tests/contract/test_account_cancellation_api.py`
- [X] T038 [US3] Comprobar que `apply_charge` (T011) y el doble terminan la cancelación vigente y que la vista y el aviso reflejan `paid` en `src/services/subscription_period_service.py`

---

## Phase 6: User Story 4 - El Dueño y la aplicación conocen el estado de la cuenta (Priority: P2)

**Goal**: la consulta documenta y devuelve los campos nuevos (FR-019, FR-020).

**Independent Test**: consultar en cada escenario de US1-US3 y comprobar los seis campos; abrir `/docs`.

- [X] T039 [P] [US4] Ejemplos y descripción de la consulta, de cancelar y de reanudar en `src/routers/subscription_periods.py`; descripción de la API y de la etiqueta `subscription-periods` sin «no bloquea ni suspende» en `src/main.py`
- [X] T040 [P] [US4] Pruebas del OpenAPI de las operaciones nuevas (permiso, seguridad, respuestas, ejemplos, esquemas) en `tests/contract/test_subscription_periods_openapi.py`

---

## Phase 7: Polish & Cross-Cutting Concerns

- [X] T041 [P] `.env.example` y `docker-compose.yml` con las nueve variables nuevas (una obligatoria)
- [X] T042 [P] README: regla de suspensión y cancelación, operaciones y campos nuevos, identidad de servicio, tarea en segundo plano, variables y pasos manuales
- [X] T043 [P] `project-definition/DATA_SCHEMA.md` con la columna y las dos tablas (`-- [spec 015-account-suspension-cancellation]`)
- [X] T044 Colección `tests/postman/collections/MailySoft-System-Periodos.postman_collection.json` (carpeta «6. Cancelación», quince campos en las consultas), `tests/postman/docker-compose.e2e.yml` (variable obligatoria y tarea apagada) y las guardianas de `tests/contract/test_periods_postman_collection.py` (ajustes A8, A9)
- [X] T045 Nivel rápido `uv run pytest` en verde (2026-11-29: 2435 passed, 891 deselected)
- [X] T046 Nivel lento `uv run pytest -m ""` contra la base de Docker en verde (repetir los archivos que fallen si el contenedor se cae) (2026-11-29: 3326 passed contra PostgreSQL 17 en el puerto 5434)
- [X] T047 Revisión final: sin tokens ni secretos en registros, capas (`test_layering.py`), trazabilidad del plan

---

## Dependencies & Execution Order

- **Setup (T001-T004)** → **Foundational (T005-T014)** → historias.
- **US1 (T015-T029)** es el MVP: el estado de la cuenta, el aviso y el recálculo.
- **US2 (T030-T035)** depende de T010-T012 y del aviso de US1 (T024).
- **US3 (T036-T038)** depende de T011 (`apply_charge` con `paid`) y de US2 (las cancelaciones).
- **US4 (T039-T040)** depende de T010 y de las operaciones de US2.
- **Polish (T041-T047)** al final.

## Parallel Example: User Story 1

```text
T015, T016, T017, T018, T019, T020   # pruebas en archivos distintos
T021, T022, T023                     # integraciones en archivos distintos
```

## Implementation Strategy

1. Setup y Foundational (esquema, reglas, DTO).
2. US1 (MVP): estado y aviso; validar con el nivel rápido.
3. US2 y US3: cancelar, reanudar y volver pagando.
4. US4 y Polish: documentación, Postman, puertas completas.
