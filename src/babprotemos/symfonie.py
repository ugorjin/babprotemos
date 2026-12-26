"""RWS Symfonie receivable dry-run planner (matches Symfonie OData tasks + taskfinance -> Protemos)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .guards import DEFAULT_MIN_LOCAL_ID
from .welocalize import PlannedReceivableOp

RWS_CLIENT_ID = 303665
USD_CURRENCY_ID = 143
UNIT_NAME_TO_ID: dict[str, int] = {
    "word": 795,
    "words": 795,
    "page": 796,
    "pages": 796,
    "hour": 797,
    "hours": 797,
    "moi": 58752,
}

# Service mapping for Symfonie tasks
SVC_MTPE_CANVA = 96712
SVC_T_ONLY_CANVA = 85846
SVC_REVIEW = 86749
SVC_LOCALIZATION = 1561
SVC_TRANSLATION = 1560


def _pick_service_id(proj_name: str, sym_task_name: str, services: dict[int, str]) -> int:
    is_canva = "canva" in proj_name.lower()
    tn = sym_task_name.lower()
    if is_canva:
        if "mtpe" in tn:
            return SVC_MTPE_CANVA
        if "translation" in tn:
            return SVC_T_ONLY_CANVA
        if "review" in tn:
            return SVC_REVIEW
        return SVC_LOCALIZATION
    # Non-Canva Symfonie tasks (e.g. FIFA TEP, AMZL Doc/Help Translation)
    if "tep" in tn:
        for sid, sname in services.items():
            if sname.strip().lower() == "tep":
                return sid
    if "review" in tn:
        return SVC_REVIEW
    return SVC_TRANSLATION


def _norm_text(s: str) -> str:
    s = s.strip().lower()
    if s.startswith("canva]"):
        s = "[" + s
    # Remove trailing MTPE / AIMTPE / TEP suffixes sometimes concatenated onto Protemos names
    s = re.sub(r"(ai)?mtpe$", "", s)
    s = re.sub(r"tep$", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _lang_matches(sym_lang: str, protemos_lp_name: str) -> bool:
    sl = (sym_lang or "").lower()
    pl = (protemos_lp_name or "").lower()
    if not sl or not pl:
        return True
    # Match primary language word (e.g. "swahili", "basque", "xhosa", "french", "zulu", "igbo")
    base = sl.split("(")[0].strip()
    return base in pl


def load_symfonie_data(json_path: Path) -> list[dict[str, Any]]:
    """Return list of Symfonie task dicts enriched with their billable financial records."""
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    tasks = raw.get("recent_tasks") or []
    tf = raw.get("task_financials") or {}

    enriched: list[dict[str, Any]] = []
    for t in tasks:
        tid = str(t.get("id") or "")
        fin_obj = tf.get(tid) or {}
        fin_rows = fin_obj.get("value", []) if isinstance(fin_obj, dict) else []
        billable = [f for f in fin_rows if f.get("isBillable") is not False and (f.get("priceMax") is not None or f.get("priceMin") is not None)]
        if not billable:
            continue
        enriched.append({
            "id": int(tid),
            "job_name": ((t.get("jobLink") or {}).get("text") or "").strip(),
            "task_name": ((t.get("linkName") or {}).get("text") or "").strip(),
            "target_lang": (t.get("targetLanguageName") or "").strip(),
            "planned_end": str(t.get("plannedEnd") or ""),
            "financials": billable,
        })
    return enriched


def build_symfonie_plan(
    snapshot: dict[str, Any],
    sym_tasks: list[dict[str, Any]],
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
) -> tuple[list[PlannedReceivableOp], list[dict[str, Any]]]:
    """Generate dry-run operations for blank RWS Symfonie projects >= min_local_id."""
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

    # Filter blank RWS projects (exclude RWS Life Sciences code pattern `^\d{2,3}-[A-Z0-9]+-[A-Z]+`)
    rws_projs = [
        p
        for p in projects
        if p.get("client_id") == RWS_CLIENT_ID
        and int(p.get("local_id") or 0) >= min_local_id
        and not rec_by_proj.get(p["id"])
        and not re.match(r"^\d{2,3}-[A-Z0-9]+-[A-Z]+", p["name"])
    ]
    # Sort so projects WITH language pairs & payables get priority over empty duplicate shells
    rws_projs.sort(
        key=lambda x: (
            0 if (x.get("projectLangPairs") and pay_by_proj.get(x["id"])) else 1,
            x["local_id"],
        )
    )

    # Index Symfonie tasks by normalized job_name
    used_sym_ids: set[int] = set()
    ops: list[PlannedReceivableOp] = []
    unmatched: list[dict[str, Any]] = []

    for proj in rws_projs:
        pname = proj["name"]
        p_norm = _norm_text(pname)
        p_dates = set(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", p_norm))
        start_date = (proj.get("start_at") or "")[:10]
        proj_lps = [x["lang_pair_id"] for x in proj.get("projectLangPairs", [])]
        proj_lp_names = [lang_pairs.get(lp, "") for lp in proj_lps]

        # Find matching Symfonie tasks (strict: never match across different drop dates)
        candidates: list[dict[str, Any]] = []
        for st in sym_tasks:
            j_norm = _norm_text(st["job_name"])
            if not j_norm:
                continue
            j_dates = set(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b", j_norm))
            if p_dates and j_dates and not (p_dates & j_dates):
                continue
            is_match = (
                p_norm == j_norm
                or (len(p_norm) >= 24 and p_norm in j_norm)
                or (len(j_norm) >= 24 and j_norm in p_norm)
            )
            if not is_match:
                continue
            # If project specifies language pairs, require language match
            if proj_lp_names and not any(_lang_matches(st["target_lang"], lpn) for lpn in proj_lp_names):
                continue
            candidates.append(st)

        if not candidates:
            unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": "no_symfonie_match"})
            continue

        # Exclude Symfonie task IDs already claimed by another Protemos project
        fresh = [c for c in candidates if c["id"] not in used_sym_ids]
        if not fresh:
            unmatched.append({
                "project_local_id": proj["local_id"],
                "start_date": start_date,
                "name": pname,
                "reason": f"duplicate_of_already_matched_symfonie_task:{[c['id'] for c in candidates]}",
            })
            continue

        for st in fresh:
            used_sym_ids.add(st["id"])
            svc_id = _pick_service_id(pname, st["task_name"], services)
            # Match LP from project's LPs
            lp_id = None
            for cand_lp in proj_lps:
                if _lang_matches(st["target_lang"], lang_pairs.get(cand_lp, "")):
                    lp_id = cand_lp
                    break
            if lp_id is None and len(proj_lps) == 1:
                lp_id = proj_lps[0]

            for fin in st["financials"]:
                qty = float(fin.get("quantity") or 0)
                unit_str = str(fin.get("unit") or "").strip().lower()
                unit_id = UNIT_NAME_TO_ID.get(unit_str, 795)
                total = round(float(fin.get("priceMax") if fin.get("priceMax") is not None else (fin.get("priceMin") or 0)), 2)
                po = str(((fin.get("poNumber") or {}).get("text")) or "").strip()

                if qty > 0 and unit_id:
                    action = "create-unit-based"
                    unit_price = round(total / qty, 6)
                else:
                    action = "create-flat-rate"
                    qty = 1.0
                    unit_price = total

                flags: list[str] = []
                if lp_id is None:
                    flags.append("missing_project_lang_pair")
                if not pay_by_proj.get(proj["id"]):
                    flags.append("zero_payables_on_protemos")

                conf = "HIGH" if not flags else "REVIEW"
                ops.append(
                    PlannedReceivableOp(
                        project_local_id=proj["local_id"],
                        project_id=proj["id"],
                        project_name=pname,
                        start_date=start_date,
                        client_name="RWS Group",
                        action=action,
                        receivable_id=None,
                        receivable_local_id=None,
                        service_id=svc_id,
                        service_name=services.get(svc_id, str(svc_id)),
                        lang_pair_id=lp_id,
                        lang_pair_name=lang_pairs.get(lp_id, "") if lp_id else "",
                        unit_id=unit_id,
                        unit_name=units.get(unit_id, unit_str),
                        currency_id=USD_CURRENCY_ID,
                        currency_code=currencies.get(USD_CURRENCY_ID, "USD"),
                        old_unit_amount=None,
                        new_unit_amount=round(qty, 6),
                        unit_price=unit_price,
                        old_total=0.0,
                        new_total=total,
                        delta=total,
                        po_number=po,
                        source=f"rws_symfonie:task_{st['id']}",
                        confidence=conf,
                        flag=";".join(flags),
                        approved=(conf == "HIGH"),
                    )
                )

    ops.sort(key=lambda x: x.project_local_id)
    unmatched.sort(key=lambda x: x["project_local_id"])
    return ops, unmatched
