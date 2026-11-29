"""Capteurs : température Follow Me à envoyer et biais."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import FollowMeConfigEntry
from .entity import FollowMeEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: FollowMeConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    controller = entry.runtime_data
    async_add_entities(
        [
            FollowMeSensor(entry, controller, "follow_me"),
            BiasSensor(entry, controller, "biais"),
            JournalSensor(entry, controller, "journal"),
            ComfortTodaySensor(entry, controller, "confort_aujourdhui"),
            ComfortYesterdaySensor(entry, controller, "confort_hier"),
        ]
    )


class FollowMeSensor(FollowMeEntity, SensorEntity):
    """Valeur entière à mettre dans le blueprint Follow Me."""

    _attr_name = None  # prend le nom de l'appareil : sensor.follow_me_intelligent_rdc
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:thermometer-auto"

    @property
    def available(self) -> bool:
        return self.controller.output is not None

    @property
    def native_value(self) -> int | None:
        return self.controller.output

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # Figés au moment de la publication : le capteur ne bouge que quand la valeur change.
        return dict(self.controller.published)


class BiasSensor(FollowMeEntity, SensorEntity):
    """Correction actuelle, en °C (0 = aucune correction)."""

    _attr_name = "Biais"
    _attr_native_unit_of_measurement = "°C"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:tune-variant"

    @property
    def native_value(self) -> float:
        return self.controller.bias

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(self.controller.diag)


class JournalSensor(FollowMeEntity, SensorEntity):
    """Dernière décision, en français (visible dans le journal de bord et l'activité)."""

    _attr_name = "Journal"
    _attr_icon = "mdi:notebook-outline"

    @property
    def native_value(self) -> str | None:
        return self.controller.journal

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"derniers_evenements": list(self.controller.journal_history)}


class ComfortTodaySensor(FollowMeEntity, SensorEntity):
    """% du temps de chauffage d'aujourd'hui passé à ±0,5 °C de la consigne."""

    _attr_name = "Confort aujourd'hui"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:sofa-outline"

    @property
    def native_value(self) -> int | None:
        return self.controller.comfort.summary()["score"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.controller.comfort.summary()
        data.pop("score")
        return data


class ComfortYesterdaySensor(FollowMeEntity, SensorEntity):
    """Score de confort de la veille (une valeur par jour)."""

    _attr_name = "Confort hier"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:sofa"

    @property
    def native_value(self) -> int | None:
        y = self.controller.comfort.yesterday
        return y.get("score") if y else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        y = self.controller.comfort.yesterday
        return {k: v for k, v in y.items() if k != "score"} if y else {}
