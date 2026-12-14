"""Remove a person's position from events already stored by the Recorder.

Releases up to v0.4.50 put positions in the events of person entries. The
Recorder keeps events after ``recorder.purge_entities`` and after the entry is
removed. This rewrites only the position fields, only in this integration's
events of one person entry. It deletes nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.recorder.core import Recorder
from homeassistant.components.recorder.db_schema import EventData, Events, EventTypes
from homeassistant.components.recorder.tasks import RecorderTask
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.json import json_bytes
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util.json import json_loads
from sqlalchemy import select

from .const import CONF_INSTANCE_TYPE, INSTANCE_TYPE_PERSON

_LOGGER = logging.getLogger(__name__)

_EVENT_PREFIX = "abc_emergency_"
# Every event field that gave a position, alone or with a public incident point
_POSITION_FIELDS = (
    "latitude",
    "longitude",
    "distance_km",
    "direction",
    "bearing",
    "monitored_latitude",
    "monitored_longitude",
)


def _without_position(shared_data: str, entry_id: str) -> bytes | None:
    """Return the replacement for stored event data, or None to leave it."""
    try:
        data = json_loads(shared_data)
    except ValueError:
        return None
    if (
        not isinstance(data, dict)
        or data.get("config_entry_id") != entry_id
        or data.get(CONF_INSTANCE_TYPE) != INSTANCE_TYPE_PERSON
    ):
        return None
    found = [field for field in _POSITION_FIELDS if data.get(field) is not None]
    if not found:
        return None
    data.update(dict.fromkeys(found))
    return json_bytes(data)


@dataclass(slots=True)
class _MinimisePersonEventsTask(RecorderTask):
    """Rewrite on the Recorder thread, which owns the event data cache."""

    entry_id: str

    def run(self, instance: Recorder) -> None:
        """Set the position fields of the entry's stored events to none."""
        changed: set[int] = set()
        ours = (
            select(Events.data_id)
            .join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
            .where(EventTypes.event_type.startswith(_EVENT_PREFIX, autoescape=True))
        )
        with session_scope(session=instance.get_session()) as session:
            rows = session.scalars(
                select(EventData)
                .where(EventData.data_id.in_(ours))
                .where(EventData.shared_data.contains(self.entry_id, autoescape=True))
            )
            for row in rows:
                if (data := _without_position(str(row.shared_data), self.entry_id)) is None:
                    continue
                row.shared_data = data.decode()
                row.hash = EventData.hash_shared_data_bytes(data)
                changed.add(row.data_id)
        if changed:
            # A later event with the old content must not reuse a rewritten row
            instance.event_data_manager.evict_purged(changed)
            _LOGGER.info("Removed positions from %d stored person event records", len(changed))


@callback
def async_minimise_person_events(hass: HomeAssistant, entry_id: str) -> None:
    """Queue the rewrite for one person entry.

    Nothing waits for it: during startup the Recorder runs its queue only after
    Home Assistant has started.
    """
    if "recorder" in hass.config.components:
        get_instance(hass).queue_task(_MinimisePersonEventsTask(entry_id))
