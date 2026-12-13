"""Light entity for the Kuna bulb."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import KunaConfigEntry
from .api import KunaError
from .const import CONFIRM_DELAY, DOMAIN
from .coordinator import KunaCoordinator


async def async_setup_entry(
    hass: HomeAssistant, entry: KunaConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([KunaLight(entry.runtime_data)])


class KunaLight(CoordinatorEntity[KunaCoordinator], LightEntity):
    """The bulb in a Kuna fixture."""

    _attr_has_entity_name = True
    _attr_name = None  # entity takes the device name
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(self, coordinator: KunaCoordinator) -> None:
        super().__init__(coordinator)
        serial = coordinator.serial
        data = coordinator.data or {}
        self._attr_unique_id = f"{serial}_light"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=data.get("name") or f"Kuna {serial}",
            manufacturer="Kuna",
            serial_number=serial,
            sw_version=str(data["firmware_version"]) if data.get("firmware_version") else None,
        )

    # State is only refreshed every 15 minutes, so show separate on/off
    # buttons instead of a toggle that may reflect stale state.
    _attr_assumed_state = True

    @property
    def available(self) -> bool:
        # Stay controllable even while polls are failing or backed off;
        # HA skips service calls to unavailable entities.
        return True

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data or {}
        value = data.get("bulb_on")
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        try:
            result = await self.coordinator.client.async_set_bulb(self.coordinator.serial, on)
        except KunaError as err:
            raise HomeAssistantError(f"Kuna didn't accept the command: {err}") from err

        # Use the PATCH response right away, falling back to the requested state.
        data = dict(self.coordinator.data or {})
        if isinstance(result, dict):
            data.update(result)
        if not isinstance(result, dict) or "bulb_on" not in result:
            data["bulb_on"] = on
        self.coordinator.async_set_updated_data(data)

        # Then double-check with a fresh read a few seconds later.
        async def _confirm(_now) -> None:
            await self.coordinator.async_request_refresh()

        async_call_later(self.hass, CONFIRM_DELAY, _confirm)
