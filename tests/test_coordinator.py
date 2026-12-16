"""Test the coordinator's polling of the Aquanta client."""

from unittest.mock import MagicMock, PropertyMock

from custom_components.aquanta.api import AquantaConnectionError
from custom_components.aquanta.coordinator import AquantaCoordinator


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
