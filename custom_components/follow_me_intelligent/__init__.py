"""Follow Me Intelligent : Follow Me Midea avec correction automatique (régulateur PI)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .controller import FollowMeController
from .export import async_register_view

PLATFORMS = [Platform.SENSOR, Platform.SWITCH, Platform.BUTTON]

type FollowMeConfigEntry = ConfigEntry[FollowMeController]


async def async_setup_entry(hass: HomeAssistant, entry: FollowMeConfigEntry) -> bool:
    """Configure une tête."""
    async_register_view(hass)
    controller = FollowMeController(hass, entry)
    await controller.async_start()
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FollowMeConfigEntry) -> bool:
    """Décharge une tête."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: FollowMeConfigEntry) -> None:
    """Recharge après un changement d'options."""
    await hass.config_entries.async_reload(entry.entry_id)
