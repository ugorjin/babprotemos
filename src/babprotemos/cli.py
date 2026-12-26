"""CLI entrypoint for babprotemos."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from .apply import apply_plan
from .client import ProtemosClient
from .fetchers import (
    fetch_lionbridge_completed_jobs,
    fetch_lionbridge_eprocurement,
    fetch_symfonie_tasks,
    fetch_welocalize_tasks,
)
from .guards import DEFAULT_MIN_LOCAL_ID, is_known_dummy_receivable
from .lionbridge import build_lionbridge_plan, load_lionbridge_jobs
from .rws_ls import build_rws_ls_plan, load_rws_ls_pos
from .snapshot import load_snapshot, pull_snapshot
from .symfonie import build_symfonie_plan, load_symfonie_data
from .welocalize import build_welocalize_plan, write_plan_files


def cmd_snapshot(args: argparse.Namespace) -> int:
    client = ProtemosClient()
    out = pull_snapshot(client, Path(args.out_dir))
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    print(f"Snapshot saved to {out}")
    for k, v in meta["counts"].items():
        print(f"  {k:<15}: {v}")
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    snap = load_snapshot(Path(args.snapshot_dir))
    clients = {c["user_id"]: c["name"] for c in snap["clients"]}
    rec_by_proj = defaultdict(list)
    for r in snap["receivables"]:
        rec_by_proj[r["project_id"]].append(r)

    projs = [
        p for p in snap["projects"] if int(p.get("local_id") or 0) >= args.min_local_id
    ]
    projs.sort(key=lambda x: x["local_id"])
    print(f"Projects >= P{args.min_local_id}: {len(projs)}")

    stats = defaultdict(lambda: {"total": 0, "valid": 0, "blank": 0, "dummy": 0, "invoiced": 0})
    for p in projs:
        cname = clients.get(p["client_id"], f"Client({p['client_id']})")
        recs = rec_by_proj.get(p["id"], [])
        st = stats[cname]
        st["total"] += 1
        if not recs:
            st["blank"] += 1
        else:
            if any(r.get("invoice_id") for r in recs):
                st["invoiced"] += 1
            if all(is_known_dummy_receivable(r) for r in recs):
                st["dummy"] += 1
            else:
                st["valid"] += 1

    print(f"\n{'Client':<38} {'Tot':>4} {'Valid':>5} {'Blank':>5} {'Dummy':>5} {'Inv':>4}")
    for cname, st in sorted(stats.items(), key=lambda x: -x[1]["total"]):
        print(
            f"{cname:<38} {st['total']:>4} {st['valid']:>5} {st['blank']:>5} {st['dummy']:>5} {st['invoiced']:>4}"
        )
    return 0


def cmd_plan_welocalize(args: argparse.Namespace) -> int:
    snap = load_snapshot(Path(args.snapshot_dir))
    ops = build_welocalize_plan(snap, min_local_id=args.min_local_id)
    csv_path, json_path = write_plan_files(ops, Path(args.out_dir), prefix="welocalize_plan")

    high = [o for o in ops if o.confidence == "HIGH"]
    review = [o for o in ops if o.confidence != "HIGH"]
    old_sum = sum(o.old_total for o in ops)
    new_sum = sum(o.new_total for o in ops)
    high_new_sum = sum(o.new_total for o in high)

    print(f"Welocalize plan written to:\n  CSV : {csv_path}\n  JSON: {json_path}")
    print(f"\nTotal projects : {len(ops)}")
    print(f"  HIGH (auto-approved): {len(high)}  (proposed total: ${high_new_sum:,.2f})")
    print(f"  REVIEW (flagged)    : {len(review)}")
    print(f"  Dummy total before  : ${old_sum:,.2f}")
    print(f"  Proposed total all  : ${new_sum:,.2f}")
    if review:
        print("\nFlagged for manual review:")
        for o in review:
            print(
                f"  P{o.project_local_id} | {o.start_date} | {o.project_name[:45]} | "
                f"proposed={o.new_unit_amount} {o.unit_name} (${o.new_total:.2f}) | {o.flag}"
            )
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    client = ProtemosClient()
    project_ids = None
    if args.projects:
        project_ids = {int(x.strip().lstrip("Pp")) for x in args.projects.split(",") if x.strip()}

    summary = apply_plan(
        client=client,
        plan_path=Path(args.plan),
        backup_dir=Path(args.backup_dir),
        execute=args.execute,
        project_local_ids=project_ids,
        limit=args.limit,
        include_unapproved=args.include_unapproved,
        allow_non_dummy=args.allow_non_dummy,
        min_local_id=args.min_local_id,
    )
    print(json.dumps(summary, indent=2))
    return 0 if not summary["errors"] else 1


def cmd_plan_lionbridge(args: argparse.Namespace) -> int:
    snap = load_snapshot(Path(args.snapshot_dir))
    jobs = load_lionbridge_jobs(Path(args.jobs_json))
    ops, unmatched = build_lionbridge_plan(snap, jobs, min_local_id=args.min_local_id)
    csv_path, json_path = write_plan_files(ops, Path(args.out_dir), prefix="lionbridge_plan")

    high = [o for o in ops if o.confidence == "HIGH"]
    review = [o for o in ops if o.confidence != "HIGH"]
    by_proj = sorted({o.project_local_id for o in high})
    total_usd = sum(o.new_total for o in high)

    print(f"Loaded {len(jobs)} unique Lionbridge completed jobs.")
    print(f"Lionbridge plan written to:\n  CSV : {csv_path}\n  JSON: {json_path}")
    print(f"\nPlanned receivable ops : {len(ops)} across {len({o.project_local_id for o in ops})} projects")
    print(f"  HIGH (auto-approved) : {len(high)} ops across {len(by_proj)} projects (total: ${total_usd:,.2f})")
    print(f"  REVIEW (flagged)     : {len(review)} ops")
    if review:
        print("\nFlagged for manual review:")
        for o in review:
            print(f"  P{o.project_local_id} | {o.project_name[:50]} | ${o.new_total:.2f} | PO={o.po_number} | {o.flag}")
    if unmatched:
        print(f"\nUnmatched / partial Lionbridge projects ({len(unmatched)}):")
        for u in unmatched:
            print(f"  P{u['project_local_id']} | {u['start_date']} | {u['name'][:55]} | {u['reason']}")
    return 0


def cmd_plan_symfonie(args: argparse.Namespace) -> int:
    snap = load_snapshot(Path(args.snapshot_dir))
    sym_tasks = load_symfonie_data(Path(args.symfonie_json))
    ops, unmatched = build_symfonie_plan(snap, sym_tasks, min_local_id=args.min_local_id)
    csv_path, json_path = write_plan_files(ops, Path(args.out_dir), prefix="symfonie_plan")

    high = [o for o in ops if o.confidence == "HIGH"]
    review = [o for o in ops if o.confidence != "HIGH"]
    total_usd = sum(o.new_total for o in high)

    print(f"Loaded {len(sym_tasks)} billable Symfonie tasks.")
    print(f"Symfonie plan written to:\n  CSV : {csv_path}\n  JSON: {json_path}")
    print(f"\nPlanned receivable ops : {len(ops)} across {len({o.project_local_id for o in ops})} projects")
    print(f"  HIGH (auto-approved) : {len(high)} ops across {len({o.project_local_id for o in high})} projects (total: ${total_usd:,.2f})")
    print(f"  REVIEW (flagged)     : {len(review)} ops")
    if review:
        print("\nFlagged for manual review:")
        for o in review:
            print(f"  P{o.project_local_id} | {o.start_date} | {o.project_name[:48]} | {o.new_unit_amount} {o.unit_name} (${o.new_total:.2f}) | PO={o.po_number} | {o.flag}")
    if unmatched:
        print(f"\nUnmatched / duplicate RWS Symfonie projects ({len(unmatched)}):")
        for u in unmatched:
            print(f"  P{u['project_local_id']} | {u['start_date']} | {u['name'][:55]} | {u['reason']}")
    return 0


def cmd_plan_rws_ls(args: argparse.Namespace) -> int:
    snap = load_snapshot(Path(args.snapshot_dir))
    pos = load_rws_ls_pos(Path(args.pos_json))
    ops, unmatched = build_rws_ls_plan(snap, pos, min_local_id=args.min_local_id)
    csv_path, json_path = write_plan_files(ops, Path(args.out_dir), prefix="rws_ls_plan")

    high = [o for o in ops if o.confidence == "HIGH"]
    review = [o for o in ops if o.confidence != "HIGH"]
    total_usd = sum(o.new_total for o in high)

    print(f"Loaded {len(pos)} unique RWS Life Sciences POs.")
    print(f"RWS LS plan written to:\n  CSV : {csv_path}\n  JSON: {json_path}")
    print(f"\nPlanned receivable ops : {len(ops)} across {len({o.project_local_id for o in ops})} projects")
    print(f"  HIGH (auto-approved) : {len(high)} ops (total: ${total_usd:,.2f})")
    print(f"  REVIEW (flagged)     : {len(review)} ops")
    if review:
        print("\nFlagged for manual review:")
        for o in review:
            print(f"  P{o.project_local_id} | {o.start_date} | {o.project_name[:48]} | ${o.new_total:.2f} | PO={o.po_number} | {o.flag}")
    if unmatched:
        print(f"\nUnmatched / duplicate RWS LS projects ({len(unmatched)}):")
        for u in unmatched:
            print(f"  P{u['project_local_id']} | {u['start_date']} | {u['name'][:55]} | {u['reason']}")
    return 0


def cmd_fetch_lionbridge(args: argparse.Namespace) -> int:
    fetch_lionbridge_completed_jobs(
        out_dir=Path(args.out_dir),
        profile_dir=Path(args.profile_dir),
        timeout_sec=args.timeout,
    )
    return 0


def cmd_fetch_eprocurement(args: argparse.Namespace) -> int:
    fetch_lionbridge_eprocurement(
        out_dir=Path(args.out_dir),
        profile_dir=Path(args.profile_dir),
        timeout_sec=args.timeout,
    )
    return 0


def cmd_fetch_symfonie(args: argparse.Namespace) -> int:
    fetch_symfonie_tasks(
        out_dir=Path(args.out_dir),
        profile_dir=Path(args.profile_dir),
        since_date=args.since,
        timeout_sec=args.timeout,
    )
    return 0


def cmd_fetch_welocalize(args: argparse.Namespace) -> int:
    fetch_welocalize_tasks(
        out_dir=Path(args.out_dir),
        profile_dir=Path(args.profile_dir),
        timeout_sec=args.timeout,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="babprotemos", description="Safe Protemos receivables updater")
    sub = parser.add_subparsers(dest="command", required=True)

    p_snap = sub.add_parser("snapshot", help="Download a read-only snapshot from Protemos API")
    p_snap.add_argument("--out-dir", default="data/snapshot", help="Snapshot output directory")
    p_snap.set_defaults(func=cmd_snapshot)

    p_aud = sub.add_parser("audit", help="Audit projects and receivable states from a snapshot")
    p_aud.add_argument("--snapshot-dir", default="data/snapshot")
    p_aud.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_aud.set_defaults(func=cmd_audit)

    p_welo = sub.add_parser("plan-welocalize", help="Generate dry-run Welocalize receivable plan")
    p_welo.add_argument("--snapshot-dir", default="data/snapshot")
    p_welo.add_argument("--out-dir", default="previews")
    p_welo.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_welo.set_defaults(func=cmd_plan_welocalize)

    p_lb = sub.add_parser("plan-lionbridge", help="Generate dry-run Lionbridge receivable plan from Job Board JSON")
    p_lb.add_argument("--snapshot-dir", default="data/snapshot")
    p_lb.add_argument("--jobs-json", default="data/external/lionbridge_completed_jobs.json")
    p_lb.add_argument("--out-dir", default="previews")
    p_lb.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_lb.set_defaults(func=cmd_plan_lionbridge)

    p_sym = sub.add_parser("plan-symfonie", help="Generate dry-run RWS Symfonie receivable plan from Symfonie JSON")
    p_sym.add_argument("--snapshot-dir", default="data/snapshot")
    p_sym.add_argument("--symfonie-json", default="data/external/symfonie_tasks.json")
    p_sym.add_argument("--out-dir", default="previews")
    p_sym.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_sym.set_defaults(func=cmd_plan_symfonie)

    p_rls = sub.add_parser("plan-rws-ls", help="Generate dry-run RWS Life Sciences plan from mailindex PO emails JSON")
    p_rls.add_argument("--snapshot-dir", default="data/snapshot")
    p_rls.add_argument("--pos-json", default="data/external/rws_ls_pos.json")
    p_rls.add_argument("--out-dir", default="previews")
    p_rls.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_rls.set_defaults(func=cmd_plan_rws_ls)

    p_app = sub.add_parser("apply", help="Dry-run or execute an approved receivable plan")
    p_app.add_argument("--plan", required=True, help="Path to plan JSON file")
    p_app.add_argument("--backup-dir", default="snapshots", help="Pre-write backup directory")
    p_app.add_argument("--execute", action="store_true", help="Actually perform writes (default is dry-run)")
    p_app.add_argument("--projects", help="Comma-separated project local IDs (e.g. P3179,P3180)")
    p_app.add_argument("--limit", type=int, help="Maximum number of operations to run")
    p_app.add_argument("--include-unapproved", action="store_true")
    p_app.add_argument("--allow-non-dummy", action="store_true")
    p_app.add_argument("--min-local-id", type=int, default=DEFAULT_MIN_LOCAL_ID)
    p_app.set_defaults(func=cmd_apply)

    p_flb = sub.add_parser(
        "fetch-lionbridge",
        help="Open headed Chromium for Lionbridge Job Board SSO and save completed jobs",
    )
    p_flb.add_argument("--out-dir", default="data/external")
    p_flb.add_argument("--profile-dir", default="data/browser_profile/lionbridge")
    p_flb.add_argument("--timeout", type=int, default=300)
    p_flb.set_defaults(func=cmd_fetch_lionbridge)

    p_fep = sub.add_parser(
        "fetch-eprocurement",
        help="Open headed Chromium for Lionbridge eProcurement SSO and save PO JSON + table rows",
    )
    p_fep.add_argument("--out-dir", default="data/external")
    p_fep.add_argument("--profile-dir", default="data/browser_profile/lionbridge")
    p_fep.add_argument("--timeout", type=int, default=300)
    p_fep.set_defaults(func=cmd_fetch_eprocurement)

    p_fsym = sub.add_parser(
        "fetch-symfonie",
        help="Open headed Chromium for RWS Symfonie SSO and save OData tasks + finances",
    )
    p_fsym.add_argument("--out-dir", default="data/external")
    p_fsym.add_argument("--profile-dir", default="data/browser_profile/symfonie")
    p_fsym.add_argument("--since", default="2026-04-25")
    p_fsym.add_argument("--timeout", type=int, default=300)
    p_fsym.set_defaults(func=cmd_fetch_symfonie)

    p_fwel = sub.add_parser(
        "fetch-welocalize",
        help="Open headed Chromium for Welocalize Junction Okta SSO and save task/PO JSON until closed",
    )
    p_fwel.add_argument("--out-dir", default="data/external")
    p_fwel.add_argument("--profile-dir", default="data/browser_profile/welocalize")
    p_fwel.add_argument("--timeout", type=int, default=600)
    p_fwel.set_defaults(func=cmd_fetch_welocalize)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
