"""Bouton : remettre le biais à zéro."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import FollowMeConfigEntry
from .entity import FollowMeEntity
from .export import async_export


async def async_setup_entry(
    hass: HomeAssistant, entry: FollowMeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities(
        [ResetButton(entry, entry.runtime_data, "reset"), ExportButton(entry, entry.runtime_data, "export")]
    )


class ResetButton(FollowMeEntity, ButtonEntity):
    """Oublie tout ce qui a été appris."""

    _attr_name = "Remettre le biais à zéro"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:restore"

    async def async_press(self) -> None:
        self.controller.async_reset()


class ExportButton(FollowMeEntity, ButtonEntity):
    """Prépare un zip des données et envoie un lien de téléchargement en notification."""

    _attr_name = "Télécharger les données"
    _attr_icon = "mdi:download"

    async def async_press(self) -> None:
        await async_export(self.hass)
