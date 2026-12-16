"""Test the entities the integration creates from coordinator data."""

import copy
from unittest.mock import AsyncMock, patch

from homeassistant.const import STATE_UNKNOWN
from homeassistant.exceptions import ServiceValidationError
import pytest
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


async def test_schedule_away_with_duration(hass):
    """schedule_away sends a UTC window built from start + duration."""
    with (
        patch("custom_components.aquanta.Aquanta") as client,
        patch(
            "custom_components.aquanta.coordinator.AquantaCoordinator._async_update_data",
            new=AsyncMock(return_value=copy.deepcopy(SAMPLE_DATA)),
        ),
    ):
        entry = MockConfigEntry(domain=DOMAIN, data=MOCK_CONFIG, entry_id="test")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        await hass.services.async_call(
            DOMAIN,
            "schedule_away",
            {
                "entity_id": "water_heater.aquanta_water_heater",
                "start": "2099-01-01T13:00:00+00:00",
                "duration": {"hours": 4},
            },
            blocking=True,
        )

    device = client.return_value.__getitem__.return_value
    device.set_away.assert_called_once_with(
        "2099-01-01T13:00:00.000Z", "2099-01-01T17:00:00.000Z"
    )


async def test_schedule_requires_end_or_duration(hass):
    """A schedule with neither an end nor a duration is rejected."""
    await _setup(hass, copy.deepcopy(SAMPLE_DATA))
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "schedule_boost",
            {"entity_id": "water_heater.aquanta_water_heater"},
            blocking=True,
        )


async def test_schedule_rejects_past_window(hass):
    """A window that already ended is rejected."""
    await _setup(hass, copy.deepcopy(SAMPLE_DATA))
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "schedule_boost",
            {
                "entity_id": "water_heater.aquanta_water_heater",
                "start": "2000-01-01T00:00:00+00:00",
                "end": "2000-01-01T01:00:00+00:00",
            },
            blocking=True,
        )


async def test_energy_sensors(hass):
    """Energy totals are reported in kWh, converted from the API's Wh."""
    data = copy.deepcopy(SAMPLE_DATA)
    data["devices"][1]["energy"] = {
        "e_used_yesterday": 625,
        "e_used_weekly": 17945,
        "e_used_monthly": 141362,
    }
    await _setup(hass, data)

    yesterday = hass.states.get("sensor.aquanta_energy_used_yesterday")
    assert yesterday.state == "0.625"
    assert yesterday.attributes["unit_of_measurement"] == "kWh"
    assert yesterday.attributes["state_class"] == "total"
    assert "last_reset" in yesterday.attributes
    assert hass.states.get("sensor.aquanta_energy_used_last_week").state == "17.945"
    assert hass.states.get("sensor.aquanta_energy_used_last_month").state == "141.362"


async def test_energy_missing(hass):
    """No energy payload leaves the sensors unknown instead of failing."""
    await _setup(hass, copy.deepcopy(SAMPLE_DATA))
    assert (
        hass.states.get("sensor.aquanta_energy_used_yesterday").state == STATE_UNKNOWN
    )


async def test_online_sensor(hass):
    """The Online sensor follows the cloud connectivity status."""
    data = copy.deepcopy(SAMPLE_DATA)
    data["devices"][1]["connectivity"] = {"status": "offline", "since": "x"}
    await _setup(hass, data)
    state = hass.states.get("binary_sensor.aquanta_online")
    assert state.state == "off"
    assert state.attributes["device_class"] == "connectivity"
