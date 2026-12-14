"""The "restore your monitored areas" repair of migrated v2 entries (issue #134).

Core adds every repair issue of this domain to the diagnostics file of every
entry, with all the fields of a persistent issue. The text names the user's
areas, so the issue is not persistent: the text lives in the integration's own
store and the issue is created again at each start (issue #253).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Final

from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_ISSUE_PREFIX: Final = "legacy_v2_restore_"
_STORE_KEY: Final = f"{DOMAIN}_restore_notices"
_LOCK_KEY: Final = f"{DOMAIN}_restore_notices_lock"


def _create_issue(hass: HomeAssistant, entry_id: str, restore: str) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"{_ISSUE_PREFIX}{entry_id}",
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="legacy_v2_restore",
        translation_placeholders={"restore": restore},
    )


async def _async_update_store(hass: HomeAssistant, new: dict[str, str]) -> dict[str, str]:
    """Add notices to the store and return all of them."""
    async with hass.data.setdefault(_LOCK_KEY, asyncio.Lock()):
        store: Store[dict[str, str]] = Store(hass, 1, _STORE_KEY, private=True)
        notices = await store.async_load() or {}
        if new:
            notices = {**notices, **new}
            await store.async_save(notices)
        return notices


async def async_record_restore_notice(hass: HomeAssistant, entry_id: str, restore: str) -> None:
    """Keep a restore notice and show it."""
    await _async_update_store(hass, {entry_id: restore})
    _create_issue(hass, entry_id, restore)


async def async_restore_notices(hass: HomeAssistant) -> None:
    """Show stored notices again and convert persistent ones of earlier releases."""
    earlier: dict[str, str] = {
        issue_id.removeprefix(_ISSUE_PREFIX): issue.translation_placeholders["restore"]
        for (domain, issue_id), issue in ir.async_get(hass).issues.items()
        if domain == DOMAIN
        and issue_id.startswith(_ISSUE_PREFIX)
        and issue.is_persistent
        and issue.translation_placeholders
    }
    for entry_id, restore in (await _async_update_store(hass, earlier)).items():
        _create_issue(hass, entry_id, restore)
