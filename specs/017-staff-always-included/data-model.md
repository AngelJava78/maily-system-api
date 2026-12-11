# Data Model: Todo plan incluye Personal

Sin tablas ni columnas nuevas.

## subscription_modules (spec 008)

| Campo | Tipo | Regla |
|---|---|---|
| `subscription_id` | int4, FK a `subscriptions.id` | parte de la llave primaria |
| `module_key` | text | parte de la llave primaria |

Desde esta spec cada plan tiene siempre las filas `patients` y `staff`. Lo garantiza
`SubscriptionService._resolve_modules`, no la base (un CHECK no ve otras filas).

## Cambio de datos

Migración 0014 (Alembic) y V53 (Flyway): una fila `(id, 'staff')` por cada plan que no la tenga, en cualquier
estatus. Ningún otro módulo cambia. `downgrade` sin efecto.
