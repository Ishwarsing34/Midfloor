"""Client for the Midfloor backend."""
import asyncio
import logging

import aiohttp

log = logging.getLogger("asha.backend")


class Refused(Exception):
    """The backend understood the request and said no. Retrying will not help."""


class Backend:
    def __init__(self, url: str, token: str, call_id: str) -> None:
        self._base = f"{url.rstrip('/')}/calls/{call_id}"
        self._headers = {"Authorization": f"Bearer {token}"}
        self._http: aiohttp.ClientSession | None = None

    async def post(self, action: str, body: dict | None = None, *, tries: int = 3, wait: float = 5) -> dict:
        """Every action is safe to repeat, so a lost reply is simply sent again."""
        if not self._http:
            self._http = aiohttp.ClientSession(headers=self._headers, timeout=aiohttp.ClientTimeout(total=5))
        for attempt in range(1, tries + 1):
            try:
                async with self._http.post(f"{self._base}/{action}", json=body or {}, timeout=aiohttp.ClientTimeout(total=wait)) as r:
                    if r.status < 400:
                        return await r.json()
                    if r.status < 500:
                        raise Refused(f"{action}: {r.status}")
                    problem: object = r.status
            except (aiohttp.ClientError, TimeoutError) as e:
                problem = type(e).__name__
            log.warning("%s failed (%s), attempt %d of %d", action, problem, attempt, tries)
            if attempt < tries:
                await asyncio.sleep(min(0.3 * 2**attempt, 3))
        raise ConnectionError(action)

    async def aclose(self) -> None:
        if self._http:
            await self._http.close()
