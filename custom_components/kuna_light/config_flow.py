"""Config flow: email + password + the light's serial number; options: poll rate."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import KunaAuthError, KunaClient, KunaError
from .const import (
    CONF_POLL_MINUTES,
    CONF_SERIAL,
    DEFAULT_POLL_MINUTES,
    DOMAIN,
    MAX_POLL_MINUTES,
    MIN_POLL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Required(CONF_SERIAL): str,
    }
)


class KunaLightConfigFlow(ConfigFlow, domain=DOMAIN):
    """One config entry per Kuna light."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KunaOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            serial = user_input[CONF_SERIAL].strip().upper()
            await self.async_set_unique_id(serial)
            self._abort_if_unique_id_configured()

            client = KunaClient(
                async_get_clientsession(self.hass),
                user_input[CONF_EMAIL].strip(),
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                camera = await client.async_get_camera(serial)
            except KunaAuthError:
                errors["base"] = "invalid_auth"
            except KunaError as err:
                _LOGGER.warning("Kuna setup failed: %s", err)
                errors["base"] = "cannot_connect"
            else:
                if "bulb_on" not in camera:
                    errors["base"] = "no_bulb"
                else:
                    return self.async_create_entry(
                        title=camera.get("name") or f"Kuna {serial}",
                        data={
                            CONF_EMAIL: user_input[CONF_EMAIL].strip(),
                            CONF_PASSWORD: user_input[CONF_PASSWORD],
                            CONF_SERIAL: serial,
                        },
                    )

        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)


class KunaOptionsFlow(OptionsFlow):
    """Set how often HA polls Kuna for the bulb state."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(CONF_POLL_MINUTES, DEFAULT_POLL_MINUTES)
        schema = vol.Schema(
            {
                vol.Required(CONF_POLL_MINUTES, default=current): vol.All(
                    vol.Coerce(int), vol.Range(min=MIN_POLL_MINUTES, max=MAX_POLL_MINUTES)
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
