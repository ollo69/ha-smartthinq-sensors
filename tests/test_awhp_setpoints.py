"""Regression tests for the active setpoint limits of an air-to-water heat pump."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.const import CONF_REGION, CONF_TOKEN

from custom_components.smartthinq_sensors import LGEDevice
from custom_components.smartthinq_sensors.climate import LGEACClimate
from custom_components.smartthinq_sensors.const import (
    CONF_LANGUAGE,
    CONF_USE_API_V2,
    DOMAIN,
    LGE_DEVICES,
)
from custom_components.smartthinq_sensors.water_heater import LGEACWaterHeater
from custom_components.smartthinq_sensors.wideq import DeviceType, TemperatureUnit
from custom_components.smartthinq_sensors.wideq.core_async import Session
from custom_components.smartthinq_sensors.wideq.device_info import DeviceInfo
from custom_components.smartthinq_sensors.wideq.devices.ac import (
    ACMode,
    ACOp,
    AirConditionerDevice,
)

MODE = "airState.miscFuncState.awhpTempSwitch"
OP_MODE = "airState.opMode"
POWER = "airState.operation"
WATER_MIN = "airState.tempState.waterTempCoolMin"
WATER_MAX = "airState.tempState.waterTempHeatMax"
HEAT_MIN = "airState.tempState.waterTempHeatMin"
COOL_MAX = "airState.tempState.waterTempCoolMax"
TANK_MIN = "airState.tempState.hotWaterTempMin"
TANK_MAX = "airState.tempState.hotWaterTempMax"
TARGET = "airState.tempState.target"
TANK_TARGET = "airState.tempState.hotWaterTarget"
TEST_URI = "https://lg.example/v1/"

# The AWHP reports both pairs even when only heating and auto are selectable.
WATER_LIMITS = {MODE: 1, WATER_MIN: 5, COOL_MAX: 24, HEAT_MIN: 20, WATER_MAX: 65}


def snapshot(values):
    return {
        "snapshot": {
            POWER: 1,
            OP_MODE: 4,
            TARGET: 20,
            **values,
        }
    }


def expected_command(field, value):
    return call(
        TEST_URI + "service/devices/test-pump/control-sync",
        {
            "ctrlKey": "basicCtrl",
            "command": "Set",
            "dataKey": field,
            "dataValue": value,
        },
        "test-token",
        "test-user",
        is_api_v2=True,
    )


def fake_client(model_type, initial, *, model_values=None):
    def enum(mapping):
        return {"data_type": "Enum", "value_mapping": mapping}

    # ThinQ models supply their own Celsius/Fahrenheit lookup tables.
    lut = {16: 61, 20: 68, 30: 86, 35: 95, 40: 104, 45: 113, 55: 131, 60: 140, 75: 167}
    model = {
        "Info": {"modelType": model_type},
        "ControlDevice": {},
        "Value": {
            POWER: enum({"0": ACOp.OFF.value, "1": ACOp.ON.value}),
            OP_MODE: enum(
                {"0": ACMode.COOL.value, "3": ACMode.AI.value, "4": ACMode.HEAT.value}
            ),
            "support.airState.opMode": enum(
                {"4": ACMode.AI.value, "5": ACMode.HEAT.value}
            ),
            MODE: enum({"0": "@AIR", "1": "@WATER"}),
            TARGET: {
                "data_type": "Range",
                "value_validation": {"min": 16, "max": 30, "step": 1},
            },
            "support.pacMode": enum({"1": "@HOTWATER"}),
            "TempCelToFah": enum({str(c): f for c, f in lut.items()}),
            "TempFahToCel": enum({str(f): c for c, f in lut.items()}),
            **(model_values or {}),
        },
    }
    info = DeviceInfo(
        {"deviceId": "test-pump", "deviceType": 401, "platformType": "thinq2"}
    )
    read = AsyncMock(return_value=snapshot(initial))
    write = AsyncMock(return_value={})
    core = SimpleNamespace(thinq2_get=read, lgedm2_post=write)
    auth = SimpleNamespace(
        gateway=SimpleNamespace(thinq2_uri=TEST_URI, core=core),
        access_token="test-token",
        user_number="test-user",
    )
    client = SimpleNamespace(
        emulation=False,
        has_devices=True,
        devices=[info],
        close=AsyncMock(),
        refresh_auth=AsyncMock(),
        model_url_info=AsyncMock(side_effect=[model, {}, {}]),
        local_lang_pack=AsyncMock(return_value={}),
        session=Session(auth),
    )
    return client, read, write


@pytest.fixture
def make_pump(hass):
    async def create(
        unit=TemperatureUnit.CELSIUS, *, model_type="AWHP", model_values=None, **initial
    ):
        client, read, write = fake_client(
            model_type, initial, model_values=model_values
        )
        api = LGEDevice(AirConditionerDevice(client, client.devices[0], unit), hass)
        assert await api.init_device()
        write.reset_mock()

        async def report(values):
            read.return_value = snapshot(values)
            await api.coordinator.async_refresh()
            assert api.coordinator.last_update_success
            write.reset_mock()  # Ignore the monitoring request made by each poll.

        return LGEACClimate(api), LGEACWaterHeater(api), report, write

    return create


@pytest.mark.parametrize(
    ("unit", "air_max", "water_max", "desired"),
    [(TemperatureUnit.CELSIUS, 30, 60, 45), (TemperatureUnit.FAHRENHEIT, 86, 140, 113)],
)
async def test_switching_control_source_changes_display_and_command_limits(
    make_pump, unit, air_max, water_max, desired
):
    climate, _, report, write = await make_pump(unit, **{MODE: 0})
    assert climate.max_temp == air_max
    await report({MODE: 1, WATER_MIN: "20", WATER_MAX: "60", TARGET: 40})
    assert climate.max_temp == water_max
    await climate.async_set_temperature(temperature=desired)
    assert write.await_args_list == [expected_command(TARGET, 45)]

    await report({MODE: 0})
    assert climate.max_temp == air_max
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=desired)
    write.assert_not_awaited()


async def test_independent_space_and_tank_limits_follow_partial_snapshots(make_pump):
    climate, tank, report, write = await make_pump(
        model_type="SAC_AWHP",
        **{MODE: 1, WATER_MIN: 20, WATER_MAX: 60, TANK_MIN: 35, TANK_MAX: 55},
    )
    assert (climate.min_temp, climate.max_temp, tank.min_temp, tank.max_temp) == (
        20,
        60,
        35,
        55,
    )
    await report({WATER_MAX: 45, TANK_MIN: 40})
    assert (climate.min_temp, climate.max_temp, tank.min_temp, tank.max_temp) == (
        20,
        45,
        40,
        55,
    )
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=55)
    with pytest.raises(ValueError, match="out of range"):
        await tank.async_set_temperature(temperature=35)
    write.assert_not_awaited()
    await climate.async_set_temperature(temperature=45)
    await tank.async_set_temperature(temperature=55)
    assert write.await_args_list == [
        expected_command(TARGET, 45),
        expected_command(TANK_TARGET, 55),
    ]


async def test_water_limits_received_after_legacy_fallback(make_pump):
    # Older models may never declare an air/water selector.
    climate, _, report, write = await make_pump()
    assert (climate.min_temp, climate.max_temp) == (5, 80)
    await report({WATER_MAX: 55})
    assert (climate.min_temp, climate.max_temp) == (5, 55)
    await report({WATER_MIN: 20, WATER_MAX: 0})
    assert (climate.min_temp, climate.max_temp) == (20, 55)
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=60)
    write.assert_not_awaited()


async def test_tank_command_validated_in_celsius_on_fahrenheit_system(make_pump):
    _, tank, _, write = await make_pump(
        TemperatureUnit.FAHRENHEIT, **{MODE: 1, TANK_MIN: 35, TANK_MAX: 55}
    )
    assert (tank.min_temp, tank.max_temp) == (95, 131)
    await tank.async_set_temperature(temperature=113)
    assert write.await_args_list == [expected_command(TANK_TARGET, 45)]


@pytest.mark.parametrize("tank_control", [False, True], ids=["space", "tank"])
async def test_unmapped_fahrenheit_setpoint_cannot_be_sent_as_celsius(
    make_pump, tank_control
):
    climate, tank, _, write = await make_pump(
        TemperatureUnit.FAHRENHEIT,
        **{MODE: 1, WATER_MIN: 20, WATER_MAX: 75, TANK_MIN: 20, TANK_MAX: 75},
    )
    entity = tank if tank_control else climate
    # 70 is inside both numerical ranges (20..75 °C and 68..167 °F), but
    # the model has no 70 °F mapping. Sending 70 °C would be incorrect.
    assert entity.min_temp < 70 < entity.max_temp
    with pytest.raises(ValueError, match="Fahrenheit"):
        await entity.async_set_temperature(temperature=70)
    write.assert_not_awaited()


async def test_incomplete_report_keeps_confirmed_air_control(make_pump):
    climate, _, report, write = await make_pump(**{MODE: 0})
    await report({WATER_MAX: 60})
    assert climate.max_temp == 30
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=45)
    write.assert_not_awaited()


async def test_air_conditioner_keeps_its_model_limits(make_pump):
    climate, _, report, write = await make_pump(model_type="RAC", **{MODE: 1})
    await report({WATER_MIN: 20, WATER_MAX: 60})
    assert (climate.min_temp, climate.max_temp) == (16, 30)
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=45)
    write.assert_not_awaited()


@pytest.fixture
async def setup_climate(hass):
    client, read, write = fake_client("AWHP", {MODE: 0})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_REGION: "FR",
            CONF_LANGUAGE: "fr-FR",
            CONF_TOKEN: "test-token",
            CONF_USE_API_V2: True,
        },
    )
    entry.add_to_hass(hass)
    with patch(
        "custom_components.smartthinq_sensors.LGEAuthentication.create_client_from_token",
        return_value=client,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        try:
            await hass.async_block_till_done()
            [entity] = hass.states.async_all("climate")
            coordinator = hass.data[DOMAIN][LGE_DEVICES][DeviceType.AC][0].coordinator
            yield entity, coordinator, read, write
        finally:
            await hass.config_entries.async_unload(entry.entry_id)


async def test_home_assistant_service_uses_new_limits_and_next_report(
    hass, setup_climate
):
    entity, coordinator, read, write = setup_climate
    assert entity.attributes["max_temp"] == 30
    read.return_value = snapshot({MODE: 1, WATER_MIN: 20, WATER_MAX: 60, TARGET: 40})
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity.entity_id).attributes["max_temp"] == 60
    write.reset_mock()
    await hass.services.async_call(
        "climate",
        "set_temperature",
        {"entity_id": entity.entity_id, "temperature": 45},
        blocking=True,
    )
    assert write.await_args_list == [expected_command(TARGET, 45)]
    # The cloud acknowledged the command but still reports 40 on the next read.
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity.entity_id).attributes["temperature"] == 40


async def test_water_limits_follow_mode_even_when_off(make_pump):
    climate, _, report, write = await make_pump(
        **{**WATER_LIMITS, POWER: 0, TARGET: 42}
    )
    assert climate.hvac_mode == "off"
    assert (climate.min_temp, climate.max_temp) == (20, 65)
    for temp in (19, 66):
        with pytest.raises(ValueError, match="out of range"):
            await climate.async_set_temperature(temperature=temp)
    write.assert_not_awaited()
    for temp in (20, 42, 65):
        await climate.async_set_temperature(temperature=temp)
    assert write.await_args_list == [expected_command(TARGET, t) for t in (20, 42, 65)]

    await report({OP_MODE: 0, COOL_MAX: "24", HEAT_MIN: 0})
    assert (climate.min_temp, climate.max_temp) == (5, 24)
    with pytest.raises(ValueError, match="out of range"):
        await climate.async_set_temperature(temperature=25)
    write.assert_not_awaited()
    await report({OP_MODE: 4, WATER_MAX: "55", HEAT_MIN: "invalid"})
    assert (climate.min_temp, climate.max_temp) == (20, 55)


async def test_validate_temperature_before_starting_heat(hass, setup_climate):
    entity, coordinator, read, write = setup_climate
    read.return_value = snapshot({**WATER_LIMITS, POWER: 0, OP_MODE: 3})
    await coordinator.async_refresh()
    write.reset_mock()
    data = {"entity_id": entity.entity_id, "hvac_mode": "heat", "temperature": 19}
    with pytest.raises(ValueError, match="out of range"):
        await hass.services.async_call(
            "climate", "set_temperature", data, blocking=True
        )
    write.assert_not_awaited()
    assert hass.states.get(entity.entity_id).state == "off"

    data["temperature"] = 42
    await hass.services.async_call("climate", "set_temperature", data, blocking=True)
    assert write.await_args_list == [
        expected_command(POWER, "1"),
        expected_command(OP_MODE, "4"),
        expected_command(TARGET, 42),
    ]
    assert hass.states.get(entity.entity_id).attributes["min_temp"] == 20


async def test_cold_start_waits_for_declared_water_limits(make_pump):
    climate, _, report, write = await make_pump(
        model_values={
            field: {"data_type": "string"} for field in (HEAT_MIN, WATER_MAX)
        },
        **{MODE: 1, WATER_MIN: 5, COOL_MAX: 24},
    )
    assert not climate.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE
    with pytest.raises(ValueError, match="limits"):
        await climate.async_set_temperature(temperature=70)
    write.assert_not_awaited()
    await report({HEAT_MIN: 20, WATER_MAX: 65})
    assert (climate.min_temp, climate.max_temp) == (20, 65)
    assert climate.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE
    await climate.async_set_temperature(temperature=65)
    assert write.await_args_list == [expected_command(TARGET, 65)]


async def test_switchable_pump_needs_a_confirmed_source_before_first_write(make_pump):
    climate, _, report, write = await make_pump(
        model_values={
            f"support.{MODE}": {
                "data_type": "enum",
                "value_mapping": {"0": "@AIR", "1": "@WATER"},
            }
        },
        **{HEAT_MIN: 20, WATER_MAX: 65},
    )
    assert not climate.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE
    with pytest.raises(ValueError, match="limits"):
        await climate.async_set_temperature(temperature=65)
    write.assert_not_awaited()
    await report({MODE: 0})
    assert (climate.min_temp, climate.max_temp) == (16, 30)
    assert climate.supported_features & ClimateEntityFeature.TARGET_TEMPERATURE


async def test_off_with_unknown_mode_does_not_expose_mixed_limits(hass, setup_climate):
    entity, coordinator, read, _ = setup_climate
    read.return_value = {"snapshot": {**WATER_LIMITS, POWER: 0}}
    await coordinator.async_refresh()
    state = hass.states.get(entity.entity_id)
    assert state.state == "off"
    assert (
        not state.attributes["supported_features"]
        & ClimateEntityFeature.TARGET_TEMPERATURE
    )


async def test_contradictory_bounds_block_writes_until_corrected(make_pump):
    climate, _, report, write = await make_pump(**WATER_LIMITS)
    await report({WATER_MAX: 15})
    with pytest.raises(ValueError, match="limits"):
        await climate.async_set_temperature(temperature=42)
    write.assert_not_awaited()
    await report({WATER_MAX: 65})
    assert (climate.min_temp, climate.max_temp) == (20, 65)
