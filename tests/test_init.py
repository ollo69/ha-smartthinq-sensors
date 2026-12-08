"""Test the setup of the SmartThinQ LGE Sensors integration."""

from datetime import timedelta
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_CLIENT_ID, CONF_REGION, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.smartthinq_sensors import SETUP_RETRY_DELAY
from custom_components.smartthinq_sensors.const import (
    CONF_LANGUAGE,
    CONF_USE_API_V2,
    DOMAIN,
)

CONFIG_DATA = {
    CONF_REGION: "US",
    CONF_LANGUAGE: "en-US",
    CONF_USE_API_V2: True,
    CONF_TOKEN: "test-token",
    CONF_CLIENT_ID: "abcde",
}


async def test_setup_retried_when_lg_unreachable(hass: HomeAssistant) -> None:
    """LG not reachable during setup: the entry is reloaded later by itself."""
    entry = MockConfigEntry(domain=DOMAIN, data=CONFIG_DATA)
    entry.add_to_hass(hass)

    with patch(
        "custom_components.smartthinq_sensors.LGEAuthentication.create_client_from_token",
        side_effect=OSError("LG cloud not reachable"),
    ) as create_client:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        # the entry stays loaded (scan_interval number entity), no LG devices
        assert entry.state is ConfigEntryState.LOADED
        assert create_client.call_count == 1

        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=1))
        await hass.async_block_till_done()
        assert create_client.call_count == 1

        async_fire_time_changed(
            hass, dt_util.utcnow() + SETUP_RETRY_DELAY + timedelta(seconds=1)
        )
        await hass.async_block_till_done()
        assert create_client.call_count == 2
        assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
