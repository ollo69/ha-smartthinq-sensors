"""Test the additional sensors of air to water heat pumps."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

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


def _update_heat(snapshot, *, is_awhp=True, **query):
    """Run the heat output query on a snapshot."""
    device = SimpleNamespace(
        is_air_to_water=is_awhp,
        model_info=SimpleNamespace(is_info_v2=True),
        feature_title=MagicMock(),
        _get_config_v2=AsyncMock(**query),
    )
    data = dict(snapshot)
    asyncio.run(ac.AirConditionerDevice._update_heat_output(device, data))
    return data, device


@pytest.mark.parametrize("live", [3300.0, 0])
def test_live_heat_output(live):
    """The live heat output replaces the value of the snapshot."""
    data, device = _update_heat(SNAPSHOT, return_value={HEAT: live, "other": 1})
    assert data == {**SNAPSHOT, HEAT: live}
    device._get_config_v2.assert_awaited_once_with(
        "energyStateCtrl", "Get", key="airState.energy.totalCurrent", value="null"
    )


@pytest.mark.parametrize(
    "query",
    [
        {"return_value": None},
        {"return_value": {}},
        {"return_value": {HEAT: None}},
        {"side_effect": TimeoutError},
    ],
)
def test_no_live_heat_output(query):
    """Without a live value the old one is removed, but the sensor is created."""
    data, device = _update_heat(SNAPSHOT, **query)
    assert data == {k: v for k, v in SNAPSHOT.items() if k != HEAT}
    device.feature_title.assert_called_once_with(Feat.HEAT_OUTPUT, status=0)


def test_heat_output_not_queried():
    """Other devices and units without heat output cause no extra request."""
    no_heat = {k: v for k, v in SNAPSHOT.items() if k != HEAT}
    for snapshot, is_awhp in ((SNAPSHOT, False), (no_heat, True)):
        data, device = _update_heat(snapshot, is_awhp=is_awhp)
        assert data == snapshot
        device._get_config_v2.assert_not_awaited()
