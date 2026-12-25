"""Read-only acceptance check: run the actual CLI as procurement and sales.

Start the seeded SRM service separately. This script never accesses its database.
Run with Python 3.11+, from any working directory; no dependencies are required.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


CLI = Path(__file__).resolve().parents[1] / "skill" / "srm_query.py"
FORBIDDEN = {"unit_cost", "payment_terms", "estimated_annual_amount", "contact_info", "remark", "support_detail"}


def assert_redacted(data):
    if isinstance(data, dict):
        exposed = FORBIDDEN.intersection(data)
        if exposed:
            raise ValueError("Sales response exposes forbidden fields: " + ", ".join(sorted(exposed)))
        for value in data.values():
            assert_redacted(value)
    elif isinstance(data, list):
        for value in data:
            assert_redacted(value)


def query_inventory(api_base: str, user_id: str, sku: str, cli: Path, switch_token=None) -> dict:
    environment = os.environ.copy()
    environment["PYTHONIOENCODING"] = "utf-8"
    environment.pop("SRM_SWITCH_TOKEN", None)
    if switch_token:
        environment["SRM_SWITCH_TOKEN"] = switch_token
    process = subprocess.run(
        [sys.executable, str(cli), "--api-base", api_base, "--user-id", user_id,
         "check-inventory", "--sku", sku, "--only-qualified", "--all"],
        capture_output=True, text=True, encoding="utf-8", env=environment, timeout=120,
        cwd=cli.parent,
    )
    if process.returncode:
        raise ValueError(f"CLI returned {process.returncode}: {process.stderr.strip()}")
    payload = json.loads(process.stdout)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("Unexpected inventory response")
    return payload


def verify(api_base: str, manager_user: str, sales_user: str, sku: str, cli: Path, manager_token=None) -> dict:
    manager = query_inventory(api_base, manager_user, sku, cli, manager_token)
    sales = query_inventory(api_base, sales_user, sku, cli)
    if not manager["items"] or not sales["items"]:
        raise ValueError("Acceptance check requires seeded, qualified inventory for both identities")
    if not all("unit_cost" in row for row in manager["items"]):
        raise ValueError("Procurement manager should receive unit_cost for visible inventory")
    assert_redacted(sales)
    required = {"supplier_name", "supplier_type", "stage", "available_stock", "moq"}
    for row in sales["items"]:
        timing = "completion_time_metric" if row.get("supplier_type") == "服务外包" else "lead_time_days"
        if not (required | {timing}) <= row.keys():
            raise ValueError("Sales inventory is missing public stock or timing fields")
    if not all(row.get("sku_code") == sku and row.get("stage") == "合格准入"
               for payload in (manager, sales) for row in payload["items"]):
        raise ValueError("SKU or qualification filter was not honored")
    sales_by_id = {row["id"]: row for row in sales["items"]}
    for row in manager["items"]:
        if row["id"] not in sales_by_id:
            raise ValueError("Sales public directory should include the manager's inventory")
        other = sales_by_id[row["id"]]
        timing = "completion_time_metric" if row["supplier_type"] == "服务外包" else "lead_time_days"
        if any(row[field] != other[field] for field in required | {timing}):
            raise ValueError("Stock/delivery fields differ between identities; rerun on a stable snapshot")
    return {
        "status": "passed", "sku": sku,
        "manager": {"user_id": manager_user, "rows": len(manager["items"]), "unit_cost_visible": True},
        "sales": {"user_id": sales_user, "rows": len(sales["items"]),
                  "stock_and_delivery_visible": True, "sensitive_fields_absent": True},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-base", default=os.environ.get("SRM_API_BASE", "http://127.0.0.1:8001"))
    # These identities are explicit fixtures of this test, never CLI defaults.
    parser.add_argument("--manager-user", default="EMP003")
    parser.add_argument("--manager-switch-token", default=os.environ.get("SRM_SWITCH_TOKEN"))
    parser.add_argument("--sales-user", default="EMP008")
    parser.add_argument("--sku", default="SKU-A100")
    parser.add_argument("--cli", type=Path, default=CLI, help="Optionally test an extracted skill script")
    args = parser.parse_args()
    try:
        result = verify(args.api_base, args.manager_user, args.sales_user, args.sku, args.cli.resolve(), args.manager_switch_token)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"status": "failed", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
