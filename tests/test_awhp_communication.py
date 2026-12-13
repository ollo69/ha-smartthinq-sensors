"""Home Assistant availability and command handling for ThinQ heat pumps."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.const import CONF_REGION, CONF_TOKEN

from custom_components.smartthinq_sensors import MAX_DISC_COUNT
from custom_components.smartthinq_sensors.const import (
    CONF_LANGUAGE,
    CONF_USE_API_V2,
    DOMAIN,
    LGE_DEVICES,
)
from custom_components.smartthinq_sensors.wideq import DeviceType
from custom_components.smartthinq_sensors.wideq.core_exceptions import (
    UseOfficialAPIError,
)
from custom_components.smartthinq_sensors.wideq.device_info import DeviceInfo
from custom_components.smartthinq_sensors.wideq.devices.ac import ACMode, ACOp

POWER = "airState.operation"
OP_MODE = "airState.opMode"
SOURCE = "airState.miscFuncState.awhpTempSwitch"
TARGET = "airState.tempState.target"
OUTLET = "airState.tempState.outWaterCurrent"
STAMP = 1_700_000_000_000
HEATING = {
    POWER: 1,
    OP_MODE: 4,
    SOURCE: 1,
    TARGET: 42,
    OUTLET: 19,
    "airState.tempState.current": 10,
}


@pytest.fixture
async def pump(hass, request):
    """Run the integration with the ThinQ session replaced at the network boundary."""

    def enum(values):
        return {"data_type": "enum", "value_mapping": values}

    model_type, initial = getattr(request, "param", ("AWHP", HEATING))
    model = {
        "Info": {"modelType": model_type},
        "ControlDevice": {},
        "Value": {
            POWER: enum({"0": ACOp.OFF.value, "1": ACOp.RIGHT_ON.value}),
            OP_MODE: enum({"4": ACMode.HEAT.value}),
            "support.airState.opMode": enum({"5": ACMode.HEAT.value}),
            SOURCE: enum({"0": "@AIR", "1": "@WATER"}),
        },
    }
    read = AsyncMock(return_value={"snapshot": initial})
    write = AsyncMock(return_value={})
    device = DeviceInfo(
        {"deviceId": "test-pump", "deviceType": 401, "platformType": "thinq2"}
    )
    client = SimpleNamespace(
        emulation=False,
        has_devices=True,
        devices=[device],
        close=AsyncMock(),
        refresh_auth=AsyncMock(),
        model_url_info=AsyncMock(side_effect=[model, {}, {}]),
        local_lang_pack=AsyncMock(return_value={}),
        session=SimpleNamespace(get_device_v2_settings=read, device_v2_controls=write),
    )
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
            write.reset_mock()  # Ignore the initial monitoring request.
            yield entity.entity_id, coordinator, read, write
        finally:
            await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("failure", [TimeoutError, None], ids=["timeout", "empty"])
async def test_missing_polls_do_not_turn_heat_off(hass, pump, failure):
    entity_id, coordinator, read, _ = pump
    assert hass.states.get(entity_id).state == "heat"
    read.side_effect = failure
    read.return_value = {"snapshot": {}}
    for _ in range(MAX_DISC_COUNT - 1):
        await coordinator.async_refresh()
        assert hass.states.get(entity_id).state == "heat"
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"
    read.side_effect = None
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"
    read.return_value = {"snapshot": {**HEATING, POWER: 0}}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "off"


@pytest.mark.parametrize("pump", [("AWHP", {})], indirect=True)
async def test_missing_initial_report_recovers_on_first_read(hass, pump):
    entity_id, coordinator, read, _ = pump
    assert hass.states.get(entity_id).state == "unavailable"
    read.return_value = {"snapshot": HEATING}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "heat"


@pytest.mark.parametrize("power", [0, 1], ids=["idle", "heating"])
async def test_frozen_snapshot_requires_a_newer_report(hass, pump, power):
    entity_id, coordinator, read, _ = pump
    report = {**HEATING, POWER: power, "timestamp": float(STAMP)}
    read.return_value = {"snapshot": report}
    await coordinator.async_refresh()
    expected = "heat" if power else "off"
    assert hass.states.get(entity_id).state == expected

    for _ in range(MAX_DISC_COUNT - 1):
        await coordinator.async_refresh()
        assert hass.states.get(entity_id).state == expected
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"

    for stamp in (STAMP, STAMP - 1, None, "invalid", float("inf"), 9_999_999_999_999):
        read.return_value = {"snapshot": {**report, "timestamp": stamp}}
        await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert hass.states.get(entity_id).state == "unavailable"

    # Unchanged temperatures and power are fine when the clock advances.
    for offset in range(1, MAX_DISC_COUNT + 2):
        read.return_value = {"snapshot": {**report, "timestamp": str(STAMP + offset)}}
        await coordinator.async_refresh()
        assert hass.states.get(entity_id).state == expected


@pytest.mark.parametrize(
    "pump", [("SAC_AWHP", {**HEATING, "timestamp": STAMP})], indirect=True
)
async def test_replayed_snapshot_cannot_undo_disconnect(hass, pump):
    entity_id, coordinator, read, _ = pump
    old_report = {**HEATING, POWER: 0, TARGET: 28, "timestamp": STAMP - 1}
    read.return_value = {"snapshot": old_report}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "heat"
    assert hass.states.get(entity_id).attributes["temperature"] == HEATING[TARGET]
    # A replay and three timeouts share the same disconnect threshold.
    read.side_effect = TimeoutError
    for _ in range(MAX_DISC_COUNT - 1):
        await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"
    read.side_effect = None
    read.return_value = {"snapshot": {**HEATING, "timestamp": STAMP}}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"
    read.return_value = {"snapshot": {**HEATING, POWER: 0, "timestamp": STAMP + 1}}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "off"


@pytest.mark.parametrize(
    "pump",
    [
        ("AWHP", HEATING),
        ("AWHP", {**HEATING, "timestamp": 0}),
        ("RAC", {**HEATING, "timestamp": STAMP}),
    ],
    indirect=True,
    ids=["no-clock", "invalid-clock", "air-to-air"],
)
async def test_snapshots_without_awhp_clock_keep_polling(hass, pump):
    entity_id, coordinator, _, _ = pump
    for _ in range(MAX_DISC_COUNT + 1):
        await coordinator.async_refresh()
        assert hass.states.get(entity_id).state == "heat"


@pytest.mark.parametrize("field", [POWER, OP_MODE])
@pytest.mark.parametrize("value", [None, "invalid"])
async def test_incomplete_report_is_not_an_off_signal(hass, pump, field, value):
    entity_id, coordinator, read, _ = pump
    report = HEATING.copy()
    if value is None:
        del report[field]
    else:
        report[field] = value
    read.return_value = {"snapshot": report}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "unavailable"
    read.return_value = {"snapshot": HEATING}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).state == "heat"


async def test_missing_outlet_temperature_does_not_report_air(hass, pump):
    entity_id, coordinator, read, _ = pump
    assert hass.states.get(entity_id).attributes["current_temperature"] == 19
    report = HEATING.copy()
    del report[OUTLET]
    read.return_value = {"snapshot": report}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).attributes.get("current_temperature") is None
    read.return_value = {"snapshot": {**HEATING, OUTLET: "-", TARGET: "invalid"}}
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert hass.states.get(entity_id).attributes.get("temperature") is None
    read.return_value = {"snapshot": {**HEATING, SOURCE: 0}}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).attributes["current_temperature"] == 10


@pytest.mark.parametrize("failure", [TimeoutError(), UseOfficialAPIError(code=9012)])
async def test_failed_command_is_not_replayed_or_assumed(hass, pump, failure):
    entity_id, coordinator, read, write = pump
    write.side_effect = failure
    with pytest.raises(type(failure)):
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": entity_id, "temperature": 45},
            blocking=True,
        )
    write.assert_awaited_once_with(
        "test-pump", "basicCtrl", "Set", TARGET, 45, ctrl_path=None
    )
    assert hass.states.get(entity_id).attributes["temperature"] == 42
    write.side_effect = None
    read.return_value = {"snapshot": {**HEATING, TARGET: 45}}
    await coordinator.async_refresh()
    assert hass.states.get(entity_id).attributes["temperature"] == 45
