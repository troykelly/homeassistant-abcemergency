"""Entry-local, in-memory notification claims. No device delivery inference."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from secrets import token_hex

from homeassistant.core import ServiceCall, ServiceResponse
from homeassistant.util.json import JsonValueType

from .models import CoordinatorData, NotificationIncident

LIMIT = 4096


class Handoffs:
    """Keep run capabilities and successful action returns with their coordinator."""

    def __init__(self) -> None:
        """Start a distinct entry lifetime."""
        self.epoch = token_hex(16)
        self.sent: OrderedDict[tuple[str, int], None] = OrderedDict()
        self.claims: OrderedDict[str, tuple[str, str, str, int]] = OrderedDict()
        self.attempts: OrderedDict[tuple[str, int], int] = OrderedDict()
        self.selected: OrderedDict[str, int] = OrderedDict()
        self.withdrawn = False
        self.replay_needed = False
        self.write_sensor: Callable[[], None] | None = None
        self._replayed = False

    def replay(self) -> None:
        """Publish a new token without changing the feed snapshot."""
        if self.replay_needed and self.write_sensor is not None:
            self.replay_needed = False
            self._replayed = True
            self.write_sensor()

    def generation(self, publication: int) -> str:
        """Bind a trigger to the original entry and publication."""
        return f"{self.epoch}:{publication}" + (":ready" if self._replayed else "")

    def publish(self, publication: int, number: int) -> str:
        """Keep the selected notice identity for queued state triggers."""
        generation = self.generation(publication)
        self.selected[generation] = number
        self.selected.move_to_end(generation)
        if len(self.selected) > LIMIT:
            self.selected.popitem(last=False)
        return generation

    def handle(
        self, automation: str, call: ServiceCall, data: CoordinatorData, available: bool
    ) -> ServiceResponse:
        """Issue bounded offers or consume one previously issued capability."""
        generation = call.data.get("number")
        invalid: dict[str, JsonValueType] = {"sent": False, "identified": False}
        if not isinstance(generation, str) or not generation.startswith(f"{self.epoch}:"):
            return {**invalid, "stale": True} if call.data.get("acknowledge") is False else invalid
        run = call.context.id
        if call.data.get("acknowledge") is True:
            token = str(call.data.get("claim"))
            claim = self.claims.get(token)
            if not claim or claim[:3] != (automation, run, generation):
                return invalid
            del self.claims[token]
            self.attempts.pop((automation, claim[3]), None)
            self.sent[automation, claim[3]] = None
            if len(self.sent) > LIMIT:
                self.sent.popitem(last=False)
            return {"sent": True}
        if call.data.get("acknowledge") is not False:
            return invalid

        def issue(number: int) -> str:
            token = token_hex(16)
            self.claims[token] = (automation, run, generation, number)
            if len(self.claims) > LIMIT:
                self.claims.popitem(last=False)
            return token

        if not call.data.get("secondary"):
            # Only the trigger's exact publication can identify its warning.
            # A partial or failed refresh cannot confirm its withdrawal.
            number = self.selected.get(generation)
            if number is None:
                return {**invalid, "stale": True}
            sent = (automation, number) in self.sent
            return {
                "identified": True,
                "sent": sent,
                "claim": "" if sent else issue(number),
            }

        if (
            not available
            or data.feed_incomplete
            or data.handoff_id is None
            or generation != self.generation(data.publication)
        ):
            return invalid

        def priority(record: NotificationIncident) -> tuple[int, int, int, str]:
            number = record.notice_id or 0
            return (
                {"Emergency Warning": 0, "Watch and Act": 1}.get(
                    record.official_warning_tier or "", 2
                ),
                self.attempts.get((automation, number), 0),
                number,
                record.id,
            )

        pending = [
            record
            for record in data.secondary_notices
            if (automation, record.notice_id) not in self.sent
        ]
        offers = sorted(pending, key=priority)[:10]
        if len(pending) > 10:
            # Reserve one slot for the oldest eligible warning, even when
            # fresh higher-tier warnings occupy the other slots every poll.
            oldest = min(pending, key=lambda record: (priority(record)[1], priority(record)[2]))
            if oldest not in offers:
                offers[-1] = oldest
        records: list[JsonValueType] = []
        for record in offers:
            number = record.notice_id or 0
            self.attempts[automation, number] = data.publication
            self.attempts.move_to_end((automation, number))
            if len(self.attempts) > LIMIT:
                self.attempts.popitem(last=False)
            records.append(
                {
                    "id": record.id[:256],
                    "official_warning_tier": record.official_warning_tier,
                    "contains_point": record.contains_point,
                    "distance_km": round(record.distance_km, 1)
                    if record.distance_km is not None
                    else None,
                    "warning_url": record.warning_url
                    if len(record.warning_url or "") <= 1024
                    else None,
                    "headline": (record.headline or "")[:512],
                    "event_type": (record.event_type or "")[:128],
                    "claim": issue(number),
                }
            )
        return {"records": records}
