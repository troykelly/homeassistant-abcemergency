"""A retired poll must not compete with its replacement for geometry work (#294)."""

import asyncio
import threading
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import async_unload_entry
from custom_components.abcemergency import coordinator as module
from custom_components.abcemergency.const import DOMAIN, INSTANCE_TYPE_PERSON, INSTANCE_TYPE_ZONE
from custom_components.abcemergency.models import EmergencyIncident

from .test_notification_incident import HOME_LAT, HOME_LON, _emergency, _response


@pytest.mark.parametrize("person", [False, True])
@pytest.mark.parametrize("stage", ["fetch", "batch", "current"])
async def test_retired_poll_stops_preparing_polygons(
    hass: HomeAssistant, stage: str, person: bool
) -> None:
    """Retire during a real await; only the already running batch may finish."""
    client = AsyncMock()
    entry = MockConfigEntry(domain=DOMAIN, data={})
    if person:
        hass.states.async_set("person.test", "home", {"latitude": HOME_LAT, "longitude": HOME_LON})
    coordinator = module.ABCEmergencyCoordinator(
        hass,
        client,
        entry,
        instance_type=INSTANCE_TYPE_PERSON if person else INSTANCE_TYPE_ZONE,
        person_entity_id="person.test" if person else None,
        latitude=HOME_LAT,
        longitude=HOME_LON,
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    cards = [
        _emergency(
            f"zone-{index}",
            "Area",
            "Flood",
            "extreme",
            "Emergency",
            HOME_LAT,
            polygon_half_size=0.01,
        )
        for index in range(17)
    ]
    client.async_get_emergencies_by_state.return_value = _response(*cards)
    started = asyncio.Event()
    release = threading.Event()
    prepare = module._prepare_geometry_batch
    sizes: list[int] = []

    def worker(batch: list[EmergencyIncident]) -> None:
        sizes.append(len(batch))
        if stage == "batch" and len(sizes) == 1:
            hass.loop.call_soon_threadsafe(started.set)
            assert release.wait(5)
        prepare(batch)

    fetched = asyncio.Event()
    if stage == "fetch":

        async def delayed_response(*args: object, **kwargs: object) -> dict[str, object]:
            started.set()
            await fetched.wait()
            return _response(*cards)

        client.async_get_emergencies_by_state.side_effect = delayed_response
    with (
        patch.object(module, "_prepare_geometry_batch", worker),
        patch.object(
            coordinator, "_parse_observations", wraps=coordinator._parse_observations
        ) as parse,
    ):
        pending = hass.async_create_task(coordinator._async_update_data())
        if stage != "current":
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                assert await async_unload_entry(hass, entry)
            finally:
                release.set()
                fetched.set()
        data = await pending
    if stage == "current":
        assert sizes == [8, 8, 1]
        assert len(data.containing_incidents) == 17
        assert data.last_successful_feed_check is not None
        return
    assert parse.call_count == (0 if stage == "fetch" else 1)
    assert sizes == ([] if stage == "fetch" else [8])
    assert not coordinator._prepared_geometry_by_id
    assert not data.location_available and data.feed_incomplete
    assert data.last_successful_feed_check is None
    assert not coordinator._seen_incidents
