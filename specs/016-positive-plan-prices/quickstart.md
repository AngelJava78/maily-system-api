# Quickstart: Todo plan cuesta más que 0.00

Cómo comprobar la feature. Los detalles del contrato están en
[contracts/positive-plan-prices.md](contracts/positive-plan-prices.md) y los de la base en
[data-model.md](data-model.md).

## Prerrequisitos

- Dependencias instaladas (`uv sync`).
- Para el nivel lento: la base de pruebas de Docker Compose (`docker compose up -d db`, puerto 5434) y
  `TEST_DATABASE_URL` en `.env`.

## Pruebas

```powershell
uv run pytest            # nivel rápido
uv run pytest -m ""      # todo, incluida la migración 0012 contra PostgreSQL real
```

Esperado: todo en verde; ninguna prueba crea un plan de precio 0 ni espera `no_charge`.

## Comprobación manual

1. Crear un plan con `"monthly_price": "0"` → 422 con el error de `monthly_price` y el mensaje del rango
   0.01 a 99 999 999.99.
2. Crear un plan con `"monthly_price": "0.01", "annual_price": "0.01"` → 201.
3. Editar un plan con `"annual_price": "0.00"` → 422; el plan no cambia.
4. Consultar el periodo de cualquier organización → `state` en `trial`/`current`/`overdue`, con
   `payment_due_at` y `days_remaining`.
5. Abrir `/docs` → el esquema del periodo no menciona `no_charge` y el de iniciar el pago no menciona
   `nothing_to_charge`.

## Migración

- `alembic upgrade head` en una base con precios positivos → la restricción `> 0` queda activa y ningún
  precio cambia.
- En una base con un plan de precio 0 → se detiene y nombra el plan; no cambia nada.
- Ambientes compartidos: aplicar primero `V20__system_positive_plan_prices.sql` de mailySoft-DB (en Azure
  dev, a mano y con el OK de la persona responsable), después desplegar esta versión de la API.
