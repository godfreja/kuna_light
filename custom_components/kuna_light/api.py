"""Minimal async client for Kuna's (undocumented) cloud API.

Endpoints are the same three the homebridge-kunalight plugin uses:
  POST  /account/auth/                 {"email", "password"} -> {"token"}
  GET   /cameras/<SERIAL>/?live=1      -> camera JSON incl. "bulb_on"
  PATCH /cameras/<SERIAL>/?live=1      {"bulb_on": bool} -> camera JSON
Auth header is "Authorization: Token <token>".
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from .const import API_BASE

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=20)


class KunaError(Exception):
    """Base error."""


class KunaAuthError(KunaError):
    """Bad credentials."""


class KunaConnectionError(KunaError):
    """Network or server problem."""


class KunaRateLimitError(KunaConnectionError):
    """Kuna said slow down (HTTP 429)."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after(resp: aiohttp.ClientResponse) -> float | None:
    value = resp.headers.get("Retry-After")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


class KunaClient:
    """Talks to server.kunasystems.com for one account."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        base_url: str = API_BASE,
    ) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._base = base_url.rstrip("/")
        self._token: str | None = None
        self._lock = asyncio.Lock()

    async def async_login(self) -> None:
        """Get a fresh auth token."""
        try:
            async with self._session.post(
                f"{self._base}/account/auth/",
                json={"email": self._email, "password": self._password},
                timeout=TIMEOUT,
            ) as resp:
                if resp.status == 429:
                    raise KunaRateLimitError("Login rate limited", _retry_after(resp))
                if resp.status in (400, 401, 403):
                    raise KunaAuthError(f"Login rejected (HTTP {resp.status})")
                if resp.status != 200:
                    raise KunaConnectionError(f"Login failed (HTTP {resp.status})")
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise KunaConnectionError(str(err)) from err

        token = body.get("token") if isinstance(body, dict) else None
        if not token:
            raise KunaAuthError("Login response had no token")
        self._token = token

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Make an authenticated request, re-logging in once on 401."""
        async with self._lock:
            if self._token is None:
                await self.async_login()

            for attempt in (1, 2):
                try:
                    async with self._session.request(
                        method,
                        f"{self._base}{path}",
                        json=payload,
                        headers={"Authorization": f"Token {self._token}"},
                        timeout=TIMEOUT,
                    ) as resp:
                        if resp.status == 401 and attempt == 1:
                            _LOGGER.debug("Kuna token expired, logging in again")
                            await self.async_login()
                            continue
                        if resp.status == 401:
                            raise KunaAuthError("Unauthorized after re-login")
                        if resp.status == 429:
                            raise KunaRateLimitError(
                                f"{method} {path} rate limited", _retry_after(resp)
                            )
                        if resp.status != 200:
                            text = await resp.text()
                            raise KunaConnectionError(
                                f"{method} {path} -> HTTP {resp.status}: {text[:200]}"
                            )
                        return await resp.json(content_type=None)
                except (aiohttp.ClientError, asyncio.TimeoutError) as err:
                    raise KunaConnectionError(str(err)) from err

        raise KunaConnectionError("unreachable")  # pragma: no cover

    async def async_get_camera(self, serial: str) -> dict[str, Any]:
        """Read one camera. ?live=1 is what the plugin used for fresh state."""
        return await self._request("GET", f"/cameras/{serial.upper()}/?live=1")

    async def async_set_bulb(self, serial: str, on: bool) -> dict[str, Any]:
        """Turn the bulb on or off; returns the updated camera JSON."""
        return await self._request(
            "PATCH", f"/cameras/{serial.upper()}/?live=1", {"bulb_on": on}
        )
