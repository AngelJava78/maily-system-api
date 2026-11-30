"""The background job of the account status (spec 015, FR-015, FR-016; research R13).

Two cadences in one asyncio task started by the `lifespan` of the application: every
`retry_interval_seconds` the notifications that the users API has not confirmed are sent again, and every
`recalculation_interval_seconds` every account is recalculated (the first time right after start-up, in
the background: the start-up does not wait for it). A failure of one pass is logged and never stops the
job; stopping the application cancels it. The job only schedules: what each pass does is given to it.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

Pass = Callable[[], Awaitable[object]]


class AccountStatusJob:
    def __init__(
        self,
        *,
        recalculate: Pass,
        retry_pending: Pass,
        recalculation_interval_seconds: float,
        retry_interval_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._recalculate = recalculate
        self._retry_pending = retry_pending
        self._recalculation_interval = recalculation_interval_seconds
        self._retry_interval = retry_interval_seconds
        self._sleep = sleep
        self._monotonic = monotonic
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start the job in the background (it does not wait for the first pass)."""
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="account-status-job")

    async def stop(self) -> None:
        """Cancel the job and wait for it to end."""
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def run(self) -> None:
        """Run the two passes forever, each on its own cadence."""
        next_recalculation = self._monotonic()
        next_retry = next_recalculation + self._retry_interval
        while True:
            now = self._monotonic()
            if now >= next_recalculation:
                await self._safely("recalculation", self._recalculate)
                next_recalculation = self._monotonic() + self._recalculation_interval
            if now >= next_retry:
                await self._safely("retry of the notifications", self._retry_pending)
                next_retry = self._monotonic() + self._retry_interval
            await self._sleep(max(0.0, min(next_recalculation, next_retry) - self._monotonic()))

    @staticmethod
    async def _safely(name: str, work: Pass) -> None:
        try:
            await work()
        except asyncio.CancelledError:
            raise
        except Exception:
            # The job outlives any failure; the trace goes to the log, never a token.
            logger.exception("The %s of the account status failed; it is tried again later", name)
