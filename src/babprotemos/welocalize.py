"""Welocalize receivable dry-run planner (derives unit_amount from payables)."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .guards import DEFAULT_MIN_LOCAL_ID, is_known_dummy_receivable

WELOCALIZE_CLIENT_ID = 303688


@dataclass
class PlannedReceivableOp:
    project_local_id: int
    project_id: int
    project_name: str
    start_date: str
    client_name: str
    action: str  # "update" | "create-unit-based" | "create-flat-rate"
    receivable_id: int | None
    receivable_local_id: int | None
    service_id: int
    service_name: str
    lang_pair_id: int | None
    lang_pair_name: str
    unit_id: int
    unit_name: str
    currency_id: int
    currency_code: str
    old_unit_amount: float | None
    new_unit_amount: float
    unit_price: float
    old_total: float
    new_total: float
    delta: float
    po_number: str
    source: str
    confidence: str  # "HIGH" | "REVIEW"
    flag: str
    approved: bool


def _pick_welocalize_unit_amount(
    pays: list[dict[str, Any]], units: dict[int, str]
) -> tuple[float, str, str]:
    """Return (proposed_unit_amount, confidence, flag) from a project's payables."""
    if not pays:
        return 0.0, "REVIEW", "no_payables"

    parsed = [
        (round(float(p.get("unit_amount") or 0), 6), units.get(p.get("unit_id"), str(p.get("unit_id"))))
        for p in pays
    ]
    amts = [a for a, _ in parsed]
    unique_amts = sorted(set(amts))

    if len(unique_amts) == 1:
        return unique_amts[0], "HIGH", ""

    # Check if we have a Word-unit payable and a 1/1000-scaled companion payable
    word_amts = [a for a, u in parsed if u.lower() == "word"]
    non_word_amts = [a for a, u in parsed if u.lower() != "word"]

    if len(unique_amts) == 2:
        lo, hi = unique_amts[0], unique_amts[1]
        if hi > 0 and abs(lo - (hi / 1000.0)) <= max(0.002, hi * 1e-4):
            return hi, "HIGH", "companion_payable_div1000"

    if word_amts and non_word_amts and len(set(word_amts)) == 1:
        w = word_amts[0]
        if all(abs(nw - (w / 1000.0)) <= max(0.005, w * 0.005) for nw in non_word_amts):
            return w, "HIGH", "companion_payable_div1000"
        return w, "REVIEW", f"payable_mismatch:{parsed}"

    # Fallback: largest payable, flagged for manual review
    return max(amts), "REVIEW", f"payable_mismatch:{parsed}"


def build_welocalize_plan(
    snapshot: dict[str, Any],
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
) -> list[PlannedReceivableOp]:
    """Generate dry-run update operations for all Welocalize projects >= min_local_id."""
    projects = snapshot["projects"]
    receivables = snapshot["receivables"]
    payables = snapshot["payables"]
    services = {s["id"]: s["name"] for s in snapshot["services"]}
    units = {u["id"]: u["name"] for u in snapshot["units"]}
    currencies = {c["id"]: c["iso_code3"] for c in snapshot["currencies"]}
    lang_pairs = {lp["id"]: lp["name"] for lp in snapshot["lang_pairs"]}

    rec_by_proj: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in receivables:
        rec_by_proj[r["project_id"]].append(r)

    pay_by_proj: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in payables:
        pay_by_proj[p["project_id"]].append(p)

    welo_projs = [
        p
        for p in projects
        if p.get("client_id") == WELOCALIZE_CLIENT_ID
        and int(p.get("local_id") or 0) >= min_local_id
    ]
    welo_projs.sort(key=lambda x: x["local_id"])

    ops: list[PlannedReceivableOp] = []
    for proj in welo_projs:
        recs = rec_by_proj.get(proj["id"], [])
        pays = pay_by_proj.get(proj["id"], [])
        new_amt, confidence, flag = _pick_welocalize_unit_amount(pays, units)

        if len(recs) == 1:
            rec = recs[0]
            if not is_known_dummy_receivable(rec):
                flag = f"non_dummy_existing;{flag}".strip(";")
                confidence = "REVIEW"
            old_amt = round(float(rec.get("unit_amount") or 0), 6)
            unit_price = round(float(rec.get("unit_price") or 0), 6)
            old_total = round(float(rec.get("total") or 0), 2)
            new_total = round(new_amt * unit_price, 2)
            ops.append(
                PlannedReceivableOp(
                    project_local_id=proj["local_id"],
                    project_id=proj["id"],
                    project_name=proj["name"],
                    start_date=(proj.get("start_at") or "")[:10],
                    client_name="Welocalize",
                    action="update",
                    receivable_id=rec["id"],
                    receivable_local_id=rec.get("local_id"),
                    service_id=rec["service_id"],
                    service_name=services.get(rec["service_id"], str(rec["service_id"])),
                    lang_pair_id=rec.get("lang_pair_id"),
                    lang_pair_name=lang_pairs.get(rec.get("lang_pair_id"), ""),
                    unit_id=rec["unit_id"],
                    unit_name=units.get(rec["unit_id"], str(rec["unit_id"])),
                    currency_id=rec["currency_id"],
                    currency_code=currencies.get(rec["currency_id"], str(rec["currency_id"])),
                    old_unit_amount=old_amt,
                    new_unit_amount=new_amt,
                    unit_price=unit_price,
                    old_total=old_total,
                    new_total=new_total,
                    delta=round(new_total - old_total, 2),
                    po_number=rec.get("po_number") or "",
                    source="protemos_payables",
                    confidence=confidence,
                    flag=flag,
                    approved=(confidence == "HIGH"),
                )
            )
        else:
            # Unexpected: 0 or >1 receivables on a Welocalize project
            ops.append(
                PlannedReceivableOp(
                    project_local_id=proj["local_id"],
                    project_id=proj["id"],
                    project_name=proj["name"],
                    start_date=(proj.get("start_at") or "")[:10],
                    client_name="Welocalize",
                    action="review_manual",
                    receivable_id=None,
                    receivable_local_id=None,
                    service_id=0,
                    service_name="",
                    lang_pair_id=None,
                    lang_pair_name="",
                    unit_id=0,
                    unit_name="",
                    currency_id=0,
                    currency_code="USD",
                    old_unit_amount=None,
                    new_unit_amount=new_amt,
                    unit_price=0.0,
                    old_total=0.0,
                    new_total=0.0,
                    delta=0.0,
                    po_number="",
                    source="protemos_payables",
                    confidence="REVIEW",
                    flag=f"unexpected_rec_count={len(recs)};{flag}".strip(";"),
                    approved=False,
                )
            )

    return ops


def write_plan_files(
    ops: list[PlannedReceivableOp], out_dir: Path, prefix: str = "welocalize_plan"
) -> tuple[Path, Path]:
    """Write plan to both CSV (for human review) and JSON (for apply runner)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"{prefix}.csv"
    json_path = out_dir / f"{prefix}.json"

    rows = [asdict(op) for op in ops]
    json_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    if rows:
        fieldnames = list(rows[0].keys())
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    return csv_path, json_path
