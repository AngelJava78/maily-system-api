# Contrato: `module_keys` siempre incluye `patients` y `staff`

Sin rutas, campos ni códigos nuevos. Cambia lo que se garantiza en `module_keys`:

| Operación | Antes | Desde la spec 017 |
|---|---|---|
| `POST /api/v1/subscriptions` sin `module_keys` | `["patients"]` | `["patients", "staff"]` |
| `POST` con `["scheduling"]` | `["patients", "scheduling"]` | `["patients", "scheduling", "staff"]` |
| `PATCH /api/v1/subscriptions/{id}` con `module_keys` sin `staff` | lo quitaba | se conserva |
| `GET /api/v1/subscriptions` y `/{id}` | lo guardado | lo guardado (después de 0014/V53, siempre con `staff`) |

Validación contra la API de usuarios: solo las claves distintas de `patients` y `staff`. Los errores no cambian:
422 `subscription_module_not_found` para una clave desconocida y 503 si la API de usuarios no responde (solo cuando
hay claves que validar).
