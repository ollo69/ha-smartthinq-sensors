"""Test the temperature properties of the climate and water heater entities."""

from types import SimpleNamespace

import pytest

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.water_heater import WaterHeaterEntity
from homeassistant.const import UnitOfTemperature
from homeassistant.util.unit_system import METRIC_SYSTEM

from custom_components.smartthinq_sensors import climate, water_heater
from custom_components.smartthinq_sensors.wideq import (
    AirConditionerFeatures,
    TemperatureUnit,
    WaterHeaterFeatures,
)

HAS_NATIVE_NAMES = hasattr(ClimateEntity, "native_temperature_unit")
OLD_NAMES = ("temperature_unit", "current_temperature", "target_temperature")


def _device(unit: TemperatureUnit) -> SimpleNamespace:
    return SimpleNamespace(
        temperature_unit=unit,
        target_temperature_min=10,
        target_temperature_max=60,
        hot_water_target_temperature_min=10,
        hot_water_target_temperature_max=60,
    )


def _ac_climate(unit):
    state = SimpleNamespace(current_temp=28.5, target_temp=21)
    entity = climate.LGEACClimate.__new__(climate.LGEACClimate)
    return entity, state, 28.5, 21


def _fridge_climate(unit):
    lookup = {v: k for k, v in climate.TEMP_UNIT_LOOKUP.items()}
    ha_unit = (
        UnitOfTemperature.FAHRENHEIT
        if unit == TemperatureUnit.FAHRENHEIT
        else UnitOfTemperature.CELSIUS
    )
    state = SimpleNamespace(temp_unit=lookup[ha_unit])
    entity = climate.LGERefrigeratorClimate.__new__(climate.LGERefrigeratorClimate)
    entity.entity_description = SimpleNamespace(
        temp_fn=lambda _: "4", range_temp_fn=lambda _: [1, 7]
    )
    entity._wrap_device = None
    return entity, state, None, 4


def _water_heater(unit):
    state = SimpleNamespace(
        device_features={WaterHeaterFeatures.HOT_WATER_TEMP: 48.5}, target_temp=51
    )
    entity = water_heater.LGEWHWaterHeater.__new__(water_heater.LGEWHWaterHeater)
    return entity, state, 48.5, 51


def _awhp_water_heater(unit):
    state = SimpleNamespace(
        device_features={AirConditionerFeatures.HOT_WATER_TEMP: 48.5},
        hot_water_target_temp=51,
    )
    entity = water_heater.LGEACWaterHeater.__new__(water_heater.LGEACWaterHeater)
    return entity, state, 48.5, 51


ENTITIES = [_ac_climate, _fridge_climate, _water_heater, _awhp_water_heater]


@pytest.mark.parametrize("unit", [TemperatureUnit.CELSIUS, TemperatureUnit.FAHRENHEIT])
@pytest.mark.parametrize("create", ENTITIES)
def test_temperatures(create, unit):
    """The device values reach Home Assistant under the names it reads."""
    entity, state, current, target = create(unit)
    entity._device = _device(unit)
    entity._api = SimpleNamespace(state=state)

    prefix = "native_" if HAS_NATIVE_NAMES else ""
    expected_unit = (
        UnitOfTemperature.FAHRENHEIT
        if unit == TemperatureUnit.FAHRENHEIT
        else UnitOfTemperature.CELSIUS
    )
    assert getattr(entity, f"{prefix}temperature_unit") == expected_unit
    assert getattr(entity, f"{prefix}current_temperature") == current
    assert getattr(entity, f"{prefix}target_temperature") == target


@pytest.mark.parametrize("create", ENTITIES)
def test_state_attributes(create):
    """The temperatures in the entity state stay the same."""
    entity, state, current, target = create(TemperatureUnit.CELSIUS)
    entity._device = _device(TemperatureUnit.CELSIUS)
    entity._api = SimpleNamespace(state=state)
    entity._attr_precision = 0.1
    entity.hass = SimpleNamespace(config=SimpleNamespace(units=METRIC_SYSTEM))
    cls = type(entity)
    patched = type(
        "Entity",
        (cls,),
        {
            "__module__": __name__,
            "supported_features": _target_feature(cls),
            "hvac_mode": None,
            "current_humidity": None,
            "fan_mode": None,
            "current_operation": None,
        },
    )
    entity.__class__ = patched
    attributes = entity.state_attributes
    assert attributes["current_temperature"] == current
    assert attributes["temperature"] == target


def _target_feature(cls):
    if issubclass(cls, ClimateEntity):
        return climate.ClimateEntityFeature.TARGET_TEMPERATURE
    assert issubclass(cls, WaterHeaterEntity)
    return water_heater.WaterHeaterEntityFeature.TARGET_TEMPERATURE


@pytest.mark.skipif(not HAS_NATIVE_NAMES, reason="old names are needed")
@pytest.mark.parametrize("module", [climate, water_heater])
def test_no_deprecated_names(module):
    """No class provides a name Home Assistant removes in 2027.11."""
    for cls in vars(module).values():
        if isinstance(cls, type) and cls.__module__ == module.__name__:
            assert not set(OLD_NAMES) & set(vars(cls)), cls
