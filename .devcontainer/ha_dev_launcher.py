#!/usr/bin/env python3
"""Start the development Home Assistant with a chosen ABC Emergency data source.

ABC_DEV_DATA=synthetic (default): the integration's API client is pointed at
the local fixture server (ABC_DEV_FIXTURE_URL) and every outbound aiohttp
request to *abc.net.au is refused (fail closed), so live data cannot be fetched.

ABC_DEV_DATA=live: no patching; the integration talks to the real ABC API.

Tracked integration code is not modified; the redirect is applied at runtime.
"""

from __future__ import annotations

import os
import sys

MODE = os.environ.get("ABC_DEV_DATA", "synthetic").strip().lower()
CONFIG_DIR = os.environ["ABC_DEV_CONFIG_DIR"]
FIXTURE_URL = os.environ.get("ABC_DEV_FIXTURE_URL", "http://127.0.0.1:8131/emergency-web/api")


def _install_synthetic() -> None:
    import aiohttp

    original_request = aiohttp.ClientSession._request

    async def guarded_request(self, method, url, *args, **kwargs):
        if "abc.net.au" in str(getattr(url, "host", None) or url):
            raise aiohttp.ClientConnectionError(
                f"ABC_DEV_DATA=synthetic: live ABC request refused: {url}"
            )
        return await original_request(self, method, url, *args, **kwargs)

    aiohttp.ClientSession._request = guarded_request

    # Import the integration the same way HA does (config dir on sys.path),
    # then default every client to the local fixture base URL.
    sys.path.insert(0, CONFIG_DIR)
    try:
        from custom_components.abcemergency import api
    finally:
        sys.path.remove(CONFIG_DIR)
        sys.path_importer_cache.pop(CONFIG_DIR, None)

    original_init = api.ABCEmergencyClient.__init__

    def init(self, session, *, base_url: str = FIXTURE_URL) -> None:
        original_init(self, session, base_url=FIXTURE_URL)

    api.ABCEmergencyClient.__init__ = init
    print(f"ha-dev: SYNTHETIC data from {FIXTURE_URL}; abc.net.au blocked", flush=True)


if MODE == "synthetic":
    _install_synthetic()
elif MODE == "live":
    print("ha-dev: LIVE data from the real ABC API", flush=True)
else:
    sys.exit(f"ha-dev: unknown ABC_DEV_DATA={MODE!r} (use synthetic or live)")

from homeassistant.__main__ import main  # noqa: E402

sys.argv = ["hass", "-c", CONFIG_DIR, *sys.argv[1:]]
sys.exit(main())
