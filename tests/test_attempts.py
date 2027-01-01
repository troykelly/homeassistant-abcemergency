"""Synthetic tests for the private warning-attempt backend."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from stat import S_IMODE
from threading import Event
from time import monotonic
from typing import cast

import pytest
from atomicwrites import AtomicWriter
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components import abcemergency
from custom_components.abcemergency import _attempts as attempts
from custom_components.abcemergency.const import DOMAIN
from custom_components.abcemergency.coordinator import STORAGE_KEY_PREFIX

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
    for entry_id in (ENTRY, "synthetic-other-entry"):
        add_entry(hass, entry_id)


def add_entry(
    hass: HomeAssistant, entry_id: str, *, disabled: bool = False, domain: str = DOMAIN
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=domain,
        entry_id=entry_id,
        disabled_by=ConfigEntryDisabler.USER if disabled else None,
    )
    entry.add_to_hass(hass)
    return entry


def journal_path(hass: HomeAssistant, entry_id: str) -> Path:
    key = sha256(entry_id.encode()).hexdigest()
    return Path(hass.config.path(".storage", f"abcemergency.attempts.{key}"))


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


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("instructions", ""),
        ("instructions", " \t"),
        ("instructions", "\u200b"),
        ("instructions", "synthetic instructions "),
        ("instructions", ["bad"]),
        ("affected_area", ""),
        ("affected_area", "area\x00"),
        ("action_link", "  "),
        ("action_link", 1),
        ("tier", []),
        ("relation", {}),
    ],
)
async def test_incomplete_update_does_not_replace_seen_revision(
    backend: tuple[Context, attempts.Attempts], hass: HomeAssistant, field: str, value: object
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (row,) = await store.async_list(ALICE)
    assert await store.async_seen(ALICE, row.handle)
    path = journal_path(hass, ENTRY)
    before = path.read_bytes()
    ctx.set(SOUTH, replace(NORTH, source_time=11, **{field: value}))
    assert not await store.async_refresh()
    assert path.read_bytes() == before
    assert await store.async_attempt(SOUTH, ALICE, CHANNEL, send()) is None
    ctx.set(replace(NORTH, source_time=12))
    assert await store.async_refresh()
    assert await store.async_attempt(replace(NORTH, source_time=12), ALICE, CHANNEL, send()) is None
    assert not await store.async_list(ALICE)


async def test_attempt_rejects_non_integer_clock_and_mutable_collection(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    invalid = replace(NORTH, source_time=10.0)
    assert await store.async_attempt(invalid, ALICE, CHANNEL, send()) is None
    ctx.snapshot = attempts.Snapshot("g1", 610, [NORTH])
    assert not await store.async_refresh()


async def test_time_type_change_invalidates_current_claim(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    (row,) = await store.async_list(ALICE)
    # A float compares equal to the accepted integer, but cannot qualify.
    ctx.set(replace(NORTH, source_time=10.0))
    assert not await store.async_seen(ALICE, row.handle)
    ctx.set(NORTH)
    assert await store.async_refresh()
    (current,) = await store.async_list(ALICE)
    assert current.handle != row.handle


@pytest.mark.parametrize("field", ["issuer", "feed"])
async def test_source_namespace_drift_never_rearms_after_restart(
    hass: HomeAssistant, field: str
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    drift = replace(NORTH, **{field: "another"}, source_time=11)
    for pair in ((NORTH, drift), (drift, NORTH)):
        ctx.set(*pair)
        assert not await store.async_refresh()
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    ctx.set()
    assert await store.async_refresh()
    await store.async_close()
    store = await ctx.open(hass, initialize=False)
    assert store is not None
    ctx.set(SOUTH, drift)
    assert not await store.async_refresh()
    assert await store.async_attempt(drift, ALICE, CHANNEL, send()) is None
    assert await store.async_attempt(SOUTH, ALICE, CHANNEL, send()) is None
    independent = replace(drift, source_id="another-id")
    ctx.set(independent, NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(independent, ALICE, CHANNEL, send())
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    changed = replace(NORTH, source_time=11, instructions="new instructions")
    ctx.set(changed)
    assert await store.async_refresh()
    assert await store.async_attempt(changed, ALICE, CHANNEL, send())
    (row,) = await store.async_list(ALICE)
    assert row.revision == 2
    await store.async_close()


@pytest.mark.parametrize("field", ["issuer", "feed", "source_id"])
@pytest.mark.parametrize("value", [" ", " padded", "trailing\n", "embedded\x00", "\ud800"])
async def test_noncanonical_source_evidence_holds(
    backend: tuple[Context, attempts.Attempts], field: str, value: str
) -> None:
    ctx, store = backend
    ctx.set(replace(NORTH, **{field: value}))
    assert not await store.async_refresh()


@pytest.mark.parametrize("damage", ["scope", "entry", "key", "lost_record", "lost_checksum"])
async def test_valid_json_damage_cannot_rearm(hass: HomeAssistant, damage: str) -> None:
    ctx = Context()
    ctx.set(NORTH)
    store = await ctx.open(hass)
    assert store is not None and await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    await store.async_close()
    path = journal_path(hass, ENTRY)
    original = path.read_bytes()
    data = json.loads(original)
    (revision,) = data["revisions"].values()
    records = revision["attempts"]
    if damage == "scope":
        (scope,) = records
        changed = f"{int(scope, 16) ^ 1:064x}"
        records[changed] = records.pop(scope)
    elif damage == "entry":
        other = await ctx.open(hass, entry="synthetic-other-entry")
        assert other is not None
        await other.async_close()
        data = json.loads(journal_path(hass, "synthetic-other-entry").read_bytes())
    elif damage == "key":
        data["key"] = f"{int(data['key'], 16) ^ 1:064x}"
    elif damage == "lost_record":
        records.clear()
    else:
        data.pop("checksum", None)
    path.write_text(json.dumps(data))
    damaged = path.read_bytes()
    for initialize in (False, True):
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, initialize=initialize)
        assert path.read_bytes() == damaged
    path.write_bytes(original)
    restored = await ctx.open(hass, initialize=False)
    assert restored is not None and await restored.async_refresh()
    assert await restored.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    await restored.async_close()


@pytest.mark.parametrize("after_replace", [False, True])
async def test_private_reservation_write_failure(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    after_replace: bool,
) -> None:
    """Neither a failed rename nor an ambiguous commit may log a journal identity."""
    ctx = Context()
    ctx.set(NORTH)
    store = await ctx.open(hass)
    assert store is not None and await store.async_refresh()
    path = journal_path(hass, ENTRY)
    before = path.read_bytes()
    commit = AtomicWriter.commit

    def fail(writer: AtomicWriter, stream: object) -> None:
        if after_replace:
            commit(writer, stream)
        raise OSError(5, "synthetic storage failure", str(path))

    with monkeypatch.context() as patch:
        patch.setattr(AtomicWriter, "commit", fail)
        assert (
            await store.async_attempt(NORTH, ALICE, CHANNEL, lambda: pytest.fail("handoff")) is None
        )
    assert not store.available
    await store.async_close()
    assert (before != path.read_bytes()) is after_replace
    assert S_IMODE(path.stat().st_mode) == 0o600
    restored = await ctx.open(hass, initialize=False)
    assert restored is not None and await restored.async_refresh()
    if after_replace:
        (row,) = await restored.async_list(ALICE)
        assert row.outcome is attempts.Outcome.UNKNOWN
        assert (
            await restored.async_attempt(NORTH, ALICE, CHANNEL, lambda: pytest.fail("duplicate"))
            is None
        )
    else:
        assert await restored.async_list(ALICE) == ()
    await restored.async_close()
    assert path.name not in caplog.text
    assert "synthetic storage failure" not in caplog.text


async def test_v2_upgrade_before_use(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = Context()
    ctx.set(NORTH)
    store = await ctx.open(hass)
    assert store is not None and await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send(attempts.Outcome.UNKNOWN))
    await store.async_close()
    path = journal_path(hass, ENTRY)
    legacy = json.loads(path.read_bytes())
    legacy.pop("checksum", None)
    legacy["version"] = 2
    path.write_text(json.dumps(legacy))
    before = path.read_bytes()

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError

    with monkeypatch.context() as patch:
        patch.setattr(AtomicWriter, "commit", fail)
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, initialize=False)
    assert path.read_bytes() == before
    for _ in range(2):
        store = await ctx.open(hass, initialize=False)
        assert store is not None and await store.async_refresh()
        upgraded = json.loads(path.read_bytes())
        assert upgraded["version"] == 3 and upgraded["checksum"]
        assert upgraded["revisions"] == legacy["revisions"]
        assert await store.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
        (row,) = await store.async_list(ALICE)
        assert row.outcome is attempts.Outcome.UNKNOWN
        await store.async_close()


async def test_legacy_scope_requires_exact_reobservation(hass: HomeAssistant) -> None:
    ctx = Context()
    journal = await ctx.open(hass)
    assert journal is not None
    ctx.set(NORTH, SOUTH)
    assert await journal.async_refresh()
    assert await journal.async_attempt(NORTH, ALICE, CHANNEL, send())
    await journal.async_close()
    path = journal_path(hass, ENTRY)
    legacy = json.loads(path.read_bytes())
    legacy["version"] = 1
    legacy.pop("checksum")
    for revision in legacy["revisions"].values():
        revision.pop("source", None)
    path.write_text(json.dumps(legacy))
    before = path.read_bytes()
    journal = await ctx.open(hass, initialize=False)
    assert journal is not None
    ctx.set(replace(NORTH, issuer="another"), SOUTH)
    assert not await journal.async_refresh()
    ctx.set(NORTH)
    assert not await journal.async_refresh()
    assert path.read_bytes() == before
    ctx.set(SOUTH, NORTH)
    assert await journal.async_refresh()
    assert json.loads(path.read_bytes())["version"] == 3
    assert await journal.async_attempt(NORTH, ALICE, CHANNEL, send()) is None
    await journal.async_close()
    data = json.loads(path.read_bytes())
    # Malformed legacy mappings still need semantic checks after migration.
    data["version"] = 2
    data.pop("checksum")
    a, b = data["revisions"].values()
    a["source"], b["source"] = b["source"], a["source"]
    path.write_text(json.dumps(data))
    journal = await ctx.open(hass, initialize=False)
    assert journal is not None
    assert not await journal.async_refresh()
    await journal.async_close()
    b["source"] = a["source"]
    path.write_text(json.dumps(data))
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass, initialize=False)


async def test_mismatched_source_digest_holds_on_reobservation(hass: HomeAssistant) -> None:
    ctx = Context()
    ctx.set(NORTH)
    journal = await ctx.open(hass)
    assert journal is not None and await journal.async_refresh()
    await journal.async_close()
    path = journal_path(hass, ENTRY)
    data = json.loads(path.read_bytes())
    data["version"] = 2
    data.pop("checksum")
    (row,) = data["revisions"].values()
    row["source"] = "f" * 64
    path.write_text(json.dumps(data))
    journal = await ctx.open(hass, initialize=False)
    assert journal is not None
    assert not await journal.async_refresh()
    await journal.async_close()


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


class SnapshotSubclass(attempts.Snapshot):
    def __eq__(self, other: object) -> bool:
        return True


class GenerationSubclass(str):
    def encode(self, encoding: str = "utf-8", errors: str = "strict") -> bytes:
        pytest.fail("must not encode a generation subclass")


class DeadlineSubclass(float):
    def __eq__(self, other: object) -> bool:
        return True


class IntegerDeadlineSubclass(int): ...


@pytest.mark.parametrize(
    "generation",
    [42, b"generation", GenerationSubclass("g1"), "\ud800", "", "x" * 257],
    ids=["int", "bytes", "subclass", "surrogate", "empty", "overlong"],
)
async def test_journal_rejects_unsafe_generation(
    backend: tuple[Context, attempts.Attempts], generation: object
) -> None:
    ctx, store = backend
    ctx.snapshot = attempts.Snapshot(cast(str, generation), 610, (NORTH,))
    assert not await store.async_refresh()
    assert not await store.async_list(ALICE)


@pytest.mark.parametrize(
    "deadline",
    [
        True,
        "610",
        10**400,
        float("nan"),
        float("inf"),
        10,
        DeadlineSubclass(610),
        IntegerDeadlineSubclass(610),
    ],
    ids=["bool", "str", "overflow", "nan", "infinite", "expired", "float-subclass", "int-subclass"],
)
async def test_journal_rejects_invalid_deadline(
    backend: tuple[Context, attempts.Attempts], deadline: object
) -> None:
    ctx, store = backend
    ctx.now = 0
    if type(deadline) is int and deadline == 10:
        ctx.now = 10  # Exact expiry is also ineligible.
    ctx.snapshot = attempts.Snapshot("g1", cast(float, deadline), (NORTH,))
    assert not await store.async_refresh()


async def test_journal_accepts_exact_integer_deadline(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    ctx, store = backend
    ctx.snapshot = attempts.Snapshot("g\N{SNOWMAN}", 610, (NORTH,))
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())


@pytest.mark.parametrize("invalid", ["snapshot", "generation", "deadline"])
async def test_invalid_snapshot_at_reservation_cannot_compare_equal(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    backend: tuple[Context, attempts.Attempts],
    invalid: str,
) -> None:
    ctx, store = backend
    ctx.set(NORTH)
    assert await store.async_refresh()
    original = hass.async_add_executor_job

    async def invalidate(func: Callable[..., None], *args: object) -> None:
        await original(func, *args)
        assert ctx.snapshot is not None
        generation, deadline, warnings = (
            ctx.snapshot.generation,
            ctx.snapshot.valid_until,
            ctx.snapshot.warnings,
        )
        cls = SnapshotSubclass if invalid == "snapshot" else attempts.Snapshot
        ctx.snapshot = cls(
            GenerationSubclass(generation) if invalid == "generation" else generation,
            DeadlineSubclass(deadline) if invalid == "deadline" else deadline,
            warnings,
        )

    with monkeypatch.context() as patch:
        patch.setattr(hass, "async_add_executor_job", invalidate)
        assert (
            await store.async_attempt(NORTH, ALICE, CHANNEL, lambda: pytest.fail("unsafe handoff"))
            is None
        )
    assert not await store.async_list(ALICE)
    ctx.set(NORTH)
    assert await store.async_refresh()
    (row,) = await store.async_list(ALICE)
    assert row.outcome is attempts.Outcome.UNKNOWN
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
        assert json.loads(raw)["version"] == 3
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


@pytest.fixture
async def loop_errors() -> AsyncIterator[list[dict[str, object]]]:
    """Capture even retrieved failures reported by shield (CPython issue 156321)."""
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    errors: list[dict[str, object]] = []

    def capture(_: asyncio.AbstractEventLoop, context: dict[str, object]) -> None:
        errors.append(context)

    loop.set_exception_handler(capture)
    try:
        yield errors
    finally:
        loop.set_exception_handler(previous)


async def test_cancel_open_drains_late_private_failure(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    loop_errors: list[dict[str, object]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed executor read must not expose its path or release ownership early."""
    ctx = Context()
    pending: asyncio.Future[attempts._State] = asyncio.get_running_loop().create_future()
    submitted = asyncio.Event()

    def submit(func: Callable[[], attempts._State]) -> asyncio.Future[attempts._State]:
        assert not submitted.is_set()
        submitted.set()
        return pending

    with monkeypatch.context() as patch:
        patch.setattr(hass, "async_add_executor_job", submit)
        opening = asyncio.create_task(ctx.open(hass))
        await asyncio.wait_for(submitted.wait(), 3)
        opening.cancel()
        await asyncio.sleep(0)
        assert not opening.done() and not pending.done()
        with pytest.raises(attempts.AttemptsUnavailable):
            await asyncio.wait_for(ctx.open(hass), 3)
        pending.set_exception(OSError("synthetic-private-journal-path"))
        with pytest.raises(asyncio.CancelledError):
            await opening
    assert not loop_errors
    assert "synthetic-private-journal-path" not in caplog.text
    assert not files(hass)
    retry = await ctx.open(hass)
    assert retry is not None
    await retry.async_close()


@pytest.mark.parametrize("cancellations", [1, 3])
async def test_cancel_open_excludes_a_second_writer(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, cancellations: int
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
        try:
            for _ in range(cancellations):
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
                with pytest.raises(attempts.AttemptsUnavailable):
                    await asyncio.wait_for(ctx.open(hass, initialize=False), 3)
        finally:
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


@pytest.mark.parametrize("kind", ["valid", "unreadable", "corrupt", "absent"])
async def test_ha_deletion_only_unlinks_the_target_journal(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """HA deletes even a disabled entry without opening or initializing a journal."""
    entry = add_entry(hass, "synthetic-disabled", disabled=True)
    target = journal_path(hass, entry.entry_id)
    ctx = Context()
    neighbor = await ctx.open(hass, entry="synthetic-other-entry")
    assert neighbor is not None
    ctx.set(SOUTH)
    assert await neighbor.async_refresh()
    if kind == "valid":
        # A copy from the neighbour would have the wrong entry checksum.
        disk = attempts._Disk(target)
        initial = await hass.async_add_executor_job(disk.load, True)
        assert await hass.async_add_executor_job(disk.load, False) == initial
    elif kind in {"unreadable", "corrupt"}:
        target.write_bytes(b"invalid synthetic bytes")
        target.chmod(0o000 if kind == "unreadable" else 0o600)

    def no_load(_disk: attempts._Disk, _initialize: bool) -> attempts._State:
        pytest.fail("entry deletion must not load or create an attempts store")

    monkeypatch.setattr(attempts._Disk, "load", no_load)
    assert await hass.config_entries.async_remove(entry.entry_id) == {"require_restart": False}
    assert hass.config_entries.async_get_entry(entry.entry_id) is None
    assert not target.exists()
    assert files(hass) == [journal_path(hass, "synthetic-other-entry")]
    assert await neighbor.async_refresh()


@pytest.mark.parametrize("boundary", ["open", "reservation"])
async def test_ha_deletion_drains_pending_owner_before_unlink(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, boundary: str
) -> None:
    """Remove cannot return before I/O drains or permit output from a stale owner."""
    ctx = Context()
    ctx.set(NORTH)
    target = journal_path(hass, ENTRY)
    entered = asyncio.Event()
    release = asyncio.Event()
    hook_started = asyncio.Event()
    orig = hass.async_add_executor_job
    store = await ctx.open(hass) if boundary == "reservation" else None
    if store is not None:
        assert await store.async_refresh()

    async def gated(func: Callable[..., object], *args: object) -> object:
        entered.set()
        await release.wait()
        return await orig(func, *args)

    with monkeypatch.context() as patch:
        # Gate only the owner invocation, not HA's actual config-entry deletion.
        patch.setattr(hass, "async_add_executor_job", gated)
        operation = asyncio.create_task(
            store.async_attempt(NORTH, ALICE, CHANNEL, lambda: pytest.fail("handoff after removal"))
            if store is not None
            else ctx.open(hass)
        )
        await asyncio.wait_for(entered.wait(), 5)
    original_hook = abcemergency.async_remove_entry

    async def observed_hook(owner: HomeAssistant, entry: MockConfigEntry) -> None:
        hook_started.set()
        await original_hook(owner, entry)

    monkeypatch.setattr(abcemergency, "async_remove_entry", observed_hook)
    removal = asyncio.create_task(hass.config_entries.async_remove(ENTRY))
    try:
        await asyncio.wait_for(hook_started.wait(), 5)
        assert not removal.done()
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass)
    finally:
        release.set()
        results = await asyncio.gather(operation, removal, return_exceptions=True)
    assert results[1] == {"require_restart": False}
    if store is not None:
        assert results[0] is None
        assert not await store.async_refresh()
    else:
        assert isinstance(results[0], attempts.AttemptsUnavailable)
    assert hass.config_entries.async_get_entry(ENTRY) is None
    assert not target.exists()
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


async def test_enabled_open_rejects_missing_or_foreign_config_entry(hass: HomeAssistant) -> None:
    ctx = Context()
    add_entry(hass, "synthetic-foreign", domain="fake_domain")
    for entry_id in ("synthetic-unregistered", "synthetic-foreign"):
        assert await ctx.open(hass, entry=entry_id, enabled=False) is None
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass, entry=entry_id)
    assert not files(hass)


async def test_ha_deletion_logs_sanitized_unlink_failure_and_blocks_reopen(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    journal = journal_path(hass, ENTRY)

    def failed(_disk: attempts._Disk) -> None:
        raise PermissionError("private synthetic path")

    monkeypatch.setattr(attempts._Disk, "remove", failed)
    assert await hass.config_entries.async_remove(ENTRY) == {"require_restart": False}
    assert journal.exists()
    assert "Could not remove the private ABC Emergency attempts journal" in caplog.text
    assert "private synthetic path" not in caplog.text
    assert not await store.async_refresh()
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


@pytest.mark.parametrize("boundary", ["close", "remove"])
@pytest.mark.parametrize("caller", ["waiting", "concurrent", "cancelled"])
async def test_entry_hook_contains_private_journal_failure(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    hass_storage: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    boundary: str,
    caller: str,
) -> None:
    """One failed removal stays private and fenced, but history and retry still work."""
    entry = hass.config_entries.async_get_entry(ENTRY)
    assert entry is not None
    ctx = Context()
    owner = await ctx.open(hass)
    assert owner is not None
    other = "synthetic-other-entry"
    neighbor = await ctx.open(hass, entry=other)
    assert neighbor is not None
    journal = journal_path(hass, ENTRY)
    history = f"{STORAGE_KEY_PREFIX}_{ENTRY}"
    hass_storage[history] = {"synthetic": "history"}
    entered = asyncio.Event()
    release = asyncio.Event()
    closes = 0
    unlinks: list[Path] = []
    secret = f"synthetic-private-token {journal} {ENTRY}"

    async def close() -> None:
        nonlocal closes
        closes += 1
        entered.set()
        await release.wait()
        if boundary == "close":
            raise RuntimeError(secret)
        await original_close()

    def remove(disk: attempts._Disk) -> None:
        unlinks.append(disk.path)
        raise RuntimeError(secret)

    original_close = owner.async_close
    with monkeypatch.context() as patch:
        patch.setattr(owner, "async_close", close)
        patch.setattr(attempts._Disk, "remove", remove)
        first = asyncio.create_task(abcemergency.async_remove_entry(hass, entry))
        callers = [first]
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if caller == "concurrent":
                second = asyncio.create_task(abcemergency.async_remove_entry(hass, entry))
                callers.append(second)
                await asyncio.sleep(0)
                assert not second.done()
            elif caller == "cancelled":
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
        finally:
            release.set()
            results = await asyncio.gather(*callers, return_exceptions=True)
            await hass.async_block_till_done()

    if caller != "cancelled":
        assert results == [None] * len(callers)
    assert closes == 1
    assert unlinks == ([] if boundary == "close" else [journal])
    assert journal.exists()
    assert history not in hass_storage
    assert not owner.available
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)
    assert caplog.messages.count("Could not remove the private ABC Emergency attempts journal") == 1
    assert "synthetic-private-token" not in caplog.text
    assert str(journal) not in caplog.text
    assert all(record.exc_info is None for record in caplog.records if record.levelname == "ERROR")

    await abcemergency.async_remove_entry(hass, entry)
    assert not journal.exists()
    assert journal_path(hass, other).exists()
    assert neighbor.available
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


@pytest.mark.parametrize("cancel_removal", [False, True])
async def test_removal_retries_after_failed_pending_write(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    hass_storage: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    cancel_removal: bool,
) -> None:
    """A real executor failure blocks the first unlink, not explicit retry."""
    entry = hass.config_entries.async_get_entry(ENTRY)
    assert entry is not None
    ctx = Context()
    owner = await ctx.open(hass)
    other = "synthetic-other-entry"
    neighbor = await ctx.open(hass, entry=other)
    assert owner is not None and neighbor is not None
    journal = journal_path(hass, ENTRY)
    history = f"{STORAGE_KEY_PREFIX}_{ENTRY}"
    hass_storage[history] = {"synthetic": "history"}
    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    release = Event()

    def fail_write(_disk: attempts._Disk, _state: attempts._State) -> None:
        loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
        raise RuntimeError(f"synthetic-private-token {journal}")

    monkeypatch.setattr(attempts._Disk, "write", fail_write)
    ctx.set(NORTH)
    refresh = asyncio.create_task(owner.async_refresh())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        removal = asyncio.create_task(abcemergency.async_remove_entry(hass, entry))
        await asyncio.sleep(0)
        assert not owner.available
        refresh.cancel()
        with pytest.raises(asyncio.CancelledError):
            await refresh
        assert journal.exists()
        assert not removal.done()
        if cancel_removal:
            removal.cancel()
            with pytest.raises(asyncio.CancelledError):
                await removal
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass)
    finally:
        release.set()
        await hass.async_block_till_done()

    if not cancel_removal:
        await removal
    assert journal.exists()
    assert history not in hass_storage
    assert caplog.messages.count("Could not remove the private ABC Emergency attempts journal") == 1
    assert "synthetic-private-token" not in caplog.text
    assert not await owner.async_refresh()
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)

    await abcemergency.async_remove_entry(hass, entry)
    assert not journal.exists()
    assert journal_path(hass, other).exists()
    assert neighbor.available
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


async def test_cancelled_removal_hook_keeps_single_unlink_and_retirement(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancellation cannot reopen a registered but retired entry or drop cleanup."""
    entry = hass.config_entries.async_get_entry(ENTRY)
    assert entry is not None
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    expected = journal_path(hass, ENTRY)
    unlink_started = asyncio.Event()
    release = asyncio.Event()
    count = 0
    original = hass.async_add_executor_job

    async def gated(func: Callable[..., None], *args: object) -> None:
        nonlocal count
        count += 1
        unlink_started.set()
        await release.wait()
        await original(func, *args)

    monkeypatch.setattr(hass, "async_add_executor_job", gated)
    removal = asyncio.create_task(attempts.async_remove_entry_journal(hass, entry))
    await asyncio.wait_for(unlink_started.wait(), 5)
    removal.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await removal
        with pytest.raises(attempts.AttemptsUnavailable):
            await ctx.open(hass)
        assert not await store.async_refresh()
        repeated = asyncio.create_task(attempts.async_remove_entry_journal(hass, entry))
        await asyncio.sleep(0)
        assert not repeated.done()
    finally:
        release.set()
    await repeated
    assert count == 1
    assert not expected.exists()
    assert hass.config_entries.async_get_entry(ENTRY) is entry
    with pytest.raises(attempts.AttemptsUnavailable):
        await ctx.open(hass)


@pytest.mark.parametrize("history_fails", [False, True])
async def test_ha_removal_cancellation_does_not_strand_history(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    hass_storage: dict[str, object],
    caplog: pytest.LogCaptureFixture,
    history_fails: bool,
) -> None:
    """The actual removal hook must finish both cleanups after cancellation."""
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    journal = journal_path(hass, ENTRY)
    history_key = f"{STORAGE_KEY_PREFIX}_{ENTRY}"
    hass_storage[history_key] = {"synthetic": "history"}
    entered = asyncio.Event()
    release = asyncio.Event()
    original = hass.async_add_executor_job

    if history_fails:

        async def failed_history(_hass: HomeAssistant, _entry_id: str) -> None:
            raise PermissionError("private history failure")

        monkeypatch.setattr(
            abcemergency.ABCEmergencyCoordinator, "async_remove_entry_storage", failed_history
        )

    async def gated(func: Callable[..., object], *args: object) -> object:
        if getattr(func, "__name__", "") == "remove":
            entered.set()
            await release.wait()
        return await original(func, *args)

    monkeypatch.setattr(hass, "async_add_executor_job", gated)
    removal = asyncio.create_task(hass.config_entries.async_remove(ENTRY))
    await asyncio.wait_for(entered.wait(), 5)
    removal.cancel()
    try:
        with pytest.raises(asyncio.CancelledError):
            await removal
    finally:
        release.set()
    await hass.async_block_till_done()
    assert not journal.exists()
    assert (history_key in hass_storage) is history_fails
    assert ("Could not finish ABC Emergency storage removal" in caplog.text) is history_fails
    assert "private history failure" not in caplog.text


async def test_absent_instructions_are_material_and_never_match_text(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    """None records that the source published none; it is not a wildcard (#304)."""
    context, journal = backend
    absent = replace(NORTH, instructions=None)
    context.set(absent)
    assert await journal.async_refresh()
    assert (
        await journal.async_attempt(absent, ALICE, CHANNEL, send()) is attempts.Outcome.HANDED_OFF
    )
    assert await journal.async_attempt(absent, ALICE, CHANNEL, send()) is None
    (row,) = await journal.async_list(ALICE)
    assert await journal.async_seen(ALICE, row.handle)

    # The current evidence says none, so a claim carrying text is refused.
    assert await journal.async_attempt(NORTH, ALICE, CHANNEL, send()) is None

    published = replace(absent, source_time=11, instructions="None")
    context.set(published)
    assert await journal.async_refresh()
    assert (
        await journal.async_attempt(published, ALICE, CHANNEL, send())
        is attempts.Outcome.HANDED_OFF
    )
    (row,) = await journal.async_list(ALICE)
    assert row.revision == 2


@pytest.mark.parametrize(
    ("before", "after"), [(None, NORTH.instructions), (NORTH.instructions, None)]
)
async def test_instruction_presence_change_at_the_same_source_time_holds(
    backend: tuple[Context, attempts.Attempts], before: str | None, after: str | None
) -> None:
    """Text appearing or disappearing without a newer source time is a conflict (#304)."""
    context, journal = backend
    context.set(replace(NORTH, instructions=before))
    assert await journal.async_refresh()
    changed = replace(NORTH, instructions=after)
    context.set(changed)
    assert not await journal.async_refresh()
    assert await journal.async_attempt(changed, ALICE, CHANNEL, send()) is None


UNTIERED = replace(
    NORTH, tier="untiered", instructions=None, headline="Minor Flood Warning for Synthetic River"
)


async def test_untiered_headline_change_is_a_new_revision(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    """Without a tier, only the headline shows a minor flood becoming major (#304)."""
    context, journal = backend
    context.set(UNTIERED)
    assert await journal.async_refresh()
    assert await journal.async_attempt(UNTIERED, ALICE, CHANNEL, send())
    assert await journal.async_attempt(UNTIERED, ALICE, CHANNEL, send()) is None
    same_time = replace(UNTIERED, headline="Major Flood Warning for Synthetic River")
    context.set(same_time)
    assert not await journal.async_refresh()
    major = replace(same_time, source_time=11)
    context.set(major)
    assert await journal.async_refresh()
    assert await journal.async_attempt(major, ALICE, CHANNEL, send())
    (row,) = await journal.async_list(ALICE)
    assert row.revision == 2


@pytest.mark.parametrize(
    "bad",
    [
        replace(UNTIERED, headline=None),
        replace(UNTIERED, headline=""),
        replace(UNTIERED, headline=" padded"),
        replace(UNTIERED, headline="line\nbreak"),
        replace(UNTIERED, headline="x" * 16385),
        replace(UNTIERED, headline=cast(str, ["bad"])),
        replace(NORTH, headline="a tiered claim must not carry one"),
    ],
)
async def test_headline_is_required_only_without_a_tier(
    backend: tuple[Context, attempts.Attempts], bad: attempts.Warning
) -> None:
    context, journal = backend
    context.set(bad)
    assert not await journal.async_refresh()
    assert await journal.async_attempt(bad, ALICE, CHANNEL, send()) is None


async def test_gaining_a_tier_is_a_new_revision(
    backend: tuple[Context, attempts.Attempts],
) -> None:
    context, journal = backend
    context.set(UNTIERED)
    assert await journal.async_refresh()
    assert await journal.async_attempt(UNTIERED, ALICE, CHANNEL, send())
    tiered = replace(UNTIERED, tier="advice", headline=None, source_time=11)
    context.set(tiered)
    assert await journal.async_refresh()
    assert await journal.async_attempt(tiered, ALICE, CHANNEL, send())


async def test_restart_preserves_cosmetic_watermark(hass: HomeAssistant) -> None:
    """An older instruction change cannot supersede a newer cosmetic poll."""
    ctx = Context()
    store = await ctx.open(hass)
    assert store is not None
    ctx.set(NORTH)
    assert await store.async_refresh()
    assert await store.async_attempt(NORTH, ALICE, CHANNEL, send())
    ctx.set(replace(NORTH, source_time=12))
    assert await store.async_refresh()
    await store.async_close()
    restored = await ctx.open(hass, initialize=False)
    assert restored is not None
    stale = replace(NORTH, instructions="Synthetic change", source_time=11)
    ctx.set(stale)
    assert not await restored.async_refresh()
    assert await restored.async_attempt(stale, ALICE, CHANNEL, send()) is None
    current = replace(stale, source_time=13)
    ctx.set(current)
    assert await restored.async_refresh()
    assert await restored.async_attempt(current, ALICE, CHANNEL, send())
    (row,) = await restored.async_list(ALICE)
    assert row.revision == 2
    await restored.async_close()
