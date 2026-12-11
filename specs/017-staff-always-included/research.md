# Research: Todo plan incluye Personal

## R1 - Dónde vive la regla

- **Decision**: en `SubscriptionService._resolve_modules`, igual que `patients` (spec 004 FR-017), con las claves
  en `src/clinic_modules.py` (`PATIENTS_KEY`, `STAFF_KEY`, `ALWAYS_INCLUDED_KEYS`).
- **Rationale**: es el único punto por el que pasan el alta y la edición de módulos; un CHECK de base de datos no
  puede ver otras filas de `subscription_modules` (spec 008 R2).
- **Alternatives considered**: que el Frontend muestre Personal sin mirar el plan (rompe la regla 10 del Frontend:
  el menú sale de los módulos del plan) o que solo se corrijan los datos de los tres planes (un plan nuevo o editado
  podría volver a quedar sin Personal).

## R2 - Qué se valida contra la API de usuarios

- **Decision**: solo las claves distintas de las garantizadas; si no hay otras, no se le pregunta.
- **Rationale**: es lo que ya hace con `patients`, y el servicio garantiza esas claves por su cuenta.
- **Alternatives considered**: validar también `staff` (una llamada más en cada alta y la misma respuesta siempre).

## R3 - La migración de los planes existentes

- **Decision**: `INSERT INTO subscription_modules (subscription_id, module_key) SELECT id, 'staff' FROM
  subscriptions ON CONFLICT DO NOTHING`, para planes en cualquier estatus; `downgrade` sin efecto.
- **Rationale**: es idempotente (la llave primaria es `(subscription_id, module_key)`), no toca otros módulos y no
  depende de nombres de planes. Deshacerla no puede distinguir los planes que ya tenían `staff`.
- **Alternatives considered**: limitarla a Luna, Tritón y Tierra por nombre (frágil, distinto por ambiente) o un
  `downgrade` que quite `staff` (quitaría Personal a planes que lo tenían desde antes).

## R4 - Ambientes compartidos

- **Decision**: la misma sentencia como `V53__system_staff_always_included.sql` en mailySoft-DB, aplicada en Azure
  dev con el OK de la persona responsable (como V25 con la spec 016).
- **Rationale**: los ambientes compartidos se cambian solo por Flyway; la API pública lee `subscription_modules`
  directo de la base, así que el dato tiene que estar ahí, no solo en la respuesta de este servicio.
