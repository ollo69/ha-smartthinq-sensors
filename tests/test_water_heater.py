"""Test the sensors of LG water heaters, with data of a WH27S (WHT_056905_WW)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.smartthinq_sensors.const import DOMAIN
from custom_components.smartthinq_sensors.sensor import WATER_HEATER_SENSORS
from custom_components.smartthinq_sensors.wideq import DeviceType
from custom_components.smartthinq_sensors.wideq.devices.waterheater import (
    WaterHeaterDevice,
    WaterHeaterStatus,
)
from custom_components.smartthinq_sensors.wideq.model_info import ModelInfo

DATA = json.loads(
    (Path(__file__).parent / "fixtures" / "water_heater_wht_056905_ww.json").read_text()
)
TRANSLATIONS = Path(__file__).parents[1] / "custom_components" / DOMAIN / "translations"
STATE = "airState.commonFunc.productStatus"
NOTIFICATION = "airState.notification"


def _device() -> WaterHeaterDevice:
    info = SimpleNamespace(
        device_id="wh-1",
        unique_id="wh-1",
        platform_type=None,
        name="Water Heater",
        type=DeviceType.WATER_HEATER,
        model_name="WHT_056905_WW",
        macaddress=None,
        firmware=None,
        ssid=None,
    )
    device = WaterHeaterDevice(None, info)
    device._model_info = ModelInfo.get_model_info(DATA["model_info"])
    assert device._model_info.is_info_v2
    return device


def _features(changes=None, remove=()):
    raw = {**DATA["status"], **(changes or {})}
    for key in remove:
        raw.pop(key)
    device = _device()
    return device, WaterHeaterStatus(device, raw).device_features


def test_features() -> None:
    """All values of the real status are decoded, the known ones unchanged."""
    _, features = _features()
    assert features == {
        "hot_water_temperature": 54.0,
        "energy_current": 581,
        "operating_state": "compressor",
        "hot_water_remaining": 100,
        "notification": "clean_filter",
        "filter_main_life": 0,
        "filter_main_use": 4320,
        "filter_main_max": 4320,
    }


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (0, "off"),
        (1, "standby"),
        (3, "heating_element"),
        (5, "compressor"),
        (7, "compressor_and_heating_element"),
        (99, None),
    ],
)
def test_operating_state(code, expected) -> None:
    """The operating state follows the product status."""
    assert _features({STATE: code})[1]["operating_state"] == expected


@pytest.mark.parametrize(
    ("code", "expected"), [(0, "none"), (15, "water_leak"), (99, None)]
)
def test_notification(code, expected) -> None:
    """The notification is decoded by the model info."""
    assert _features({NOTIFICATION: code})[1]["notification"] == expected


@pytest.mark.parametrize(
    ("remaining", "life", "used"), [(4320, 100, 0), (1080, 25, 3240), (0, 0, 4320)]
)
def test_filter_life(remaining, life, used) -> None:
    """The device reports the remaining hours, a filter reset sets the maximum."""
    features = _features({"airState.filterMngStates.useTime": remaining})[1]
    assert features["filter_main_life"] == life
    assert features["filter_main_use"] == used


@pytest.mark.parametrize(
    ("code", "remaining", "expected"),
    [
        (9, 0, "clean_filter"),
        (9, 4319, "none"),
        (9, None, "clean_filter"),
        (15, 4319, "water_leak"),
    ],
)
def test_notification_after_filter_reset(code, remaining, expected) -> None:
    """A filter message that the cloud keeps after a reset is not shown."""
    key = "airState.filterMngStates.useTime"
    if remaining is None:
        features = _features({NOTIFICATION: code}, remove=[key])[1]
    else:
        features = _features({NOTIFICATION: code, key: remaining})[1]
    assert features["notification"] == expected


def test_model_without_new_values() -> None:
    """Devices that do not report the new values get no new sensors."""
    new = [k for k in DATA["status"] if "filterMng" in k]
    device, features = _features(
        remove=[STATE, NOTIFICATION, "airState.waterTank.remain", *new]
    )
    assert set(features) == {"hot_water_temperature", "energy_current"}
    assert set(device.available_features) == set(features)


@pytest.mark.parametrize("language", ["en", "de"])
def test_translations(language) -> None:
    """Every sensor name and every option is translated."""
    sensors = json.loads((TRANSLATIONS / f"{language}.json").read_text())["entity"][
        "sensor"
    ]
    for desc in WATER_HEATER_SENSORS:
        if desc.translation_key:
            assert sensors[desc.translation_key]["name"]
            assert set(sensors[desc.translation_key].get("state", {})) == set(
                desc.options or []
            )
