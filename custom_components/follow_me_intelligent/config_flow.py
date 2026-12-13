"""Configuration par l'interface."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_DATALOG,
    CONF_EXTRA,
    CONF_PUSH_HOLD,
    CONF_STOP_DELAY,
    CONF_STOP_MARGIN,
    CONF_STOP_RISING,
    DEFAULT_STOP_RISING,
    DEFAULT_DATALOG,
    DEFAULT_PUSH_HOLD,
    DEFAULT_STOP_DELAY,
    DEFAULT_STOP_MARGIN,
    CONF_ACC_MAX,
    CONF_BIAS_MAX,
    CONF_CLIMATE,
    CONF_EXT_REF,
    CONF_KEXT,
    CONF_KI,
    CONF_KP,
    CONF_OUTDOOR,
    CONF_PERIOD,
    CONF_PROFILE,
    CONF_RISE_RATE,
    CONF_TEMP_SENSOR,
    DEFAULT_EXT_REF,
    DEFAULT_PERIOD,
    DEFAULT_PROFILE,
    DEFAULT_RISE_RATE,
    DOMAIN,
    PROFILE_OPTIONS,
    PROFILES,
)

PROFILE_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=PROFILE_OPTIONS, translation_key="profile", mode=SelectSelectorMode.DROPDOWN
    )
)
OUTDOOR_SELECTOR = EntitySelector(EntitySelectorConfig(domain=["sensor", "weather"]))


def _num(minimum: float, maximum: float, step: float, unit: str | None = None) -> NumberSelector:
    config: dict[str, Any] = {"min": minimum, "max": maximum, "step": step, "mode": NumberSelectorMode.BOX}
    if unit:
        config["unit_of_measurement"] = unit
    return NumberSelector(NumberSelectorConfig(**config))


class FollowMeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout d'une tête."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_CLIMATE])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=f"Follow Me intelligent {user_input[CONF_NAME]}",
                data={
                    CONF_TEMP_SENSOR: user_input[CONF_TEMP_SENSOR],
                    CONF_CLIMATE: user_input[CONF_CLIMATE],
                },
                options={
                    CONF_OUTDOOR: user_input.get(CONF_OUTDOOR),
                    CONF_PROFILE: user_input[CONF_PROFILE],
                    CONF_PERIOD: DEFAULT_PERIOD,
                    CONF_EXT_REF: DEFAULT_EXT_REF,
                    CONF_RISE_RATE: DEFAULT_RISE_RATE,
                },
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_NAME, default="RDC"): str,
                vol.Required(CONF_TEMP_SENSOR): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
                vol.Required(CONF_CLIMATE): EntitySelector(EntitySelectorConfig(domain="climate")),
                vol.Optional(CONF_OUTDOOR): OUTDOOR_SELECTOR,
                vol.Required(CONF_PROFILE, default=DEFAULT_PROFILE): PROFILE_SELECTOR,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return FollowMeOptionsFlow()


class FollowMeOptionsFlow(OptionsFlow):
    """Réglages d'une tête."""

    def __init__(self) -> None:
        self._opts: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._opts = {**self.config_entry.options, **user_input}
            self._opts[CONF_OUTDOOR] = user_input.get(CONF_OUTDOOR)
            self._opts[CONF_PERIOD] = int(user_input[CONF_PERIOD])
            self._opts[CONF_EXTRA] = list(user_input.get(CONF_EXTRA) or [])
            for key in (CONF_STOP_DELAY, CONF_PUSH_HOLD):
                self._opts[key] = int(user_input[key])
            if user_input[CONF_PROFILE] == "expert":
                return await self.async_step_expert()
            return self.async_create_entry(data=self._opts)

        o = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_OUTDOOR, description={"suggested_value": o.get(CONF_OUTDOOR)}
                ): OUTDOOR_SELECTOR,
                vol.Required(CONF_PROFILE, default=o.get(CONF_PROFILE, DEFAULT_PROFILE)): PROFILE_SELECTOR,
                vol.Required(CONF_PERIOD, default=o.get(CONF_PERIOD, DEFAULT_PERIOD)): _num(1, 30, 1, "min"),
                vol.Required(CONF_EXT_REF, default=o.get(CONF_EXT_REF, DEFAULT_EXT_REF)): _num(-15, 15, 0.5, "°C"),
                vol.Required(CONF_RISE_RATE, default=o.get(CONF_RISE_RATE, DEFAULT_RISE_RATE)): _num(0.1, 3, 0.1, "°C/h"),
                vol.Required(CONF_STOP_MARGIN, default=o.get(CONF_STOP_MARGIN, DEFAULT_STOP_MARGIN)): _num(0.5, 3, 0.1, "°C"),
                vol.Required(CONF_STOP_DELAY, default=o.get(CONF_STOP_DELAY, DEFAULT_STOP_DELAY)): _num(0, 120, 5, "min"),
                vol.Required(
                    CONF_STOP_RISING, default=o.get(CONF_STOP_RISING, DEFAULT_STOP_RISING)
                ): BooleanSelector(),
                vol.Required(CONF_PUSH_HOLD, default=o.get(CONF_PUSH_HOLD, DEFAULT_PUSH_HOLD)): _num(0, 120, 5, "min"),
                vol.Optional(
                    CONF_EXTRA, description={"suggested_value": o.get(CONF_EXTRA, [])}
                ): EntitySelector(EntitySelectorConfig(multiple=True)),
                vol.Required(CONF_DATALOG, default=o.get(CONF_DATALOG, DEFAULT_DATALOG)): BooleanSelector(),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    async def async_step_expert(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._opts.update(user_input)
            return self.async_create_entry(data=self._opts)

        base = PROFILES[DEFAULT_PROFILE]
        o = self._opts
        schema = vol.Schema(
            {
                vol.Required(CONF_KP, default=o.get(CONF_KP, base[CONF_KP])): _num(0, 3, 0.05),
                vol.Required(CONF_KI, default=o.get(CONF_KI, base[CONF_KI])): _num(0, 3, 0.05),
                vol.Required(CONF_KEXT, default=o.get(CONF_KEXT, base[CONF_KEXT])): _num(0, 0.3, 0.01),
                vol.Required(CONF_BIAS_MAX, default=o.get(CONF_BIAS_MAX, base[CONF_BIAS_MAX])): _num(0, 5, 0.1, "°C"),
                vol.Required(CONF_ACC_MAX, default=o.get(CONF_ACC_MAX, base[CONF_ACC_MAX])): _num(0, 20, 0.5, "°C·h"),
            }
        )
        return self.async_show_form(step_id="expert", data_schema=schema)
