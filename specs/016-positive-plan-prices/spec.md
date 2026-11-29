# Feature Specification: Todo plan cuesta más que 0.00

**Feature Branch**: `016-positive-plan-prices`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "No hay planes de $0. El precio de cualquier plan debe ser >$0." Lo confirmó
la persona responsable el 2026-11-28, al revisar la spec 015 (ver «Clarifications»). Hoy el catálogo
acepta un precio de 0 y la consulta del periodo tiene un estado propio para ese caso (`no_charge`). Esta
especificación cubre lo que le toca a `maily-system-api`: que el catálogo rechace un precio de 0 o menos
y que desaparezca el estado `no_charge`, porque ya no puede ocurrir. Tiene dos piezas hermanas con el
mismo nombre: Backoffice `028-positive-plan-prices` (el formulario del catálogo) y Frontend
`039-positive-plan-prices` (deja de manejar `no_charge`).

## Relación con otras specs

| Repositorio | Spec | Relación con esta spec |
|---|---|---|
| maily-system-api | `001-subscriptions-api` | Cambia su FR-013 y su caso especial «Precio cero»: el precio mensual ya no puede ser 0. |
| maily-system-api | `004-correct-subscriptions-api` | Cambia sus FR-011 y FR-012 y su caso especial «Precio mensual o anual en cero». |
| maily-system-api | `010-subscription-periods` | Quita el estado `no_charge` (FR-013), los valores nulos de su FR-014 y FR-015, su FR-018 (409 `nothing_to_charge`), los escenarios 4 de la US1 y 5 de la US2 y el caso especial «Una sola de las dos tarifas en 0.00». |
| maily-system-api | `015-account-suspension-cancellation` | Aún sin integrar. Su FR-002 (respaldo para un importe de 0.00) y la suposición sobre el catálogo dejan de hacer falta y se quitan en esa spec. |
| maily-backoffice | `028-positive-plan-prices` | El formulario del catálogo deja de aceptar un precio de 0. |
| mailySoft-frontend | `039-positive-plan-prices` | Deja de manejar `no_charge` y `nothing_to_charge`; la fecha de pago siempre viene. |
| mailySoft-DB | Migración de Flyway (siguiente versión disponible) | Lleva la restricción de la base a los ambientes compartidos (ver «Dependencias»). |

## Clarifications

### Session 2026-11-28

Decisiones de la persona responsable, tomadas en conversación antes de escribir las especificaciones:

- Q: ¿Existen planes de 0.00? → A: No. El precio de cualquier plan debe ser mayor que 0.00.
- Q: ¿Aplica al precio mensual y al anual? → A: Sí, a los dos: los dos son obligatorios en cada plan.
- Q: ¿Hay un precio mínimo distinto? → A: No. La regla es «mayor que 0», así que el mínimo es 0.01; el
  máximo no cambia (99 999 999.99).
- Q: ¿Qué pasa con el estado `no_charge` de la consulta del periodo? → A: Se quita en este mismo cambio,
  en esta API y en el Frontend, en lugar de dejarlo como un caso que ya no puede ocurrir.

Esta especificación **revierte una decisión de las specs 001 y 004**, que aceptaban un precio de 0 para
«planes a cotizar, históricos o de cortesía». Desde ahora ningún plan, en ningún estatus, puede tener
un precio de 0.

## User Scenarios & Testing *(mandatory)*

Los actores son: **quien administra el catálogo** (una persona con un rol de Sistema que crea y edita
planes, hoy desde el Backoffice); **el Dueño** de una organización, que consulta su periodo y paga
(spec 010); y **la persona que opera los ambientes**, que aplica el cambio de la base.

### User Story 1 - Quien administra el catálogo no puede guardar un plan con precio de 0 (Priority: P1)

Al crear un plan o al cambiar sus precios, esta API rechaza un precio mensual o anual de 0 o menos, con
el mismo formato de error que ya usa para un precio inválido y un mensaje que dice el rango aceptado. La
base de datos tampoco acepta un precio de 0, de modo que ningún otro camino (un script, otro servicio)
puede guardarlo.

**Why this priority**: Es la regla que pidió la persona responsable y la que hace posible quitar
`no_charge`: si el catálogo pudiera tener un precio de 0, el periodo necesitaría ese estado.

**Independent Test**: Crear y editar planes con precios de 0, 0.00, negativos, 0.01 y 99 999 999.99, y
comprobar cuáles se aceptan; intentar guardar un precio de 0 directamente en la base y comprobar que se
rechaza.

**Acceptance Scenarios**:

1. **Given** quien administra el catálogo, **When** crea un plan con precio mensual «0» o «0.00» y un
   precio anual válido, **Then** la respuesta es 422 con el error del campo `monthly_price` y no se crea
   nada.
2. **Given** quien administra el catálogo, **When** crea un plan con precio mensual válido y precio anual
   «0», **Then** la respuesta es 422 con el error del campo `annual_price` y no se crea nada.
3. **Given** quien administra el catálogo, **When** crea un plan con precio mensual «0.01» y precio anual
   «0.01», **Then** el plan se crea.
4. **Given** un plan existente con precio mensual 499.00, **When** se edita para cambiar su precio
   mensual a «0», **Then** la respuesta es 422, el precio sigue en 499.00 y nada más cambia.
5. **Given** un plan existente, **When** se editan otros datos sin enviar precios, **Then** la edición se
   acepta como hoy y los precios no cambian.
6. **Given** un precio negativo, con más de dos decimales o mayor que 99 999 999.99, **When** se crea o
   edita un plan, **Then** se sigue rechazando como hoy, con el mensaje nuevo del rango.
7. **Given** la base de datos con el cambio aplicado, **When** alguien intenta guardar un precio mensual
   o anual de 0 sin pasar por esta API, **Then** la base lo rechaza.

---

### User Story 2 - Todo periodo tiene fecha de pago (Priority: P1)

Como ningún plan cuesta 0, toda organización tiene algo que pagar. La consulta del periodo siempre trae
uno de tres estados (`trial`, `current` u `overdue`), la fecha del siguiente pago y los días que faltan.
Iniciar el pago nunca responde «no hay nada que cobrar».

**Why this priority**: Es la otra mitad de lo que pidió la persona responsable: quitar el estado
`no_charge` en lugar de dejarlo como un caso imposible que cada consumidor tiene que manejar.

**Independent Test**: Consultar el periodo de organizaciones en prueba, al corriente y vencidas, con
periodo de cobro mensual y anual, y comprobar que nunca aparece `no_charge` y que `payment_due_at` y
`days_remaining` siempre traen valor; revisar que el contrato publicado (OpenAPI) ya no menciona
`no_charge` ni `nothing_to_charge`.

**Acceptance Scenarios**:

1. **Given** una organización en prueba, **When** el Dueño consulta su periodo, **Then** el estado es
   `trial` y trae `payment_due_at` y `days_remaining` (spec 010, sin cambios).
2. **Given** cualquier organización con un plan del catálogo, **When** se consulta su periodo, **Then** el
   estado es `trial`, `current` u `overdue`, y `payment_due_at` y `days_remaining` nunca son `null`.
3. **Given** una organización al corriente o vencida, **When** el Dueño inicia el pago, **Then** la API
   lo crea como en la spec 010; el único 409 posible es el de un plan que no existe en el catálogo.
4. **Given** el contrato publicado de la API, **When** se revisa, **Then** el estado del periodo solo
   admite `trial`, `current` y `overdue`, `payment_due_at` y `days_remaining` no admiten `null`, y no
   existe el error `nothing_to_charge`.

---

### User Story 3 - El cambio de la base no toca los precios existentes (Priority: P2)

La restricción nueva de la base se aplica sin modificar ningún precio. Si en algún ambiente hubiera un
plan con precio de 0, el cambio se detiene sin aplicar nada y dice qué planes son, para que quien opera
decida su precio.

**Why this priority**: Cambiar un precio en silencio sería decidir algo comercial sin la persona
responsable. En Azure dev ningún plan tiene precio de 0 (7 planes, revisado el 2026-11-28), así que hoy
el cambio se aplica directo; la regla protege a cualquier otro ambiente.

**Independent Test**: Aplicar el cambio a una base con planes de precios positivos y comprobar que
ningún precio cambió; aplicarlo a una base con un plan de precio 0 y comprobar que se detiene, que no
cambió nada y que el mensaje nombra ese plan.

**Acceptance Scenarios**:

1. **Given** una base donde todos los planes tienen precios mayores que 0, **When** se aplica el cambio,
   **Then** la restricción queda activa y todos los precios son los mismos que antes.
2. **Given** una base con un plan «Cortesía» de precio mensual 0, **When** se aplica el cambio, **Then**
   se detiene sin aplicar nada y el mensaje nombra el identificador y el nombre de ese plan.
3. **Given** un plan Eliminado con precio de 0, **When** se aplica el cambio, **Then** también lo detiene:
   la regla vale para todos los planes, sin importar su estatus.

---

### Edge Cases

- **Planes Inactivos, Bloqueados o Eliminados**: la regla también les aplica. Un plan Eliminado con
  precio de 0 en algún ambiente detiene el cambio de la base hasta que quien opera le ponga precio.
- **Un cliente que aún envía 0** (por ejemplo, el Backoffice antes de su spec 028): la API responde 422
  con el error del campo, y el Backoffice ya marca ese campo con su propio texto.
- **Un consumidor que aún espera `no_charge`** (el Frontend antes de su spec 039): nunca lo recibe; los
  otros tres estados ya los maneja, así que sigue funcionando.
- **Cambio de plan o de periodo de cobro**: el importe del periodo siempre es mayor que 0, sea cual sea
  el plan o el periodo de cobro (FR-033 de la spec 010, sin cambios).
- **Cobros registrados**: ya no admitían un importe de 0 (spec 010); no cambian.
- **Precio de 0.001 o con coma**: se sigue rechazando por el formato, como hoy.
- **La API pública** (`maily-public-api`): solo lee el catálogo; no cambia.

## Requirements *(mandatory)*

### Functional Requirements

**Catálogo**

- **FR-001**: Al crear un plan, el precio mensual y el precio anual MUST ser importes mayores que 0.00 y
  como máximo 99 999 999.99, con hasta dos decimales. Un precio de 0 (en cualquiera de sus formas, como
  «0» o «0.00») o negativo MUST rechazarse con 422, con el formato y el código de error de campo que hoy
  recibe un precio inválido, y sin crear nada. Cambia el FR-013 de la spec 001 y los FR-011 y FR-012 de
  la spec 004.
- **FR-002**: Al editar un plan, el precio que se envíe (mensual, anual o los dos) MUST cumplir la misma
  regla; si no la cumple, MUST rechazarse con 422 sin cambiar nada del plan.
- **FR-003**: El mensaje de un precio inválido MUST decir el rango nuevo (de 0.01 a 99 999 999.99, con
  hasta dos decimales), para el precio mensual y para el anual.
- **FR-004**: La base de datos MUST rechazar un precio mensual o anual de 0 o menor en cualquier plan, sin
  importar su estatus ni quién lo escriba.
- **FR-005**: El cambio que activa la restricción de FR-004 MUST NOT modificar ningún precio. Si algún
  plan tiene un precio de 0 o menor, MUST detenerse sin aplicar nada e indicar el identificador y el
  nombre de cada plan que lo impide.

**Periodo**

- **FR-006**: El estado del periodo MUST ser uno de tres: `trial`, `current` u `overdue`, con las reglas
  de la spec 010. El estado `no_charge` MUST desaparecer de las respuestas y del contrato publicado.
  Cambia el FR-013 de la spec 010.
- **FR-007**: La consulta del periodo MUST traer siempre `payment_due_at` y `days_remaining` (nunca
  `null`). Cambia los FR-014 y FR-015 de la spec 010.
- **FR-008**: Iniciar el pago MUST NOT tener un caso de «nada que cobrar»: el error `nothing_to_charge` y
  su 409 MUST desaparecer; el 409 por un plan que no existe en el catálogo sigue igual. Quita el FR-018 de
  la spec 010.
- **FR-009**: La API MUST NOT tener un comportamiento propio para un importe de 0.00: la restricción de
  FR-004 garantiza que no existe.

**Documentación y despliegue**

- **FR-010**: Las descripciones de la API (OpenAPI), sus ejemplos, el README y la colección de Postman
  MUST dejar de mencionar `no_charge`, `nothing_to_charge` y los precios de 0, y MUST describir los
  precios como mayores que 0.
- **FR-011**: En cada ambiente, la restricción de FR-004 MUST aplicarse antes que la versión de la API
  sin `no_charge`, o al mismo tiempo.

### Key Entities

- **Plan del catálogo** (sin campos nuevos): su precio mensual y su precio anual son siempre mayores que
  0.00.
- **Estado del periodo** (calculado, no se guarda): `trial`, `current` u `overdue`; `payment_due_at` y
  `days_remaining` siempre traen valor.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: El 100 % de los intentos de guardar un precio de 0 o menor se rechazan, al crear, al editar
  y directamente en la base.
- **SC-002**: En las pruebas, ninguna consulta del periodo devuelve `no_charge` ni un `payment_due_at` o
  `days_remaining` nulo.
- **SC-003**: Al aplicar el cambio en Azure dev, los 7 planes conservan exactamente sus precios.
- **SC-004**: El contrato publicado no contiene `no_charge` ni `nothing_to_charge`.

## Assumptions

- El mínimo es 0.01 y el máximo sigue siendo 99 999 999.99; un precio mínimo comercial mayor se decidiría
  aparte.
- Pagos ya exige un importe mayor que 0 en cada pago; no cambia.
- No cambian Usuarios, Clínicas ni la API pública.
- La spec 015 (aún sin integrar) quita su FR-002 y su suposición sobre el catálogo en su propia rama.
- **Fuera de alcance**: cambiar los precios de planes existentes; un precio mínimo distinto de 0.01.
- **Dependencias**: la migración de mailySoft-DB que lleva la restricción de FR-004 a los ambientes
  compartidos (Azure dev se migra a mano y se aplica con el OK de la persona responsable); Backoffice
  `028-positive-plan-prices` (formulario); Frontend `039-positive-plan-prices` (deja de manejar
  `no_charge`).
