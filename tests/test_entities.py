"""Test the entities the integration creates from coordinator data."""

import copy
from unittest.mock import AsyncMock, patch

from homeassistant.const import STATE_UNKNOWN
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aquanta.const import DOMAIN

from .conftest import SAMPLE_DATA
from .const import MOCK_CONFIG


async def _setup(hass, data):
    """Set up the integration with the given coordinator payload."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_CONFIG, entry_id="test")
    entry.add_to_hass(hass)
    with (
        patch("custom_components.aquanta.Aquanta"),
        patch(
            "custom_components.aquanta.coordinator.AquantaCoordinator._async_update_data",
            new=AsyncMock(return_value=data),
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def test_water_heater_state(hass, caplog):
    """The water heater reports temperatures and mode without deprecation noise."""
    data = copy.deepcopy(SAMPLE_DATA)
    data["devices"][1]["advanced"]["thermostatEnabled"] = True
    await _setup(hass, data)

    state = hass.states.get("water_heater.aquanta_water_heater")
    assert state is not None
    assert state.state == "thermostat"
    assert state.attributes["current_temperature"] == 45
    assert state.attributes["temperature"] == 49
    assert state.attributes["min_temp"] == 10
    assert state.attributes["max_temp"] == 110
    assert "deprecated" not in caplog.text


async def test_sensor_states(hass):
    """Sensors read the coordinator payload."""
    await _setup(hass, copy.deepcopy(SAMPLE_DATA))

    assert hass.states.get("sensor.aquanta_temperature").state == "45.0"
    assert hass.states.get("sensor.aquanta_hot_water_available").state == "100.0"
    assert hass.states.get("sensor.aquanta_mode").state == "off"


async def test_sensor_handles_missing_and_new_values(hass):
    """A missing reading or an unknown mode must not raise (issues #128, #170)."""
    data = copy.deepcopy(SAMPLE_DATA)
    data["devices"][1]["water"]["available"] = None
    data["devices"][1]["info"]["currentMode"]["type"] = "inactive"
    await _setup(hass, data)

    assert hass.states.get("sensor.aquanta_hot_water_available").state == STATE_UNKNOWN
    assert hass.states.get("sensor.aquanta_mode").state == "inactive"
