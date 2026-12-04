from collections import defaultdict, deque

from lib.runevent import column_lineage_facet, dataset, to_wire
from lib.types import ColumnEdge, ColumnRef, DatasetRef, ImpactResult, RunContext


def reachable(origin: ColumnRef, edges: set[ColumnEdge]) -> dict[ColumnRef, list[ColumnRef]]:
    """Cấp sẵn: duyệt theo chiều rộng, trả {cột tới được: đường đi từ origin}, kể cả origin."""
    neighbors = defaultdict(list)
    for edge in sorted(edges):
        neighbors[edge.source].append(edge.target)
    visited = {origin: [origin]}
    queue = deque([origin])
    while queue:
        node = queue.popleft()
        for child in neighbors[node]:
            if child not in visited:
                visited[child] = visited[node] + [child]
                queue.append(child)
    return visited


def build_run_event(context: RunContext, event_type: str, inputs: list[DatasetRef],
                    outputs: list[DatasetRef], column_edges: list[ColumnEdge]) -> dict:
    if event_type not in {"START", "COMPLETE", "FAIL"}:
        raise ValueError("Loại sự kiện lineage chưa được hỗ trợ")
    sources = [dataset(ref) for ref in sorted(inputs)]
    targets = (
        [dataset(ref, column_lineage_facet(ref, column_edges)) for ref in sorted(outputs)]
        if event_type == "COMPLETE"
        else []
    )
    return to_wire(context, event_type, sources, targets)


def trace_impact(events: list[dict], origin: ColumnRef, run_ids: set[str],
                 expected_edges: set[ColumnEdge]) -> ImpactResult:
    by_run: dict[str, list[dict]] = defaultdict(list)
    for event in events:
        run_id = event.get("run", {}).get("runId")
        if run_id in run_ids:
            by_run[run_id].append(event)

    observed: set[ColumnEdge] = set()
    for run_events in by_run.values():
        ordered = sorted(run_events, key=lambda e: e.get("eventTime", ""))
        if len(ordered) != 2:
            continue
        first, second = ordered
        if first.get("eventType") != "START" or second.get("eventType") != "COMPLETE":
            continue
        first_job = (first.get("job", {}).get("namespace"), first.get("job", {}).get("name"))
        second_job = (second.get("job", {}).get("namespace"), second.get("job", {}).get("name"))
        if first_job != second_job:
            continue

        for out in second.get("outputs", []):
            out_ns, out_name = out["namespace"], out["name"]
            fields = out.get("facets", {}).get("columnLineage", {}).get("fields", {})
            for field_name, field_meta in fields.items():
                target = ColumnRef(out_ns, out_name, field_name)
                for inp in field_meta.get("inputFields", []):
                    source = ColumnRef(inp["namespace"], inp["name"], inp["field"])
                    observed.add(ColumnEdge(source=source, target=target))

    observed_edges = sorted(observed)
    coverage = f"{len(observed & expected_edges)}/{len(expected_edges)}"

    confirmed = reachable(origin, observed)
    possible = reachable(origin, observed | expected_edges)

    impacts: dict[str, str] = {}
    paths: dict[str, list[ColumnRef]] = {}
    for col in sorted(possible.keys()):
        if col == origin:
            continue
        key = f"{col.name}/{col.field}"
        if col in confirmed:
            impacts[key] = "CONFIRMED_IMPACT"
            paths[key] = confirmed[col]
        else:
            impacts[key] = "POSSIBLE_IMPACT"
            paths[key] = possible[col]

    return ImpactResult(
        coverage=coverage,
        observed_edges=observed_edges,
        impacts=impacts,
        paths=paths,
    )