"""Safe, auditable batch executor for approved Protemos receivable plans."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .client import ProtemosClient
from .guards import DEFAULT_MIN_LOCAL_ID, validate_write_target
from .snapshot import backup_receivables


def apply_plan(
    *,
    client: ProtemosClient,
    plan_path: Path,
    backup_dir: Path,
    execute: bool = False,
    project_local_ids: set[int] | None = None,
    limit: int | None = None,
    include_unapproved: bool = False,
    allow_non_dummy: bool = False,
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
    delay_sec: float = 0.25,
) -> dict[str, Any]:
    """Execute (or dry-run) a planned JSON batch with live guard checks and pre-write backup."""
    ops: list[dict[str, Any]] = json.loads(plan_path.read_text(encoding="utf-8"))

    # Filter candidate operations
    selected: list[dict[str, Any]] = []
    for op in ops:
        if project_local_ids and int(op["project_local_id"]) not in project_local_ids:
            continue
        if not include_unapproved and not op.get("approved"):
            continue
        if op.get("action") not in {"update", "create-unit-based", "create-flat-rate"}:
            continue
        selected.append(op)
        if limit is not None and len(selected) >= limit:
            break

    summary: dict[str, Any] = {
        "mode": "EXECUTE" if execute else "DRY_RUN",
        "plan_file": str(plan_path),
        "selected_count": len(selected),
        "backup_file": None,
        "applied": [],
        "blocked": [],
        "errors": [],
    }

    if not selected:
        return summary

    # Fetch live projects & receivables for fresh guard checks
    live_projects = {p["id"]: p for p in client.get_all_pages("project/index")}
    live_receivables = {r["id"]: r for r in client.get_all_pages("receivable/index")}

    if execute:
        backup_file = backup_receivables(client, backup_dir)
        summary["backup_file"] = str(backup_file)

    for op in selected:
        pid = int(op["project_id"])
        plocal = int(op["project_local_id"])
        action = op["action"]
        proj = live_projects.get(pid)
        if proj is None:
            summary["blocked"].append(
                {"project_local_id": plocal, "reasons": [f"Project id={pid} not found live."]}
            )
            continue

        existing_rec = None
        if action == "update":
            rid = int(op["receivable_id"])
            existing_rec = live_receivables.get(rid)

        violations = validate_write_target(
            action=action,
            project=proj,
            existing_receivable=existing_rec,
            min_local_id=min_local_id,
            allow_non_dummy_overwrite=allow_non_dummy,
        )
        if violations:
            summary["blocked"].append({"project_local_id": plocal, "reasons": violations})
            continue

        payload: dict[str, Any]
        if action == "update":
            assert existing_rec is not None
            payload = {
                "service_id": op["service_id"],
                "lang_pair_id": op["lang_pair_id"],
                "unit_amount": op["new_unit_amount"],
                "unit_id": op["unit_id"],
                "unit_price": op["unit_price"],
                "currency_id": op["currency_id"],
            }
            if op.get("po_number"):
                payload["po_number"] = op["po_number"]
        elif action == "create-unit-based":
            payload = {
                "service_id": op["service_id"],
                "lang_pair_id": op["lang_pair_id"],
                "unit_amount": op["new_unit_amount"],
                "unit_id": op["unit_id"],
                "unit_price": op["unit_price"],
                "currency_id": op["currency_id"],
            }
            if op.get("po_number"):
                payload["po_number"] = op["po_number"]
        else:
            payload = {
                "service_id": op["service_id"],
                "lang_pair_id": op["lang_pair_id"],
                "total": op["new_total"],
                "currency_id": op["currency_id"],
            }
            if op.get("po_number"):
                payload["po_number"] = op["po_number"]

        if not execute:
            summary["applied"].append(
                {
                    "project_local_id": plocal,
                    "action": action,
                    "receivable_id": op.get("receivable_id"),
                    "payload": payload,
                    "status": "DRY_RUN_OK",
                }
            )
            continue

        try:
            if action == "update":
                resp = client.update_receivable(int(op["receivable_id"]), payload)
            elif action == "create-unit-based":
                resp = client.create_unit_receivable(pid, payload)
            else:
                resp = client.create_flat_receivable(pid, payload)
            summary["applied"].append(
                {
                    "project_local_id": plocal,
                    "action": action,
                    "receivable_id": resp.get("id") if isinstance(resp, dict) else op.get("receivable_id"),
                    "new_total": resp.get("total") if isinstance(resp, dict) else op.get("new_total"),
                    "status": "APPLIED",
                }
            )
            if delay_sec > 0:
                time.sleep(delay_sec)
        except Exception as exc:
            summary["errors"].append(
                {"project_local_id": plocal, "action": action, "error": str(exc)}
            )

    if execute:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        log_path = backup_dir / f"apply_log_{ts}.json"
        log_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        summary["log_file"] = str(log_path)

    return summary
