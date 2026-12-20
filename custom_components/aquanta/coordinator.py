"""DataUpdateCoordinator for aquanta."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)

from .api import AquantaAuthError, AquantaConnectionError
from .const import DOMAIN, LOGGER


# Energy totals only change about once a day, so poll them far less than state.
ENERGY_INTERVAL = timedelta(minutes=30)

# Aquanta's cloud routinely fails or times out on an odd poll. Keep showing the
# last good data through this many consecutive failed polls before marking
# entities unavailable (#31).
FAILED_POLL_TOLERANCE = 3


# https://developers.home-assistant.io/docs/integration_fetching_data#coordinated-single-api-poll-for-data-for-all-entities
class AquantaCoordinator(DataUpdateCoordinator):
    """Defines an Aquanta data update coordinator."""

    def __init__(
        self, hass: HomeAssistant, aquanta, account_id, config_entry: ConfigEntry
    ) -> None:
        """Initialize the coordinator."""
        self.aquanta = aquanta
        self.account_id = account_id
        super().__init__(
            hass=hass,
            logger=LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=60),
        )
        # Set after super().__init__ so it is correct on every HA version.
        self.config_entry = config_entry
        self._energy: dict = {}
        self._energy_fetched: datetime | None = None
        self._failed_polls = 0

    def _refresh_energy(self) -> None:
        """Refresh the energy totals when they are stale.

        Energy is a nice-to-have: a failure keeps the last values instead of
        failing the whole update.
        """
        now = datetime.now()
        if self._energy_fetched and now - self._energy_fetched < ENERGY_INTERVAL:
            return
        for aquanta_id in self.aquanta.devices():
            try:
                self._energy[aquanta_id] = self.aquanta[aquanta_id].energy
            except AquantaConnectionError as err:
                LOGGER.debug("Could not fetch energy for %s: %s", aquanta_id, err)
        self._energy_fetched = now

    @staticmethod
    def _connectivity(device) -> dict:
        """Return connectivity, or {} if it can't be read (never fails the poll)."""
        try:
            return device.connectivity or {}
        except AquantaConnectionError as err:
            LOGGER.debug("Could not fetch connectivity: %s", err)
            return {}

    def get_device_data(self):
        """Get all data from the Aquanta API for each device."""
        data = {"id": self.account_id, "devices": {}}
        self._refresh_energy()

        for aquanta_id in self.aquanta.devices():
            device = self.aquanta[aquanta_id]
            data["devices"][aquanta_id] = {
                "water": device.water,
                "info": device.infocenter,
                "advanced": device.advanced,
                "energy": self._energy.get(aquanta_id) or {},
                "connectivity": self._connectivity(device),
            }

        return data

    async def _async_update_data(self):
        try:
            # Per-request timeouts (10s each) bound the work; an outer asyncio
            # timeout would only cancel the await, leaving the executor thread
            # running and racing the next poll.
            data = await self.hass.async_add_executor_job(self.get_device_data)
        except AquantaAuthError as exception:
            # Token can no longer be refreshed -> trigger the reauth flow.
            raise ConfigEntryAuthFailed(exception) from exception
        except RuntimeError as exception:
            self._failed_polls += 1
            if self.data is not None and self._failed_polls <= FAILED_POLL_TOLERANCE:
                LOGGER.debug(
                    "Aquanta poll failed (%s of %s tolerated), keeping last data: %s",
                    self._failed_polls,
                    FAILED_POLL_TOLERANCE,
                    exception,
                )
                return self.data
            raise UpdateFailed(exception) from exception
        self._failed_polls = 0
        return data
