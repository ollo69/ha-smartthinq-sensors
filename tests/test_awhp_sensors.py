"""Test the additional sensors of air to water heat pumps."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from custom_components.smartthinq_sensors.wideq import AirConditionerFeatures as Feat
from custom_components.smartthinq_sensors.wideq.devices import ac

HEAT = "airState.calorie.onCurrent"
POWER = "airState.energy.onCurrent"
ON_OFF = {"0": "@OFF", "1": "@ON"}
ENUMS = {
    "airState.2ndCircuit.onOff": ON_OFF,
    "airState.miscFuncState.ecoHotWater": ON_OFF,
    "airState.miscFuncState.powerHotWater": ON_OFF,
    "airState.miscFuncState.awhpWaterControl": {"0": "@ALL_OUTLET", "3": "@ALL_INLET"},
    "airState.opMode": {"3": "@AC_MAIN_OPERATION_MODE_AI_W"},
}
SNAPSHOT = {
    HEAT: 5794.0,
    POWER: 1500.0,
    "airState.tempState.target": 21.0,
    "airState.2ndCircuit.onOff": 1.0,
    "airState.2nd.tempState.target": 20.0,
    "airState.2nd.tempState.outWaterCurrent": 30.5,
    "airState.miscFuncState.ecoHotWater": 1.0,
    "airState.miscFuncState.powerHotWater": 0.0,
    "airState.miscFuncState.awhpWaterControl": 0.0,
    "airState.opMode": 3.0,
    "airState.diagCode": 0.0,
}
EXPECTED = {
    Feat.HEAT_OUTPUT: 5794,
    Feat.FIRST_CIRCUIT_TARGET: 21,
    Feat.SECOND_CIRCUIT_TARGET: 20,
    Feat.SECOND_CIRCUIT_OUT_TEMP: 30.5,
    Feat.ECO_HOT_WATER: True,
    Feat.QUICK_HOT_WATER: False,
    Feat.WATER_CONTROL: "outlet",
    Feat.AWHP_OPERATION_MODE: "AI",
    Feat.DIAGNOSIS_CODE: 0,
}
SECOND_CIRCUIT = {Feat.SECOND_CIRCUIT_TARGET, Feat.SECOND_CIRCUIT_OUT_TEMP}


def _features(data, *, is_awhp=True, is_v2=True):
    """Return the tested features exposed for a snapshot."""
    device = MagicMock()
    device.is_air_to_water = is_awhp
    device.model_info.is_info_v2 = is_v2
    device.model_info.enum_name.side_effect = lambda key, value: ENUMS.get(key, {}).get(
        value
    )
    device.conv_temp_unit.side_effect = lambda value: value
    status = ac.AirConditionerStatus(device, data)
    return {k: v for k, v in status.device_features.items() if k in EXPECTED}


def test_all_sensors():
    """All values reported by the device are exposed."""
    assert _features(SNAPSHOT) == EXPECTED


@pytest.mark.parametrize("missing", list(SNAPSHOT))
def test_missing_value(missing):
    """A value that is not reported does not affect the other sensors."""
    features = _features({k: v for k, v in SNAPSHOT.items() if k != missing})
    assert features.items() <= EXPECTED.items()
    assert len(features) < len(EXPECTED) or missing == POWER


def test_single_circuit():
    """Second circuit sensors need an installed second circuit."""
    features = _features({**SNAPSHOT, "airState.2ndCircuit.onOff": 0.0})
    assert set(features) == set(EXPECTED) - SECOND_CIRCUIT


@pytest.mark.parametrize(("is_awhp", "is_v2"), [(False, True), (True, False)])
def test_other_devices(is_awhp, is_v2):
    """Air conditioners and ThinQ1 devices do not get the sensors."""
    assert not _features(SNAPSHOT, is_awhp=is_awhp, is_v2=is_v2)


@pytest.mark.parametrize(
    ("readings", "expected"),
    [
        # (seconds, heat, power): stuck while electrical power changes
        ([(0, 5794, 600), (120, 5794, 2500), (300, 5794, 1900)], [True, True, False]),
        # recovers with the first new value
        ([(0, 5794, 600), (300, 5794, 2500), (330, 6100, 2500)], [True, False, True]),
        # same value with steady electrical power
        ([(0, 5794, 1500), (300, 5794, 1550)], [True, True]),
        # unchanged for a short time only
        ([(0, 5794, 600), (200, 5794, 2500)], [True, True]),
        # compressor off
        ([(0, 0, 90), (300, 0, 400)], [True, True]),
    ],
)
def test_stuck_heat_output(readings, expected):
    """A heat output that does not follow the electrical power is dropped."""
    device = SimpleNamespace(
        is_air_to_water=True,
        model_info=SimpleNamespace(is_info_v2=True),
        _heat_watch=None,
    )
    result = []
    for now, heat, power in readings:
        data = {HEAT: float(heat), POWER: float(power)}
        with patch.object(ac, "monotonic", return_value=now):
            ac.AirConditionerDevice._drop_stuck_heat_output(device, data)
        result.append(HEAT in data)
    assert result == expected
