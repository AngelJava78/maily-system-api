"""The notification of the account access to the users API (spec 015, FR-014, FR-015; research R8).

The users API applies the account access of each organization with its own clock (FR-017), so it only
needs the dates when they change. The Notifier keeps an outbox with what this service last computed for
each organization: a new computation is recorded only when its values differ from the stored ones, and it
is sent right away; what the users API does not confirm stays pending and `retry_pending` (the background
job) tries it again until it is confirmed. Repeating a notification is harmless: the `PUT` is idempotent and
the users API keeps the most recent `computed_at`. Nothing here ever makes an operation of a person fail.
"""

import logging
from typing import Protocol
from uuid import UUID

from src.integrations.errors import (
    AccountAccessNotAccepted,
    ServiceIdentityUnavailable,
    UsersApiUnavailable,
)
from src.repositories.account_access_notification_repository import (
    AccountAccessNotificationRepository,
    StoredAccess,
)
from src.services.account_rules import AccountAccess
from src.services.clock import Clock

logger = logging.getLogger(__name__)

# How many pending notifications one retry pass sends at most.
RETRY_BATCH = 100


class ServiceTokens(Protocol):
    """What the Notifier needs from the service identity (`ServiceTokenProvider`)."""

    async def get_token(self) -> str: ...

    def forget(self) -> None: ...


class AccountAccessNotifier:
    def __init__(
        self,
        notifications: AccountAccessNotificationRepository,
        users_api: object,
        tokens: ServiceTokens | None,
        clock: Clock,
    ) -> None:
        """`users_api` is the `UsersApiClient` (its `put_account_access`); `tokens` is `None` when the service
        identity is not configured: the computations are still recorded, and stay pending."""
        self._notifications = notifications
        self._users = users_api
        self._tokens = tokens
        self._clock = clock

    async def sync(self, organization_id: UUID, access: AccountAccess) -> bool:
        """Record `access` if it changed and, if it did, send it now; `True` if the users API confirmed it.

        Unchanged values are neither recorded nor sent (what is pending is the job's to retry).
        """
        stored = await self._notifications.record(
            organization_id,
            read_only_from=access.read_only_from,
            blocked_from=access.blocked_from,
            reason=access.reason,
            computed_at=self._clock.now(),
        )
        if stored is None:
            return False
        return await self._deliver(stored)

    async def retry_pending(self, limit: int = RETRY_BATCH) -> int:
        """Send again the notifications that the users API has not confirmed; how many it confirmed now."""
        if self._tokens is None:
            return 0  # without a service identity nothing can be sent (the start-up already warned)
        confirmed = 0
        for stored in await self._notifications.list_pending(limit):
            if await self._deliver(stored):
                confirmed += 1
        return confirmed

    async def _deliver(self, stored: StoredAccess) -> bool:
        if self._tokens is None:
            logger.debug(
                "Account access of organization %s kept pending: no service identity", stored.organization_id
            )
            return False
        try:
            token = await self._tokens.get_token()
            await self._users.put_account_access(  # type: ignore[attr-defined]
                token,
                stored.organization_id,
                read_only_from=stored.read_only_from,
                blocked_from=stored.blocked_from,
                reason=stored.reason,
                computed_at=stored.computed_at,
            )
        except (ServiceIdentityUnavailable, UsersApiUnavailable) as error:
            if isinstance(error, AccountAccessNotAccepted) and error.status_code == 401:
                self._tokens.forget()  # maybe revoked or rotated: the next attempt asks Auth0 again
            # The clients already logged the cause (never a token nor a body).
            logger.warning(
                "Account access of organization %s not confirmed by the users API; it stays pending",
                stored.organization_id,
            )
            await self._notifications.fail(stored.organization_id, stored.computed_at, self._clock.now())
            return False
        await self._notifications.confirm(stored.organization_id, stored.computed_at, self._clock.now())
        return True
