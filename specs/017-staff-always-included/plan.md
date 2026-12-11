# Implementation Plan: Todo plan incluye Personal

**Branch**: `017-staff-always-included` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/017-staff-always-included/spec.md`

## Summary

`staff` se suma a `patients` como clave que el servicio garantiza en todo plan
([research](research.md) R1): `src/clinic_modules.py` expone `ALWAYS_INCLUDED_KEYS` y
`SubscriptionService._resolve_modules` la usa al crear y al editar módulos; solo las demás claves se validan
contra la API de usuarios (R2). Una migración de Alembic nueva (0014) agrega la fila `staff` a cada plan que no
la tenga, idempotente, con `downgrade` sin efecto (R3); mailySoft-DB recibe la misma migración como V53 (R4). Sin
endpoints, permisos, columnas ni variables de entorno nuevos.

## Technical Context

**Language/Version**: Python 3.14+ (igual que el resto del servicio)

**Primary Dependencies**: las del proyecto, sin dependencias nuevas.

**Storage**: PostgreSQL 17; migración `0014_staff_always_included.py`: `INSERT … SELECT id, 'staff' FROM
subscriptions ON CONFLICT DO NOTHING`. En mailySoft-DB, `V53__system_staff_always_included.sql`.

**Testing**: pytest + pytest-asyncio. Nivel rápido: `test_clinic_modules.py` y el Service con dobles
(`test_subscription_service.py`). Nivel lento: la migración 0014 contra PostgreSQL real
(`tests/integration/test_migrations.py`). Postman: la colección de Suscripciones espera `staff`.

**Target Platform**: el contenedor del servicio (sin cambios).

**Project Type**: API web (un servicio).

**Performance Goals**: sin cambio; un alta o edición con solo las claves garantizadas deja de consultar la API de
usuarios.

**Constraints**: Principio IX (el catálogo de módulos es de la API de usuarios): el servicio solo conoce las dos
claves que garantiza.

**Scale/Scope**: 7 planes en Azure dev; 2 archivos de `src/` con lógica, textos de contrato y una migración.

## Constitution Check

| Principio | Cumple | Nota |
|---|---|---|
| Capas (Router → Service → Repository) | Sí | La regla vive en el Service, como la de `patients`. |
| DTO y contrato | Sí | Solo cambian descripciones; el esquema de la respuesta no cambia. |
| VI (esquema por migraciones de Alembic) | Sí | Migración 0014; sin DDL manual. |
| VII (impacto en datos existentes) | Sí | Solo agrega filas `staff`; no quita ni cambia otras (research R3). |
| IX (catálogo de módulos ajeno) | Sí | Igual que `patients`: dos claves conocidas, ninguna lista fija más. |
| Pruebas antes del código | Sí | Las pruebas nuevas y ajustadas van antes del cambio (tasks). |

Sin violaciones; Complexity Tracking vacío.

## Ajustes a las pruebas existentes

Las pruebas que esperan `[patients]` o `[patients, …]` como resultado de un alta o una edición pasan a incluir
`staff` en su lugar alfabético. Las del repositorio (que guarda lo que el Service ya resolvió) no cambian.

## Documentación y despliegue

- `src/dtos/subscription.py`, `src/routers/subscriptions.py`, `src/main.py`, `src/clinic_modules.py`,
  `src/models/subscription.py`, `project-definition/DATA_SCHEMA.md` y `create_database.sql`: «siempre incluye
  `patients` y `staff`».
- Versión 4.3.0 en `pyproject.toml` y `src/__init__.py`.
- Despliegue: aplicar V53 en Azure dev (con el OK de la persona responsable) y reiniciar el servicio.

## Project Structure

### Documentation (this feature)

```text
specs/017-staff-always-included/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/staff-always-included.md
├── checklists/requirements.md
└── tasks.md
```

### Source Code (repository root)

```text
alembic/versions/0014_staff_always_included.py   # nueva
src/clinic_modules.py                             # STAFF_KEY y ALWAYS_INCLUDED_KEYS
src/services/subscription_service.py              # _resolve_modules
src/dtos/subscription.py, src/routers/subscriptions.py, src/main.py, src/models/subscription.py  # textos
tests/unit/test_clinic_modules.py, tests/unit/test_subscription_service.py, tests/unit/fakes.py
tests/integration/test_migrations.py
tests/postman/collections/MailySoft-System-Suscripciones.postman_collection.json
```

## Trazabilidad de requisitos

| Requisito | Dónde |
|---|---|
| FR-001, FR-003 | `clinic_modules.py`, `_resolve_modules` |
| FR-002 | `_resolve_modules` (solo las claves no garantizadas van a la API de usuarios) |
| FR-004 | `0014_staff_always_included.py`, V53 en mailySoft-DB |
| FR-005 | textos del contrato y del esquema |
| FR-006 | `pyproject.toml`, `src/__init__.py` |

## Complexity Tracking

Sin entradas.
