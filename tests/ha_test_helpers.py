"""Support both names of Home Assistant's external integration test helpers."""

from importlib.util import find_spec

if find_spec("pytest_homeassistant") is not None:
    from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

    PYTEST_PLUGIN = "pytest_homeassistant"
else:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
    )

    PYTEST_PLUGIN = "pytest_homeassistant_custom_component"

__all__ = ["MockConfigEntry", "PYTEST_PLUGIN", "async_fire_time_changed"]
