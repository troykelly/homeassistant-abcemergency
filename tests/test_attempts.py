"""Synthetic tests for the private warning-attempt backend."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from stat import S_IMODE
from time import monotonic

import pytest
from homeassistant.core import HomeAssistant

from custom_components.abcemergency import _attempts as attempts

ENTRY = "synthetic-entry"
ALICE = "synthetic-alice"
BOB = "synthetic-bob"
CHANNEL = "synthetic-channel"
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
class Context:
    """Trusted test inputs. No Home Assistant users or outputs are involved."""

    snapshot: attempts.Snapshot | None = None
    now: float = 10
    alice_bound: bool = True
    bob_bound: bool = True

    def current(self) -> attempts.Snapshot | None:
        return self.snapshot

    def bound(self, principal: str) -> tuple[str, ...]:
        if (principal == ALICE and self.alice_bound) or (principal == BOB and self.bob_bound):
            return (CHANNEL, "synthetic-channel-2")
        return ()

    def clock(self) -> float:
        return self.now

    def set(self, *warnings: attempts.Warning, generation: str = "g1") -> None:
        self.snapshot = attempts.Snapshot(generation, self.now + 600, warnings)

    async def open(
        self,
        hass: HomeAssistant,
        *,
        initialize: bool = True,
        enabled: bool = True,
        entry: str = ENTRY,
    ) -> attempts.Attempts | None:
        return await attempts.Attempts.async_open(
            hass,
            entry,
            enabled=enabled,
            initialize=initialize,
            current_snapshot=self.current,
            is_bound=self.bound,
            clock=self.clock,
        )


@pytest.fixture(autouse=True)
def isolate_storage(hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))


@pytest.fixture
async def backend(hass: HomeAssistant) -> tuple[Context, attempts.Attempts]:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    return ctx, store


def send(result: attempts.Outcome = attempts.Outcome.HANDED_OFF) -> Callable[[], attempts.Outcome]:
    return lambda: result


def files(hass: HomeAssistant) -> list[Path]:
    return list(Path(hass.config.path(".storage")).glob("abcemergency.attempts.*"))


async def test_opt_in_single_owner_and_cleanup(hass: HomeAssistant) -> None:
    ctx = Context()
    assert await ctx.open(hass, enabled=False) is None
    assert not files(hass)
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, initialize=False)
    store = await ctx.open(hass)
    assert store is not None
    (path,) = files(hass)
    assert S_IMODE(path.stat().st_mode) == 0o600
    assert ENTRY not in path.name
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, initialize=False)
    await store.async_remove()
    assert not files(hass)
    assert not await store.async_refresh()
    await store.async_close()
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, initialize=False)


async def test_serial_reservation_seen_isolation_and_independent_revisions(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.set(NORTH, SOUTH)
    assert await store.async_refresh()
    invoked = 0

    def handoff() -> attempts.Outcome:
        nonlocal invoked
        invoked += 1
        return attempts.Outcome.HANDED_OFF

    assert sorted(
        await asyncio.gather(
            *(store.async_attempt(NORTH, ALICE, CHANNEL, handoff) for _ in range(4))
        ),
        key=bool,
    ) == [None, None, None, attempts.Outcome.HANDED_OFF]
    assert invoked == 1
    assert await store.async_attempt(SOUTH, ALICE, CHANNEL, send()) is attempts.Outcome.HANDED_OFF
    assert await store.async_attempt(NORTH, BOB, CHANNEL, send()) is attempts.Outcome.HANDED_OFF
    alice = await store.async_list(ALICE)
    bob = await store.async_list(BOB)
    assert len(alice) == 2 and len(bob) == 1
    (north,) = [row for row in alice if row.incident_key == bob[0].incident_key]
    assert north.revision == 1 and north.handle != bob[0].handle
    assert not await store.async_seen(BOB, north.handle)
    assert await store.async_seen(ALICE, north.handle)
    assert not await store.async_seen(ALICE, north.handle)
    assert len(await store.async_list(ALICE)) == 1
    assert await store.async_list(BOB) == bob
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, handoff) is None


@pytest.mark.parametrize(
    "change",
    [
        {"tier": "watch_and_act"},
        {"relation": "nearby"},
        {"instructions": "new effective instructions"},
        {"affected_area": "new affected area"},
        {"action_link": "https://example.invalid/change"},
    ],
)
async def test_material_revisions_and_rollback_are_distinct(
    backend: tuple[Context, attempts.Attempts], change: dict[str, str]
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (first,) = await store.async_list(ALICE)
    cosmetic = replace(NORTH, source_time=11)
    ctx.set(cosmetic)
    assert await store.async_refresh()
    assert await store.async_attempt(cosmetic, ALICE, CHANNEL, send()) is None
    assert await store.async_list(ALICE) == (first,)
    changed = replace(NORTH, source_time=12, **change)
    reverted = replace(NORTH, source_time=13)
    for warning, expected in ((changed, 2), (reverted, 3)):
        ctx.set(warning)
        assert await store.async_refresh()
        assert not await store.async_seen(ALICE, first.handle)
        assert await store.async_attempt(warning, ALICE, CHANNEL, send())
        (row,) = await store.async_list(ALICE)
        assert row.incident_key == first.incident_key and row.revision == expected


@pytest.mark.parametrize(
    "bad",
    [
        (NORTH, NORTH),
        (replace(NORTH, issuer=""),),
        (replace(NORTH, source_time=0),),
        (replace(NORTH, source_time=9),),
        (replace(NORTH, instructions="conflicting at the same source time"),),
        (replace(NORTH, relation="unknown"),),
        (replace(NORTH, tier="unknown"),),
        (replace(NORTH, instructions="x" * 16385),),
    ],
)
async def test_bad_evidence_holds_without_reset(
    backend: tuple[Context, attempts.Attempts], bad: tuple[attempts.Warning, ...]
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    ctx.set(*bad)
    assert not await store.async_refresh()
    assert not await store.async_list(ALICE)
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None


async def test_gap_expiry_revocation_and_generation_never_rearm(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    assert not await store.async_refresh()
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (first,) = await store.async_list(ALICE)
    ctx.alice_bound = False
    assert not await store.async_seen(ALICE, first.handle)
    assert not await store.async_list(ALICE)
    assert await store.async_attempt(NORTH, ALICE, "unbound", send()) is None
    ctx.alice_bound = True
    ctx.now += 301
    assert not await store.async_seen(ALICE, first.handle)
    (renewed,) = await store.async_list(ALICE)
    assert renewed.handle != first.handle
    ctx.set()
    assert not await store.async_seen(ALICE, renewed.handle)
    assert await store.async_refresh()
    ctx.set(NORTH, generation="g2")
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    assert not await store.async_seen(ALICE, renewed.handle)
    assert not await store.async_list(ALICE)
    ctx.now += 600
    assert not await store.async_refresh()
    assert await store.async_attempt(NORTH, BOB, CHANNEL, send()) is None


async def test_failed_and_unknown_persist_across_restart_with_no_replay(
    hass: HomeAssistant,
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    ctx.set(NORTH, SOUTH)
    assert await store.async_refresh()

    def interrupted_handoff() -> attempts.Outcome:
        raise RuntimeError("private synthetic output error")

    assert (
        await store.async_attempt(NORTH, ALICE, CHANNEL, interrupted_handoff)
        is attempts.Outcome.UNKNOWN
    )
    assert (
        await store.async_attempt(SOUTH, ALICE, CHANNEL, send(attempts.Outcome.FAILED))
        is attempts.Outcome.FAILED
    )
    (before,) = await store.async_list(ALICE)
    assert before.outcome is attempts.Outcome.UNKNOWN
    await store.async_close()
    store = await ctx.open(hass, initialize=False)
    assert store is not None
    assert not await store.async_list(ALICE)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    assert await store.async_attempt(SOUTH, ALICE, CHANNEL, send()) is None
    assert not await store.async_seen(ALICE, before.handle)
    (after,) = await store.async_list(ALICE)
    assert after.handle != before.handle and after.incident_key == before.incident_key
    assert await store.async_seen(ALICE, after.handle)
    await store.async_close()
    store = await ctx.open(hass, initialize=False)
    assert store is not None
    assert await store.async_refresh()
    assert not await store.async_list(ALICE)


@pytest.mark.parametrize(
    "bad_data",
    [
        "not json",
        "{}",
        "null",
        '{"version":99,"key":"' + "a" * 64 + '","revisions":{}}',
        '{"version":99,"version":1,"key":"' + "a" * 64 + '","revisions":{}}',
    ],
)
async def test_corrupt_or_unknown_storage_never_bootstraps(
    hass: HomeAssistant, bad_data: str
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    await store.async_close()
    (path,) = files(hass)
    path.write_text(bad_data, encoding="utf-8")
    for initialize in (False, True):
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, initialize=initialize)
    assert path.read_text(encoding="utf-8") == bad_data


@pytest.mark.parametrize("error_at", ["refresh", "reservation", "handoff", "seen"])
async def test_write_failure_latches_closed(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, error_at: str
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    ctx.set(NORTH)
    method = attempts._Disk.write
    writes = 0
    error_index = {"refresh": 1, "reservation": 2, "handoff": 3, "seen": 4}[error_at]
    invoked = False

    def write(disk: attempts._Disk, data: attempts._State, *, create: bool = False) -> None:
        nonlocal writes
        writes += 1
        if writes == error_index:
            raise OSError("synthetic failure")
        method(disk, data, create=create)

    def output() -> attempts.Outcome:
        nonlocal invoked
        invoked = True
        return attempts.Outcome.HANDED_OFF

    monkeypatch.setattr(attempts._Disk, "write", write)
    assert await store.async_refresh() is (error_at != "refresh")
    result = await store.async_attempt(NORTH, ALICE, CHANNEL, output)
    assert invoked is (error_at in {"handoff", "seen"})
    if error_at == "seen":
        assert result is attempts.Outcome.HANDED_OFF
        (row,) = await store.async_list(ALICE)
        assert not await store.async_seen(ALICE, row.handle)
    else:
        assert result is (attempts.Outcome.UNKNOWN if error_at == "handoff" else None)
    assert not await store.async_refresh()
    assert not await store.async_list(ALICE)
    await store.async_close()
    restarted = await ctx.open(hass, initialize=False)
    assert restarted is not None
    assert await restarted.async_refresh()
    if invoked:
        assert await restarted.async_attempt(NORTH, ALICE, CHANNEL, send()) is None


async def test_cancel_between_reservation_and_handoff_holds_across_restart(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    ctx.set(NORTH)
    assert await store.async_refresh()
    entered = asyncio.Event()
    release = asyncio.Event()
    original = hass.async_add_executor_job

    async def gated(func: Callable[..., None], *args: object) -> None:
        await original(func, *args)
        entered.set()
        await release.wait()

    with monkeypatch.context() as patch:
        patch.setattr(hass, "async_add_executor_job", gated)
        task = asyncio.create_task(
            store.async_attempt(NORTH, ALICE, CHANNEL, lambda: pytest.fail("unexpected handoff"))
        )
        await asyncio.wait_for(entered.wait(), 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        close = asyncio.create_task(store.async_close())
        await asyncio.sleep(0)
        assert not close.done()
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, initialize=False)
        release.set()
        await close
    assert not await store.async_refresh()
    reopened = await ctx.open(hass, initialize=False)
    assert reopened is not None
    assert await reopened.async_refresh()
    assert await reopened.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    (row,) = await reopened.async_list(ALICE)
    assert row.outcome is attempts.Outcome.UNKNOWN


async def test_policy_changed_during_reservation_prevents_handoff(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    original = hass.async_add_executor_job

    async def revoke(func: Callable[..., None], *args: object) -> None:
        await original(func, *args)
        ctx.alice_bound = False
        ctx.snapshot = None

    with monkeypatch.context() as patch:
        patch.setattr(hass, "async_add_executor_job", revoke)
        assert (
            await store.async_attempt(
                NORTH, ALICE, CHANNEL, lambda: pytest.fail("unexpected handoff")
            )
            is None
        )
    ctx.alice_bound = True
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None


async def test_retention_capacity_is_a_hold_not_an_eviction(
    monkeypatch: pytest.MonkeyPatch, backend: tuple[Context, attempts.Attempts]
) -> None:
    ctx, store = backend
    monkeypatch.setattr(attempts, "_MAX_INCIDENTS", 1)
    monkeypatch.setattr(attempts, "_MAX_ATTEMPTS_PER_REVISION", 1)
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    assert (
        await store.async_attempt(NORTH, BOB, CHANNEL, lambda: pytest.fail("overflow delivered"))
        is None
    )
    ctx.set(SOUTH)
    assert not await store.async_refresh()
    assert await store.async_attempt(SOUTH, ALICE, CHANNEL, send()) is None
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None


async def test_private_minimised_storage_and_entry_scope(hass: HomeAssistant) -> None:
    ctx = Context(now=monotonic())
    a = await ctx.open(hass)
    b = await ctx.open(hass, entry="synthetic-other-entry")
    assert a is not None and b is not None
    ctx.set(NORTH)
    for store in (a, b):
        assert await store.async_refresh()
        assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (first,) = await a.async_list(ALICE)
    (second,) = await b.async_list(ALICE)
    assert first.incident_key != second.incident_key
    assert not await b.async_seen(ALICE, first.handle)
    for path in files(hass):
        raw = path.read_text(encoding="utf-8")
        assert json.loads(raw)["version"] == 1
        for private in (
            ALICE,
            BOB,
            ENTRY,
            NORTH.source_id,
            NORTH.issuer,
            NORTH.feed,
            NORTH.instructions,
            NORTH.affected_area,
            NORTH.action_link,
            first.handle,
            second.handle,
        ):
            assert private not in raw


@pytest.mark.parametrize(
    "malformed",
    [
        "key",
        "index",
        "number",
        "outcome",
        "seen_type",
        "seen_duplicate",
        "revision",
        "bytes",
        "mode",
    ],
)
async def test_reject_invalid_nested_journal(hass: HomeAssistant, malformed: str) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (row,) = await store.async_list(ALICE)
    assert await store.async_seen(ALICE, row.handle)
    assert await store.async_attempt(NORTH, BOB, CHANNEL, send())
    await store.async_close()
    (path,) = files(hass)
    data = json.loads(path.read_text(encoding="utf-8"))
    (revision,) = data["revisions"].values()
    if malformed == "key":
        data["key"] = "too short"
    elif malformed == "index":
        revision["attempts"] = []
    elif malformed == "number":
        revision["source_time"] = False
    elif malformed == "outcome":
        next(iter(revision["attempts"].values()))["outcome"] = {"synthetic": 1}
    elif malformed == "seen_type":
        revision["seen"] = {}
    elif malformed == "seen_duplicate":
        revision["seen"] *= 2
    elif malformed == "revision":
        revision["number"] = 11
    if malformed == "mode":
        path.chmod(0o644)
    path.write_text(
        " " * (attempts._MAX_BYTES + 1) if malformed == "bytes" else json.dumps(data),
        encoding="utf-8",
    )
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, initialize=False)


async def test_seen_stops_channels_for_only_this_principal(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (row,) = await store.async_list(ALICE)
    assert await store.async_seen(ALICE, row.handle)
    assert await store.async_attempt(NORTH, ALICE, "synthetic-channel-2", send()) is None
    assert await store.async_attempt(NORTH, BOB, "synthetic-channel-2", send())


async def test_removal_error_remains_closed(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None

    def failed(_disk: attempts._Disk) -> None:
        raise OSError("synthetic remove failure")

    with monkeypatch.context() as patch:
        patch.setattr(attempts._Disk, "remove", failed)
        with pytest.raises(attempts.AttemptsUnavailable):
            await store.async_remove()
        assert not await store.async_refresh()
    await store.async_remove()
    await store.async_remove()


async def test_cancel_open_excludes_a_second_writer(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Context()
    started = asyncio.Event()
    release = asyncio.Event()
    original = hass.async_add_executor_job

    async def gate(func: Callable[..., attempts._State], *args: object) -> attempts._State:
        result = await original(func, *args)
        started.set()
        await release.wait()
        return result

    with monkeypatch.context() as patch:
        patch.setattr(hass, "async_add_executor_job", gate)
        task = asyncio.create_task(ctx.open(hass))
        await asyncio.wait_for(started.wait(), 3)
        task.cancel()
        await asyncio.sleep(0)
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, initialize=False)
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert await ctx.open(hass, initialize=False)


async def test_size_ceiling_and_invalid_entry(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx = Context()
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, entry="")
    monkeypatch.setattr(attempts, "_MAX_BYTES", 1)
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


async def test_unverified_handoff_stays_unknown(backend: tuple[Context, attempts.Attempts]) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert (
        await store.async_attempt(NORTH, ALICE, CHANNEL, send(attempts.Outcome.UNKNOWN))
        is attempts.Outcome.UNKNOWN
    )
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
