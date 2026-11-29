# Data Model: Todo plan cuesta más que 0.00

Sin tablas ni columnas nuevas. Cambian dos restricciones y la forma del estado calculado del periodo.

## Plan del catálogo (`subscriptions`)

| Columna | Antes | Después |
|---|---|---|
| `monthly_price` `numeric(10,2) NOT NULL` | `subscriptions_monthly_price_check`: `monthly_price >= 0` | `monthly_price > 0` |
| `annual_price` `numeric(10,2) NOT NULL` | `subscriptions_annual_price_check`: `annual_price >= 0` | `annual_price > 0` |

Validación de entrada (crear y editar): de 0.01 a 99 999 999.99, hasta dos decimales. La regla vale para
cualquier estatus del plan (Activa, Inactiva, Bloqueada o Eliminada).

Migración 0012 (y V20 en mailySoft-DB):

1. Si existe algún plan con `monthly_price <= 0` o `annual_price <= 0`, se detiene sin cambiar nada y
   nombra el `id` y el `name` de cada uno.
2. Si no, reemplaza las dos restricciones por las de `> 0`, con los mismos nombres.

## Estado del periodo (calculado, no se guarda)

| Campo | Antes (spec 010) | Después |
|---|---|---|
| `state` | `trial`, `current`, `overdue` o `no_charge` | `trial`, `current` u `overdue` |
| `payment_due_at` | fecha o `null` en `no_charge` | siempre una fecha |
| `days_remaining` | entero o `null` en `no_charge` | siempre un entero |
| `amount` | texto con dos decimales, «0.00» en `no_charge` | siempre mayor que «0.00» |

Orden de evaluación del estado: `trial` (hay prueba y el reloj está antes de su fin); `overdue` (el reloj
es igual o posterior a la fecha del siguiente pago); `current` (cualquier otro caso).

## Cobros (`subscription_charges`)

Sin cambios: ya exigían `amount > 0`.
