# Feature Specification: Todo plan incluye Personal

**Feature Branch**: `017-staff-always-included`

**Created**: 2026-12-11

**Status**: Draft

**Input**: User description: «Todos los planes, individual y empresarial incluyen Personal. Por ejemplo, el plan
más pequeño, incluye por lo menos una asistente. Pero no me está apareciendo. Revisa y corrige esta situación.»
Lo dijo la persona responsable el 2026-12-11, al ver que la cuenta de un Dueño con el plan Luna no tiene la sección
Personal en Mi consultorio. La causa: el catálogo guarda los módulos de cada plan y en Azure dev tres de los siete
planes (Luna, Tritón y Tierra) no traen el módulo `staff` («Personal»), aunque todos permiten al menos una asistente.
El Frontend arma el menú con los módulos del plan, así que en esos planes no aparece Personal. Esta especificación
cubre lo que le toca a `maily-system-api`: que `staff` vaya siempre, igual que `patients`, y que los planes
existentes lo reciban. Tiene dos piezas hermanas: Backoffice `030-staff-always-included` (el formulario del
catálogo) y una migración de Flyway en mailySoft-DB.

## Relación con otras specs

| Repositorio | Spec | Relación con esta spec |
|---|---|---|
| maily-system-api | `004-correct-subscriptions-api` | Amplía su FR-017 («`patients` siempre incluido»): desde ahora son dos claves, `patients` y `staff`. |
| maily-system-api | `008-subscription-modules-table` | Los módulos siguen en `subscription_modules`; la migración nueva solo agrega filas. |
| maily-system-api | `009-remove-module-dependencies` | Sin cambio: ninguna otra clave se valida contra las demás. |
| maily-backoffice | `030-staff-always-included` | «Personal» queda marcado y sin poder quitarse, como «Pacientes». |
| mailySoft-frontend | `060-personal`, `065-cuenta-del-personal` | Sin cambio: la sección Personal aparece en cuanto el plan trae `staff`. |
| mailySoft-DB | `V53__system_staff_always_included.sql` | Lleva el mismo cambio de datos a los ambientes compartidos. |

## Clarifications

### Session 2026-12-11

- Q: ¿Qué planes incluyen Personal? → A: Todos, Individual y Empresarial (lo dijo la persona responsable).
- Q: ¿Se corrige solo el dato de los tres planes o también la regla? → A: Las dos cosas (opción recomendada, sin
  pregunta): una regla que el servicio garantiza, igual que `patients`, para que un plan nuevo o editado no pueda
  quedar sin Personal, y una migración para los planes que ya existen.
- Q: ¿Y si un plan no tiene asistentes (`assistants_limit` 0)? → A: Igual incluye `staff`: la regla de la persona
  responsable es «todos los planes». Hoy ningún plan tiene 0 asistentes.

## User Scenarios & Testing *(mandatory)*

Los actores son **quien administra el catálogo** (rol de Sistema, desde el Backoffice), **el Dueño** de una
organización (ve Personal en Mi consultorio o Mi clínica según lo que trae su plan) y **la persona que opera los
ambientes** (aplica las migraciones).

### User Story 1 - Ningún plan puede quedar sin Personal (Priority: P1)

Quien administra el catálogo crea o edita un plan. Aunque no mande `staff` en `module_keys`, o lo quite, el plan
queda con `staff`, igual que con `patients`.

**Why this priority**: es la regla que pidió la persona responsable; sin ella, un plan nuevo o editado vuelve a dejar
al Dueño sin Personal.

**Independent Test**: crear y editar planes con y sin `staff` en `module_keys`.

**Acceptance Scenarios**:

1. **Given** una solicitud de alta sin `module_keys`, **When** se crea el plan, **Then** `module_keys` es
   `["patients", "staff"]` y no se consulta la API de usuarios.
2. **Given** una solicitud de alta con `["scheduling"]`, **When** se crea el plan, **Then** `module_keys` es
   `["patients", "scheduling", "staff"]` (orden alfabético).
3. **Given** un plan con `staff`, **When** se edita con `module_keys` `["scheduling"]`, **Then** conserva `patients`
   y `staff`.
4. **Given** una edición que no manda `module_keys`, **When** se guarda, **Then** los módulos no cambian.

---

### User Story 2 - Los planes que ya existen reciben Personal (Priority: P1)

La persona que opera los ambientes aplica la migración nueva: cada plan que no tenía `staff` lo recibe, y ningún otro
módulo cambia.

**Why this priority**: es lo que hoy deja sin Personal a los Dueños de Luna, Tritón y Tierra.

**Independent Test**: planes con y sin `staff` antes de la migración; después, todos con `staff` y los demás
módulos iguales.

**Acceptance Scenarios**:

1. **Given** un plan sin `staff`, **When** se aplica la migración, **Then** tiene `staff` y sus demás módulos.
2. **Given** un plan que ya tenía `staff`, **When** se aplica la migración, **Then** no cambia (sin duplicados).
3. **Given** un plan Eliminado o Inactivo, **When** se aplica la migración, **Then** también recibe `staff` (la
   regla es para todos los planes).

### Edge Cases

- La API de usuarios no responde: si la solicitud solo trae claves garantizadas (`patients`, `staff`), no se le
  pregunta y el plan se guarda; si trae otras, se responde 503 como hoy.
- `staff` enviado dos veces o junto con `patients`: se guarda una sola vez.
- La migración se aplica dos veces (o la de Alembic y la de Flyway en la misma base): la segunda no hace nada.
- Deshacer la migración no quita `staff`: no hay forma de saber qué planes ya lo tenían; la regla lo volvería a
  poner en la siguiente edición.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: Todo plan MUST incluir siempre los módulos `patients` y `staff`, se envíen o no al crearlo o al
  editar sus módulos; el servicio lo garantiza por su cuenta, no la base de datos.
- **FR-002**: Solo las claves distintas de `patients` y `staff` se validan contra la API de usuarios; si una solicitud
  no trae otras, no se consulta esa API.
- **FR-003**: `module_keys` se sigue devolviendo en orden alfabético y sin repetidos.
- **FR-004**: Una migración nueva de Alembic MUST agregar `staff` a cada plan que no lo tenga, en cualquier estatus,
  sin quitar ni agregar ningún otro módulo, y MUST poder aplicarse más de una vez sin efecto. Su `downgrade` no
  quita filas (ver Edge Cases).
- **FR-005**: La documentación del contrato (descripciones de OpenAPI, README, `src/main.py`) y los comentarios del
  esquema MUST decir que `module_keys` siempre incluye `patients` y `staff`.
- **FR-006**: La versión del servicio pasa de 4.2.0 a 4.3.0 (una garantía nueva, compatible hacia atrás).

### Key Entities

- **Plan (suscripción del catálogo)**: sus módulos en `subscription_modules` (una fila por clave). Desde esta spec
  siempre tiene las filas `patients` y `staff`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Después de la migración, los 7 planes de Azure dev traen `staff` en `module_keys` y conservan sus
  demás módulos.
- **SC-002**: Ningún alta ni edición de plan, por ninguna combinación de `module_keys`, deja un plan sin `staff`.
- **SC-003**: Un Dueño con el plan Luna ve la sección Personal en Mi consultorio (verificación con el Frontend).

## Assumptions

- El módulo `staff` existe y está activo, de tipo Clínica, en el catálogo de la API de usuarios (lo usan Titán,
  Neptuno, Saturno y Jupiter).
- Los permisos de Personal (`staff:read` y demás) los dan los roles, no el plan; esta spec no los toca.
- Los ambientes compartidos reciben el cambio por Flyway (mailySoft-DB), aplicado con el OK de la persona
  responsable, igual que V25 con la spec 016.
