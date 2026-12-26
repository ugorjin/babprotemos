"""RWS Life Sciences receivable dry-run planner (matches RWS LS PO emails -> Protemos)."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from .guards import DEFAULT_MIN_LOCAL_ID
from .welocalize import PlannedReceivableOp

RWS_CLIENT_ID = 303665
USD_CURRENCY_ID = 143

# Historical RWS Life Sciences service mapping on Protemos
TASK_TYPE_TO_SVC: dict[str, int] = {
    "ePRF": 87165,   # Proofreading LS
    "pPRF": 87165,   # Proofreading LS
    "PRFLV": 87165,  # Proofreading LS
    "ePROD": 87165,  # Proofreading LS
    "TRLV": 96792,   # Translation LS
    "BTLV": 96792,   # Translation LS
    "HARM": 96786,   # Harmonization
    "ALGN": 96709,   # Alignment
    "MIGR": 92665,   # Migration
    "EDAD": 1562,    # Editing
    "EDIT": 1562,    # Editing
}

LANG_CODE_HINTS: dict[str, str] = {
    "zulu": "zu-",
    "xhosa": "xh-",
    "afrikaans": "af-",
    "ganda": "lg-",
    "luganda": "lg-",
    "tswana": "tn-",
    "setswana": "tn-",
    "swahili": "sw-",
    "amharic": "am-",
    "igbo": "ig-",
    "yoruba": "yo-",
    "hausa": "ha-",
    "shona": "sn-",
    "sotho": "st-",
    "sepedi": "nso-",
}


def load_rws_ls_pos(json_path: Path) -> list[dict[str, Any]]:
    """Parse and deduplicate RWS Life Sciences PO emails from rws_ls_pos.json."""
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    by_po: dict[str, dict[str, Any]] = {}
    for msg in raw:
        body = (msg.get("body_text") or "").replace("\xa0", " ")
        subj = msg.get("subject") or ""
        m = re.search(r"Purchase Order:\s*([A-Z0-9]+)", body, re.I) or re.search(
            r"PO:\s*([A-Z0-9]+)", subj, re.I
        )
        if not m:
            continue
        po_num = m.group(1).upper()
        # Prefer the original PO email over RE: replies
        if po_num not in by_po or not subj.lower().startswith("re:"):
            by_po[po_num] = msg

    parsed: list[dict[str, Any]] = []
    for po_num, msg in by_po.items():
        body = (msg.get("body_text") or "").replace("\xa0", " ")
        pm = re.search(r"Project Number:\s*([A-Z0-9-]+)", body)
        proj_code = pm.group(1).strip().upper() if pm else ""
        dm = re.search(r"Date:\s*(\d{4}-\d{2}-\d{2})", body)
        po_date = dm.group(1) if dm else (msg.get("sent_at") or "")[:10]
        lm = re.search(r"([A-Za-z ()]+)->([A-Za-z ()]+)", body)
        target_lang = lm.group(2).strip() if lm else ""
        ttypes = sorted(
            set(
                re.findall(
                    r"\b(HARM|ePRF|pPRF|ePROD|TRLV|BTLV|CGLV|ALGN|MIGR|EDAD|EDIT|REV|PRFLV|DTP|LSO|CRLV)\s*-",
                    body,
                )
            )
        )
        gt = re.search(r"Total Authorized in US Dollars\s*\$([\d,]+\.\d{2})", body, re.I)
        total = float(gt.group(1).replace(",", "")) if gt else None
        if total is not None:
            parsed.append(
                {
                    "po": po_num,
                    "date": po_date,
                    "proj_code": proj_code,
                    "target_lang": target_lang,
                    "ttypes": ttypes,
                    "total": round(total, 2),
                }
            )
    return sorted(parsed, key=lambda x: (x["date"], x["po"]))


def _norm_code(code: str) -> str:
    # Handle occasional missing leading '2' typo on Protemos (e.g. 61-D1541A-ABVLV vs 261-D1541A-ABVLV)
    return re.sub(r"^2(?=\d{2}-)", "", code.upper())


def _lang_ok(po_lang: str, proj_lps: list[int], lp_names: dict[int, str], proj_name: str) -> bool:
    base = (po_lang or "").lower().split("(")[0].strip()
    if not base:
        return True
    for lp_id in proj_lps:
        if base in (lp_names.get(lp_id, "")).lower():
            return True
    pname_lo = proj_name.lower()
    for k, prefix in LANG_CODE_HINTS.items():
        if k in base and prefix in pname_lo:
            return True
    return len(proj_lps) == 0


def build_rws_ls_plan(
    snapshot: dict[str, Any],
    pos: list[dict[str, Any]],
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
) -> tuple[list[PlannedReceivableOp], list[dict[str, Any]]]:
    """Generate dry-run flat-rate receivable ops for blank RWS Life Sciences projects >= min_local_id."""
    projects = snapshot["projects"]
    receivables = snapshot["receivables"]
    payables = snapshot["payables"]
    services = {s["id"]: s["name"] for s in snapshot["services"]}
    lang_pairs = {lp["id"]: lp["name"] for lp in snapshot["lang_pairs"]}

    rec_by_proj: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for r in receivables:
        rec_by_proj[r["project_id"]].append(r)

    pay_by_proj: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for p in payables:
        pay_by_proj[p["project_id"]].append(p)

    ls_projs = [
        p
        for p in projects
        if p.get("client_id") == RWS_CLIENT_ID
        and int(p.get("local_id") or 0) >= min_local_id
        and not rec_by_proj.get(p["id"])
        and re.match(r"^\d{2,3}-[A-Z0-9]+-[A-Z]+", p["name"])
    ]
    # Prioritize projects with payables & language pairs over empty duplicate shells
    ls_projs.sort(
        key=lambda x: (
            0 if (x.get("projectLangPairs") and pay_by_proj.get(x["id"])) else 1,
            x["local_id"],
        )
    )

    used_pos: set[str] = set()
    ops: list[PlannedReceivableOp] = []
    unmatched: list[dict[str, Any]] = []

    for proj in ls_projs:
        pname = proj["name"]
        start_date = (proj.get("start_at") or "")[:10]
        pdate = datetime.strptime(start_date, "%Y-%m-%d")
        proj_lps = [x["lang_pair_id"] for x in proj.get("projectLangPairs", [])]

        m_code = re.match(r"^(\d{2,3}-[A-Z0-9]+-[A-Z]+)", pname)
        pcode = m_code.group(1).upper() if m_code else ""
        m_tt = re.search(
            r"-\s*(HARM|ePRF|pPRF|ePROD|TRLV|BTLV|CGLV|ALGN|MIGR|EDAD|EDIT|REV|PRFLV|DTP|LSO|CRLV)\b",
            pname,
        )
        ptt = m_tt.group(1) if m_tt else ""

        cands: list[tuple[int, dict[str, Any]]] = []
        for po in pos:
            if po["po"] in used_pos:
                continue
            if po["proj_code"] != pcode and _norm_code(po["proj_code"]) != _norm_code(pcode):
                continue
            if not _lang_ok(po["target_lang"], proj_lps, lang_pairs, pname):
                continue
            if ptt and po["ttypes"] and ptt not in po["ttypes"]:
                continue
            podate = datetime.strptime(po["date"], "%Y-%m-%d")
            diff_days = abs((podate - pdate).days)
            if diff_days <= 30:
                cands.append((diff_days, po))

        cands.sort(key=lambda x: x[0])
        if not cands:
            unmatched.append(
                {
                    "project_local_id": proj["local_id"],
                    "start_date": start_date,
                    "name": pname,
                    "reason": "no_unused_po_match",
                }
            )
            continue

        diff_days, best_po = cands[0]
        used_pos.add(best_po["po"])

        svc_key = ptt or (best_po["ttypes"][0] if best_po["ttypes"] else "")
        svc_id = TASK_TYPE_TO_SVC.get(svc_key, 96792)

        lp_id = None
        po_base = (best_po["target_lang"] or "").lower().split("(")[0].strip()
        for cand_lp in proj_lps:
            if po_base and po_base in (lang_pairs.get(cand_lp, "")).lower():
                lp_id = cand_lp
                break
        if lp_id is None and len(proj_lps) == 1:
            lp_id = proj_lps[0]

        flags: list[str] = []
        if lp_id is None:
            flags.append("missing_project_lang_pair")
        if diff_days > 14:
            flags.append(f"date_gap_{diff_days}d")
        if len(cands) > 1 and cands[1][0] == diff_days:
            flags.append(f"multiple_same_day_pos:{[c[1]['po'] for c in cands[:2]]}")

        conf = "HIGH" if not flags else "REVIEW"
        total = best_po["total"]
        ops.append(
            PlannedReceivableOp(
                project_local_id=proj["local_id"],
                project_id=proj["id"],
                project_name=pname,
                start_date=start_date,
                client_name="RWS Group",
                action="create-flat-rate",
                receivable_id=None,
                receivable_local_id=None,
                service_id=svc_id,
                service_name=services.get(svc_id, str(svc_id)),
                lang_pair_id=lp_id,
                lang_pair_name=lang_pairs.get(lp_id, "") if lp_id else "",
                unit_id=0,
                unit_name="Flat",
                currency_id=USD_CURRENCY_ID,
                currency_code="USD",
                old_unit_amount=None,
                new_unit_amount=1.0,
                unit_price=total,
                old_total=0.0,
                new_total=total,
                delta=total,
                po_number=best_po["po"],
                source=f"rws_ls_email_po:{best_po['po']} ({best_po['date']})",
                confidence=conf,
                flag=";".join(flags),
                approved=(conf == "HIGH"),
            )
        )

    ops.sort(key=lambda x: x.project_local_id)
    unmatched.sort(key=lambda x: x["project_local_id"])
    return ops, unmatched
