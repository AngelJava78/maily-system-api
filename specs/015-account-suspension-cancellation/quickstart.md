# Quickstart: Suspensión por falta de pago y cancelación del plan

Cómo comprobar la feature. El contrato está en [contracts/api-contract.md](contracts/api-contract.md), lo
que se consume de otros sistemas en [contracts/consumed-contracts.md](contracts/consumed-contracts.md) y la
base en [data-model.md](data-model.md).

## Prerrequisitos

- Dependencias instaladas (`uv sync`).
- Para el nivel lento: la base de pruebas de Docker Compose (`docker compose -p maily-system-api up -d db`,
  puerto 5434) y `TEST_DATABASE_URL` apuntando a `maily_system_test` en esa base.
- Ninguna prueba necesita Auth0, Usuarios, Clínicas ni Pagos reales: la fixture `autouse` de
  `tests/conftest.py` define `ACCOUNT_RESTRICTIONS_START_AT`, apaga la tarea en segundo plano y borra las
  variables `AUTH0_*`.

## Pruebas

```powershell
uv run pytest            # nivel rápido: reglas, Service, Notifier, tarea, clientes, configuración
uv run pytest -m ""      # todo: además la migración 0013, los Repositories y el contrato HTTP
```

Esperado: todo en verde. Las pruebas de reglas reproducen las fechas de la spec (fecha de pago
2026-12-01T18:00:00Z; gracia hasta 2026-12-04T18:00:00Z; sin acceso desde 2027-01-01T18:00:00Z).

## Comprobación manual (servicio local con las simulaciones o contra un ambiente de prueba)

1. Consultar el periodo de una organización al corriente → `account_status` `active`, `access` `full`,
   `read_only_from` = `payment_due_at`, `blocked_from` = un mes después, `cancels_at` `null`.
2. `POST …/cancellation` con `{"reason": "Prueba"}` → 200, `cancels_at` = `payment_due_at`, la cuenta sigue
   `active`/`full`; repetirlo → 200 con la misma fecha y el mismo motivo.
3. `DELETE …/cancellation` → 200, `cancels_at` `null`; repetirlo → 200 sin cambios.
4. Con una organización vencida: `POST …/cancellation` → 200 con `account_status` `cancelled`, `access`
   `blocked`; `DELETE …/cancellation` → 409 `already_cancelled`; `POST …/cancellation` → 409
   `already_cancelled`.
5. Iniciar el pago de esa organización y aprobarlo en Pagos (o en la simulación); consultar → `active`/`full`,
   `cancels_at` `null` y la nueva fecha de pago empieza en la aprobación.
6. Con la identidad de servicio configurada: la tabla `account_access_notifications` tiene una fila
   `confirmed` por organización consultada y Usuarios (spec 025) devuelve las mismas fechas en
   `GET /api/v1/tenants/{tenant_id}/account-access`.
7. Sin la identidad de servicio: el arranque registra la advertencia y las filas quedan `pending`; nada falla.

## Arranque y configuración

- Sin `ACCOUNT_RESTRICTIONS_START_AT` (o sin zona horaria) → el servicio no arranca y el mensaje nombra la
  variable, nunca su valor.
- Con solo algunas de `AUTH0_DOMAIN`, `AUTH0_AUDIENCE`, `AUTH0_M2M_CLIENT_ID`, `AUTH0_M2M_CLIENT_SECRET` →
  no arranca y nombra las que faltan. Con ninguna → arranca con una advertencia.
- `ACCOUNT_STATUS_JOB_ENABLED=false` → no corre ni el recálculo ni los reintentos.

## Despliegue

1. Aplicar la migración 0013 (`alembic upgrade head`; en Azure dev, el `V__` equivalente de mailySoft-DB, a
   mano y con el OK de la persona responsable).
2. Definir `ACCOUNT_RESTRICTIONS_START_AT` (el instante del despliegue o uno posterior: SC-005) y las cuatro
   `AUTH0_*` de la aplicación M2M.
3. En Usuarios (spec 025), dar de alta la identidad de servicio con el rol «System API Service».
4. Desplegar esta versión (`4.2.0`) y comprobar en `/info` la versión.
