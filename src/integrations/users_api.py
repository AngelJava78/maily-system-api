"""Client of the users API: asks whether the person who owns a token has a permission.

Contract: `specs/001-subscriptions-api/contracts/users-api-integration.md`. This service never
verifies tokens itself: it forwards the token untouched and obeys the answer. Anything that is not
exactly the expected answer is "unavailable" (fail closed), never a decision.

Since spec 015 it also tells the users API the account access of an organization
(`put_account_access`, `specs/015-account-suspension-cancellation/contracts/consumed-contracts.md`),
with the token of this service's own identity.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

import httpx

from src.integrations.errors import AccountAccessNotAccepted, UsersApiRejectedToken, UsersApiUnavailable

logger = logging.getLogger(__name__)

CHECK_PATH = "/api/v1/authorization/check"
ME_PATH = "/api/v1/authorization/me"
MODULES_PATH = "/api/v1/modules"
# Spec 015: where the account access of an organization (a tenant of the users API) is registered.
ACCOUNT_ACCESS_PATH = "/api/v1/tenants/{tenant_id}/account-access"
# type_id 2 = Clinic (1 is System); status_id 1 = Active. Both sent explicitly even though
# status_id 1 is that API's own default, so this contract does not depend on that default staying
# the same (contracts/users-api-integration.md).
MODULES_PARAMS = {"type_id": 2, "status_id": 1}
_REJECTION_CODES = {"unauthenticated", "token_expired", "invalid_token"}


@dataclass(frozen=True, slots=True)
class CallerAccess:
    """Identity of whoever calls, computed per request from `GET /api/v1/authorization/me`.

    `permissions` is the union of the `permissions` of every Active role in the response (research
    R1): resolving a permission from `/me` is one call, same as `check_permission` is for `/check`.
    """

    tenant_id: str | None
    permissions: frozenset[str]
    password_change_required: bool
    # Spec 015: the user of the users API (`user.id`), kept as who asked for a cancellation; `None` when
    # the answer has no user or its id is not a UUID. Never a reason to refuse the request.
    user_id: UUID | None = None


class UsersApiClient:
    def __init__(
        self, http_client: httpx.AsyncClient, base_url: str, timeout_seconds: float
    ) -> None:
        self._http = http_client
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds

    async def check_permission(self, token: str, permission: str) -> bool:
        """Whether the person who owns `token` has `permission` (one call, no cache, no retries).

        Raises `UsersApiRejectedToken` when the users API refuses the token and
        `UsersApiUnavailable` for anything else that is not a valid answer.
        """
        try:
            # The time limit covers the whole call; `httpx` only limits each phase separately.
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{CHECK_PATH}",
                    params={"permission": permission},
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            # Only the kind of failure is logged: never the token, the address or the body.
            logger.warning("Users API request failed (%s)", type(error).__name__)
            raise UsersApiUnavailable from None

        status = response.status_code
        if status == 401:
            raise UsersApiRejectedToken(self._rejection_code(response))
        if status != 200:
            if 400 <= status < 500:
                logger.error("Users API answered an unexpected status %s", status)
            else:
                logger.warning("Users API answered status %s", status)
            raise UsersApiUnavailable

        try:
            data = response.json()
        except ValueError:
            raise UsersApiUnavailable from None
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("allowed"), bool)
            or data.get("permission") != permission
        ):
            raise UsersApiUnavailable
        return data["allowed"]

    async def get_current_access(self, token: str) -> CallerAccess:
        """The identity and access of whoever owns `token` (research R1; FR-030, FR-031).

        Only one call per request, used instead of `check_permission` for an operation that needs
        the caller's own `tenant_id` (`/check` does not report it). Raises `UsersApiRejectedToken`
        when the users API refuses the token and `UsersApiUnavailable` for anything else that is
        not a valid answer (same exceptions as `check_permission`: this is the same external API).
        """
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{ME_PATH}",
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning("Users API /me request failed (%s)", type(error).__name__)
            raise UsersApiUnavailable from None

        status = response.status_code
        if status == 401:
            raise UsersApiRejectedToken(self._rejection_code(response))
        if status != 200:
            if 400 <= status < 500:
                logger.error("Users API answered an unexpected status %s for /me", status)
            else:
                logger.warning("Users API answered status %s for /me", status)
            raise UsersApiUnavailable

        try:
            data = response.json()
        except ValueError:
            raise UsersApiUnavailable from None
        return self._parse_access(data)

    @staticmethod
    def _parse_access(data: object) -> CallerAccess:
        if not isinstance(data, dict) or "tenant_id" not in data:
            raise UsersApiUnavailable
        tenant_id = data["tenant_id"]
        roles = data.get("roles")
        password_change_required = data.get("password_change_required")
        if (
            (tenant_id is not None and not isinstance(tenant_id, str))
            or not isinstance(roles, list)
            or not isinstance(password_change_required, bool)
        ):
            raise UsersApiUnavailable
        permissions: set[str] = set()
        for role in roles:
            if not isinstance(role, dict) or not isinstance(role.get("permissions"), list):
                raise UsersApiUnavailable
            if not all(isinstance(permission, str) for permission in role["permissions"]):
                raise UsersApiUnavailable
            permissions.update(role["permissions"])
        return CallerAccess(
            tenant_id=tenant_id,
            permissions=frozenset(permissions),
            password_change_required=password_change_required,
            user_id=_user_id_of(data.get("user")),
        )

    async def list_clinic_module_keys(self, token: str) -> frozenset[str]:
        """The `key` of every active, clinic-type module the users API knows about.

        Called only when creating or updating a subscription's modules (never on a read): research
        R5. Raises `UsersApiRejectedToken` when the users API refuses the token and
        `UsersApiUnavailable` for anything else that is not a valid answer (same exceptions as
        `check_permission`: this is the same external API).
        """
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.get(
                    f"{self._base_url}{MODULES_PATH}",
                    params=MODULES_PARAMS,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            logger.warning("Users API modules request failed (%s)", type(error).__name__)
            raise UsersApiUnavailable from None

        status = response.status_code
        if status == 401:
            raise UsersApiRejectedToken(self._rejection_code(response))
        if status != 200:
            if 400 <= status < 500:
                logger.error("Users API answered an unexpected status %s for modules", status)
            else:
                logger.warning("Users API answered status %s for modules", status)
            raise UsersApiUnavailable

        try:
            data = response.json()
        except ValueError:
            raise UsersApiUnavailable from None
        if not isinstance(data, list):
            raise UsersApiUnavailable
        keys: set[str] = set()
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get("key"), str) or not item["key"]:
                raise UsersApiUnavailable
            keys.add(item["key"])
        return frozenset(keys)

    async def put_account_access(
        self,
        service_token: str,
        tenant_id: UUID,
        *,
        read_only_from: datetime | None,
        blocked_from: datetime | None,
        reason: str | None,
        computed_at: datetime,
    ) -> None:
        """Register the account access of an organization in the users API (spec 015, FR-014).

        `service_token` is the token of this service's own identity (it needs `account_access:update`).
        One call with the total time limit of the users API and no redirection. Returns on 204 (also
        when the users API already held a newer computation). Raises `AccountAccessNotAccepted` for 401,
        403 (configuration) and 422 (a bug of this service), and `UsersApiUnavailable` for anything else;
        the caller keeps the notification pending in every case. The `PUT` is idempotent, so trying it
        again is always harmless (Principle IX).
        """
        body = {
            "read_only_from": _utc_text(read_only_from),
            "blocked_from": _utc_text(blocked_from),
            "reason": reason,
            "computed_at": _utc_text(computed_at),
        }
        try:
            async with asyncio.timeout(self._timeout):
                response = await self._http.put(
                    f"{self._base_url}{ACCOUNT_ACCESS_PATH.format(tenant_id=tenant_id)}",
                    json=body,
                    headers={"Authorization": f"Bearer {service_token}", "Accept": "application/json"},
                )
        except (httpx.HTTPError, TimeoutError) as error:
            # Only the kind of failure is logged: never the token, the address or the body.
            logger.warning("Users API account-access request failed (%s)", type(error).__name__)
            raise UsersApiUnavailable from None

        status = response.status_code
        if status == 204:
            return
        if status in (401, 403):
            logger.error(
                "Users API refused the account access (status %s): check the service identity and its "
                "account_access:update permission",
                status,
            )
            raise AccountAccessNotAccepted(status)
        if status == 422:
            logger.error("Users API rejected the account access as invalid (status 422)")
            raise AccountAccessNotAccepted(status)
        logger.warning("Users API answered status %s to the account access", status)
        raise UsersApiUnavailable

    @staticmethod
    def _rejection_code(response: httpx.Response) -> str:
        """The code of a 401; an unreadable body or an unknown code is an invalid token."""
        try:
            code = response.json().get("code")
        except (ValueError, AttributeError):
            return "invalid_token"
        return code if code in _REJECTION_CODES else "invalid_token"


def _utc_text(moment: datetime | None) -> str | None:
    """An ISO 8601 instant in UTC with `Z`, or `None`."""
    if moment is None:
        return None
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _user_id_of(user: object) -> UUID | None:
    """The `id` of the `user` of `/authorization/me` if it is a UUID; `None` otherwise (never an error)."""
    if not isinstance(user, dict):
        return None
    identifier = user.get("id")
    if not isinstance(identifier, str):
        return None
    try:
        return UUID(identifier)
    except ValueError:
        return None

