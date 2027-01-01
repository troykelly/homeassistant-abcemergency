"""Synthetic service calls for the tiered handoff entry lifecycle (#286)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import Context, Event, HomeAssistant, ServiceResponse
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency.const import DOMAIN

from .test_blueprint_notifications import _entity, _start, zone_entry
from .test_issue286_notice_id import A_COVERING, B, _partial, _poll, client, wide_entry
from .test_notification_incident import _response

__all__ = ["client", "wide_entry", "zone_entry"]


@pytest.mark.parametrize(
    "phase", ["unload", "disable", "disabled_loaded", "replaced", "setup", "setup_error", "partial"]
)
async def test_only_loaded_enabled_owner_offers_claims(
    hass: HomeAssistant,
    wide_entry: MockConfigEntry,
    client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    phase: str,
) -> None:
    """Distinguish offer eligibility from acknowledgement and feed completeness."""
    entry = wide_entry
    eid = entry.entry_id
    await _start(hass, entry, client, _response())
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {"id": "owner_probe", "alias": "Owner Probe", "triggers": [], "actions": []}
            ]
        },
    )
    await hass.async_block_till_done()
    sensor = _entity(hass, entry, "sensor", "nearest_incident")

    def assert_state(expected: ConfigEntryState) -> None:
        assert entry.state is expected

    def publication() -> str:
        state = hass.states.get(sensor)
        assert state is not None
        number = state.attributes.get("handoff_id")
        assert isinstance(number, str)
        return number

    async def handoff(number: str, *, secondary: bool = False, claim: str = "") -> ServiceResponse:
        context = run if claim else Context()
        if not claim:
            Event("automation_triggered", {"entity_id": "automation.owner_probe"}, context=context)
        return await hass.services.async_call(
            DOMAIN,
            "tiered_handoff",
            {
                "sensor": sensor,
                "number": number,
                "secondary": secondary,
                "acknowledge": bool(claim),
                "claim": claim,
            },
            context=context,
            blocking=True,
            return_response=True,
        )

    async def offers(number: str) -> tuple[bool, bool]:
        primary = await handoff(number)
        secondary = await handoff(number, secondary=True)
        assert primary is not None and secondary is not None
        return bool(primary.get("claim")), bool(secondary.get("records"))

    manager = hass.config_entries
    await _poll(hass, entry, A_COVERING, B)
    old = publication()
    assert await offers(old) == (True, True)
    run = Context()
    Event("automation_triggered", {"entity_id": "automation.owner_probe"}, context=run)
    receipt_offer = await hass.services.async_call(
        DOMAIN,
        "tiered_handoff",
        {"sensor": sensor, "number": old, "acknowledge": False},
        context=run,
        blocking=True,
        return_response=True,
    )
    assert receipt_offer is not None
    claim = receipt_offer.get("claim")
    assert isinstance(claim, str) and claim

    if phase == "partial":
        await _partial(hass, entry, A_COVERING, B)
        assert await offers(publication()) == (True, False)
        return

    reached = asyncio.Event()
    resume = asyncio.Event()
    if phase == "replaced":
        with monkeypatch.context() as patch:
            patch.setattr(manager, "async_get_entry", lambda _: None)
            assert await offers(old) == (False, False)
        return

    if phase == "disabled_loaded":
        with monkeypatch.context() as patch:
            patch.setattr(entry, "disabled_by", ConfigEntryDisabler.USER)
            assert_state(ConfigEntryState.LOADED)
            assert await offers(old) == (False, False)
        return

    if phase in {"unload", "disable"}:
        original_unload = manager.async_unload_platforms

        async def pause_unload(config: ConfigEntry, platforms: list[Platform]) -> bool:
            assert config is entry
            reached.set()
            await resume.wait()
            return await original_unload(config, platforms)

        with monkeypatch.context() as patch:
            patch.setattr(manager, "async_unload_platforms", pause_unload)
            unload = (
                manager.async_unload(eid)
                if phase == "unload"
                else manager.async_set_disabled_by(eid, ConfigEntryDisabler.USER)
            )
            task = asyncio.create_task(unload)
            try:
                await asyncio.wait_for(reached.wait(), 3)
                assert_state(ConfigEntryState.UNLOAD_IN_PROGRESS)
                during = await offers(old)
                assert await handoff(old, claim=claim) == {"sent": True}
            finally:
                resume.set()
                assert await task
        assert_state(ConfigEntryState.NOT_LOADED)
        assert await offers(old) == (False, False)
        if phase == "disable":
            assert await manager.async_set_disabled_by(eid, None)
        else:
            assert await manager.async_setup(eid)
        assert during == (False, False)
    else:
        assert await manager.async_unload(eid)
        original_setup = manager.async_forward_entry_setups
        client.async_get_emergencies_by_state = AsyncMock(return_value=_response(A_COVERING, B))

        async def pause_setup(config: ConfigEntry, platforms: list[Platform]) -> None:
            await original_setup(config, platforms)
            if Platform.SENSOR in platforms:
                reached.set()
                await resume.wait()
                if phase == "setup_error":
                    raise RuntimeError("Synthetic failure after sensor publication")

        with monkeypatch.context() as patch:
            patch.setattr(manager, "async_forward_entry_setups", pause_setup)
            task = asyncio.create_task(manager.async_setup(eid))
            try:
                await asyncio.wait_for(reached.wait(), 3)
                assert_state(ConfigEntryState.SETUP_IN_PROGRESS)
                pending = publication()
                during = await offers(pending)
            finally:
                resume.set()
                await task
        if phase == "setup_error":
            assert_state(ConfigEntryState.SETUP_ERROR)
            assert await offers(pending) == (False, False)
            assert during == (False, False)
            return  # Recovery after partial forwarding is tracked separately in #502.
        assert during == (False, False)

    assert_state(ConfigEntryState.LOADED)
    assert await handoff(old) == {"identified": False, "sent": False, "stale": True}
    assert await handoff(old, claim=claim) == {"identified": False, "sent": False}
    await _poll(hass, entry, A_COVERING, B)
    assert await offers(publication()) == (True, True)
