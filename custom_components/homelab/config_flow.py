"""Adding a machine: address, port and token."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_TOKEN
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import MelderAuthError, MelderError, async_get_status
from .const import CONF_LOCAL, DEFAULT_PORT, DOMAIN
from .local import NAME, async_create_sampler

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_TOKEN = vol.Schema({vol.Required(CONF_TOKEN): _PASSWORD})
_ADDRESS = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
        vol.Required(CONF_TOKEN): _PASSWORD,
    }
)


class HomelabConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handles setup, a new address and a new token."""

    async def _async_try(
        self, data: Mapping[str, Any]
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        try:
            status = await async_get_status(
                async_get_clientsession(self.hass), data[CONF_HOST], data[CONF_PORT], data[CONF_TOKEN]
            )
        except MelderAuthError:
            return None, {"base": "invalid_auth"}
        except MelderError:
            return None, {"base": "cannot_connect"}
        await self.async_set_unique_id(status["id"])
        return status, {}

    @staticmethod
    def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
        """Copied text often brings spaces or a line break along."""
        return {key: value.strip() if isinstance(value, str) else value for key, value in user_input.items()}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if any(entry.data.get(CONF_LOCAL) for entry in self._async_current_entries()):
            return await self.async_step_machine()
        return self.async_show_menu(step_id="user", menu_options=["machine", "local"])

    async def async_step_local(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The machine Home Assistant runs on."""
        sampler = await async_create_sampler(self.hass)
        await self.async_set_unique_id(sampler.uid)
        self._abort_if_unique_id_configured()
        system = (await self.hass.async_add_executor_job(sampler.sample))["system"]
        if system["memory"] is None:
            return self.async_abort(reason="not_supported")
        return self.async_create_entry(title=NAME, data={CONF_LOCAL: True})

    async def async_step_machine(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Another machine, over its Melder."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = self._clean(user_input)
            status, errors = await self._async_try(user_input)
            if status:
                self._abort_if_unique_id_configured(updates=user_input)
                return self.async_create_entry(title=status["name"], data=user_input)
        return self.async_show_form(
            step_id="machine",
            data_schema=self.add_suggested_values_to_schema(_ADDRESS, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        if entry.data.get(CONF_LOCAL):
            return self.async_abort(reason="nothing_to_change")
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = self._clean(user_input)
            status, errors = await self._async_try(user_input)
            if status:
                self._abort_if_unique_id_mismatch(reason="other_machine")
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        shown = user_input or {CONF_HOST: entry.data[CONF_HOST], CONF_PORT: entry.data[CONF_PORT]}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(_ADDRESS, shown),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = self._clean(user_input)
            status, errors = await self._async_try({**entry.data, **user_input})
            if status:
                self._abort_if_unique_id_mismatch(reason="other_machine")
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_TOKEN,
            errors=errors,
            description_placeholders={"name": entry.title},
        )
