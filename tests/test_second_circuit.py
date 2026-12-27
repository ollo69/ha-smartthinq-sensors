"""Test the second heating circuit of air to water heat pumps."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.smartthinq_sensors.wideq import AirConditionerFeatures
from custom_components.smartthinq_sensors.wideq.devices.ac import (
    AirConditionerDevice,
    AirConditionerStatus,
)

INSTALLED = "airState.2ndCircuit.onOff"
OPERATION = "airState.2nd.operation"
ENUM = {"0": "@OFF", "1": "@ON"}


def _device(is_awhp=True):
    """Return a mocked ThinQ2 device using the enums of a real model."""
    device = MagicMock()
    device.is_air_to_water = is_awhp
    device.model_info.is_info_v2 = True
    device.model_info.enum_name.side_effect = lambda key, value: ENUM.get(value)
    device.model_info.enum_value.side_effect = lambda key, name: {
        v: k for k, v in ENUM.items()
    }.get(name)
    return device


@pytest.mark.parametrize(
    ("data", "is_awhp", "expected"),
    [
        ({INSTALLED: 1.0, OPERATION: 1.0}, True, True),
        ({INSTALLED: 1.0, OPERATION: 0.0}, True, False),
        ({INSTALLED: 0.0, OPERATION: 0.0}, True, None),
        ({INSTALLED: 1.0}, True, None),
        ({OPERATION: 1.0}, True, None),
        ({}, True, None),
        ({INSTALLED: 1.0, OPERATION: 1.0}, False, None),
    ],
)
def test_second_circuit_status(data, is_awhp, expected):
    """The feature is only exposed when a second circuit is installed."""
    status = AirConditionerStatus(_device(is_awhp), data)

    assert status.second_circuit is expected
    exposed = AirConditionerFeatures.SECOND_CIRCUIT in status._device_features
    assert exposed is (expected is not None)


@pytest.mark.parametrize(("value", "expected"), [(True, "1"), (False, "0")])
async def test_set_second_circuit(value, expected):
    """Turning the circuit on or off writes its power state."""
    device = _device()
    device._get_cmd_keys = lambda keys: [keys[0][1], keys[1], keys[2][1]]
    device.set = AsyncMock()

    await AirConditionerDevice.set_second_circuit(device, value)

    device.set.assert_awaited_once_with(
        "basicCtrl", "Set", key=OPERATION, value=expected
    )


async def test_set_second_circuit_not_supported():
    """Devices that are not heat pumps reject the command."""
    with pytest.raises(ValueError):
        await AirConditionerDevice.set_second_circuit(_device(False), True)
