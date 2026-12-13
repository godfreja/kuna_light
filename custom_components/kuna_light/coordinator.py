"""Polling coordinator for one Kuna light, with capped exponential backoff."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import KunaAuthError, KunaClient, KunaError, KunaRateLimitError
from .const import BACKOFF_CAP, CONF_POLL_MINUTES, DEFAULT_POLL_MINUTES, DOMAIN

_LOGGER = logging.getLogger(__name__)


class KunaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches the camera JSON for one serial."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: KunaClient, serial: str
    ) -> None:
        self.base_interval = timedelta(
            minutes=entry.options.get(CONF_POLL_MINUTES, DEFAULT_POLL_MINUTES)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_{serial}",
            update_interval=self.base_interval,
        )
        self.client = client
        self.serial = serial

    def _back_off(self, retry_after: float | None = None) -> timedelta:
        """Double the poll interval (or honor Retry-After), never past the cap."""
        cap = max(BACKOFF_CAP, self.base_interval)
        current = self.update_interval or self.base_interval
        nxt = current * 2
        if retry_after:
            nxt = max(nxt, timedelta(seconds=retry_after))
        nxt = min(nxt, cap)
        self.update_interval = nxt
        return nxt

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.async_get_camera(self.serial)
        except KunaRateLimitError as err:
            nxt = self._back_off(err.retry_after)
            raise UpdateFailed(f"Kuna rate limited; next poll in {nxt}") from err
        except KunaAuthError as err:
            nxt = self._back_off()
            raise UpdateFailed(f"Kuna login failed ({err}); next poll in {nxt}") from err
        except KunaError as err:
            nxt = self._back_off()
            raise UpdateFailed(f"Kuna API error ({err}); next poll in {nxt}") from err

        if self.update_interval != self.base_interval:
            _LOGGER.info("Kuna poll recovered; back to every %s", self.base_interval)
            self.update_interval = self.base_interval
        return data
