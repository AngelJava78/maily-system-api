# Feature Specification: Suspensión por falta de pago y cancelación del plan

**Feature Branch**: `015-account-suspension-cancellation`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "Agregar una opción para cancelar el plan actual." Las reglas de negocio se
acordaron con la persona responsable en una conversación del 2026-11-28 (ver «Clarifications»): una
cuenta que no paga queda **Suspendida** (solo lectura durante un mes y después sin acceso) y una cuenta
cuyo Dueño cancela queda **Cancelada** (sin acceso) cuando termina lo que ya pagó; de las dos se vuelve
pagando. Esta especificación cubre lo que le toca a `maily-system-api`: **decidir** el estado de cada
cuenta y la fecha de cada cambio, registrar la cancelación y avisar a Usuarios. Tiene dos piezas
hermanas que se especifican en sus repositorios con el mismo nombre: Usuarios
`025-account-suspension-cancellation` (aplica el acceso en sus respuestas de autorización) y Frontend
`038-account-suspension-cancellation` (pantallas, advertencia y modo de solo lectura).

## Relación con otras specs

| Repositorio | Spec | Relación con esta spec |
|---|---|---|
| mailySoft-usuarios | `025-account-suspension-cancellation` | Recibe de esta API las fechas de cada organización y las aplica en los permisos de cada petición de cualquier servicio. |
| mailySoft-frontend | `038-account-suspension-cancellation` | Usa la consulta del periodo y las operaciones de cancelar y reanudar de esta spec; el acceso de cualquier persona lo lee en Usuarios. |
| maily-system-api | `010-subscription-periods` | Periodo, fecha de pago, cobros y su reconciliación. Esta spec modifica su decisión D1 y su descripción. |
| mailySoft-clinicas | `1.3.47` (cambio de plan del Dueño) | El Dueño cambia el plan de su organización, también con la cuenta restringida, para volver con otro plan. |

## Clarifications

### Session 2026-11-28

Decisiones de la persona responsable, tomadas en conversación antes de escribir las especificaciones:

- Q: ¿Qué significan Suspendida y Cancelada? → A: **Suspendida** es la cuenta que no pagó: puede seguir
  usando el sistema en modo de solo lectura durante un mes. **Cancelada** es la cuenta cuyo Dueño realizó
  la acción de cancelar con la intención de no volver.
- Q: ¿Qué pasa cuando una cuenta queda Cancelada? → A: Bloqueo total. Antes de confirmar, la aplicación
  muestra una advertencia de lo que significa (spec 038 del Frontend).
- Q: ¿Se puede volver después? → A: Sí. Una cuenta Suspendida o Cancelada vuelve a operar cuando realiza
  su pago. Al volver puede quedarse con el plan que tenía o elegir otro.
- Q: ¿Cuándo pasa a Suspendida? → A: Al llegar la fecha de pago si no hay un registro con intención de
  pagar (un cobro en proceso). Con un cobro en proceso puede seguir operando **como máximo 3 días** para
  completar su pago. La opción de pagar sigue disponible en todo momento.
- Q: ¿Si ya está Suspendida y empieza un pago? → A: Sigue en solo lectura hasta que el pago se apruebe;
  pulsar «Pagar» no devuelve el acceso completo.
- Q: ¿Cuándo se pierde todo acceso por falta de pago? → A: Un mes después de la fecha de pago. Los 3 días
  solo sirven para completar un pago y no recorren esa fecha.
- Q: ¿Cuándo surte efecto la cancelación? → A: Cuando termina lo que ya pagó. Hasta entonces la cuenta
  opera normalmente.
- Q: ¿Cuánto paga para volver? → A: Mientras no pague sigue en solo lectura (o sin acceso); cuando paga,
  empieza un periodo nuevo desde ese día. Es la regla que ya aplica esta API a un pago tardío (FR-029 de
  la spec 010): no se cobra el tiempo sin pagar.
- Q: ¿Qué pasa con los datos de una cuenta sin acceso? → A: Se conservan. Si la clínica los necesita, se
  comunica con el equipo de soporte; una descarga desde la aplicación queda fuera por ahora.
- Q: ¿Quién aplica el acceso? → A: Usuarios, que ya decide los permisos de cada petición en todos los
  servicios. Esta API decide el estado y le informa las fechas; Usuarios las aplica con su reloj.

Esta especificación **modifica la decisión D1 de la spec 010** («sin periodo de gracia»): el estado del
periodo sigue siendo `overdue` desde la fecha de pago, pero el acceso tiene hasta 3 días de gracia cuando
hay un cobro en proceso. También deja sin efecto la frase «la API informa y cobra, pero no bloquea ni
suspende» de la descripción de la API y del README: ahora decide la suspensión y la cancelación.

## User Scenarios & Testing *(mandatory)*

Los actores son: **el Dueño** (Owner) de una organización, la única persona que consulta el periodo,
paga, cancela o reanuda (mismo control que la spec 010); **Usuarios**, que recibe de esta API las fechas
de cada cuenta y las aplica en cada petición de cualquier persona de la organización; y **el reloj**:
los cambios de estado ocurren por el paso del tiempo, sin que nadie actúe.

En los ejemplos, la fecha de pago (`payment_due_at`) de la organización es **2026-12-01T18:00:00Z**, su
plan cuesta 499.00 al mes, y por lo tanto:

- fin de la gracia con un cobro en proceso: **2026-12-04T18:00:00Z** (72 horas después);
- pérdida de todo acceso por falta de pago: **2027-01-01T18:00:00Z** (un mes calendario después, con la
  regla de FR-030 de la spec 010).

### User Story 1 - Una cuenta que no paga queda Suspendida y después sin acceso (Priority: P1)

Cuando llega la fecha de pago y no hay ningún cobro en proceso, la cuenta queda Suspendida: solo lectura.
Si al llegar la fecha había un cobro en proceso (por ejemplo, una ficha de OXXO), la cuenta sigue
operando hasta que ese cobro se resuelva, como máximo 3 días. Un mes después de la fecha de pago, si
sigue sin pagar, la cuenta pierde todo acceso, salvo lo que el Dueño necesita para pagar. Esta API
calcula esas fechas y se las informa a Usuarios, que las aplica sin que nadie tenga que intervenir.

**Why this priority**: Es la regla que da sentido al cobro: hoy una organización puede no pagar nunca
y seguir usando todo. Sin ella, cancelar tampoco cambiaría nada.

**Independent Test**: Con una organización de plan de pago y un reloj controlado, consultar su periodo
antes de la fecha, en la fecha, 3 días después y un mes después, con y sin un cobro en proceso, y
comprobar en cada momento el estado de la cuenta que devuelve esta API y las fechas que recibió Usuarios.

**Acceptance Scenarios**:

1. **Given** la organización al corriente y sin cobros en proceso, **When** el reloj llega a
   2026-12-01T18:00:00Z, **Then** su cuenta es `suspended` con acceso `read_only`, y Usuarios ya tenía
   `read_only_from` = 2026-12-01T18:00:00Z y `blocked_from` = 2027-01-01T18:00:00Z, con el motivo
   `non_payment`.
2. **Given** un cobro iniciado el 2026-11-30 que sigue pendiente, **When** el reloj llega a la fecha de
   pago, **Then** la cuenta sigue `active` con acceso `full`, el periodo es `overdue` con
   `payment_in_progress` en `true`, y `read_only_from` es 2026-12-04T18:00:00Z.
3. **Given** el escenario anterior, **When** el cobro se aprueba el 2026-12-02T09:00:00Z, **Then** se
   aplica (spec 010) y, como llegó después de la fecha de pago, el periodo nuevo empieza en la aprobación
   (FR-029 de la spec 010): la fecha de pago pasa a 2027-01-02T09:00:00Z y Usuarios recibe las fechas
   nuevas.
4. **Given** el mismo cobro, **When** sigue pendiente a las 2026-12-04T18:00:00Z, **Then** la cuenta queda
   `suspended` con acceso `read_only`, aunque el cobro siga pendiente.
5. **Given** el mismo cobro, **When** esta API se entera el 2026-12-02 de que se rechazó, **Then** la
   cuenta queda `suspended` con acceso `read_only` desde ese momento (ya no hay intención de pago).
6. **Given** la cuenta `suspended` sin cobros, **When** el Dueño inicia un pago el 2026-12-10, **Then** la
   cuenta sigue `read_only` hasta que ese pago se apruebe.
7. **Given** la cuenta `suspended`, **When** el reloj llega a 2027-01-01T18:00:00Z sin un pago aprobado,
   **Then** la cuenta sigue `suspended` y su acceso es `blocked`.
8. **Given** la cuenta `blocked` por falta de pago, **When** un pago se aprueba el 2027-02-15T10:00:00Z,
   **Then** la cuenta vuelve a `active` con acceso `full`, su nueva fecha de pago es
   2027-03-15T10:00:00Z y Usuarios recibe que ya no hay restricción.
9. **Given** una organización con un plan de 0.00 (`no_charge`), **When** pasa cualquier fecha, **Then**
   su cuenta nunca queda suspendida ni bloqueada.

---

### User Story 2 - El Dueño cancela su plan y puede arrepentirse antes de la fecha (Priority: P1)

El Dueño pide cancelar. La cancelación se programa para cuando termina lo que ya pagó (o la prueba) y
hasta esa fecha la cuenta opera normalmente. Mientras no llegue la fecha puede reanudar sin costo. Al
llegar, la cuenta queda Cancelada y sin acceso. Si no tiene nada pagado (vencida, suspendida o con un
plan de 0.00), la cancelación es inmediata.

**Why this priority**: Es lo que pidió la persona responsable: una opción para cancelar el plan actual,
con efecto al terminar lo pagado para no cobrar días que no se usarán ni quitar días que ya se pagaron.

**Independent Test**: Con un reloj controlado, cancelar una organización al corriente, otra en prueba,
otra vencida y otra con plan de 0.00; reanudar una antes de la fecha; dejar pasar la fecha en otra; y
comprobar la fecha de efecto, el estado de la cuenta y lo que recibió Usuarios.

**Acceptance Scenarios**:

1. **Given** la organización al corriente con fecha de pago 2026-12-01T18:00:00Z, **When** el Dueño cancela
   el 2026-11-20, **Then** la respuesta trae `cancels_at` = 2026-12-01T18:00:00Z, la cuenta sigue `active`
   con acceso `full`, y Usuarios recibe `read_only_from` = `blocked_from` = 2026-12-01T18:00:00Z con el
   motivo `cancelled`.
2. **Given** esa cancelación programada, **When** el reloj llega a 2026-12-01T18:00:00Z, **Then** la cuenta
   es `cancelled` con acceso `blocked` (no pasa por solo lectura).
3. **Given** esa cancelación programada, **When** el Dueño reanuda el 2026-11-25, **Then** ya no hay
   `cancels_at`, la cuenta sigue `active` y Usuarios recibe de nuevo las fechas de falta de pago
   (`read_only_from` = 2026-12-01T18:00:00Z, `blocked_from` = 2027-01-01T18:00:00Z, `non_payment`).
4. **Given** la cuenta ya `cancelled`, **When** el Dueño intenta reanudar, **Then** la API responde 409
   `already_cancelled`: para volver tiene que pagar.
5. **Given** una organización en prueba hasta 2026-12-10T18:00:00Z sin pagos, **When** el Dueño cancela,
   **Then** `cancels_at` es el fin de la prueba.
6. **Given** una organización vencida, suspendida o bloqueada, **When** el Dueño cancela, **Then**
   `cancels_at` es el momento de la solicitud y la cuenta queda `cancelled` con acceso `blocked` de
   inmediato.
7. **Given** una organización con un plan de 0.00, **When** el Dueño cancela, **Then** la cancelación es
   inmediata.
8. **Given** una cancelación programada, **When** el Dueño vuelve a cancelar, **Then** la API responde con
   la misma cancelación, sin cambiar su fecha ni su motivo.

---

### User Story 3 - Una cuenta Cancelada vuelve pagando, con su plan o con otro (Priority: P1)

El Dueño de una cuenta Cancelada (o Suspendida) entra, elige quedarse con su plan o cambiarlo, y paga.
En cuanto el pago se aprueba, la cancelación termina y empieza un periodo nuevo desde ese día.

**Why this priority**: La persona responsable pidió que de las dos situaciones se pueda volver pagando;
sin esta historia, una cuenta Cancelada no tendría salida.

**Independent Test**: Con una cuenta `cancelled`, cambiar su plan en Clínicas (o no), iniciar un pago,
aprobarlo en la simulación de Pagos y comprobar que la cuenta vuelve a `active`, que el importe fue el
del plan vigente y que el periodo empieza en la aprobación.

**Acceptance Scenarios**:

1. **Given** una cuenta `cancelled` desde el 2026-12-01, **When** el Dueño inicia un pago el 2027-02-15,
   **Then** la API lo crea como cualquier otro (spec 010) con el importe del plan vigente.
2. **Given** ese pago, **When** se aprueba el 2027-02-15T10:00:00Z, **Then** la cancelación queda
   terminada «por pago», la cuenta vuelve a `active` con acceso `full`, la nueva fecha de pago es
   2027-03-15T10:00:00Z y Usuarios recibe que ya no hay restricción.
3. **Given** una cuenta `cancelled` cuyo Dueño cambió en Clínicas a un plan más barato, **When** inicia el
   pago, **Then** el importe es el del plan nuevo (FR-033 de la spec 010).
4. **Given** una cancelación **programada** (aún no surte efecto) y un cobro pendiente iniciado antes,
   **When** ese cobro se aprueba, **Then** se aplica y la cancelación programada también termina «por
   pago»: el dinero recibido significa que la cuenta sigue.

---

### User Story 4 - El Dueño y la aplicación conocen el estado de la cuenta (Priority: P2)

La consulta del periodo que ya existe (spec 010) devuelve además el estado de la cuenta, su acceso y las
fechas de cada cambio, para que la aplicación avise con anticipación («tu cuenta pasa a solo lectura el
1 de diciembre», «tu plan termina el 1 de diciembre»).

**Why this priority**: Las historias anteriores funcionan sin ella (Usuarios aplica las fechas), pero sin
estas fechas la aplicación no puede avisar ni explicar por qué la cuenta está restringida.

**Independent Test**: Consultar el periodo en cada escenario de las historias 1 a 3 y comprobar los
campos nuevos.

**Acceptance Scenarios**:

1. **Given** la organización al corriente, **When** el Dueño consulta el periodo, **Then** recibe
   `account_status` = `active`, `access` = `full`, las fechas futuras `read_only_from` =
   2026-12-01T18:00:00Z y `blocked_from` = 2027-01-01T18:00:00Z, y `cancels_at` = `null`.
2. **Given** una cancelación programada, **When** consulta, **Then** recibe `cancels_at` con su fecha y el
   motivo que escribió al cancelar, si escribió alguno.
3. **Given** una organización con un plan de 0.00, **When** consulta, **Then** `read_only_from` y
   `blocked_from` son `null`.

---

### Edge Cases

- **Organizaciones que ya están vencidas al activar la regla**: nadie debe perder el acceso sin aviso el
  día del despliegue. Para ellas, las fechas cuentan desde la fecha de entrada en vigor configurable
  (FR-018): solo lectura desde ese instante y sin acceso un mes después.
- **Una organización cuyo Dueño nunca consulta el periodo** (por ejemplo, solo entra su personal): la
  regla también le aplica. El recálculo periódico (FR-016) crea su registro y avisa a Usuarios.
- **Usuarios no responde al avisarle**: la operación del Dueño (consultar, pagar, cancelar, reanudar) no
  falla por eso; el aviso queda pendiente y se reintenta hasta que Usuarios lo confirme (FR-015).
- **Dos avisos de la misma organización se cruzan**: cada aviso lleva el instante en que se calculó;
  Usuarios conserva el más reciente (spec 025 de Usuarios).
- **Pagos no responde al consultar**: las fechas se calculan con lo guardado. Un cobro cuyo resultado no
  se pudo verificar cuenta como «en proceso», pero nunca da más de los 3 días de gracia.
- **Un cobro pendiente que nunca se resuelve** (por ejemplo, el Dueño pulsó «Pagar» y cerró la página):
  Pagos no hace caducar los pagos pendientes, pero la gracia termina a los 3 días de la fecha de pago de
  todos modos.
- **Cobro iniciado después de la fecha de pago**: no da gracia; la cuenta ya está suspendida y sigue así
  hasta la aprobación.
- **Cambio de plan durante una suspensión**: se permite (es parte de volver). Si el plan nuevo cuesta
  0.00, la cuenta deja de estar restringida en el siguiente recálculo; si cuesta más, las fechas no
  cambian (FR-033 de la spec 010).
- **Una organización pasa de un plan de 0.00 a uno de pago**: su fecha de pago sigue la regla de la spec
  010; si ya pasó, queda suspendida hasta que pague, como cualquier cuenta vencida (ver «Assumptions»).
- **Cancelar con un cobro en proceso**: se permite. Si después ese cobro se aprueba, la cancelación
  termina «por pago» (US3, escenario 4).
- **Cancelar una cuenta ya suspendida o bloqueada por falta de pago**: la cancelación es inmediata y el
  motivo pasa a `cancelled`.
- **Plan inexistente en el catálogo, Clínicas o Usuarios caídos al consultar**: se mantienen las
  respuestas de la spec 010 (409 o 503) y no se avisa nada nuevo a Usuarios.
- **Las personas que administran la plataforma** (roles de Sistema, sin organización) nunca quedan
  restringidas por esta regla.

## Requirements *(mandatory)*

### Functional Requirements

**Estado de la cuenta**

- **FR-001**: La API MUST calcular, para cada organización, su **estado de cuenta** (`account_status`,
  valores propuestos): `active` (Activa), `suspended` (Suspendida) o `cancelled` (Cancelada); y su
  **acceso** (`access`): `full`, `read_only` o `blocked`. El estado del periodo de la spec 010
  (`trial`, `current`, `overdue`, `no_charge`) MUST seguir existiendo sin cambios.
- **FR-002**: Con un importe vigente de 0.00 (`no_charge`) y sin cancelación, la cuenta MUST ser `active`
  con acceso `full` y sin fechas de restricción.
- **FR-003**: Con un importe vigente mayor que 0.00 y sin cancelación, siendo `D` la fecha del siguiente
  pago (FR-010 de la spec 010):
  - `read_only_from` MUST ser `D` más 72 horas si existe un cobro **pendiente** que se inició **antes de
    `D`**; en cualquier otro caso MUST ser `D`.
  - `blocked_from` MUST ser `D` más un mes calendario, con la regla de FR-030 de la spec 010, sin importar
    la gracia.
- **FR-004**: Con la regla de FR-003, la cuenta MUST ser: `active`/`full` antes de `read_only_from`;
  `suspended`/`read_only` desde `read_only_from` y antes de `blocked_from`; `suspended`/`blocked` desde
  `blocked_from`.
- **FR-005**: Un cobro aplicado MUST mover `D` (spec 010) y con ello las dos fechas: la cuenta vuelve a
  `active`/`full` en cuanto la API aplica el pago.
- **FR-006**: Iniciar un pago **después** de `D` MUST NOT cambiar las fechas: la cuenta sigue restringida
  hasta que ese pago se aplique.

**Cancelación**

- **FR-007**: El Dueño MUST poder solicitar la cancelación de su organización
  (`POST /api/v1/subscription-periods/{organization_id}/cancellation`, propuesta), con un motivo opcional
  de texto libre (de 1 a 500 caracteres; los espacios de los extremos no cuentan). Permiso:
  `subscription_periods:write`; el control de Dueño es el de la spec 010.
- **FR-008**: La fecha de efecto (`cancels_at`) MUST ser `D` si el importe vigente es mayor que 0.00 y `D`
  está en el futuro (lo pagado o la prueba aún no terminan); en cualquier otro caso (vencida, suspendida,
  bloqueada o plan de 0.00) MUST ser el instante de la solicitud.
- **FR-009**: Con una cancelación cuya fecha no ha llegado, la cuenta MUST seguir `active`/`full`. Desde
  `cancels_at`, la cuenta MUST ser `cancelled`/`blocked`, sin pasar por solo lectura, y su
  `read_only_from` y `blocked_from` MUST ser `cancels_at`.
- **FR-010**: Solicitar la cancelación cuando ya hay una programada MUST responder con esa misma
  cancelación sin cambiar su fecha ni su motivo. Solicitarla cuando la cuenta ya es `cancelled` MUST
  responder 409 `already_cancelled`.
- **FR-011**: El Dueño MUST poder reanudar una cancelación programada antes de su fecha
  (`DELETE /api/v1/subscription-periods/{organization_id}/cancellation`, propuesta; mismo permiso). La
  cuenta vuelve a la regla de FR-003. Sin cancelación programada MUST responder sin cambiar nada; con la
  cuenta ya `cancelled` MUST responder 409 `already_cancelled`.
- **FR-012**: Un cobro aplicado MUST terminar cualquier cancelación, programada o ya en efecto, con el
  desenlace «por pago», y la cuenta MUST seguir la regla de FR-003 con la nueva `D`. El pago de una cuenta
  `cancelled` empieza su periodo en la aprobación (FR-029 de la spec 010, sin cambios).
- **FR-013**: La API MUST conservar el historial de solicitudes de cancelación de cada organización: quién
  la pidió, cuándo, su fecha de efecto, su motivo y cómo terminó (reanudada, por pago o, si no terminó,
  vigente). Ese historial MUST NOT exponerse en esta feature más allá de la cancelación vigente.

**Aviso a Usuarios**

- **FR-014**: La API MUST informar a Usuarios, por organización, `read_only_from`, `blocked_from`, el
  motivo (`non_payment` o `cancelled`; `null` sin restricción) y el instante del cálculo, con el contrato
  de la spec 025 de Usuarios (ver «Contrato consumido»). MUST hacerlo cada vez que alguno de esos valores
  cambie: al crear el registro del periodo, al iniciar un cobro antes de `D`, al aplicar o cerrar un cobro,
  al cancelar, al reanudar y cuando un recálculo detecte un cambio (por ejemplo, un cambio de plan hecho en
  Clínicas).
- **FR-015**: Un aviso que Usuarios no confirma MUST quedar pendiente y reintentarse hasta que lo confirme;
  la operación del Dueño que lo originó MUST NOT fallar por eso. Repetir un aviso MUST ser inofensivo.
- **FR-016**: La API MUST recalcular periódicamente, al menos una vez al día, a todas las organizaciones
  de Clínicas: crear el registro de las que aún no lo tienen (FR-007 de la spec 010), revisar en Pagos los
  cobros pendientes y avisar a Usuarios lo que haya cambiado o siga pendiente. Para eso usa su propia
  identidad de servicio, no el token de ninguna persona.
- **FR-017**: Usuarios aplica las fechas con su propio reloj: el paso de `read_only_from`, `blocked_from` o
  `cancels_at` MUST NOT necesitar un aviso nuevo para surtir efecto.

**Entrada en vigor**

- **FR-018**: La regla MUST tener una fecha de entrada en vigor configurable y obligatoria. Antes de esa
  fecha ninguna cuenta queda restringida. Una organización cuya `D` es anterior a la entrada en vigor MUST
  usar, para FR-003, la entrada en vigor en lugar de `D` (solo lectura desde la entrada en vigor, sin
  acceso un mes después); su `D` y su estado del periodo no cambian.

**Consulta**

- **FR-019**: La consulta del periodo (spec 010) MUST devolver además `account_status`, `access`,
  `read_only_from`, `blocked_from`, `cancels_at` y `cancellation_reason` (los cuatro últimos, `null` cuando
  no aplican). Las respuestas de cancelar y reanudar MUST devolver la misma representación.
- **FR-020**: Las descripciones de la API (OpenAPI) y el README MUST dejar de decir que la API «no bloquea
  ni suspende» y explicar estas reglas.

**Degradación y control de acceso**

- **FR-021**: Cancelar y reanudar MUST seguir el control de acceso y la degradación de la spec 010: 401,
  403, 404 si la persona no es el Dueño o la organización no existe, y 503 si Usuarios o Clínicas no
  responden al autorizar, sin cambiar nada.
- **FR-022**: Esta API MUST NOT bloquear ni restringir por sí misma ninguna petición por el estado de la
  cuenta: quien aplica el acceso es Usuarios. Sus operaciones de pago, consulta, cancelación y reanudación
  MUST seguir disponibles para el Dueño de una cuenta restringida mientras Usuarios le conceda los permisos
  (spec 025 de Usuarios).

### Contrato consumido

**Usuarios — registrar el acceso de una organización** (lo define la spec 025 de Usuarios; nombres
propuestos):

- `PUT /api/v1/tenants/{tenant_id}/account-access`, con el token de la identidad de servicio de esta API y
  el permiso `account_access:update`.
- Cuerpo: `read_only_from` y `blocked_from` (fechas UTC o `null`), `reason` (`non_payment`, `cancelled` o
  `null`) y `computed_at` (fecha UTC del cálculo).
- Respuestas: 204 si lo registró o si ya tenía un cálculo más reciente (en los dos casos el aviso queda
  confirmado); 401 o 403 son un error de configuración que se registra y se reintenta; 422 es un error de
  esta API; cualquier otra falla o falta de respuesta se reintenta (FR-015).

**Clínicas — listar organizaciones** (para el recálculo de FR-016): la lista de organizaciones con su
identificador, que hoy ya ofrece Clínicas a los roles de Sistema; se confirma en el plan.

**Pagos — consultar un pago**: sin cambios; el recálculo usa la consulta con el token de servicio que ya
existe para reconciliar.

### Key Entities

- **Estado de la cuenta** (calculado, no se guarda): `account_status`, `access`, `read_only_from`,
  `blocked_from`. Se deriva del periodo, de sus cobros, del importe vigente, de la cancelación y de la
  fecha de entrada en vigor.
- **Cancelación**: una solicitud del Dueño para una organización. Lleva quién la pidió, cuándo, la fecha
  de efecto, el motivo opcional y su desenlace (vigente, reanudada o por pago). Hay como máximo una vigente
  por organización.
- **Aviso a Usuarios**: lo último que se le informó a Usuarios de cada organización y si está confirmado o
  pendiente de reintento.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: En las pruebas con reloj controlado, el 100 % de las organizaciones de pago sin un pago
  aplicado quedan en solo lectura en su fecha de pago (o 72 horas después, con un cobro iniciado antes) y
  sin acceso un mes después de su fecha de pago, sin intervención de nadie.
- **SC-002**: Ninguna organización con un plan de 0.00 queda restringida en ningún escenario de prueba.
- **SC-003**: En el 100 % de los escenarios de cancelación, la fecha de efecto coincide con el fin de lo
  pagado o de la prueba, o con el instante de la solicitud cuando no hay nada pagado.
- **SC-004**: Una cuenta restringida vuelve a operar en la siguiente petición después de que esta API
  aplica su pago, siempre que Usuarios esté disponible.
- **SC-005**: Con Usuarios caído durante una hora, al volver, lo informado a Usuarios coincide con lo
  calculado por esta API para el 100 % de las organizaciones afectadas, sin intervención manual.
- **SC-006**: Ninguna organización pierde el acceso el día del despliegue: todas las que ya estaban
  vencidas pasan a solo lectura a partir de la fecha de entrada en vigor.

## Assumptions

- Los 3 días de gracia son 72 horas desde la fecha de pago y el mes es un mes calendario con la regla de
  FR-030 de la spec 010.
- La gracia solo depende de que exista un cobro pendiente iniciado antes de la fecha de pago; un cobro
  cuyo resultado no se pudo verificar cuenta como pendiente.
- Una organización que pasa de un plan de 0.00 a uno de pago queda vencida si su fecha de pago ya pasó, y
  la aplicación la lleva a pagar en seguida; si la persona responsable prefiere darle gracia, se decide en
  `/speckit-clarify`.
- No hay reembolsos: la cancelación respeta lo ya pagado (decisión D3 de la spec 010, sin cambios).
- Las clínicas de Clínicas no cambian de estatus: Suspendida y Cancelada son estados de la cuenta, no de
  cada clínica. El estatus de clínica «Cancelada» sigue siendo una decisión de quien administra la
  plataforma.
- **Fuera de alcance**: avisos por correo (los avisos son en la aplicación, spec 038 del Frontend); la
  descarga de datos (se piden a soporte); una vista de estas cuentas para quien administra la plataforma;
  cambios en Pagos.
- **Dependencias**: Usuarios `025-account-suspension-cancellation` (registrar y aplicar el acceso, y la
  identidad de servicio de esta API con `account_access:update` y lo necesario para listar organizaciones
  en Clínicas); Frontend `038-account-suspension-cancellation` (cancelar, reanudar, avisos y pantallas).
