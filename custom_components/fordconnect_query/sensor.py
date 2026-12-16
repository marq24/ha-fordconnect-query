"""All vehicle sensors from the accessible by the API"""
import _threading_local
import logging
from dataclasses import replace
from datetime import datetime
from numbers import Number
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.restore_state import RestoreEntity

from . import FordPassEntity, FordConQDataCoordinator
from .const import DOMAIN
from .const_shared import COORDINATOR_KEY
from .const_tags import SENSORS, ExtSensorEntityDescription, Tag
from .fordpass_handler import MY_UNSUPPORTED

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, config_entry: ConfigEntry, async_add_entities):
    """Add the Entities from the config."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id][COORDINATOR_KEY]
    _LOGGER.debug(f"{coordinator.vli}SENSOR async_setup_entry")
    sensors = []

    for a_entity_description in SENSORS:
        a_entity_description: ExtSensorEntityDescription

        if not coordinator.tag_supported_by_vehicle(a_entity_description.tag):
            _LOGGER.debug(f"{coordinator.vli}SENSOR '{a_entity_description.tag}' not supported for this engine-type/vehicle")
            continue

        # calling the state reading function to check if the sensor should be added (if there is any data)
        if not a_entity_description.tag.state_fn:
            _LOGGER.debug(f"{coordinator.vli}SENSOR '{a_entity_description.tag}' skipping cause no state function defined")
            continue

        value = a_entity_description.tag.state_fn(coordinator.data, None)
        if value is not None and ((isinstance(value, (str, Number)) and str(value) != MY_UNSUPPORTED) or
                                  (isinstance(value, (dict, list)) and len(value) != 0) or
                                  (isinstance(value, datetime) and value) ):
            sensor = FordPassSensor(coordinator, a_entity_description)
            sensors.append(sensor)
        else:
            _LOGGER.debug(f"{coordinator.vli}SENSOR '{a_entity_description.tag}' skipping cause no data available: type: {type(value).__name__} - value:'{value}'")

    async_add_entities(sensors, True)


class FordPassSensor(FordPassEntity, SensorEntity, RestoreEntity):
    _previous_state: Any|None = None

    def __init__(self, coordinator:FordConQDataCoordinator, entity_description:ExtSensorEntityDescription):
        # make sure that we set the device class for battery sensors [see #89]
        if (coordinator.has_ev_soc and entity_description.tag == Tag.SOC) or (not coordinator.supportFuel and entity_description.tag == Tag.FUEL):
            entity_description = replace(
                entity_description,
                device_class=SensorDeviceClass.BATTERY
            )
        self._previous_state = None
        super().__init__(entity_type=Platform.SENSOR, a_tag=entity_description.tag, coordinator=coordinator, description=entity_description)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # restoring the 'a_state_val' for 'TOTAL_INCREASING' and set it as 'self._previous_state'
        # currently this is just the case for the ODOMETER Sensor [the check (with previous data)
        # is happening in the fordpass_handler each tag.state_fn can implement the behavior
        # individually]
        if hasattr(self, "async_get_last_state") and hasattr(self.entity_description, "state_class"):
            if self.entity_description.state_class == SensorStateClass.TOTAL_INCREASING:
                a_state_obj = await self.async_get_last_state()
                if a_state_obj is not None:
                    a_state_val = a_state_obj.state
                    if isinstance(a_state_val, Number) or (isinstance(a_state_val, str) and a_state_val.lower() not in ("unknown", "unavailable", "unsupported", "none")):
                        _LOGGER.debug(f"{self.coordinator.vli}SENSOR '{self._tag}' restoring previous state: {a_state_val}")
                        self._previous_state = float(a_state_val)

    @property
    def extra_state_attributes(self):
        """Return sensor attributes"""
        return self._tag.get_attributes(self.coordinator.data, self.coordinator.units)

    @property
    def native_value(self):
        """Return Native Value"""
        new_state = self._tag.get_state(self.coordinator.data, self._previous_state)
        if new_state is not None and new_state is not MY_UNSUPPORTED:
            self._previous_state = new_state
        return new_state

    @property
    def available(self):
        """Return True if the entity is available."""
        state = super().available
        # the countdown sensor can be always active (does not hurt)
        # if self._tag == Tag.REMOTE_START_COUNTDOWN:
        #     return state and Tag.REMOTE_START_STATUS.get_state(self.coordinator.data) == REMOTE_START_STATE_ACTIVE
        return state