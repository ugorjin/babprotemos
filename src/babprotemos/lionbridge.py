"""Lionbridge receivable dry-run planner (matches Job Board completed jobs -> Protemos)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .guards import DEFAULT_MIN_LOCAL_ID, is_known_dummy_receivable
from .welocalize import PlannedReceivableOp

LIONBRIDGE_CLIENT_ID = 303687
USD_CURRENCY_ID = 143
WORD_UNIT_ID = 795
SVC_TRANSLATION = 1560
SVC_TRANSLATION_SAMSUNG = 85851

# Language code token in Lionbridge job titles -> Protemos lang_pair_id
LB_LANG_TO_LP: dict[str, int] = {
    "ha": 926,
    "ha-latn-ng": 926,
    "ibo": 927,
    "ig-ng": 927,
    "yo": 928,
    "yo-ng": 928,
    "af-za": 645976,
    "am": 645977,
    "am-et": 645977,
    "rw-rw": 645981,
    "ti-et": 645984,
    "xh-za": 645985,
    "zu-za": 645986,
    "sw-ke": 648910,  # English - Swahili (used on STMS Health & MSA)
    "tn-za": 649078,
    "wo-sn": 661756,
}

# Samsung Visual Display uses 645983 (English (United States) - Swahili (Kenya))
SAMSUNG_VD_LANG_TO_LP: dict[str, int] = {
    "am": 645977,
    "sw-ke": 645983,
}


def load_lionbridge_jobs(json_path: Path) -> list[dict[str, Any]]:
    """Extract and deduplicate all completed jobs from a fetch-lionbridge JSON file."""
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    by_id: dict[str, dict[str, Any]] = {}

    def ingest(obj: Any) -> None:
        if isinstance(obj, dict) and isinstance(obj.get("items"), list):
            for it in obj["items"]:
                if isinstance(it, dict) and it.get("jobId"):
                    by_id[str(it["jobId"])] = it
        elif isinstance(obj, list):
            for it in obj:
                if isinstance(it, dict) and it.get("jobId"):
                    by_id[str(it["jobId"])] = it

    for v in (raw.get("api_results") or {}).values():
        ingest(v)
    for ir in raw.get("intercepted_responses") or []:
        if "/jobs/completed/" in str(ir.get("url", "")):
            ingest(ir.get("data"))

    return sorted(by_id.values(), key=lambda x: x.get("completedDate") or "")


def _extract_lang_token(title: str) -> str | None:
    """Extract normalized language token from a Lionbridge job title."""
    # Pattern 1: parenthesized code e.g. (am), (sw-ke), (yo), (ha), (ibo)
    m = re.search(r"\(([a-z]{2,3}(?:-[a-z]{2,4})?)\)", title, re.I)
    if m:
        return m.group(1).lower()
    # Pattern 2: suffix code before ' - Translation' e.g. _ha-Latn-NG - Translation or _ ti-ET - Translation
    m = re.search(r"_\s*([a-z]{2,3}(?:-[a-z]{2,4}){1,2})\s*-\s*Translation", title, re.I)
    if m:
        return m.group(1).lower()
    return None


def build_lionbridge_plan(
    snapshot: dict[str, Any],
    lb_jobs: list[dict[str, Any]],
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
) -> tuple[list[PlannedReceivableOp], list[dict[str, Any]]]:
    """Generate dry-run operations for Lionbridge projects >= min_local_id.

    Returns (planned_ops, unmatched_projects).
    """
    projects = snapshot["projects"]
    receivables = snapshot["receivables"]
    services = {s["id"]: s["name"] for s in snapshot["services"]}
    units = {u["id"]: u["name"] for u in snapshot["units"]}
    currencies = {c["id"]: c["iso_code3"] for c in snapshot["currencies"]}
    lang_pairs = {lp["id"]: lp["name"] for lp in snapshot["lang_pairs"]}

    rec_by_proj: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in receivables:
        rec_by_proj[r["project_id"]].append(r)

    # Index Lionbridge jobs by category
    sam_vd: dict[tuple[str, int], dict[str, Any]] = {}  # (HO_num, lp_id) -> job
    sam_health: dict[tuple[str, int], dict[str, Any]] = {}  # (HO_num, lp_id) -> job
    msa_updated: dict[int, dict[str, Any]] = {}  # lp_id -> job
    by_wu_code: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for j in lb_jobs:
        title = j.get("jobTitle") or ""
        t_up = title.upper()
        lang = _extract_lang_token(title)

        if "SAMSUNG_VISUALDISPLAY" in t_up:
            m = re.search(r"HO\s*(\d{3,4})", title, re.I)
            if m and lang in SAMSUNG_VD_LANG_TO_LP:
                sam_vd[(m.group(1), SAMSUNG_VD_LANG_TO_LP[lang])] = j
        elif "SAMSUNG HEALTH" in t_up and "WF_TRANSLATION" in t_up:
            m = re.search(r"HO\s*(\d{1,3})", title, re.I)
            if m and lang in LB_LANG_TO_LP:
                sam_health[(m.group(1), LB_LANG_TO_LP[lang])] = j
        elif "MSA_UPDATE_2026_MSA_PAGE_LEGAL_ROW_UPDATED" in t_up:
            if lang in LB_LANG_TO_LP:
                msa_updated[LB_LANG_TO_LP[lang]] = j

        for wu in re.findall(r"W[UV]-\d{6,}", title, re.I):
            by_wu_code[wu.upper()].append(j)

    lb_projs = [
        p
        for p in projects
        if p.get("client_id") == LIONBRIDGE_CLIENT_ID
        and int(p.get("local_id") or 0) >= min_local_id
    ]
    lb_projs.sort(key=lambda x: x["local_id"])

    ops: list[PlannedReceivableOp] = []
    unmatched: list[dict[str, Any]] = []

    for proj in lb_projs:
        recs = rec_by_proj.get(proj["id"], [])
        # Skip projects that already have non-dummy receivables
        if recs and not any(is_known_dummy_receivable(r) for r in recs):
            continue

        pname = proj["name"]
        p_up = pname.upper()
        start_date = (proj.get("start_at") or "")[:10]

        # 1. Samsung Visual Display (update existing dummy 123-word receivables in place)
        if "SAMSUNG_VISUALDISPLAY" in p_up:
            m = re.search(r"HO\s*(\d{3,4})", pname, re.I)
            ho = m.group(1) if m else None
            matched_any = False
            for rec in recs:
                lp_id = rec.get("lang_pair_id")
                job = sam_vd.get((ho, lp_id)) if ho and lp_id else None
                if not job:
                    continue
                matched_any = True
                cost = round(float(job.get("cost") or 0), 2)
                unit_price = round(float(rec.get("unit_price") or 0.11), 6)
                new_amt = round(cost / unit_price, 4) if unit_price else 0.0
                old_amt = round(float(rec.get("unit_amount") or 0), 6)
                old_total = round(float(rec.get("total") or 0), 2)
                ops.append(
                    PlannedReceivableOp(
                        project_local_id=proj["local_id"],
                        project_id=proj["id"],
                        project_name=pname,
                        start_date=start_date,
                        client_name="Lionbridge",
                        action="update",
                        receivable_id=rec["id"],
                        receivable_local_id=rec.get("local_id"),
                        service_id=rec["service_id"],
                        service_name=services.get(rec["service_id"], str(rec["service_id"])),
                        lang_pair_id=lp_id,
                        lang_pair_name=lang_pairs.get(lp_id, ""),
                        unit_id=rec["unit_id"],
                        unit_name=units.get(rec["unit_id"], str(rec["unit_id"])),
                        currency_id=rec["currency_id"],
                        currency_code=currencies.get(rec["currency_id"], "USD"),
                        old_unit_amount=old_amt,
                        new_unit_amount=new_amt,
                        unit_price=unit_price,
                        old_total=old_total,
                        new_total=cost,
                        delta=round(cost - old_total, 2),
                        po_number=str(job.get("poNumber") or ""),
                        source="lionbridge_jobboard",
                        confidence="HIGH",
                        flag="",
                        approved=True,
                    )
                )
            if not matched_any:
                unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": "no_lb_job_for_HO"})
            continue

        # 2. STMS Health Translation ([HO9], [HO10], [HO12], [HO13], [HO14])
        if "STMS HEALTH" in p_up and "TRANSLATION" in p_up and not recs:
            m = re.search(r"HO\s*(\d{1,3})", pname, re.I)
            ho = m.group(1) if m else None
            proj_lps = [x["lang_pair_id"] for x in proj.get("projectLangPairs", [])]
            matched_cnt = 0
            for lp_id in proj_lps:
                job = sam_health.get((ho, lp_id)) if ho else None
                if not job:
                    continue
                matched_cnt += 1
                cost = round(float(job.get("cost") or 0), 2)
                ops.append(
                    PlannedReceivableOp(
                        project_local_id=proj["local_id"],
                        project_id=proj["id"],
                        project_name=pname,
                        start_date=start_date,
                        client_name="Lionbridge",
                        action="create-flat-rate",
                        receivable_id=None,
                        receivable_local_id=None,
                        service_id=SVC_TRANSLATION,
                        service_name=services.get(SVC_TRANSLATION, "Translation"),
                        lang_pair_id=lp_id,
                        lang_pair_name=lang_pairs.get(lp_id, ""),
                        unit_id=0,
                        unit_name="Flat",
                        currency_id=USD_CURRENCY_ID,
                        currency_code="USD",
                        old_unit_amount=None,
                        new_unit_amount=1.0,
                        unit_price=cost,
                        old_total=0.0,
                        new_total=cost,
                        delta=cost,
                        po_number=str(job.get("poNumber") or ""),
                        source="lionbridge_jobboard",
                        confidence="HIGH",
                        flag="",
                        approved=True,
                    )
                )
            if matched_cnt == 0:
                unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": "no_lb_jobs_for_STMS_HO"})
            elif matched_cnt < len(proj_lps):
                unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": f"partial_match:{matched_cnt}/{len(proj_lps)}_lps"})
            continue

        # 3. MSA_Update_2026_MSA_Page_Legal_ROW_Updated (P3223)
        if "MSA_UPDATE_2026_MSA_PAGE_LEGAL_ROW_UPDATED" in p_up and not recs:
            proj_lps = [x["lang_pair_id"] for x in proj.get("projectLangPairs", [])]
            matched_cnt = 0
            for lp_id in proj_lps:
                job = msa_updated.get(lp_id)
                if not job:
                    continue
                matched_cnt += 1
                cost = round(float(job.get("cost") or 0), 2)
                ops.append(
                    PlannedReceivableOp(
                        project_local_id=proj["local_id"],
                        project_id=proj["id"],
                        project_name=pname,
                        start_date=start_date,
                        client_name="Lionbridge",
                        action="create-flat-rate",
                        receivable_id=None,
                        receivable_local_id=None,
                        service_id=SVC_TRANSLATION,
                        service_name=services.get(SVC_TRANSLATION, "Translation"),
                        lang_pair_id=lp_id,
                        lang_pair_name=lang_pairs.get(lp_id, ""),
                        unit_id=0,
                        unit_name="Flat",
                        currency_id=USD_CURRENCY_ID,
                        currency_code="USD",
                        old_unit_amount=None,
                        new_unit_amount=1.0,
                        unit_price=cost,
                        old_total=0.0,
                        new_total=cost,
                        delta=cost,
                        po_number=str(job.get("poNumber") or ""),
                        source="lionbridge_jobboard",
                        confidence="HIGH",
                        flag="",
                        approved=True,
                    )
                )
            if matched_cnt < len(proj_lps):
                unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": f"partial_match:{matched_cnt}/{len(proj_lps)}_lps"})
            continue

        # 4. Generic WU-/WV- code match (e.g. Travelport P3431)
        wu_hits: list[dict[str, Any]] = []
        for wu in re.findall(r"W[UV]-\d{6,}", pname, re.I):
            wu_hits.extend(by_wu_code.get(wu.upper(), []))
        if wu_hits and not recs:
            # Deduplicate
            seen = {j["jobId"]: j for j in wu_hits}
            proj_lps = [x["lang_pair_id"] for x in proj.get("projectLangPairs", [])]
            for job in seen.values():
                cost = round(float(job.get("cost") or 0), 2)
                lp_id = proj_lps[0] if len(proj_lps) == 1 else None
                conf = "HIGH" if len(proj_lps) == 1 else "REVIEW"
                flag = "" if len(proj_lps) == 1 else f"multi_lp_confirm:{[lang_pairs.get(x) for x in proj_lps]}"
                ops.append(
                    PlannedReceivableOp(
                        project_local_id=proj["local_id"],
                        project_id=proj["id"],
                        project_name=pname,
                        start_date=start_date,
                        client_name="Lionbridge",
                        action="create-flat-rate",
                        receivable_id=None,
                        receivable_local_id=None,
                        service_id=SVC_TRANSLATION,
                        service_name=services.get(SVC_TRANSLATION, "Translation"),
                        lang_pair_id=lp_id,
                        lang_pair_name=lang_pairs.get(lp_id, "") if lp_id else "",
                        unit_id=0,
                        unit_name="Flat",
                        currency_id=USD_CURRENCY_ID,
                        currency_code="USD",
                        old_unit_amount=None,
                        new_unit_amount=1.0,
                        unit_price=cost,
                        old_total=0.0,
                        new_total=cost,
                        delta=cost,
                        po_number=str(job.get("poNumber") or ""),
                        source="lionbridge_jobboard",
                        confidence=conf,
                        flag=flag,
                        approved=(conf == "HIGH"),
                    )
                )
            continue

        unmatched.append({"project_local_id": proj["local_id"], "start_date": start_date, "name": pname, "reason": "not_in_jobboard_capture"})

    return ops, unmatched
