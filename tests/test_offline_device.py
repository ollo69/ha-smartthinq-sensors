"""Test the availability of devices that lost their connection to ThinQ."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.smartthinq_sensors import LGEDevice
from custom_components.smartthinq_sensors.wideq.core_exceptions import (
    MonitorRefreshError,
)
from custom_components.smartthinq_sensors.wideq.device import Device
from custom_components.smartthinq_sensors.wideq.devices.ac import (
    AirConditionerDevice,
    AirConditionerStatus,
)

OPERATION = "airState.operation"


@pytest.fixture
def api():
    """Return a wrapped air conditioner without a connection to ThinQ."""
    device = AirConditionerDevice.__new__(AirConditionerDevice)
    device._should_poll = False
    device._is_offline = False
    device._temperature_step = None
    device._filter_status = None
    device._status = AirConditionerStatus(device)
    device.update_duct_zones = AsyncMock()
    wrapper = LGEDevice.__new__(LGEDevice)
    wrapper._device = device
    wrapper._hass = None
    wrapper._name = "test"
    wrapper._disc_count = 0
    wrapper._available = True
    wrapper._state = device._status
    return wrapper


async def _update(api, result):
    kwargs = (
        {"side_effect": result}
        if isinstance(result, Exception)
        else {"return_value": result}
    )
    with (
        patch.object(AirConditionerDevice, "_device_poll", AsyncMock(**kwargs)),
        patch.object(AirConditionerStatus, "is_on", False),
    ):
        await api._async_state_update()
    return api.available


async def test_offline_and_back(api):
    """The device is unavailable exactly while ThinQ reports it as offline."""
    assert await _update(api, {"online": True, OPERATION: 1})
    assert not await _update(api, {"online": False, OPERATION: 1})
    assert not await _update(api, {"online": False, OPERATION: 1})
    assert await _update(api, {"online": True, OPERATION: 0})


@pytest.mark.parametrize("extra", [{}, {"online": None}])
async def test_missing_online_value(api, extra):
    """Devices without the value stay available."""
    assert await _update(api, {OPERATION: 1, **extra})


@pytest.mark.parametrize("result", [None, MonitorRefreshError("id", "test")])
async def test_failed_update_keeps_state(api, result):
    """A failed update is no reason to change the availability."""
    assert await _update(api, result)
    assert not await _update(api, {"online": False, OPERATION: 1})
    assert not await _update(api, result)


async def test_thinq1_is_not_affected(api):
    """ThinQ1 devices do not report the value reliably."""
    api._device._should_poll = True
    api._device._current_power = None
    with patch.object(AirConditionerDevice, "is_air_to_water", False):
        assert await _update(api, {"online": False, OPERATION: 1})


def test_other_devices_are_not_affected():
    """Washers and other devices are offline while they are turned off."""
    device = Device.__new__(Device)
    device._device_info = SimpleNamespace(isonline=False)
    assert not device.is_offline
