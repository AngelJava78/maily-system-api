# Research: Suspensión por falta de pago y cancelación del plan

Decisiones de la Fase 0. La persona responsable pidió ejecutar el ciclo completo sin preguntas: cada duda se
resolvió con la opción recomendada y queda registrada aquí (formato: decisión, razón y alternativas). Los
nombres del contrato con el Frontend (spec 038) y con Usuarios (spec 025) ya estaban acordados por quien
coordina y **no se renombran**.

## R1. Dónde viven las reglas del estado de la cuenta

- **Decision**: un módulo nuevo de funciones puras, `src/services/account_rules.py`, junto a
  `billing_rules.py`: la fecha efectiva `D' = max(D, E)` (FR-018), las fechas de falta de pago (FR-003), la
  fecha de efecto de una cancelación (FR-008) y el estado de la cuenta (FR-004, FR-009). Sin E/S ni reloj:
  reciben `now`, `D`, `E`, los inicios de los cobros pendientes y la cancelación vigente. Los 3 días son
  `timedelta(hours=72)`; el mes, `billing_rules.add_months(D', 1)` (FR-030 de la spec 010).
- **Rationale**: es la misma separación que la spec 010 (R3): las reglas que la persona responsable más va a
  revisar se prueban con tablas de fechas y sin dobles.
- **Alternatives considered**: meterlas en `billing_rules.py` (mezcla el estado del periodo con el de la
  cuenta y lo hace crecer); calcularlas en el Service (no se pueden probar sin dobles).

## R2. Qué es «un cobro pendiente iniciado antes de D»

- **Decision**: un cobro con resultado propio `pending` **después** de la conciliación (verificado como
  pendiente en Pagos o sin poder verificarse: el supuesto de la spec dice que un cobro no verificable cuenta
  como pendiente) cuyo instante de inicio es anterior a `D'`. El instante de inicio es una **columna nueva**
  `subscription_charges.initiated_at`, que pone el Service con su reloj inyectable al registrar el cobro; las
  filas que ya existen la reciben con su `created_at` (la migración la rellena) y la columna queda `NOT NULL`
  con valor por omisión `CURRENT_TIMESTAMP`.
- **Rationale**: la regla depende del tiempo, así que debe usar el reloj inyectable (FR-011 de la spec 010);
  `created_at` lo pone el reloj de PostgreSQL y no se puede fijar en las pruebas. `settles_due_at` no sirve:
  un cobro iniciado antes o después de `D` salda la misma `D`. Pasar el reloj a `created_at` cambiaría el
  orden del historial de cobros (spec 012) en pruebas existentes con el reloj fijo (dos cobros en el mismo
  instante).
- **Alternatives considered**: usar `created_at` (no se puede probar con reloj fijo); escribir `created_at`
  con el reloj del Service (rompe el orden determinista del historial en las pruebas); inferirlo de
  `settles_due_at` (no distingue antes y después de `D`).

## R3. La entrada en vigor (FR-018) también fija la fecha de una cancelación

- **Decision**: la fecha efectiva `D' = max(D, E)` sustituye a `D` en FR-003 **y** en FR-008: una
  cancelación pedida antes de la entrada en vigor por una organización vencida se programa para `E`, no para
  el momento de la solicitud. Sin cancelación, las dos fechas de falta de pago parten de `D'`; el «cobro
  iniciado antes de `D`» también compara contra `D'`.
- **Rationale**: FR-018 dice «antes de esa fecha ninguna cuenta queda restringida». Con `D'` en FR-008 eso se
  cumple también para las cancelaciones y la regla sigue siendo la misma («cuando termina lo pagado», y antes
  de `E` nadie pierde nada). En el caso normal (`E` en el pasado) `D' = D` y no cambia nada.
- **Alternatives considered**: aplicar `E` solo a FR-003, como dice la letra (una cancelación de una cuenta
  vencida dejaría sin acceso a alguien antes de la entrada en vigor, contra la misma FR-018); ignorar `E` en
  las cancelaciones porque son voluntarias (contradice la frase de FR-018).

## R4. Cancelaciones: historial, una vigente y desenlaces

- **Decision**: tabla `subscription_cancellations` (ver [data-model.md](data-model.md)): una fila por
  solicitud, con `requested_by`, `requested_at`, `cancels_at`, `reason`, `outcome` (`active`, `resumed`,
  `paid`), `resolved_at` y `resolved_by`. Un índice único parcial
  `subscription_cancellations_active_key (organization_id) WHERE outcome = 'active'` garantiza **como máximo
  una vigente** aunque lleguen dos solicitudes a la vez (la segunda lee la que ganó y responde con ella). La
  cuenta es `cancelled` cuando hay una vigente y el reloj alcanzó `cancels_at`; una cancelación en efecto
  sigue con `outcome = 'active'` hasta que un pago la termina (`paid`). Reanudar solo es posible antes de
  `cancels_at` (`resumed`). Al aplicar un cobro, la vigente se termina con `paid` **en la misma transacción**
  que mueve `paid_until` (`apply_charge`), para que nunca quede una cuenta pagada y cancelada.
- **Rationale**: FR-010 a FR-013 y la entidad «Cancelación» de la spec. La transacción única evita el
  estado imposible «pagó pero sigue cancelada» si el proceso cae entre dos escrituras.
- **Alternatives considered**: un `outcome = 'effective'` al llegar `cancels_at` (obligaría a una escritura
  por el paso del tiempo, contra FR-017); borrar la fila al reanudar (pierde el historial que pide FR-013).

## R5. Rutas, operaciones y control de acceso

- **Decision**: `POST` y `DELETE /api/v1/subscription-periods/{organization_id}/cancellation` (nombres
  acordados), con `operationId` `create_subscription_cancellation` y `delete_subscription_cancellation`, la
  etiqueta `subscription-periods` y el permiso `subscription_periods:write`. Las dos responden **200** con la
  misma representación que la consulta (`SubscriptionPeriodRead`). El permiso se comprueba con
  `GET /api/v1/authorization/me` (`require_caller`, como el cobro de una suscripción de clínica) en lugar de
  `/check`: es **una** llamada a Usuarios igual que `/check` y además devuelve el usuario, que se guarda como
  `requested_by` («quién la pidió», FR-013). Después, el control del Dueño de la spec 010 (leer la
  organización en Clínicas con el token de la persona). Precedencia (FR-004 de la spec 010): 401 → 403/503
  (Usuarios) → 422 (identificador o cuerpo) → 404/503 (Clínicas) → 409 (plan fuera del catálogo o
  `already_cancelled`).
- **Rationale**: FR-007, FR-011, FR-013 y FR-021. `/me` es la única respuesta de Usuarios que identifica a
  la persona sin que este servicio lea el token (Principio VIII). Con la spec 025 de Usuarios, los permisos
  de `/me` ya reflejan la restricción de la cuenta, igual que `/check`.
- **Alternatives considered**: `/check` y no guardar quién (incumple FR-013); `/check` más `/me` (dos
  llamadas); leer el `sub` del JWT sin verificarlo (este servicio no interpreta tokens, Principio VIII);
  `operationId` `cancel_subscription_period` (la prueba G2 de la colección de Postman lo usa como ejemplo de
  operación inexistente).
- **Consecuencia**: con `/me`, una persona con cambio de contraseña pendiente recibe 403
  `password_change_required`, como en el cobro de clínica. Las dos operaciones nuevas entran en
  `ME_BASED_OPERATIONS` de la prueba de cobertura de permisos y tienen su propia prueba de acceso.

## R6. Cuerpo de cancelar

- **Decision**: cuerpo opcional `{"reason": "..."}` (DTO `SubscriptionCancellationCreate`, `extra="forbid"`,
  `str_strip_whitespace=True`, `reason` de 1 a 500 caracteres o `null`). Sin cuerpo, `{}` o `reason: null`:
  sin motivo. Un motivo de solo espacios queda vacío y es 422; más de 500 caracteres (después de quitar los
  extremos), 422; un campo desconocido, 422. `DELETE` no lleva cuerpo (si trae uno, se ignora). Un cuerpo
  ilegible responde 422 aun sin token: es la excepción aceptada del repositorio
  (`test_an_unreadable_body_is_the_only_exception_and_answers_422_even_without_token`).
- **Rationale**: FR-007 («los espacios de los extremos no cuentan»); `extra="forbid"` es la regla de los
  demás DTOs de entrada del servicio.
- **Alternatives considered**: tratar un motivo de solo espacios como «sin motivo» (oculta un error del
  cliente); aceptar campos desconocidos (un error tipográfico perdería el motivo en silencio).

## R7. Campos nuevos de la consulta

- **Decision**: `SubscriptionPeriodRead` suma, siempre presentes: `account_status`
  (`active`|`suspended`|`cancelled`), `access` (`full`|`read_only`|`blocked`), `read_only_from`,
  `blocked_from`, `cancels_at` y `cancellation_reason` (los cuatro últimos declarados anulables, como acordó
  quien coordina). En esta versión `read_only_from` y `blocked_from` siempre traen valor (toda organización
  tiene `D`, spec 016); `cancels_at` y `cancellation_reason` son `null` sin una cancelación vigente
  (`cancellation_reason` también sin motivo). Con una cancelación vigente, `read_only_from` = `blocked_from` =
  `cancels_at` (FR-009). Son los mismos valores que se informan a Usuarios.
- **Rationale**: FR-019 y el contrato acordado; declararlos anulables deja margen sin romper a nadie.
- **Alternatives considered**: omitir las claves que no aplican (el contrato de la spec 010 siempre trae todas
  las claves).

## R8. Aviso a Usuarios: una bandeja de salida por organización

- **Decision**: tabla `account_access_notifications` (una fila por organización) con lo último calculado
  (`read_only_from`, `blocked_from`, `reason`, `computed_at`), `status` (`pending`|`confirmed`), `attempts`,
  `last_attempt_at` y `confirmed_at`. Regla del Notifier (`src/services/account_access_notifier.py`):
  1. Tras cada cálculo (consulta, inicio de pago, cancelar, reanudar, recálculo), si los tres valores difieren
     de los guardados (o no hay fila), se guarda el cálculo nuevo con `computed_at = reloj` y `pending`
     (`INSERT … ON CONFLICT DO UPDATE … WHERE` los valores cambian y el `computed_at` guardado no es
     posterior). El `computed_at` guardado **siempre crece** (`GREATEST(nuevo, guardado + 1 µs)`): Usuarios
     ignora un aviso cuyo `computed_at` no es posterior al que tiene (spec 025, FR-004), así que dos cálculos
     distintos en el mismo instante no pueden perderse.
  2. Si cambió, se envía en ese momento (síncrono, con el tiempo máximo de Usuarios); si Usuarios confirma
     (204), la fila pasa a `confirmed` **solo si su `computed_at` sigue siendo el enviado**
     (compare-and-swap); si no, queda `pending` con un intento más. Nunca falla la operación del Dueño.
  3. Lo `pending` se reintenta en segundo plano (R13) hasta que se confirme.
  Si los valores no cambiaron, no se envía nada en la petición (lo pendiente es de la tarea de reintentos).
- **Rationale**: FR-014, FR-015 y SC-003/SC-004. El `PUT` es idempotente y Usuarios conserva el
  `computed_at` más reciente (spec 025, FR-004), así que repetir es inofensivo y dos avisos cruzados no se
  pisan. Enviar en la petición cuando cambia hace que un pago aplicado devuelva el acceso en la siguiente
  petición (SC-003); los reintentos cubren a Usuarios caído (SC-004).
- **Alternatives considered**: enviar siempre en segundo plano (un pago no devolvería el acceso hasta el
  siguiente ciclo); enviar en cada consulta aunque no cambie nada (tráfico inútil y la consulta paga la
  latencia de Usuarios); guardar todo el historial de avisos (la spec pide solo «lo último»).

## R9. Identidad de servicio: credenciales de cliente de Auth0

- **Decision**: `src/integrations/service_identity.py` con `ServiceTokenProvider`, copia del
  `M2mTokenProvider` de mailySoft-clinicas (lectura): `POST https://{AUTH0_DOMAIN}/oauth/token` con
  `grant_type=client_credentials`, `client_id`, `client_secret` y `audience`; el token se guarda **en
  memoria** hasta 60 s antes de vencer y las llamadas simultáneas comparten una sola petición
  (`asyncio.Lock`). Configuración opcional y de todo o nada: `AUTH0_DOMAIN`, `AUTH0_AUDIENCE`,
  `AUTH0_M2M_CLIENT_ID`, `AUTH0_M2M_CLIENT_SECRET` (y `AUTH0_M2M_TIMEOUT_SECONDS`, 5 s). Si solo algunas están
  definidas, el servicio no arranca y el mensaje nombra las que faltan; si ninguna está, arranca con una
  advertencia («la identidad de servicio no está configurada: el acceso no se informa a Usuarios y el
  recálculo no puede listar organizaciones») y los avisos quedan pendientes. El secreto y el token nunca se
  registran ni se guardan en la base.
- **Rationale**: FR-016 exige «su propia identidad de servicio, no el token de ninguna persona», y un token
  estático vencería (los de Auth0 caducan). Es el mismo mecanismo que ya usa Clínicas, con los mismos nombres
  de variables, lo que simplifica la operación. Opcional para que el servicio local de la persona siga
  arrancando sin credenciales nuevas.
- **Alternatives considered**: un token de servicio estático en una variable (como `PAGOS_API_SERVICE_TOKEN`:
  caduca y alguien tendría que renovarlo a mano); obligatoria (rompe el arranque local y la pila e2e sin
  aportar nada a las pruebas).
- **Constitución**: el Principio VIII dice que este servicio «MUST NOT verificar el token por sí mismo ni
  comunicarse con Auth0». Pedir un token propio no es verificar el de nadie, pero sí es comunicarse con
  Auth0: se justifica en el «Complexity Tracking» del plan (C1). Se recomienda a la persona responsable una
  enmienda de la constitución (MINOR) que lo permita solo para la identidad de servicio, como hizo Clínicas
  (su constitución 1.6.0); no se aplica aquí porque toda enmienda requiere su aprobación.

## R10. El cliente de Usuarios para el aviso

- **Decision**: `UsersApiClient.put_account_access(service_token, tenant_id, read_only_from, blocked_from,
  reason, computed_at)`: `PUT {USERS_API_BASE_URL}/api/v1/tenants/{tenant_id}/account-access` con
  `Authorization: Bearer <token de servicio>` y el cuerpo `{"read_only_from", "blocked_from", "reason",
  "computed_at"}` (fechas ISO 8601 en UTC con `Z` o `null`). 204 es la confirmación; 401/403 se registran como
  error de configuración, 422 como error de esta API, cualquier otra respuesta o falla como no disponible; en
  todos esos casos el aviso queda pendiente. Mismo tiempo máximo total que las demás llamadas a Usuarios
  (`USERS_API_TIMEOUT_SECONDS`), sin redirecciones (el cliente compartido ya no las sigue).
- **Rationale**: el contrato consumido de la spec (y el acordado con Usuarios 025). El Principio IX solo
  prohíbe reintentar automáticamente lo que no es idempotente; este `PUT` lo es.
- **Alternatives considered**: dejar de reintentar ante 422 (la spec dice «cualquier otra falla … se
  reintenta» solo para lo demás; para no perder nada se reintenta también, con un registro de error en cada
  intento).
- **`tenant_id`**: es el identificador de la organización de Clínicas (`organization_id`), el mismo que
  Usuarios guarda en `users.tenant_id` y que Pagos usa para aislar los pagos (spec 010).

## R11. Listar las organizaciones de Clínicas

- **Decision**: `ClinicsApiClient.list_organization_ids(token)`: `GET /api/v1/organizations?page=N&limit=100`
  (operación `list_organizations` de mailySoft-clinicas, solo roles de Sistema con `organizations:read`;
  responde `{items: [{id, name, legal_name, rfc, subscription_id, onboarding_state}], total, page, limit}`),
  página a página hasta reunir `total` (tope de seguridad de 1000 páginas). Para cada organización **sin
  periodo** se lee `GET /api/v1/organizations/{id}` con el mismo token (un rol de Sistema lee cualquiera; trae
  `subscription_id`, `billing_period` y `created_at`) y se crea su registro como en la spec 010 (FR-007). Las
  que ya tienen periodo no necesitan Clínicas: sus fechas no dependen del plan (FR-033 de la spec 010).
  Validación estricta; cualquier otra cosa es «no disponible» y el ciclo sigue con las que ya conoce.
- **Rationale**: FR-016 y el contrato consumido «Clínicas — listar organizaciones … se confirma en el plan»:
  confirmado leyendo `src/routers/organizations.py` de mailySoft-clinicas (solo lectura). La lista no trae la
  fecha de alta ni el periodo de cobro, por eso la lectura individual de las nuevas.
- **Alternatives considered**: leer cada organización en cada ciclo (N llamadas diarias sin necesidad).

## R12. Pagos en el recálculo

- **Decision**: el recálculo verifica los cobros pendientes con `PaymentsApiClient.get_payment_as_service`
  (el token de servicio que ya existe, `PAGOS_API_SERVICE_TOKEN`, contra `PAYMENTS_API_BASE_URL`), con la
  misma aplicación o cierre de la spec 010 (`_settle`). Sin ese token, o si Pagos no responde o responde por
  otro pago, el cobro queda sin verificar y **cuenta como pendiente** (nunca da más de 72 h de gracia).
- **Rationale**: el contrato consumido de la spec («el recálculo usa la consulta con el token de servicio que
  ya existe»). Limitación conocida: Pagos responde 404 a un token sin organización (lectura de
  `payment_service.get` de mailySoft-pagos), así que con una cuenta de servicio sin organización ningún cobro
  se verifica en segundo plano; se acepta porque la gracia está acotada y la siguiente consulta del Dueño
  aplica el pago con su token. Cambiar Pagos está fuera de alcance.
- **Alternatives considered**: usar el token de la identidad de servicio de Auth0 (Pagos también lo rechazaría
  por no tener organización).

## R13. Recálculo periódico y reintentos: una tarea en segundo plano

- **Decision**: `src/services/account_status_job.py` con `AccountStatusJob`, iniciado en el `lifespan` de
  FastAPI con `asyncio.create_task` y cancelado al apagar. Dos cadencias: cada
  `ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS` (300 por omisión) reintenta los avisos pendientes; cada
  `ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS` (21600 = 6 h por omisión, de 60 a 86400) recalcula todas
  las organizaciones (R11 y R12) y avisa lo que cambió. El primer recálculo corre al arrancar, en segundo
  plano (no retrasa el arranque). `ACCOUNT_STATUS_JOB_ENABLED` (`true` por omisión) lo apaga; las pruebas lo
  apagan. Cada ciclo abre sus propias sesiones de base de datos (como la salud, spec 005) y aísla las fallas
  por organización: una organización con un error no detiene a las demás y nada se propaga al proceso.
  Varias réplicas pueden correrlo a la vez sin daño (todo es idempotente), así que no hay bloqueo
  distribuido.
- **Rationale**: FR-016 («al menos una vez al día») y FR-015 (reintentar hasta confirmar) sin dependencias
  nuevas (la tabla de tecnologías de la constitución no tiene un planificador). El intervalo por omisión de
  6 h deja margen de sobra para «al menos una vez al día».
- **Alternatives considered**: un cron externo con un script (otra pieza que desplegar en cada ambiente);
  `BackgroundTasks` de FastAPI (solo existen dentro de una petición); APScheduler/Celery (fuera del stack).
- **La spec 010 decía** «sin tareas programadas ni procesos en segundo plano» (FR-012 y «Fuera de alcance»):
  la spec 015 lo cambia de forma expresa (FR-016). El estado del periodo (`state`) sigue calculándose al
  consultar; la tarea solo crea registros, concilia y avisa.

## R14. Reloj, capas y composición

- **Decision**: todo instante sale del `Clock` inyectable (`get_clock`). Los Services no importan
  `sqlalchemy` ni `fastapi` (`test_layering.py`): la tarea recibe funciones (`recalculate_all`,
  `retry_pending`) que arma la raíz de composición (`dependencies.py`) abriendo sesiones propias, como
  `read_enabled_components` de la salud. El proveedor del token de servicio y el cliente HTTP compartido viven
  en `app.state` (los crea el `lifespan`); la dependencia `get_account_access_notifier` arma el Notifier de
  cada petición con la sesión de la petición.
- **Rationale**: Principio I; mismo patrón que la salud (spec 005).

## R15. Configuración nueva

- **Decision**: `AccountStatusSettings` (validada al arrancar con las demás):
  `ACCOUNT_RESTRICTIONS_START_AT` (**obligatoria**, ISO 8601 con zona, en UTC; FR-018),
  `ACCOUNT_STATUS_JOB_ENABLED` (`true`), `ACCOUNT_STATUS_RECALCULATION_INTERVAL_SECONDS` (21600, de 60 a
  86400) y `ACCOUNT_ACCESS_RETRY_INTERVAL_SECONDS` (300, de 10 a 86400); y `ServiceIdentitySettings`
  (opcionales, todas o ninguna, R9). `.env.example`, `docker-compose.yml`, la pila e2e y el README las
  documentan.
- **Rationale**: FR-018 pide una fecha «configurable y obligatoria»; como `BILLING_CUTOFF_AT`, sin valor por
  omisión. En el primer despliegue debe valer el instante del despliegue o uno posterior (SC-005).
- **Consecuencia para quien opera**: después de integrar, el servicio local de la persona **no arranca** hasta
  definir `ACCOUNT_RESTRICTIONS_START_AT` en su `.env` (el mensaje nombra la variable). Todo lo demás es
  opcional.
- **Alternatives considered**: un valor por omisión (por ejemplo, el arranque del proceso; movería la fecha en
  cada reinicio y contradice «obligatoria»).

## R16. Lo que esta spec cambia de la spec 010

- **D1** («sin periodo de gracia»): el estado del periodo sigue siendo `overdue` desde `D`; el **acceso**
  tiene hasta 72 h con un cobro pendiente iniciado antes de `D` (la spec 015 lo dice expresamente).
- **FR-005** («sin credenciales de máquina»): ahora hay una identidad de servicio, solo para avisar a
  Usuarios y listar organizaciones (R9); a Clínicas y a Pagos, en las operaciones del Dueño, se sigue
  reenviando el token de la persona.
- **FR-012** y «Fuera de alcance» («sin tareas en segundo plano»): R13.
- **Descripción de la API y README**: dejan de decir «informa y cobra, pero no bloquea ni suspende» (FR-020):
  ahora la API **decide** la suspensión y la cancelación y las informa; quien aplica el acceso es Usuarios
  (FR-022).

## R17. Versión

- **Decision**: `4.1.0` → `4.2.0` (dos operaciones, un código de error y campos nuevos, todo compatible).
- **Rationale**: es la regla de la spec 010 (R20) para cambios compatibles; esta feature cambia el contrato y
  el comportamiento de forma notable y `/info` permite a quien coordina comprobar qué versión está desplegada.
- **Alternatives considered**: no subirla, como 011-016 (perdería esa señal).

## R18. Esquema en los documentos del proyecto

- **Decision**: migración `alembic/versions/0013_account_suspension_cancellation.py` (columna
  `subscription_charges.initiated_at` y tablas `subscription_cancellations` y `account_access_notifications`),
  reversible; `project-definition/DATA_SCHEMA.md` con `-- [spec 015-account-suspension-cancellation]`;
  `contracts/database-schema.sql` con el SQL exacto para que quien coordina escriba el `V__` de mailySoft-DB.
  `project-definition/create_database.sql` **no cambia**: crea solo hasta la 0007 (las tablas de periodos y
  cobros las crea `alembic upgrade head`), y la spec 016 lo tocó solo porque cambió una tabla que ese archivo
  define.
- **Rationale**: Principio VI y la práctica de la spec 016 (R7 de esa spec).

## R19. Pruebas

- **Decision**: nivel rápido: reglas puras con las fechas de la spec (todas las historias), Service con dobles
  (cancelar, reanudar, pagar, gracia, entrada en vigor, aviso), Notifier y tarea con dobles, clientes nuevos
  contra simulaciones en memoria (Usuarios, Clínicas, Auth0), configuración y arranque. Nivel lento: la
  migración 0013, los Repositories contra PostgreSQL real (una sola cancelación vigente, `paid` en la misma
  transacción, bandeja con compare-and-swap) y el contrato HTTP de las operaciones nuevas y de la consulta.
  Una fixture `autouse` define `ACCOUNT_RESTRICTIONS_START_AT` en el pasado, apaga la tarea y borra las
  variables `AUTH0_*` en todas las pruebas, para que ninguna toque Auth0 ni Usuarios reales.
- **Ajustes a pruebas existentes** (solo para reconocer lo nuevo, ninguno de comportamiento): el número de
  códigos de error (28 → 29) y la versión (`4.1.0` → `4.2.0`) en las pruebas que los fijan; la matriz de
  permisos (`EXPECTED_PERMISSIONS`, `ME_BASED_OPERATIONS`); las constantes de la colección de Postman
  (operaciones, carpetas, alcance de escritura); las claves exactas de la respuesta de la consulta en las
  pruebas que la fijan (9 → 15); la pila e2e (variable obligatoria nueva, tarea apagada y las cuatro
  `AUTH0_*` vacías para no heredar las del `.env` de quien la corre); y la guardiana de secretos de
  `tests/postman/` (`test_no_file_of_the_postman_folder_holds_a_token_or_a_secret`), que admite solo la línea
  exacta `AUTH0_M2M_CLIENT_SECRET: ""` de la pila e2e (el nombre de la variable vacía; cualquier valor seguiría
  fallando).
- **Hallazgo de la implementación**: una escritura que no cambia nada hace `rollback` y caduca las instancias
  de la sesión; por eso la vista se arma **antes** de avisar (si no, leer el periodo después del aviso exige
  E/S fuera del contexto async: `MissingGreenlet`). Y el `ON CONFLICT` del índice único parcial necesita el
  predicado literal (`outcome = 'active'`), no un parámetro.

## R20. Postman

- **Decision**: la colección `MailySoft-System-Periodos` gana la carpeta «6. Cancelación» (cancelar con
  motivo, repetir sin cambios, reanudar, reanudar sin cancelación, motivo de 501 caracteres → 422, cancelar
  una vencida → `cancelled` inmediato, reanudar ya cancelada → 409 `already_cancelled`, sin permiso → 403) y
  sus comprobaciones de la consulta pasan a esperar los quince campos. Las guardianas G1-G8 se ajustan para
  reconocer las dos operaciones nuevas (G2) y la escritura `POST`/`DELETE …/cancellation` (G7). La pila e2e
  define `ACCOUNT_RESTRICTIONS_START_AT` y apaga la tarea.
- **Rationale**: Principio V y la regla de la constitución de actualizar la colección en el mismo cambio que
  la API. Newman lo corre quien integra a `main` (Principio V).
