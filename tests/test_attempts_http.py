"""Check the opt-in Seen transport through Home Assistant's HTTP stack."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import timedelta
from time import monotonic
from typing import cast

import pytest
from aiohttp import ClientResponse, web
from aiohttp.test_utils import TestClient
from homeassistant.auth.models import User
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.abcemergency import _attempts as attempts
from custom_components.abcemergency import _attempts_http as transport
from custom_components.abcemergency._attempts_http import async_register_attempt_views
from custom_components.abcemergency.const import DOMAIN

type HAClient = TestClient[web.Request, web.Application]

LIST = "/api/abcemergency/attempts/list"
SEEN = "/api/abcemergency/attempts/seen"
CHANNEL = "synthetic-channel"
ENTRY = "synthetic-private-entry"
NORTH = attempts.Warning(
    issuer="synthetic-issuer",
    feed="synthetic-feed",
    source_id="synthetic-north",
    source_time=10,
    tier="advice",
    relation="inside",
    instructions="synthetic instructions",
    affected_area="synthetic area",
    action_link="https://example.invalid/north",
)
SOUTH = replace(NORTH, source_id="synthetic-south")


@dataclass
class BoundJournal:
    """Trusted, synthetic snapshot and binding state."""

    principal: str
    snapshot: attempts.Snapshot
    journal: attempts.Attempts | None = None
    channels: tuple[str, ...] = (CHANNEL,)
    enabled: bool = True
    fail: bool = False

    session_id: str | None = None

    def resolve(self, principal: str, session_id: str) -> attempts.Attempts | None:
        if self.fail:
            raise RuntimeError("synthetic binding failure detail")
        if self.session_id and session_id != self.session_id:
            return None
        return self.journal if self.enabled and principal == self.principal else None

    def bound(self, principal: str) -> tuple[str, ...]:
        return self.channels if self.enabled and principal == self.principal else ()

    def current(self) -> attempts.Snapshot:
        return self.snapshot

    async def reserve(self, warning: attempts.Warning) -> None:
        assert self.journal is not None
        assert (
            await self.journal.async_attempt(
                warning, self.principal, CHANNEL, lambda: attempts.Outcome.UNKNOWN
            )
            is attempts.Outcome.UNKNOWN
        )


@pytest.fixture
async def http(hass: HomeAssistant) -> None:
    """Set up actual HA auth and HTTP, with a permissive site CORS setting."""
    assert await async_setup_component(
        hass, "http", {"http": {"cors_allowed_origins": ["https://example.invalid"]}}
    )


@pytest.fixture
async def bound_journal(
    hass: HomeAssistant, http: None, hass_read_only_user: User
) -> AsyncIterator[BoundJournal]:
    MockConfigEntry(domain=DOMAIN, entry_id=ENTRY).add_to_hass(hass)
    ctx = BoundJournal(
        hass_read_only_user.id,
        attempts.Snapshot("synthetic-generation", monotonic() + 600, (NORTH, SOUTH)),
    )
    journal = await attempts.Attempts.async_open(
        hass, ENTRY, enabled=True, initialize=True, current_snapshot=ctx.current, is_bound=ctx.bound
    )
    assert journal is not None
    ctx.journal = journal
    try:
        assert await journal.async_refresh()
        await ctx.reserve(NORTH)
        await ctx.reserve(SOUTH)
        async_register_attempt_views(hass, ctx.resolve)
        yield ctx
    finally:
        await journal.async_remove()


def _private(response: ClientResponse, status: int) -> None:
    assert response.status == status
    assert response.headers["Cache-Control"] == "private, no-store"
    assert "Access-Control-Allow-Origin" not in response.headers
    assert "Content-Encoding" not in response.headers


async def _rows(client: HAClient) -> list[dict[str, str | int]]:
    response = await client.post(LIST, json={})
    _private(response, 200)
    body = await response.json()
    assert set(body) == {"outstanding"}
    return cast(list[dict[str, str | int]], body["outstanding"])


async def test_not_registered_by_default(
    http: None, hass_client_no_auth: Callable[[], Awaitable[HAClient]]
) -> None:
    client = await hass_client_no_auth()
    for path in (LIST, SEEN):
        assert (await client.post(path, json={})).status == 404


async def test_http_is_an_optional_setup_order_dependency(hass: HomeAssistant) -> None:
    """Declare the transport import without starting HTTP on a minimal Core."""
    integration = await async_get_integration(hass, DOMAIN)
    assert "http" in integration.after_dependencies
    assert "http" not in integration.dependencies
    assert "http" not in hass.config.components
    assert await async_setup_component(hass, DOMAIN, {})
    assert DOMAIN in hass.config.components
    assert "http" not in hass.config.components
    assert getattr(hass, "http", None) is None


async def test_private_authenticated_seen_and_independent_revisions(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_access_token: str,
    hass_access_token: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    client = await hass_client(hass_read_only_access_token)
    stranger = await hass_client(hass_access_token)
    first, second = await _rows(client)
    assert all(set(row) == {"warning_ref", "revision", "handle"} for row in (first, second))
    assert first["warning_ref"] != second["warning_ref"]
    assert first["handle"] != second["handle"]
    assert first["revision"] == second["revision"] == 1
    assert await _rows(stranger) == []

    async def see(who: HAClient, row: dict[str, str | int], status: int) -> None:
        response = await who.post(SEEN, json={"handle": row["handle"]})
        _private(response, status)
        assert await response.json() == (
            {"seen": True} if status == 200 else {"error": "not_found"}
        )

    await see(stranger, first, 404)
    await see(client, first, 200)
    await see(client, first, 404)
    assert await _rows(client) == [second]

    updated = replace(SOUTH, source_time=11, instructions="synthetic revision instructions")
    assert bound_journal.journal is not None
    bound_journal.snapshot = replace(bound_journal.snapshot, warnings=(NORTH, updated))
    assert await bound_journal.journal.async_refresh()
    await bound_journal.reserve(updated)
    await see(client, second, 404)
    (current,) = await _rows(client)
    assert current["warning_ref"] == second["warning_ref"]
    assert current["revision"] == 2
    assert current["handle"] != second["handle"]
    bound_journal.channels = ()
    await see(client, current, 404)
    assert await _rows(client) == []
    bound_journal.channels = (CHANNEL,)
    bound_journal.enabled = False
    await see(client, current, 404)
    assert await _rows(client) == []
    assert "Authenticated" in caplog.text
    assert any(record.name == "aiohttp.access" for record in caplog.records)
    for row in (first, second, current):
        assert str(row["handle"]) not in caplog.text
        assert str(row["warning_ref"]) not in caplog.text
    for private in (
        ENTRY,
        CHANNEL,
        NORTH.source_id,
        SOUTH.source_id,
        NORTH.instructions,
        NORTH.affected_area,
        NORTH.action_link,
        bound_journal.principal,
        hass_read_only_access_token,
        hass_access_token,
    ):
        assert private not in caplog.text


@pytest.mark.parametrize("committed", [False, True], ids=["before-write", "after-write"])
async def test_unconfirmed_seen_does_not_reveal_commit_or_rearm_attempts(
    hass: HomeAssistant,
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
    committed: bool,
) -> None:
    """The same HTTP responses can correspond to opposite durable Seen states."""
    client = await hass_client(hass_read_only_access_token)
    first, second = await _rows(client)
    ctx = bound_journal
    journal = ctx.journal
    assert journal is not None
    write = journal._disk.write

    def interrupted(state: attempts._State) -> None:
        if committed:
            write(state)
        raise OSError("synthetic journal interruption")

    with monkeypatch.context() as patch:
        patch.setattr(journal._disk, "write", interrupted)
        response = await client.post(SEEN, json={"handle": first["handle"]})
    _private(response, 404)
    assert await response.json() == {"error": "not_found"}
    assert not journal.available
    assert await _rows(client) == []
    await journal.async_close()
    reopened = await attempts.Attempts.async_open(
        hass, ENTRY, enabled=True, current_snapshot=ctx.current, is_bound=ctx.bound
    )
    assert reopened is not None
    ctx.journal = reopened
    try:
        assert await _rows(client) == []
        assert await reopened.async_refresh()
        rows = await _rows(client)
        expected = [second] if committed else [first, second]
        assert {(row["warning_ref"], row["revision"]) for row in rows} == {
            (row["warning_ref"], row["revision"]) for row in expected
        }
        for old in (first, second):
            _private(await client.post(SEEN, json={"handle": old["handle"]}), 404)
        for warning in (NORTH, SOUTH):
            assert (
                await reopened.async_attempt(
                    warning, ctx.principal, CHANNEL, lambda: pytest.fail("duplicate handoff")
                )
                is None
            )
    finally:
        await reopened.async_remove()


async def test_concurrent_seen_confirms_once_for_only_one_warning(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_access_token: str,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    first, second = await _rows(client)
    responses = await asyncio.gather(
        *(client.post(SEEN, json={"handle": first["handle"]}) for _ in range(4))
    )
    assert sorted(response.status for response in responses) == [200, 404, 404, 404]
    for response in responses:
        _private(response, response.status)
        assert await response.json() == (
            {"seen": True} if response.status == 200 else {"error": "not_found"}
        )
    assert await _rows(client) == [second]


async def test_other_session_of_same_user_cannot_read_or_consume(
    hass: HomeAssistant,
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_user: User,
) -> None:
    first, second = [
        await hass.auth.async_create_refresh_token(
            hass_read_only_user, client_id="https://example.invalid/"
        )
        for _ in range(2)
    ]
    bound_journal.session_id = first.id
    owner = await hass_client(hass.auth.async_create_access_token(first))
    other = await hass_client(hass.auth.async_create_access_token(second))
    row, sibling = await _rows(owner)
    assert await _rows(other) == []
    _private(await other.post(SEEN, json={"handle": row["handle"]}), 404)
    assert await _rows(owner) == [row, sibling]
    _private(await owner.post(SEEN, json={"handle": row["handle"]}), 200)


async def test_bearer_and_post_only(
    hass: HomeAssistant,
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_client_no_auth: Callable[[], Awaitable[HAClient]],
    hass_read_only_user: User,
    hass_read_only_access_token: str,
    hass_supervisor_access_token: str,
    hass_supervisor_user: User,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    anonymous = await hass_client_no_auth()
    invalid = await hass_client("synthetic-invalid-token")
    system = await hass_client(hass_supervisor_access_token)
    for who in (anonymous, invalid):
        assert (await who.post(LIST, json={})).status == 401
    _private(
        await anonymous.post(
            LIST,
            json={},
            headers=[
                ("Authorization", f"Bearer {hass_read_only_access_token}"),
                ("Authorization", "Bearer [BEARER_TOKEN]"),
            ],
        ),
        401,
    )
    bound_journal.principal = hass_supervisor_user.id
    _private(await system.post(LIST, json={}), 403)
    bound_journal.principal = hass_read_only_user.id
    hass_read_only_user.is_active = False
    assert (await client.post(LIST, json={})).status == 401
    hass_read_only_user.is_active = True

    refresh_token = next(iter(hass_read_only_user.refresh_tokens.values()))
    signed = async_sign_path(hass, SEEN, timedelta(seconds=60), refresh_token_id=refresh_token.id)
    assert (await anonymous.get(signed)).status == 405
    assert (await anonymous.post(signed, json={"handle": "x" * 43})).status == 401
    _private(await client.post(signed, json={"handle": "x" * 43}), 400)
    for path in (LIST, SEEN):
        for method in ("GET", "HEAD", "PUT", "DELETE"):
            assert (await client.request(method, path)).status == 405
        response = await anonymous.options(
            path,
            headers={
                "Origin": "https://example.invalid",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type",
            },
        )
        assert response.status == 405
        assert "Access-Control-Allow-Origin" not in response.headers
    first, _second = await _rows(client)
    hass.auth.async_remove_refresh_token(refresh_token)
    assert (await client.post(SEEN, json={"handle": first["handle"]})).status == 401


@pytest.mark.parametrize(("disable", "status"), [(True, 401), (False, 404)])
async def test_seen_withholds_confirmation_after_authority_changes(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_user: User,
    hass_read_only_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
    disable: bool,
    status: int,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    first, second = await _rows(client)
    journal = bound_journal.journal
    assert journal is not None
    original = journal.async_seen

    async def revoke_after_commit(principal: str, handle: str) -> bool:
        assert await original(principal, handle)
        if disable:
            hass_read_only_user.is_active = False
        else:
            bound_journal.enabled = False
        return True

    monkeypatch.setattr(journal, "async_seen", revoke_after_commit)
    response = await client.post(SEEN, json={"handle": first["handle"]})
    _private(response, status)
    assert await response.json() == {"error": "unauthorized" if disable else "not_found"}
    # The write did commit. Do not roll it back or acknowledge its sibling.
    hass_read_only_user.is_active = True
    bound_journal.enabled = True
    assert [row["warning_ref"] for row in await _rows(client)] == [second["warning_ref"]]


async def test_list_discards_rows_if_binding_changes_during_lookup(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    journal = bound_journal.journal
    assert journal is not None
    original = journal.async_list

    async def revoke_after_lookup(principal: str) -> tuple[attempts.Outstanding, ...]:
        rows = await original(principal)
        assert len(rows) == 2
        bound_journal.enabled = False
        return rows

    monkeypatch.setattr(journal, "async_list", revoke_after_lookup)
    assert await _rows(client) == []


async def test_list_discards_rows_if_user_is_disabled_during_lookup(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_user: User,
    hass_read_only_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    journal = bound_journal.journal
    assert journal is not None
    original = journal.async_list

    async def disable_after_lookup(principal: str) -> tuple[attempts.Outstanding, ...]:
        rows = await original(principal)
        assert len(rows) == 2
        hass_read_only_user.is_active = False
        return rows

    monkeypatch.setattr(journal, "async_list", disable_after_lookup)
    response = await client.post(LIST, json={})
    _private(response, 401)
    assert await response.json() == {"error": "unauthorized"}


async def test_user_must_still_be_active_after_body_read(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_user: User,
    hass_read_only_access_token: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = await hass_client(hass_read_only_access_token)
    reading = asyncio.Event()
    read = transport._read_object

    async def signal_reader(request: web.Request) -> dict[str, object] | None:
        reading.set()
        return await read(request)

    async def post_body() -> AsyncIterator[bytes]:
        yield b"{"
        await asyncio.wait_for(reading.wait(), timeout=5)
        hass_read_only_user.is_active = False
        yield b"}"

    monkeypatch.setattr(transport, "_read_object", signal_reader)
    response = await client.post(
        LIST, data=post_body(), headers={"Content-Type": "application/json"}
    )
    _private(response, 401)
    assert await response.json() == {"error": "unauthorized"}


async def test_reject_unsafe_requests_without_logging_body(
    bound_journal: BoundJournal,
    hass_client: Callable[[str], Awaitable[HAClient]],
    hass_read_only_access_token: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    client = await hass_client(hass_read_only_access_token)
    original = await _rows(client)
    handle = str(original[0]["handle"])
    marker = "synthetic-private-parser-marker"
    for headers in (
        {"Origin": "https://example.invalid"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "same-site"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Mode": "navigate"},
        {"Origin": "https://example.invalid", "Host": ":not-a-port"},
    ):
        _private(await client.post(SEEN, json={"handle": handle}, headers=headers), 403)
    for body in (
        f'{{"handle":"{handle}", "user_id":"{marker}"}}'.encode(),
        f'{{"handle":"{marker}", "handle":"{handle}"}}'.encode(),
        f'{{"handle":"{handle}", "entry_id":"{ENTRY}"}}'.encode(),
        f'{{"handle":"{marker}'.encode(),
        b'"' + b"\xff" + b'"',
        b"[" * 120 + b"]" * 120,
        b"[]",
        b"{}",
        b'{"handle":42}',
        b'{"handle":"' + b"!" * 43 + b'"}',
    ):
        response = await client.post(SEEN, data=body, headers={"Content-Type": "application/json"})
        _private(response, 400)
        assert await response.json() == {"error": "invalid_request"}
    _private(await client.post(SEEN, data={"handle": handle}), 400)
    _private(await client.post(SEEN, json={"handle": handle}, compress="deflate"), 400)
    response = await client.post(
        SEEN, data=b" " * 4096, headers={"Content-Type": "application/json"}
    )
    _private(response, 400)

    async def oversized() -> AsyncIterator[bytes]:
        yield b" " * 200
        yield b" " * 200

    _private(
        await client.post(SEEN, data=oversized(), headers={"Content-Type": "application/json"}), 400
    )
    _private(await client.post(LIST + "?entry_id=unknown", json={}), 400)
    _private(await client.post(LIST, json={"entry_id": ENTRY}), 400)
    assert await _rows(client) == original
    origin = str(client.make_url("/").origin())
    _private(
        await client.post(
            SEEN,
            json={"handle": handle},
            headers={"Origin": origin, "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "cors"},
        ),
        200,
    )
    bound_journal.fail = True
    _private(await client.post(LIST, json={}), 503)
    _private(await client.post(SEEN, json={"handle": handle}), 503)
    assert handle not in caplog.text
    assert marker not in caplog.text
    assert "synthetic binding failure detail" not in caplog.text
