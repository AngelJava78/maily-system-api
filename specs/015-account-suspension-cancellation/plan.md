# Implementation Plan: Suspensión por falta de pago y cancelación del plan

**Branch**: `015-account-suspension-cancellation` | **Date**: 2026-11-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/015-account-suspension-cancellation/spec.md`

**Note**: This template is filled in by the `/speckit-plan` command; its definition describes the execution workflow.

## Summary

La API pasa de «informa y cobra» a **decidir** el estado de cada cuenta: `active`, `suspended` (solo lectura
desde la fecha de pago —o 72 h después si había un cobro pendiente iniciado antes— y sin acceso un mes
después) o `cancelled` (sin acceso desde que termina lo pagado, cuando el Dueño cancela). La consulta del
periodo (spec 010) suma `account_status`, `access`, `read_only_from`, `blocked_from`, `cancels_at` y
`cancellation_reason`; dos operaciones nuevas, `POST` y `DELETE …/{organization_id}/cancellation`, cancelan y
reanudan (200 con la misma representación; 409 `already_cancelled`). Un cobro aplicado termina cualquier
cancelación «por pago». Las fechas se informan a Usuarios (`PUT /api/v1/tenants/{tenant_id}/account-access`,
spec 025) con una identidad de servicio propia (credenciales de cliente de Auth0) y una bandeja de salida que
reintenta hasta que Usuarios confirma; una tarea en segundo plano recalcula todas las organizaciones de
Clínicas al menos una vez al día. Una fecha de entrada en vigor obligatoria evita que alguien pierda el acceso
el día del despliegue.

Enfoque técnico (decisiones y evidencia en [research.md](research.md)):

- **Reglas puras (R1-R3)**: `services/account_rules.py` con `D' = max(D, E)`, la gracia de 72 h, el mes
  calendario, la fecha de efecto de una cancelación y el estado de la cuenta; probadas con las fechas de la
  spec y sin dobles.
- **Datos (R2, R4, R8, R18)**: migración `0013`: `subscription_charges.initiated_at` (reloj del Service),
  `subscription_cancellations` (historial; una vigente por índice único parcial) y
  `account_access_notifications` (bandeja de salida, una fila por organización).
- **Operaciones (R5-R7)**: `create_subscription_cancellation` y `delete_subscription_cancellation`, permiso
  `subscription_periods:write` comprobado con `/authorization/me` (guarda quién pidió), control del Dueño de
  la spec 010, cuerpo opcional con `reason` de 1 a 500 caracteres.
- **Aviso (R8-R10)**: `AccountAccessNotifier` registra el cálculo cuando cambia y lo envía en ese momento; lo
  pendiente se reintenta en segundo plano; confirmar es compare-and-swap por `computed_at`.
- **Identidad de servicio (R9)**: `integrations/service_identity.py`, copia del proveedor M2M de Clínicas
  (token en memoria hasta su vencimiento), configuración opcional de todo o nada.
- **Recálculo (R11-R13)**: `AccountStatusJob` en el `lifespan` (reintentos cada 5 min, recálculo cada 6 h por
  omisión), lista organizaciones en Clínicas, crea los registros que faltan, concilia con Pagos con el token
  de servicio existente y avisa lo que cambió.
- **Versión (R17)**: `4.1.0` → `4.2.0`.

## Technical Context

**Language/Version**: Python 3.14+ (el entorno de desarrollo ejecuta 3.15)

**Primary Dependencies**: las del proyecto, **sin dependencias nuevas** (FastAPI, Pydantic v2 +
pydantic-settings, SQLAlchemy 2.0 async + asyncpg, Alembic, httpx, uvicorn) y la biblioteca estándar
(`asyncio`, `datetime`). Desarrollo: pytest, pytest-asyncio; herramienta aparte: Newman.

**Storage**: PostgreSQL 17. Migración `0013_account_suspension_cancellation.py`: una columna nueva en
`subscription_charges` y dos tablas nuevas (`subscription_cancellations`, `account_access_notifications`).

**Testing**: pytest + pytest-asyncio + httpx. Nivel rápido: reglas puras, Service con dobles (cancelar,
reanudar, gracia, entrada en vigor, pago que termina la cancelación, aviso), Notifier, tarea, proveedor del
token, clientes de Usuarios y Clínicas contra simulaciones, configuración y arranque. Nivel lento: migración,
Repositories contra PostgreSQL 17 real y contrato HTTP. Postman/Newman: la colección de Periodos ampliada (lo
corre quien integra).

**Target Platform**: contenedor Linux (Docker Compose); la pila e2e define la variable obligatoria nueva.

**Project Type**: web-service

**Performance Goals**: la consulta conserva el objetivo de la spec 010 (< 3 s en el 95 %); el aviso a
Usuarios solo se envía en la petición cuando los valores cambian (con el tiempo máximo de Usuarios). El
recálculo procesa las organizaciones una por una (decenas o cientos hoy), sin bloquear peticiones.

**Constraints**: ninguna operación del Dueño falla porque Usuarios no responda al aviso; la API no bloquea
ninguna petición por el estado de la cuenta (FR-022); acceso con falla cerrada como en la spec 010; todo
instante sale del reloj inyectable; el token de servicio y el secreto nunca se guardan ni se registran;
ninguna prueba toca Auth0, Usuarios, Clínicas ni Pagos reales; la tarea en segundo plano no impide arrancar
ni apagar.

**Scale/Scope**: 2 operaciones nuevas y 1 ampliada; 1 código de error nuevo (28 → 29); 1 migración (1
columna, 2 tablas); 9 variables de entorno nuevas (1 obligatoria); módulos nuevos en `src/`: `account_rules`,
`account_access_notifier`, `account_status_recalculation`, `account_status_job`, `service_identity`, 2
Repositories, 2 modelos, 1 DTO de entrada; modificados de forma aditiva: config, main, dependencies, security
(sin cambios de permisos), messages, exceptions, routers/subscription_periods, servicio y Repository de
periodos, clientes de Usuarios y Clínicas, DTO del periodo.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principio / regla | Evaluación inicial | Tras diseño (Fase 1) |
|---|---|---|
| I. Capas estrictas y código en `src/` | ✅ | ✅ Router: valida con DTOs, llama al Service, serializa. Reglas puras en `account_rules`; orquestación en Services (sin `fastapi` ni `sqlalchemy`); SQL (una cancelación vigente, `paid` en la transacción del cobro, compare-and-swap de la bandeja) en Repositories; Auth0, Usuarios y Clínicas en `integrations/`. La tarea recibe funciones que arma `dependencies.py` con sesiones propias (como la salud). `test_layering.py` lo vigila sin cambios |
| II. Modelos ≠ DTOs | ✅ | ✅ `SubscriptionCancellation` y `AccountAccessNotification` (ORM) separados de `SubscriptionPeriodRead` y `SubscriptionCancellationCreate`; ningún DTO expone `requested_by`, intentos ni tokens |
| III. Asincronía | ✅ | ✅ httpx y SQLAlchemy async; la tarea es una corrutina de `asyncio`; sin llamadas bloqueantes |
| IV. OpenAPI y REST | ✅ | ✅ Subrecurso `cancellation` bajo el periodo: `POST` crea (200 también si ya existe: idempotente, acordado), `DELETE` reanuda (200 con la representación; no-op si no hay); 401/403/404/409/422/500/503 con ejemplos en español; sin listados |
| V. Pruebas pytest | ✅ | ✅ Service con dobles; Repositories y migración contra PostgreSQL 17 real; endpoints por HTTP; simulaciones de Usuarios (registro de acceso), Clínicas (listado) y Auth0 con sus fallas; cobertura de permisos ampliada; niveles rápido/lento; colección de Postman actualizada en el mismo cambio |
| VI. Migraciones Alembic | ✅ | ✅ `0013` reversible; modelos consistentes (`test_models_match_migrations.py`); cambio declarado en [data-model.md](data-model.md); `DATA_SCHEMA.md` con `-- [spec 015-account-suspension-cancellation]`; sin datos iniciales (la columna nueva se rellena desde `created_at`) |
| VII. Idioma | ✅ | ✅ Rutas, campos, estados y códigos en inglés; mensajes, OpenAPI y documentos en español |
| VIII. Control de acceso delegado | ⚠️ | ⚠️ Las operaciones del Dueño siguen reenviando su token a Usuarios y fallando cerrado (401/403/503) antes de validar o buscar; permiso declarado en cada ruta. **Desviación justificada (C1)**: la identidad de servicio pide su token a Auth0 (credenciales de cliente) para avisar a Usuarios y listar organizaciones; nunca verifica el token de una persona. El token y el secreto no se guardan ni se registran |
| IX. Integraciones | ✅ | ✅ Nada ajeno se copia: la bandeja guarda lo que **esta** API calculó y envió. Llamadas asíncronas con tiempo máximo total y sin redirecciones; el único reintento automático es el `PUT` idempotente a Usuarios (permitido por el principio); fallas traducidas sin filtrar cuerpos ni direcciones; contratos consumidos documentados ([consumed-contracts.md](contracts/consumed-contracts.md)) y simulados; la consulta no depende del aviso |
| Stack obligatorio | ✅ | ✅ Solo tecnologías de la tabla; sin dependencias nuevas |
| Configuración por entorno, sin secretos | ✅ | ✅ Variables validadas al arrancar en el mismo mensaje que las demás (nombran la variable, nunca su valor); `AUTH0_M2M_CLIENT_SECRET` como secreto; `.env.example` sin valores |
| Docker y Compose | ✅ | ✅ `docker-compose.yml` pasa las variables nuevas; la pila e2e define la obligatoria y apaga la tarea |
| Flujo y puertas de calidad | ✅ | ✅ Matriz «operación → permiso» y colección de Postman actualizadas en este cambio; suite completa (`-m ""`) antes de integrar |

**Resultado**: PASS con **una desviación justificada** (C1, Principio VIII) y sin enmendar la constitución;
se recomienda a la persona responsable una enmienda MINOR (research R9).

## Ajustes a las pruebas existentes

Solo para reconocer lo nuevo; ninguna comprobación de comportamiento cambia:

| Id | Archivo | Ajuste | Por qué |
|---|---|---|---|
| A1 | `tests/contract/test_permission_coverage.py` | `EXPECTED_PERMISSIONS` suma las dos operaciones; `ME_BASED_OPERATIONS` las incluye (se comprueban con `/me`, research R5); `snapshot` incluye las dos tablas nuevas | La prueba exige igualdad exacta con el OpenAPI |
| A2 | `tests/contract/test_openapi_contract.py`, `tests/contract/test_dashboard_openapi.py`, `tests/unit/test_billing_messages.py`, `tests/unit/test_dashboard_messages.py`, `tests/unit/test_health_messages.py`, `tests/unit/test_error_messages.py` | `len(ErrorCode)` 28 → 29 y el conjunto exacto de códigos suma `already_cancelled` | Fijan el catálogo |
| A3 | `tests/contract/test_openapi_contract.py`, `tests/contract/test_dashboard_openapi.py`, `tests/unit/test_main.py`, `tests/unit/test_health_settings.py` | `4.1.0` → `4.2.0` (con `src/__init__.py`, `pyproject.toml`, `uv.lock`) | `test_version.py` exige la misma versión en todos lados |
| A4 | `tests/unit/test_subscription_period_dtos.py`, `tests/contract/test_subscription_periods_openapi.py`, `tests/contract/test_subscription_periods_api.py` | Las claves exactas de `SubscriptionPeriodRead` pasan de 9 a 15 (y «nueve» → «quince» en la descripción) | Fijan la forma de la respuesta |
| A5 | `tests/unit/test_billing_design_rules.py` | `CHARGE_COLUMNS` suma `initiated_at` | Fija las columnas de la tabla |
| A6 | `tests/conftest.py` | La fixture `autouse` define `ACCOUNT_RESTRICTIONS_START_AT`, apaga la tarea, borra `AUTH0_*` y no lee `.env` para las configuraciones nuevas; la fixture `api`/`billing_api` vacía también las tablas nuevas | Las pruebas que arrancan el `lifespan` no conocen la variable obligatoria nueva |
| A7 | `tests/billing_support.py` | `FakePeriodRepository` gana las cancelaciones e `initiated_at`; `make_world` acepta la entrada en vigor y un Notifier doble | El Service usa los métodos nuevos |
| A8 | `tests/contract/test_periods_postman_collection.py` | Las operaciones (G2), la escritura permitida (G7), las carpetas y los fragmentos de escenarios reconocen la cancelación | La colección cubre las operaciones nuevas |
| A9 | `tests/postman/docker-compose.e2e.yml` y la prueba que la fija | `ACCOUNT_RESTRICTIONS_START_AT`, `ACCOUNT_STATUS_JOB_ENABLED: "false"` y las cuatro `AUTH0_*` vacías | La API e2e no arrancaría sin la variable, y nunca debe heredar credenciales reales de Auth0 |
| A11 | `tests/contract/test_health_openapi.py` (número de códigos) y `tests/contract/test_postman_collection.py` | 28 → 29; la guardiana de secretos admite solo la línea exacta `AUTH0_M2M_CLIENT_SECRET: ""` de la pila e2e | Fija el catálogo; la pila e2e vacía la identidad de servicio a propósito y el nombre de la variable contiene la palabra que la guardiana busca |
| A10 | `tests/stubs/users_api/app.py` y `tests/stubs/clinics_api/app.py` | Usuarios: `PUT …/account-access` y su superficie `/__test__/`; Clínicas: `GET /api/v1/organizations` (listado) | Las pruebas y la pila e2e necesitan simular lo nuevo |

## Documentación y despliegue

- **README**: la regla de suspensión y cancelación (y quitar «no bloquea ni suspende»), las operaciones
  nuevas, los campos nuevos, la identidad de servicio, la tarea en segundo plano, las variables nuevas y los
  pasos fuera del código.
- **Descripción de la API** (`src/main.py`) y la etiqueta `subscription-periods`: FR-020.
- **`.env.example`** y **`docker-compose.yml`**: las nueve variables (una obligatoria).
- **`project-definition/DATA_SCHEMA.md`**: columna y tablas con `-- [spec 015-account-suspension-cancellation]`.
  `create_database.sql` no cambia (research R18).
- **mailySoft-DB**: quien coordina escribe el `V__` desde [contracts/database-schema.sql](contracts/database-schema.sql).

## Puntos a confirmar fuera de este repositorio (no bloquean el plan)

1. **Auth0**: aplicación M2M para maily-system-api con la audiencia de la plataforma.
2. **mailySoft-usuarios (spec 025)**: `PUT …/account-access`, el permiso `account_access:update` y el alta de
   la identidad de servicio con el rol «System API Service» (que incluye `organizations:read` para el listado
   de Clínicas).
3. **Operación**: `ACCOUNT_RESTRICTIONS_START_AT` en cada ambiente (el instante del despliegue o uno
   posterior) y la migración 0013 (Azure dev, a mano con el OK de la persona responsable).

## Project Structure

### Documentation (this feature)

```text
specs/015-account-suspension-cancellation/
├── plan.md                      # Este archivo
├── research.md                  # Fase 0: decisiones R1-R20
├── data-model.md                # Fase 1: columna, dos tablas, estado calculado, DTOs y configuración
├── quickstart.md                # Fase 1: cómo comprobarlo
├── contracts/
│   ├── api-contract.md          # Contrato publicado: consulta ampliada, cancelar, reanudar, errores, matriz
│   ├── consumed-contracts.md    # Auth0, Usuarios (account-access), Clínicas (listado), Pagos y pasos manuales
│   └── database-schema.sql      # SQL exacto de la migración 0013 (para mailySoft-DB)
├── checklists/requirements.md
└── tasks.md                     # Fase 2 (/speckit-tasks)
```

### Source Code (repository root)

```text
src/
├── __init__.py                              # (modifica) VERSION = "4.2.0"
├── config.py                                # (modifica) AccountStatusSettings, ServiceIdentitySettings y su validación de todo o nada
├── main.py                                  # (modifica) descripción y etiqueta; lifespan: carga y valida, advierte sin identidad, crea el proveedor del token y arranca/detiene la tarea
├── dependencies.py                          # (modifica) Notifier por petición, Repositories nuevos, funciones de la tarea con sesiones propias
├── messages.py                              # (modifica) ALREADY_CANCELLED y mensajes de `reason`
├── exceptions.py                            # (modifica) AccountAlreadyCancelledError
├── routers/subscription_periods.py          # (modifica) dos operaciones nuevas y la representación ampliada
├── services/
│   ├── account_rules.py                     # (nuevo) reglas puras
│   ├── account_access_notifier.py           # (nuevo) bandeja: registrar, enviar, confirmar, reintentar
│   ├── account_status_recalculation.py      # (nuevo) un ciclo: listar, crear registros, conciliar y avisar
│   ├── account_status_job.py                # (nuevo) la tarea periódica (reintentos y recálculo)
│   └── subscription_period_service.py       # (modifica) estado de la cuenta, cancelar, reanudar, aviso, recálculo de una organización
├── integrations/
│   ├── service_identity.py                  # (nuevo) ServiceTokenProvider (Auth0 client credentials)
│   ├── users_api.py                         # (modifica) put_account_access; CallerAccess.user_id
│   ├── clinics_api.py                       # (modifica) list_organization_ids
│   └── errors.py                            # (modifica) ServiceIdentityUnavailable, AccountAccessNotAccepted
├── repositories/
│   ├── subscription_period_repository.py    # (modifica) initiated_at, cancelaciones, `paid` al aplicar, listar periodos
│   └── account_access_notification_repository.py  # (nuevo)
├── models/
│   ├── subscription_charge.py               # (modifica) initiated_at
│   ├── subscription_cancellation.py         # (nuevo)
│   └── account_access_notification.py       # (nuevo)
└── dtos/subscription_period.py              # (modifica) seis campos y SubscriptionCancellationCreate

alembic/versions/0013_account_suspension_cancellation.py   # (nuevo)

tests/
├── account_support.py                       # (nuevo) dobles del Notifier, del Repository de la bandeja, de Usuarios y del token
├── unit/test_account_rules.py               # (nuevo) historias 1, 2 y 4 con fechas de la spec; entrada en vigor
├── unit/test_account_status_service.py      # (nuevo) cancelar, reanudar, pagar, gracia y aviso con dobles
├── unit/test_account_access_notifier.py     # (nuevo)
├── unit/test_account_status_job.py          # (nuevo) recálculo y tarea con dobles
├── unit/test_service_identity.py            # (nuevo) token, caché, fallas
├── unit/test_account_access_client.py       # (nuevo) PUT a Usuarios y listado de Clínicas contra simulaciones
├── unit/test_account_status_config.py       # (nuevo) variables nuevas y arranque
├── contract/test_account_cancellation_api.py        # (nuevo) HTTP: cancelar, reanudar, consultar, aviso
├── contract/test_account_cancellation_access_control.py  # (nuevo) 401/403/404/422/503 y orden
├── integration/test_account_status_repositories.py  # (nuevo) contra PostgreSQL 17
├── integration/test_account_status_migration.py     # (nuevo) 0013 sube y baja
└── (ajustes A1-A10)
```

**Structure Decision**: el proyecto único de siempre (`src/` y `tests/`), sin carpetas nuevas. La cancelación
es un subrecurso del periodo, así que vive en su Router, Service y Repository; el aviso y el recálculo son
Services propios que reutilizan el Service del periodo para una organización.

## Trazabilidad de requisitos

| Requisito | Dónde se cumple |
|---|---|
| FR-001 a FR-006 (estado, fechas, gracia, pago) | `account_rules` (R1, R2); `subscription_period_service` (`initiated_at`, conciliación) |
| FR-007 a FR-013 (cancelar, reanudar, por pago, historial) | Router y Service (R4-R6); `subscription_cancellations`; `apply_charge` termina la vigente |
| FR-014, FR-015 (aviso y reintentos) | `account_access_notifier`, `account_access_notifications`, `users_api.put_account_access` (R8, R10) |
| FR-016, FR-017 (recálculo con identidad propia; fechas con el reloj de Usuarios) | `account_status_recalculation`, `account_status_job`, `service_identity`, `clinics_api.list_organization_ids` (R9, R11-R13) |
| FR-018 (entrada en vigor) | `ACCOUNT_RESTRICTIONS_START_AT`; `account_rules.effective_due_at` (R3, R15) |
| FR-019 (campos de la consulta) | `SubscriptionPeriodRead` (R7) |
| FR-020 (descripciones) | `main.py`, Router, README (R16) |
| FR-021, FR-022 (acceso y no bloquear) | `require_caller` + control del Dueño (R5); ninguna dependencia lee el estado de la cuenta |

## Complexity Tracking

| Id | Desviación | Por qué hace falta | Alternativa más simple descartada porque |
|---|---|---|---|
| C1 | **Principio VIII** («MUST NOT … comunicarse con Auth0»): la identidad de servicio pide su propio token a Auth0 con credenciales de cliente | FR-016 exige que el recálculo y el aviso usen «su propia identidad de servicio, no el token de ninguna persona», y Usuarios (spec 025) autoriza el `PUT …/account-access` solo con `account_access:update`, que no tiene ninguna persona. El token de una persona no sirve (no existe fuera de su petición y no tiene ese permiso). La comunicación se limita a `POST /oauth/token`; este servicio sigue **sin verificar** ningún token: el de cada persona se reenvía a Usuarios como siempre | Un token estático en una variable caduca (Auth0) y obligaría a renovarlo a mano en cada ambiente; delegar el aviso a otro servicio (Clínicas ya tiene M2M) mezclaría responsabilidades y añadiría un salto que también necesitaría identidad |

Limitaciones aceptadas, que no son violaciones:

- **Sin identidad de servicio configurada**, los avisos quedan pendientes y el recálculo no lista Clínicas (el
  servicio arranca con una advertencia): así el servicio local sigue arrancando sin credenciales nuevas.
- **Pagos no verifica cobros con un token sin organización**: en segundo plano los cobros pendientes quedan
  sin verificar y cuentan como pendientes (como máximo 72 h de gracia, research R12).
- **Varias réplicas** pueden recalcular a la vez: inofensivo (todo es idempotente), sin bloqueo distribuido.
