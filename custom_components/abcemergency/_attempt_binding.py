"""Private, session-only consent for a fixed Zone. No route or sender is enabled.

A trusted enrolment owner must authenticate the user, authorise that exact Zone,
verify the opaque channel's ownership and collect explicit consent. It must call
revoke synchronously BEFORE any membership or destination change, then close the
journal. Never restore a grant or infer it from admin status or notify services.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import replace
from time import time

from homeassistant.auth.models import TOKEN_TYPE_NORMAL, User
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import MAJOR_VERSION, MINOR_VERSION, PATCH_VERSION
from homeassistant.core import HomeAssistant

from ._attempts import Attempts, Snapshot
from .const import CONF_INSTANCE_TYPE, DOMAIN, INSTANCE_TYPE_ZONE

# Earlier Core (including 2024.12.0) can retain the same session through
# deactivate/reactivate without an intervening callback. Require the tested floor.
_SESSION_REVOCATION = PATCH_VERSION.isdecimal() and (
    MAJOR_VERSION,
    MINOR_VERSION,
    int(PATCH_VERSION),
) >= (2026, 2, 3)


class FixedBinding:
    """One recipient, session and stable private channel ID, not a notify target."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, user: User, session_id: str, channel: str
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._data = entry.data
        self._options = entry.options
        self._coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
        self._user = user
        self._session_id = session_id
        self._channel = channel
        self._epoch = secrets.token_bytes(32)
        self._revoked = True

    @classmethod
    def create(
        cls,
        hass: HomeAssistant,
        entry: ConfigEntry,
        user: User,
        session_id: str,
        channel: str,
        *,
        consent: bool = False,
    ) -> FixedBinding | None:
        """Accept trusted HA middleware identities only, never fields from a request body."""
        if (
            not _SESSION_REVOCATION
            or consent is not True
            or not re.fullmatch(r"[0-9a-f]{32}", channel)
        ):
            return None
        binding = cls(hass, entry, user, session_id, channel)
        binding._revoked = False
        return binding if binding.channels(user.id) else None

    def revoke(self) -> None:
        """Withdraw consent without waiting for journal I/O."""
        self._revoked = True

    def channels(self, principal: str) -> tuple[str, ...]:
        """Recheck the session and exact loaded configuration on every access."""
        entry = self._entry
        token = self._hass.auth.async_get_refresh_token(self._session_id)
        if (
            self._revoked
            or self._hass.is_stopping
            or token is None
            or token.user is not self._user
            or token.token_type != TOKEN_TYPE_NORMAL
            or not self._user.is_active
            or self._user.system_generated
            or (token.expire_at is not None and not token.expire_at > time())
            or entry.domain != DOMAIN
            or entry.data.get(CONF_INSTANCE_TYPE) != INSTANCE_TYPE_ZONE
            or self._hass.config_entries.async_get_entry(entry.entry_id) is not entry
            or entry.state is not ConfigEntryState.LOADED
            or entry.disabled_by is not None
            or entry.data is not self._data
            or entry.options is not self._options
            or self._coordinator is None
            or self._hass.data.get(DOMAIN, {}).get(entry.entry_id) is not self._coordinator
        ):
            self.revoke()
            return ()
        return (self._channel,) if principal == self._user.id else ()

    async def async_open(
        self, current: Callable[[], Snapshot | None], *, initialize: bool = False
    ) -> Attempts | None:
        """Scope visibility to this grant; keep durable duplicate fences across grants."""

        def scoped() -> Snapshot | None:
            if not self.channels(self._user.id):
                return None
            observation = current()
            if observation is None or not 0 < len(observation.generation) <= 256:
                return None
            generation = hashlib.sha256(self._epoch + observation.generation.encode()).hexdigest()
            return replace(observation, generation=generation)

        if not self.channels(self._user.id):
            return None
        journal = await Attempts.async_open(
            self._hass,
            self._entry.entry_id,
            enabled=True,
            initialize=initialize,
            current_snapshot=scoped,
            is_bound=self.channels,
        )
        if journal is not None and not self.channels(self._user.id):
            await journal.async_close()
            return None
        return journal
