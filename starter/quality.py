from lib.types import BatchAction, RuleResult, RuleSpec

_ACTION_RANK: dict[BatchAction, int] = {
    "PASS": 0,
    "WARN": 1,
    "QUARANTINE": 2,
    "HOLD": 3,
}


def summarize_rule(rule: RuleSpec, eligible_count: int, bad_ids: list[str]) -> RuleResult:
    unique_bad_ids = sorted(set(bad_ids))
    bad_count = len(unique_bad_ids)

    if eligible_count < 0:
        raise ValueError(f"eligible_count cannot be negative: {eligible_count}")
    if bad_count > eligible_count:
        raise ValueError(
            f"distinct bad_ids ({bad_count}) exceeds eligible_count ({eligible_count})"
        )

    if eligible_count == 0:
        pass_rate = None
        outcome = "NO_DATA"
        action: BatchAction = "WARN" if rule.severity == "WARN" else "HOLD"
    else:
        good_count = eligible_count - bad_count
        pass_rate = good_count / eligible_count
        # Cross-multiply to avoid floating-point precision issues at the boundary (e.g. 19/20 vs 95%)
        if good_count * 100 >= rule.threshold * eligible_count:
            outcome = "PASS"
            action = "PASS"
        else:
            outcome = "FAIL"
            action = rule.action

    return RuleResult(
        rule_id=rule.rule_id,  # verify exact field names against lib/types.py
        eligible_count=eligible_count,
        pass_rate=pass_rate,
        outcome=outcome,
        severity=rule.severity,
        action=action,
        bad_ids=unique_bad_ids,
    )


def decide_action(results: list[RuleResult]) -> BatchAction:
    if not results:
        return "PASS"
    return max((r.action for r in results), key=lambda a: _ACTION_RANK[a])