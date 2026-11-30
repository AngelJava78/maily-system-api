"""One periodic recalculation of the status of every account (spec 015, FR-016; research R11 to R13).

Nobody has to consult an organization for the rule to apply to it: a cycle (1) lists the organizations of
the clinics API with this service's own identity and creates the record of the ones that do not have one
yet (FR-007 of spec 010), and (2) for every organization with a period, reconciles its pending charges
with the payments API, computes the status of its account and tells the users API what changed. No
person's token is involved. A failure is isolated: the clinics API down skips (1) but not (2), and one
organization that fails does not stop the others. Nothing here raises to the caller (the job).
"""

import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from uuid import UUID

from src.integrations.clinics_api import ClinicsApiClient
from src.integrations.errors import (
    ClinicsApiUnavailable,
    OrganizationNotFound,
    ServiceIdentityUnavailable,
)
from src.services.account_access_notifier import ServiceTokens
from src.services.subscription_period_service import SubscriptionPeriodService

logger = logging.getLogger(__name__)

# How many periods are read at a time when walking all of them.
PAGE_SIZE = 100

PeriodServices = Callable[[], AbstractAsyncContextManager[SubscriptionPeriodService]]


@dataclass(frozen=True, slots=True)
class RecalculationSummary:
    """What one cycle did (for the log and the tests)."""

    listed: int
    created: int
    refreshed: int
    failed: int


class AccountStatusRecalculation:
    def __init__(
        self,
        *,
        period_services: PeriodServices,
        clinics_api: ClinicsApiClient,
        tokens: ServiceTokens | None,
        page_size: int = PAGE_SIZE,
    ) -> None:
        """`period_services` opens a `SubscriptionPeriodService` with a session of its own (one per unit of
        work); `tokens` is `None` without a service identity (then the clinics API is not listed)."""
        self._services = period_services
        self._clinics = clinics_api
        self._tokens = tokens
        self._page_size = page_size

    async def run_once(self) -> RecalculationSummary:
        listed, created = await self._create_missing_periods()
        refreshed, failed = await self._refresh_every_period()
        summary = RecalculationSummary(listed, created, refreshed, failed)
        logger.info(
            "Account status recalculated: %s organizations listed, %s periods created, %s refreshed, %s failed",
            summary.listed,
            summary.created,
            summary.refreshed,
            summary.failed,
        )
        return summary

    async def _create_missing_periods(self) -> tuple[int, int]:
        """Create the period of every organization of the clinics API that has none (FR-016)."""
        if self._tokens is None:
            logger.warning("The recalculation cannot list the organizations: no service identity")
            return 0, 0
        try:
            token = await self._tokens.get_token()
            identifiers = await self._clinics.list_organization_ids(token)
        except (ServiceIdentityUnavailable, ClinicsApiUnavailable):
            logger.warning("The recalculation could not list the organizations of the clinics API")
            return 0, 0
        created = 0
        for organization_id in identifiers:
            try:
                if await self._create_period(organization_id):
                    created += 1
            except Exception:
                logger.exception("The period of organization %s could not be created", organization_id)
        return len(identifiers), created

    async def _create_period(self, organization_id: UUID) -> bool:
        async with self._services() as service:
            if await service.has_period(organization_id):
                return False
            try:
                token = await self._tokens.get_token()  # type: ignore[union-attr]
                organization = await self._clinics.get_organization(token, organization_id)
            except (ServiceIdentityUnavailable, ClinicsApiUnavailable, OrganizationNotFound):
                logger.warning("Organization %s could not be read from the clinics API", organization_id)
                return False
            return await service.ensure_period_as_service(organization)

    async def _refresh_every_period(self) -> tuple[int, int]:
        """Recompute and tell the account of every organization that has a period."""
        refreshed = failed = 0
        after: UUID | None = None
        while True:
            async with self._services() as service:
                identifiers = await service.list_organization_ids(after=after, limit=self._page_size)
            if not identifiers:
                return refreshed, failed
            for organization_id in identifiers:
                try:
                    async with self._services() as service:
                        await service.refresh_as_service(organization_id)
                    refreshed += 1
                except Exception:
                    failed += 1
                    logger.exception("The account of organization %s could not be recalculated", organization_id)
            after = identifiers[-1]
