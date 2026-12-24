"""Test that DeviceInfo and the UNDEFINED sentinel are used the way Home Assistant 2027.12 requires."""

from pathlib import Path
import subprocess
import sys
import textwrap

ROOT = Path(__file__).resolve().parent.parent

# Home Assistant logs a removal warning the first time a deprecated name is used, so
# the check runs in a fresh interpreter: modules imported by other tests would hide
# the import-time warnings.
SCRIPT = textwrap.dedent(
    """
    import importlib
    import logging

    found = []

    class Grab(logging.Handler):
        def emit(self, record):
            found.append(record.getMessage())

    logging.getLogger().addHandler(Grab())
    logging.getLogger().setLevel(logging.DEBUG)

    import homeassistant.core  # noqa: F401

    pkg = "custom_components.smartthinq_sensors"
    for name in (
        "",
        ".config_flow",
        ".diagnostics",
        ".binary_sensor",
        ".sensor",
    ):
        importlib.import_module(pkg + name)

    from custom_components.smartthinq_sensors import LGEDevice
    from custom_components.smartthinq_sensors.wideq import DeviceType

    dev = object.__new__(LGEDevice)
    dev._device_id = "dev-1"
    dev._name = "Washer"
    dev._model = "WM1"
    dev._type = DeviceType.WASHER
    dev._firmware = "1.2.3"
    dev._mac = "aa:bb:cc:dd:ee:ff"
    dev._root_dev_id = None
    plain = dev.device_info
    dev._root_dev_id = "root-1"
    child = dev.device_info

    for message in found:
        print("LOG " + message)
    for label, info in (("PLAIN", plain), ("CHILD", child)):
        fields = info.as_dict() if hasattr(info, "as_dict") else dict(info)
        print(label + " " + repr(sorted(fields)))
    """
)

# Names whose removal (2027.12) this change prepares for.
REMOVED_NAMES = (
    "alias UNDEFINED",
    "DeviceInfo[",
)


def _run() -> list[str]:
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stdout.splitlines()


def test_no_removal_warning_on_import_or_device_info() -> None:
    """Importing the modules and building a DeviceInfo uses no removed name."""
    lines = _run()
    assert [
        line
        for line in lines
        if line.startswith("LOG ") and any(name in line for name in REMOVED_NAMES)
    ] == []


def test_device_info_keeps_its_fields() -> None:
    """The DeviceInfo built in one step has the same keys as before."""
    lines = _run()
    assert (
        "PLAIN ['connections', 'identifiers', 'manufacturer', 'model', 'name', 'sw_version']"
        in lines
    )
    assert (
        "CHILD ['identifiers', 'manufacturer', 'model', 'name', 'sw_version', 'via_device']"
        in lines
    )
