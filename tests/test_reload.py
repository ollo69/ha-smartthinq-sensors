"""Test the reload of the entry after a credential error while polling."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_REGION, CONF_TOKEN

from custom_components.smartthinq_sensors import LGEDevice
from custom_components.smartthinq_sensors.const import (
    CONF_LANGUAGE,
    CONF_USE_API_V2,
    DOMAIN,
)
from custom_components.smartthinq_sensors.wideq import DeviceType
from custom_components.smartthinq_sensors.wideq.core_exceptions import (
    InvalidCredentialError,
)

MODULE = "custom_components.smartthinq_sensors"


async def test_every_credential_error_reloads_the_entry(hass) -> None:
    """The entry is set up again after each credential error."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_REGION: "US",
            CONF_LANGUAGE: "en-US",
            CONF_USE_API_V2: True,
            CONF_TOKEN: "test-token",
        },
    )
    entry.add_to_hass(hass)
    client = AsyncMock()
    client.has_devices = True
    create = AsyncMock(return_value=client)
    device = LGEDevice(
        SimpleNamespace(
            name="Test",
            unique_id="test",
            device_info=SimpleNamespace(
                type=DeviceType.WATER_HEATER,
                macaddress=None,
                firmware=None,
                model_name="test",
            ),
            poll=AsyncMock(side_effect=InvalidCredentialError("rejected")),
        ),
        hass,
    )

    with (
        patch(f"{MODULE}.LGEAuthentication.create_client_from_token", create),
        patch(f"{MODULE}.lge_devices_setup", AsyncMock(return_value=({}, {}, {}))),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert create.await_count == 1

        for expected_setups in (2, 3):
            await device._async_state_update()
            await hass.async_block_till_done()
            assert create.await_count == expected_setups
            assert entry.state is ConfigEntryState.LOADED

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
