# Contratos consumidos

Lo que esta feature consume de otros sistemas (Principio IX). «Existe» se verificó leyendo esos
repositorios en solo lectura el 2026-11-29.

## Auth0 — token de la identidad de servicio (research R9)

- `POST https://{AUTH0_DOMAIN}/oauth/token`, cuerpo JSON
  `{"grant_type": "client_credentials", "client_id": "...", "client_secret": "...", "audience": "..."}`.
- 200 con `{"access_token": "<texto no vacío>", "expires_in": <número>, ...}`. Cualquier otra respuesta, un
  cuerpo distinto, una falla de red o el tiempo agotado (`AUTH0_M2M_TIMEOUT_SECONDS`) = no disponible: el
  aviso o el recálculo que lo necesitaba se pospone.
- El token se guarda en memoria hasta 60 s antes de `expires_in`; nunca en la base ni en un registro.
- Mismo mecanismo que `src/security/m2m_token.py` de mailySoft-clinicas.

## Usuarios — registrar el acceso de una organización (spec 025 de Usuarios; acordado)

- `PUT {USERS_API_BASE_URL}/api/v1/tenants/{tenant_id}/account-access`
- Cabeceras: `Authorization: Bearer <token de la identidad de servicio>`, `Content-Type: application/json`.
  La identidad necesita `account_access:update` (rol de Sistema «System API Service» de la spec 025).
- Cuerpo (siempre las cuatro claves):

```json
{
  "read_only_from": "2026-12-01T18:00:00Z",
  "blocked_from": "2027-01-01T18:00:00Z",
  "reason": "non_payment",
  "computed_at": "2026-11-20T10:00:00Z"
}
```

  `read_only_from`/`blocked_from`: fechas UTC con `Z` o `null`; `reason`: `non_payment`, `cancelled` o `null`;
  `computed_at`: fecha UTC del cálculo. En esta versión las dos fechas siempre traen valor (toda organización
  tiene fecha de pago); con una cancelación vigente las dos son `cancels_at` y `reason` = `cancelled`.
- Respuestas: **204** = confirmado (también si Usuarios ya tenía un cálculo más reciente). 401/403 = error de
  configuración (se registra como error y se reintenta). 422 = error de esta API (se registra como error y se
  reintenta). Cualquier otra respuesta, redirección, falla de red o tiempo agotado
  (`USERS_API_TIMEOUT_SECONDS`) = se reintenta.
- `tenant_id` es el `organization_id` de Clínicas.

## Clínicas — listar organizaciones (para el recálculo; research R11)

- `GET {CLINICS_API_BASE_URL}/api/v1/organizations?page={n}&limit=100` con el token de la identidad de
  servicio (rol de Sistema con `organizations:read`; un rol de clínica recibe 403).
- 200 con `{"items": [{"id": "<uuid>", "name", "legal_name", "rfc", "subscription_id": <int>,
  "onboarding_state"}], "total": <int>, "page": <int>, "limit": <int>}`, ordenado por nombre e id.
- Esta API solo lee `items[].id` y `total`; se piden páginas hasta reunir `total`.
- Para cada organización **sin periodo**: `GET {CLINICS_API_BASE_URL}/api/v1/organizations/{id}` con el mismo
  token (un rol de Sistema lee cualquiera), con el contrato de la spec 010 (`id`, `subscription_id`,
  `billing_period`, `created_at`).
- Cualquier otra respuesta = no disponible: el ciclo no crea registros nuevos y sigue con las organizaciones
  que ya tienen periodo.

## Pagos — consultar un pago (sin cambios; research R12)

- `GET {PAYMENTS_API_BASE_URL}/api/v1/payments/{payment_id}` con `PAGOS_API_SERVICE_TOKEN` (el token de
  servicio que ya existe). Mismo contrato que la spec 010.
- Sin el token, o con cualquier falla, el cobro queda sin verificar y cuenta como pendiente (como máximo 72 h
  de gracia). Pagos responde 404 a un token sin organización: con una cuenta de servicio sin organización,
  en la práctica el recálculo no verifica cobros; la consulta del Dueño sí (con su token).

## Pasos fuera del código (no los hace esta feature)

1. **Auth0**: crear una aplicación Machine-to-Machine «maily-system-api» autorizada para la audiencia del
   API de la plataforma (la misma `AUTH0_AUDIENCE` de los demás servicios) y copiar su `client_id` y
   `client_secret` a `AUTH0_M2M_CLIENT_ID`/`AUTH0_M2M_CLIENT_SECRET` de cada ambiente.
2. **Usuarios** (spec 025): dar de alta en `users` a esa aplicación (su `auth0_id` es `<client_id>@clients`,
   como la de Clínicas en `bootstrap_clinics_service.sql`) y asignarle el rol de Sistema «System API Service»
   con `account_access:update`, `account_access:read` y `organizations:read`.
3. **Ambientes** (Azure dev y los demás): definir `ACCOUNT_RESTRICTIONS_START_AT` (obligatoria; el instante
   del despliegue o uno posterior) y, si se quiere avisar, las cuatro `AUTH0_*`; aplicar la migración 0013
   (en Azure dev, a mano y con el OK de la persona responsable, vía el `V__` de mailySoft-DB).
