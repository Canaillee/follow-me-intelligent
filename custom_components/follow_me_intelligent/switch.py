"""Interrupteur : correction active ou non."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import FollowMeConfigEntry
from .entity import FollowMeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: FollowMeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([CorrectionSwitch(entry, entry.runtime_data, "correction")])


class CorrectionSwitch(FollowMeEntity, SwitchEntity):
    """Éteint : envoie la vraie température arrondie, sans biais ni apprentissage."""

    _attr_name = "Correction active"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:brain"

    @property
    def is_on(self) -> bool:
        return self.controller.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.controller.async_set_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.controller.async_set_enabled(False)
