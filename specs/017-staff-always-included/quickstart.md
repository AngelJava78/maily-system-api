# Quickstart: Todo plan incluye Personal

## Pruebas automáticas

```powershell
docker compose up -d db
uv run pytest tests/unit/test_clinic_modules.py tests/unit/test_subscription_service.py
uv run pytest tests/integration/test_migrations.py
uv run pytest
```

## Verificación con los ambientes compartidos

1. Con el OK de la persona responsable, aplicar `V53__system_staff_always_included.sql` de mailySoft-DB en Azure
   dev y reiniciar este servicio (8001) desde `main`.
2. `GET /api/v1/subscriptions` (o la API pública `GET /api/v1/subscriptions` en 8006): los 7 planes traen `staff`
   en `module_keys` y conservan sus demás módulos.
3. En el Frontend (8080), un Dueño con el plan Luna ve la sección Personal en Mi consultorio (SC-003).
4. En el Backoffice, editar un plan sin tocar sus módulos: `staff` sigue (spec hermana 030).
