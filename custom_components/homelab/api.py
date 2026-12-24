"""Client for the Homelab Melder."""

from __future__ import annotations

from typing import Any

import aiohttp
from yarl import URL

STATUS_PATH = "/v1/status"
TIMEOUT = aiohttp.ClientTimeout(total=10)


class MelderError(Exception):
    """The Melder cannot be reached or answers nonsense."""


class MelderAuthError(MelderError):
    """The Melder refuses the token."""


async def async_get_status(
    session: aiohttp.ClientSession, host: str, port: int, token: str
) -> dict[str, Any]:
    """Fetch the machine's current state."""
    try:
        url = URL.build(scheme="http", host=host.strip("[]"), port=port, path=STATUS_PATH)
        async with session.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=TIMEOUT,
            allow_redirects=False,
        ) as response:
            if response.status == 401:
                raise MelderAuthError("the token was refused")
            if response.status != 200:
                raise MelderError(f"HTTP {response.status}")
            data = await response.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise MelderError(str(err) or type(err).__name__) from err
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("id"), str)
        or not isinstance(data.get("name"), str)
        or not isinstance(data.get("system"), dict)
        or not isinstance(data["system"].get("disks"), list)
        or not isinstance(data.get("services"), list)
        or not isinstance(data.get("gpus"), list)
    ):
        raise MelderError("this is not a Homelab Melder")
    return data
