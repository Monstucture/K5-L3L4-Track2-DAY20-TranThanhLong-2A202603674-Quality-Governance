from datetime import datetime

from duckdb import DuckDBPyConnection

from lib.clock import parse_utc
from lib.db import compare_groups, compare_orders
from lib.silver_rules import group_by_key
from lib.types import DedupResult, Event, GateResult


def validate_envelope(raw: object) -> str | None:
    if not isinstance(raw, dict) or raw.get("op") not in ("c", "u"):
        return "BAD_OP"
    after = raw.get("after")
    if not isinstance(after, dict):
        return "MISSING_AFTER"
    source = raw.get("source")
    if not isinstance(source, dict):
        return "MISSING_SOURCE"

    order_id = after.get("order_id")
    if not isinstance(order_id, str) or not order_id.strip():
        return "EMPTY_ORDER_ID"

    source_seq = source.get("source_seq")
    if (
        isinstance(source_seq, bool)
        or not isinstance(source_seq, int)
        or source_seq < 0
        or source_seq >= 2**63
    ):
        return "BAD_SOURCE_SEQ"

    for ts in (after.get("event_at"), raw.get("ingest_ts")):
        if not isinstance(ts, str):
            return "BAD_TIMESTAMP"
        try:
            parse_utc(ts)
        except ValueError:
            return "BAD_TIMESTAMP"

    ingest_id = raw.get("ingest_id")
    if not isinstance(ingest_id, str) or not ingest_id.strip():
        return "BAD_INGEST_ID"

    return None


def deduplicate(events: list[Event]) -> DedupResult:
    kept: list[Event] = []
    replayed_ids: list[str] = []
    quarantined_ids: list[str] = []

    for _key, group in sorted(group_by_key(events).items(), key=lambda item: item[0]):
        ordered = sorted(group, key=lambda e: (e.ingest_ts, e.ingest_id))
        first_payload = ordered[0].payload
        if any(e.payload != first_payload for e in ordered[1:]):
            quarantined_ids.extend(e.ingest_id for e in ordered)
        else:
            kept.append(ordered[0])
            replayed_ids.extend(e.ingest_id for e in ordered[1:])

    return DedupResult(
        kept=kept,
        replayed_ids=sorted(replayed_ids),
        quarantined_ids=sorted(quarantined_ids),
    )


def reconcile(con: DuckDBPyConnection, candidate_id: str, cutoff: datetime) -> GateResult:
    upstream_hold, silver_count, group_diffs = compare_groups(con, candidate_id, cutoff)
    order_diffs = compare_orders(con, candidate_id, cutoff)

    if upstream_hold:
        decision, reason = "HOLD", "UPSTREAM_HOLD"
    elif silver_count == 0:
        decision, reason = "HOLD", "EMPTY_SILVER"
    elif group_diffs or order_diffs:
        decision, reason = "HOLD", "GROUP_MISMATCH"
    else:
        decision, reason = "PUBLISH", "RECONCILED"

    return GateResult(
        decision=decision,
        reason=reason,
        group_diffs=group_diffs,
        order_diffs=order_diffs,
    )