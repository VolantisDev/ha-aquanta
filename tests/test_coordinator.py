"""Test the coordinator's polling of the Aquanta client."""

from unittest.mock import MagicMock, PropertyMock

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.aquanta.api import AquantaConnectionError
from custom_components.aquanta.coordinator import (
    FAILED_POLL_TOLERANCE,
    AquantaCoordinator,
)


def _client(energy):
    device = MagicMock()
    device.water = {"temperature": 50, "available": 1}
    device.infocenter = {"currentMode": {"type": "setpoint"}, "records": []}
    device.advanced = {"controlEnabled": True}
    type(device).energy = energy
    device.connectivity = {"status": "online"}
    client = MagicMock()
    client.devices.return_value = {1: device}
    client.__getitem__.return_value = device
    return client


async def test_energy_is_polled_sparingly(hass):
    """Energy is fetched once per interval, not on every poll."""
    energy = PropertyMock(return_value={"e_used_yesterday": 625})
    coordinator = AquantaCoordinator(hass, _client(energy), "acct", MagicMock())

    first = coordinator.get_device_data()
    coordinator.get_device_data()

    assert first["devices"][1]["energy"] == {"e_used_yesterday": 625}
    assert energy.call_count == 1


async def test_energy_failure_does_not_fail_update(hass):
    """An energy error keeps the rest of the update."""
    energy = PropertyMock(side_effect=AquantaConnectionError("boom"))
    coordinator = AquantaCoordinator(hass, _client(energy), "acct", MagicMock())

    data = coordinator.get_device_data()

    assert data["devices"][1]["energy"] == {}
    assert data["devices"][1]["water"]["temperature"] == 50
    assert data["devices"][1]["connectivity"] == {"status": "online"}


async def test_single_failed_poll_keeps_last_data(hass):
    """A transient cloud failure keeps the last data instead of going unavailable."""
    client = _client(PropertyMock(return_value={}))
    coordinator = AquantaCoordinator(hass, client, "acct", MagicMock())
    good = await coordinator._async_update_data()
    coordinator.data = good

    device = client[1]
    type(device).water = PropertyMock(side_effect=AquantaConnectionError("timeout"))
    for _ in range(FAILED_POLL_TOLERANCE):
        assert await coordinator._async_update_data() is good

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()


async def test_success_resets_failure_count(hass):
    """A good poll resets the tolerance so later blips are ridden out again."""
    client = _client(PropertyMock(return_value={}))
    coordinator = AquantaCoordinator(hass, client, "acct", MagicMock())
    coordinator.data = await coordinator._async_update_data()

    water = PropertyMock(side_effect=AquantaConnectionError("timeout"))
    type(client[1]).water = water
    for _ in range(FAILED_POLL_TOLERANCE):
        await coordinator._async_update_data()

    type(client[1]).water = PropertyMock(return_value={"temperature": 51})
    coordinator.data = await coordinator._async_update_data()
    type(client[1]).water = water
    assert await coordinator._async_update_data() is coordinator.data


async def test_first_poll_failure_is_not_hidden(hass):
    """With no data yet, a failure surfaces immediately (setup retries)."""
    client = _client(PropertyMock(return_value={}))
    type(client[1]).water = PropertyMock(side_effect=AquantaConnectionError("down"))
    coordinator = AquantaCoordinator(hass, client, "acct", MagicMock())

    with pytest.raises(UpdateFailed):
        await coordinator._async_update_data()
