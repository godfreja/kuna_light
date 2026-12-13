"""Kuna Light: control the bulb on a Kuna / Maximus security light."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import KunaClient
from .const import CONF_SERIAL
from .coordinator import KunaCoordinator

PLATFORMS = [Platform.LIGHT]

type KunaConfigEntry = ConfigEntry[KunaCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: KunaConfigEntry) -> bool:
    client = KunaClient(
        async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
    )
    coordinator = KunaCoordinator(hass, entry, client, entry.data[CONF_SERIAL])
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: KunaConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: KunaConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
