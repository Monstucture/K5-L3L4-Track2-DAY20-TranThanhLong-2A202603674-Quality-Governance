import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import duckdb
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.harness import ci_matrix
from lib.io import read_jsonl, read_yaml, write_json
from lib.paths import CONTRACTS, FIXTURES, RESULTS, ROOT, SCHEMAS


def _dcc_cmd() -> list[str]:
    if env_bin := os.environ.get("LAB_DCC_BIN"):
        return [env_bin]
    if dcc := shutil.which("datacontract"):
        return [dcc]
    if uv := shutil.which("uv"):
        return [
            uv, "tool", "run", "--python", "3.12",
            "--from", "datacontract-cli[duckdb]==1.2.12",
            "datacontract",
        ]
    raise RuntimeError("Neither datacontract-cli nor uv was found on PATH")


def _core_decisions(out_dir: Path) -> dict[str, str]:
    return {name: res.decision for name, res in ci_matrix(out_dir).items()}


def _make_proposed(base_doc: dict, version_str: str, db_path: Path) -> dict:
    doc = yaml.safe_load(yaml.safe_dump(base_doc))
    doc["version"] = version_str
    doc["servers"] = {
        "lab": {
            "type": "duckdb",
            "path": str(db_path),
        }
    }
    for table in doc.get("schema", []):
        if table.get("name") == "orders":
            for prop in table.get("properties", []):
                if prop.get("name") == "status":
                    prop["name"] = "order_status"
    return doc


def _create_duckdb(db_path: Path, rows: list[dict]) -> None:
    try:
        con = duckdb.connect(str(db_path), config={"storage_compatibility_version": "v1.4.0"})
    except Exception:
        con = duckdb.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE orders (
                order_id VARCHAR,
                customer_id VARCHAR,
                order_status VARCHAR,
                amount_vnd BIGINT,
                currency VARCHAR
            )
            """
        )
        for row in rows:
            con.execute(
                "INSERT INTO orders VALUES (?, ?, ?, ?, ?)",
                [
                    row.get("order_id"),
                    row.get("customer_id"),
                    row.get("order_status", row.get("status")),
                    row.get("amount_vnd"),
                    row.get("currency"),
                ],
            )
    finally:
        con.close()


def run(out: Path):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cmd_prefix = _dcc_cmd()
    base_doc = read_yaml(CONTRACTS / "orders.odcs.yaml")
    rows = read_jsonl(FIXTURES / "cp3" / "orders_v2.jsonl")

    specs = [
        ("minor_rename", "1.5.0"),
        ("major_unapproved", "2.0.0"),
        ("major_approved", "2.0.0"),
    ]
    cases: list[dict] = []

    with TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        core = _core_decisions(tmp_dir / "core_ci")

        base_path = tmp_dir / "base.odcs.yaml"
        base_path.write_text(yaml.safe_dump(base_doc, sort_keys=False), encoding="utf-8")

        db_path = tmp_dir / "orders.duckdb"
        _create_duckdb(db_path, rows)

        for case_name, ver in specs:
            proposed_path = tmp_dir / f"{case_name}.odcs.yaml"
            proposed_doc = _make_proposed(base_doc, ver, db_path)
            proposed_path.write_text(
                yaml.safe_dump(proposed_doc, sort_keys=False), encoding="utf-8"
            )

            breaking_proc = subprocess.run(
                [*cmd_prefix, "breaking", str(base_path), str(proposed_path)],
                capture_output=True,
                text=True,
            )
            junit_path = out / f"{case_name}.xml"
            ci_proc = subprocess.run(
                [
                    *cmd_prefix,
                    "ci",
                    str(proposed_path),
                    "--server", "lab",
                    "--output-format", "junit",
                    "--output", str(junit_path),
                ],
                capture_output=True,
                text=True,
            )

            cases.append({
                "case": case_name,
                "core": core[case_name],
                "breaking_exit": breaking_proc.returncode,
                "ci_exit": ci_proc.returncode,
                "junit_path": str(junit_path),
            })

    payload = {
        "cases": cases,
        "explanation": (
            "datacontract-cli checks structural breaking changes (breaking exits 1 for all "
            "three cases) and data-against-schema conformance (ci exits 0 for all three), "
            "whereas the core contract_gate also enforces semantic major-bump rules and "
            "consumer approvals from the trusted registry (blocking minor_rename and "
            "major_unapproved while passing major_approved)."
        ),
    }
    write_json(out / "dcc_parity.json", payload)
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Chạy so chéo datacontract-cli")
    parser.add_argument("--out", type=Path, default=RESULTS / "stretch")
    run(parser.parse_args().out)