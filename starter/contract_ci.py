from typing import Literal

from lib.contracts import (contract_columns, contract_primary_key, enum, fixture_valid, logical_type,
                           migration_matches, valid_contract, version)
from lib.types import Approval, Change, CiResult, Contract, Migration, Ownership


def classify_changes(base: Contract, proposed: Contract) -> list[Change]:
    old, new = contract_columns(base), contract_columns(proposed)
    changes: list[Change] = []

    for field in sorted(old.keys() - new.keys()):
        changes.append(Change(field, "REMOVE", "BREAKING", old[field]))
    for field in sorted(new.keys() - old.keys()):
        classification = "BREAKING" if new[field].get("required") else "COMPATIBLE"
        changes.append(Change(field, "ADD", classification, after=new[field]))

    for field in sorted(old.keys() & new.keys()):
        old_col, new_col = old[field], new[field]

        old_type, new_type = logical_type(old_col), logical_type(new_col)
        if old_type != new_type:
            cls = "COMPATIBLE" if (old_type, new_type) in {("int", "bigint"), ("integer", "bigint")} else "BREAKING"
            changes.append(Change(field, "TYPE", cls, old_type, new_type))

        old_req, new_req = bool(old_col.get("required")), bool(new_col.get("required"))
        if old_req != new_req:
            cls = "BREAKING" if new_req else "COMPATIBLE"
            changes.append(Change(field, "REQUIRED", cls, old_req, new_req))

        old_enum, new_enum = enum(old_col), enum(new_col)
        old_set, new_set = set(old_enum or ()), set(new_enum or ())
        if old_set != new_set:
            if not old_set:
                cls = "BREAKING"
            elif not new_set or old_set.issubset(new_set):
                cls = "COMPATIBLE"
            else:
                cls = "BREAKING"
            changes.append(Change(field, "ENUM", cls, old_enum, new_enum))

        old_cls, new_cls = old_col.get("classification"), new_col.get("classification")
        if old_cls != new_cls:
            changes.append(Change(field, "CLASSIFICATION", "COMPATIBLE", old_cls, new_cls))

        old_desc, new_desc = old_col.get("description"), new_col.get("description")
        if old_desc != new_desc:
            changes.append(Change(field, "DESCRIPTION", "COMPATIBLE", old_desc, new_desc))

    old_pk, new_pk = contract_primary_key(base), contract_primary_key(proposed)
    if old_pk != new_pk:
        changes.append(Change("primary_key", "PRIMARY_KEY", "BREAKING", old_pk, new_pk))

    return changes


def required_bump(changes: list[Change]) -> Literal["major", "minor", "patch"]:
    if any(c.classification == "BREAKING" for c in changes):
        return "major"
    if any(c.kind != "DESCRIPTION" for c in changes):
        return "minor"
    return "patch"


def contract_gate(base: Contract, proposed: Contract, migration: Migration | None,
                  trusted_approvals: list[Approval], ownership: Ownership,
                  rows: list[dict[str, object]]) -> CiResult:
    if (not valid_contract(base) or not valid_contract(proposed)
            or base.document["id"] != proposed.document["id"]):
        return CiResult("BLOCK", "INVALID_CONTRACT")

    changes = classify_changes(base, proposed)
    bump = required_bump(changes)
    old_ver, new_ver = version(base), version(proposed)
    major_bumped = new_ver[0] > old_ver[0]

    if bump == "major" and not major_bumped:
        return CiResult("BLOCK", "BREAKING_REQUIRES_MAJOR", "SKIPPED", changes)

    if bump == "minor" and not (major_bumped or (new_ver[0] == old_ver[0] and new_ver[1] > old_ver[1])):
        return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL", "SKIPPED", changes)

    if bump == "patch" and new_ver <= old_ver:
        return CiResult("BLOCK", "VERSION_BUMP_TOO_SMALL", "SKIPPED", changes)

    if major_bumped:
        target_version = str(proposed.document["version"])
        approved = {
            a.consumer_id
            for a in trusted_approvals
            if a.to_version == target_version and a.candidate_sha256 == proposed.sha256
        }
        if not set(ownership.required_consumers).issubset(approved):
            return CiResult("BLOCK", "MISSING_CONSUMER_APPROVAL", "SKIPPED", changes)

        if not migration_matches(base, proposed, migration):
            return CiResult("BLOCK", "MIGRATION_MISMATCH", "SKIPPED", changes)

    if not rows or not fixture_valid(proposed, rows, migration if major_bumped else None):
        return CiResult("BLOCK", "FIXTURE_FAILED", "FAIL", changes)

    reason = "MIGRATION_VERIFIED" if major_bumped else "COMPATIBLE_CHANGE"
    return CiResult("PASS", reason, "PASS", changes)