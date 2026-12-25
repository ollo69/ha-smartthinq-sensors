"""Test ThinQ gateway URL construction."""

from unittest.mock import Mock
from urllib.parse import parse_qs, urlparse

import pytest

from custom_components.smartthinq_sensors.wideq.core_async import CoreAsync, Gateway


@pytest.mark.parametrize(
    ("country", "host"),
    [
        ("AU", "au.m.lgaccount.com"),
        ("DE", "de.m.lgaccount.com:8443"),
        ("US", "us.m.lgaccount.com"),
    ],
)
def test_oauth_login_region(country, host):
    """Use the gateway's regional host and port for both login and callback."""
    core = Mock(spec=CoreAsync, country=country, language="en")
    info = dict.fromkeys(
        ("empUri", "empTermsUri", "thinq1Uri", "thinq2Uri"), "https://example.com"
    )
    info["empSpxUri"] = f"https://{host}"
    gateway = Gateway(info, core)

    login = urlparse(gateway.oauth_login_url())
    callback = urlparse(parse_qs(login.query)["callback_url"][0])

    assert login.netloc == callback.netloc == host
    assert login.path == "/login/signIn"
    assert callback.path == "/login/iabClose"
