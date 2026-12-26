"""Local headed-browser SSO fetchers for Lionbridge Job Board and RWS Symfonie.

Run these commands on your local machine so you can complete interactive SSO/MFA
in a real Chromium window. Playwright is imported lazily so the core Protemos CLI
remains zero-dependency.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _require_playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is required for interactive SSO fetchers.\n"
            "Install it locally with:\n"
            "  pip install -r requirements-fetch.txt\n"
            "  python -m playwright install chromium"
        ) from exc
    return sync_playwright


def _extract_token_from_storage(page: Any) -> str | None:
    """Scan localStorage and sessionStorage for a Bearer/OIDC access_token."""
    try:
        return page.evaluate(
            """() => {
                for (const store of [window.localStorage, window.sessionStorage]) {
                    if (!store) continue;
                    const direct = store.getItem('access_token');
                    if (direct && direct.length > 20) return direct;
                    for (let i = 0; i < store.length; i++) {
                        const k = store.key(i) || '';
                        const v = store.getItem(k) || '';
                        if (k.toLowerCase().includes('oidc') || k.toLowerCase().includes('token')) {
                            try {
                                const obj = JSON.parse(v);
                                if (obj && typeof obj.access_token === 'string' && obj.access_token.length > 20) {
                                    return obj.access_token;
                                }
                            } catch (_) {}
                            if (v.startsWith('eyJ') && v.length > 40) return v;
                        }
                    }
                }
                return null;
            }"""
        )
    except Exception:
        return None


def fetch_lionbridge_completed_jobs(
    out_dir: Path,
    profile_dir: Path,
    timeout_sec: int = 300,
) -> Path:
    """Open Lionbridge Job Board in headed Chromium, capture Bearer token, and fetch all 2026-05..2026-12 jobs."""
    sync_playwright = _require_playwright()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)

    captured_responses: list[dict[str, Any]] = []
    captured_token: dict[str, str | None] = {"value": None}

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        def handle_request(req: Any) -> None:
            auth = req.headers.get("authorization") or req.headers.get("Authorization")
            if auth and auth.lower().startswith("bearer ") and len(auth) > 30:
                if not captured_token["value"]:
                    print(f"[detected] Captured Bearer token from {req.url[:80]}")
                captured_token["value"] = auth.split(" ", 1)[1].strip()

        def handle_response(resp: Any) -> None:
            url = resp.url
            if "lionbridge.com" not in url.lower() or resp.status != 200:
                return
            ct = (resp.headers.get("content-type") or "").lower()
            if "json" not in ct:
                return
            if any(k in url.lower() for k in ("/jobs/", "completed", "earning", "invoice", "api/")):
                try:
                    data = resp.json()
                    captured_responses.append({"url": url, "data": data})
                    size = len(data) if isinstance(data, list) else len(str(data))
                    print(f"[captured] {url[:100]} (size={size})")
                except Exception:
                    pass

        # Listen across ALL tabs/popups in this browser context
        context.on("request", handle_request)
        context.on("response", handle_response)

        print("Opening https://lcx-jobboard.lionbridge.com/completed-jobs ...")
        print("Complete SSO login if prompted. Waiting automatically for Bearer token...")
        page.goto("https://lcx-jobboard.lionbridge.com/completed-jobs", wait_until="domcontentloaded")

        # Automatically wait until Bearer token is captured (immune to pasted newlines)
        deadline = time.time() + timeout_sec
        while time.time() < deadline and not captured_token["value"]:
            for pg in context.pages:
                tok = _extract_token_from_storage(pg)
                if tok:
                    captured_token["value"] = tok.replace("Bearer ", "").strip()
                    print("[detected] Captured Bearer token from browser storage.")
                    break
            if not captured_token["value"]:
                page.wait_for_timeout(1000)

        api_results: dict[str, Any] = {}
        token = captured_token["value"]
        if token:
            print("Fetching ALL Lionbridge completed jobs (2026-05 through 2026-12, pageSize=100)...")
            for year, month in [(2026, m) for m in range(5, 13)]:
                endpoint = (
                    f"https://lcx-marketplace.lionbridge.com/interface/resources/api/v2/"
                    f"jobs/completed/{year}/{month}?page=0&pageSize=100&requestOrigin=Web"
                )
                try:
                    resp = context.request.get(
                        endpoint,
                        headers={
                            "Authorization": f"Bearer {token}",
                            "Accept": "application/json",
                        },
                        timeout=30000,
                    )
                    if resp.ok:
                        body = resp.json()
                        items = body.get("items", []) if isinstance(body, dict) else body
                        tot = body.get("total", len(items)) if isinstance(body, dict) else len(items)
                        api_results[f"{year}-{month:02d}"] = body
                        print(f"  [api] {year}-{month:02d}: fetched {len(items)} / {tot} jobs")
                    else:
                        print(f"  [api] {year}-{month:02d} -> HTTP {resp.status}")
                except Exception as exc:
                    print(f"  [api] {year}-{month:02d} failed: {exc}")
        else:
            print(f"[warn] Timed out after {timeout_sec}s without capturing a Bearer token.")

        context.close()

    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "lionbridge_jobboard",
        "token_captured": bool(token),
        "api_results": api_results,
        "intercepted_responses": captured_responses,
    }
    dest = out_dir / "lionbridge_completed_jobs.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    total_jobs = sum(len(v.get("items", [])) for v in api_results.values() if isinstance(v, dict))
    print(f"Saved Lionbridge data ({total_jobs} jobs across {len(api_results)} months) to {dest}")
    return dest


def fetch_symfonie_tasks(
    out_dir: Path,
    profile_dir: Path,
    since_date: str = "2026-04-25",
    timeout_sec: int = 300,
) -> Path:
    """Open RWS Symfonie in headed Chromium, fetch recent /odata/tasks and /task/{id}/financial/flat data."""
    sync_playwright = _require_playwright()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)

    captured_responses: list[dict[str, Any]] = []
    captured_token: dict[str, str | None] = {"value": None}

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        def handle_request(req: Any) -> None:
            auth = req.headers.get("authorization") or req.headers.get("Authorization")
            if auth and auth.lower().startswith("bearer ") and len(auth) > 30:
                if not captured_token["value"]:
                    print(f"[detected] Captured Bearer token from {req.url[:80]}")
                captured_token["value"] = auth.split(" ", 1)[1].strip()

        def handle_response(resp: Any) -> None:
            url = resp.url
            if "moravia.com" not in url.lower() or resp.status != 200:
                return
            ct = (resp.headers.get("content-type") or "").lower()
            if "json" not in ct:
                return
            try:
                data = resp.json()
                captured_responses.append({"url": url, "data": data})
                print(f"[captured] {url[:115]}")
            except Exception:
                pass

        context.on("request", handle_request)
        context.on("response", handle_response)

        print("Opening https://projects.moravia.com/ ...")
        print("Complete RWS/Moravia SSO login if prompted. Waiting automatically for Symfonie to load...")
        page.goto("https://projects.moravia.com/", wait_until="domcontentloaded")

        # Wait until we are on projects.moravia.com (past SSO) and cookies are active
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            cur = page.url.lower()
            if cur.startswith("https://projects.moravia.com/") and "signin" not in cur and "login" not in cur:
                page.wait_for_timeout(3000)
                break
            page.wait_for_timeout(1000)

        headers: dict[str, str] = {"Accept": "application/json"}
        if captured_token["value"]:
            headers["Authorization"] = f"Bearer {captured_token['value']}"

        # 1. Fetch newest tasks directly from Symfonie's web OData endpoint
        tasks_by_id: dict[int, dict[str, Any]] = {}
        next_url: str | None = (
            "https://projects.moravia.com/odata/tasks"
            "?$orderby=id%20desc&$top=100&$filter=(isArchived%20eq%20false)"
        )
        for page_idx in range(3):
            if not next_url:
                break
            try:
                resp = context.request.get(next_url, headers=headers, timeout=30000)
                if not resp.ok:
                    print(f"  [odata] page {page_idx + 1} -> HTTP {resp.status}")
                    break
                body = resp.json()
                batch = body.get("value", []) if isinstance(body, dict) else []
                for t in batch:
                    if t.get("id"):
                        tasks_by_id[int(t["id"])] = t
                print(f"  [odata] tasks page {page_idx + 1}: {len(batch)} items (total unique: {len(tasks_by_id)})")
                next_url = body.get("@odata.nextLink") if isinstance(body, dict) else None
            except Exception as exc:
                print(f"  [odata] page {page_idx + 1} failed: {exc}")
                break

        # Also merge any tasks captured from page traffic
        for ir in captured_responses:
            if "/odata/tasks" in ir["url"].lower() and isinstance(ir["data"], dict) and isinstance(ir["data"].get("value"), list):
                for t in ir["data"]["value"]:
                    if t.get("id"):
                        tasks_by_id[int(t["id"])] = t

        recent_tasks = [
            t for t in tasks_by_id.values()
            if str(t.get("plannedEnd") or "") >= since_date
        ]
        recent_tasks.sort(key=lambda x: int(x["id"]), reverse=True)
        print(f"Found {len(recent_tasks)} Symfonie tasks with plannedEnd >= {since_date}.")

        # 2. Visit the first recent task's /financial/flat page to discover its exact JSON/OData endpoint
        task_financials: dict[str, Any] = {}
        discovered_pattern: str | None = None
        if recent_tasks:
            tid0 = int(recent_tasks[0]["id"])
            before_count = len(captured_responses)
            fin_url = f"https://projects.moravia.com/task/{tid0}/financial/flat"
            print(f"Inspecting {fin_url} to discover financials API...")
            page.goto(fin_url, wait_until="networkidle", timeout=30000)
            page.wait_for_timeout(2000)

            # Look for any newly captured JSON URL containing tid0
            for ir in captured_responses[before_count:]:
                u = ir["url"]
                if str(tid0) in u and any(k in u.lower() for k in ("finan", "amount", "flat", "order", "price", "bill")):
                    discovered_pattern = u.replace(str(tid0), "{id}")
                    task_financials[str(tid0)] = ir["data"]
                    print(f"[discovered] Financials endpoint: {discovered_pattern}")
                    break

            # Fallback: if any JSON response contained tid0 at all
            if not discovered_pattern:
                for ir in captured_responses[before_count:]:
                    u = ir["url"]
                    if str(tid0) in u:
                        discovered_pattern = u.replace(str(tid0), "{id}")
                        task_financials[str(tid0)] = ir["data"]
                        print(f"[discovered-fallback] Endpoint: {discovered_pattern}")
                        break

            # 3. Replay discovered endpoint for ALL recent tasks (or scrape rendered text if server-rendered)
            if discovered_pattern:
                print(f"Fetching financials for all {len(recent_tasks)} recent tasks...")
                for idx, t in enumerate(recent_tasks, 1):
                    tid = int(t["id"])
                    if str(tid) in task_financials:
                        continue
                    u = discovered_pattern.replace("{id}", str(tid))
                    try:
                        resp = context.request.get(u, headers=headers, timeout=20000)
                        if resp.ok:
                            task_financials[str(tid)] = resp.json()
                    except Exception:
                        pass
                    if idx % 20 == 0:
                        print(f"  progress: {idx}/{len(recent_tasks)} tasks")
            else:
                print("No JSON financials endpoint detected; reading /financial/flat page text directly...")
                for idx, t in enumerate(recent_tasks, 1):
                    tid = int(t["id"])
                    try:
                        page.goto(f"https://projects.moravia.com/task/{tid}/financial/flat", wait_until="networkidle", timeout=20000)
                        task_financials[str(tid)] = {"page_text": page.inner_text("body")[:3000]}
                    except Exception as exc:
                        task_financials[str(tid)] = {"error": str(exc)}
                    if idx % 10 == 0:
                        print(f"  progress: {idx}/{len(recent_tasks)} tasks")

        context.close()

    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "rws_symfonie",
        "since_date": since_date,
        "recent_tasks_count": len(recent_tasks),
        "discovered_pattern": discovered_pattern,
        "recent_tasks": recent_tasks,
        "task_financials": task_financials,
        "intercepted_responses": captured_responses[-30:],
    }
    dest = out_dir / "symfonie_tasks.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved Symfonie data ({len(recent_tasks)} tasks, {len(task_financials)} financials) to {dest}")
    return dest


def fetch_lionbridge_eprocurement(
    out_dir: Path,
    profile_dir: Path,
    timeout_sec: int = 300,
) -> Path:
    """Open Lionbridge eProcurement, wait for Dashboard SSO, and auto-scrape POs list & detail pages."""
    sync_playwright = _require_playwright()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        print("Opening https://eprocurement.lionbridge.com/ ...")
        print("Complete SSO login if prompted. Waiting automatically for eProcurement Dashboard...")
        page.goto("https://eprocurement.lionbridge.com/", wait_until="domcontentloaded")

        # Non-blocking wait until Dashboard/En-US loads on any tab (keeps browser responsive!)
        deadline = time.time() + timeout_sec
        eproc_page = None
        while time.time() < deadline and eproc_page is None:
            for pg in context.pages:
                u = pg.url.lower()
                if "eprocurement.lionbridge.com" in u and "login" not in u and "signin" not in u:
                    eproc_page = pg
                    break
            if eproc_page is None:
                page.wait_for_timeout(1000)

        if eproc_page is None:
            context.close()
            raise TimeoutError(f"Timed out after {timeout_sec}s waiting for eProcurement Dashboard.")

        eproc_page.wait_for_load_state("networkidle", timeout=30000)
        eproc_page.wait_for_timeout(1500)
        print(f"[detected] Logged into {eproc_page.url}")

        def scrape_page(pg: Any) -> dict[str, Any]:
            tables = pg.evaluate(
                """() => Array.from(document.querySelectorAll('table')).map(tbl =>
                    Array.from(tbl.querySelectorAll('tr')).map(tr =>
                        Array.from(tr.querySelectorAll('th,td')).map(c => (c.innerText || '').trim())
                    ).filter(row => row.some(Boolean))
                ).filter(t => t.length > 0)"""
            )
            links = pg.evaluate(
                """() => Array.from(document.querySelectorAll('a[href]')).map(a => ({
                    text: (a.innerText || '').trim(),
                    href: a.href
                })).filter(x => x.text || x.href)"""
            )
            return {
                "url": pg.url,
                "tables": tables,
                "links": links[:200],
                "body_text": pg.inner_text("body")[:25000],
            }

        page_snapshots: list[dict[str, Any]] = []
        po_detail_urls: list[tuple[str, str]] = []
        seen_urls: set[str] = set()

        def scrape_current_view(label: str) -> None:
            snap = scrape_page(eproc_page)
            snap["label"] = label
            page_snapshots.append(snap)
            print(f"[scraped] {label} ({len(snap['tables'])} tables)")
            for lnk in snap["links"]:
                h = lnk["href"]
                if "read.aspx" in h.lower() and h not in seen_urls:
                    seen_urls.add(h)
                    po_detail_urls.append((f"{label}:{len(po_detail_urls)+1}", h))

        target_views = [
            ("POs_ToAccept", "https://eprocurement.lionbridge.com/En-US/POs/Views/ToAccept.aspx"),
            ("POs_ToInvoice", "https://eprocurement.lionbridge.com/En-US/POs/Views/ToInvoice.aspx"),
            ("Invoices_Created", "https://eprocurement.lionbridge.com/En-US/Invoices/Views/Created.aspx"),
            ("Invoices_Submitted", "https://eprocurement.lionbridge.com/En-US/Invoices/Views/Processed.aspx"),
        ]

        for view_name, view_url in target_views:
            try:
                print(f"[nav] Opening {view_name} -> {view_url}")
                eproc_page.goto(view_url, wait_until="networkidle", timeout=30000)
                eproc_page.wait_for_timeout(1200)
                scrape_current_view(f"{view_name}:default")

                # Check for any Site <select> dropdown and iterate all options (e.g. Ireland, USA)
                selects = eproc_page.locator("select")
                sel_count = selects.count()
                for si in range(sel_count):
                    sel = selects.nth(si)
                    opts = sel.evaluate(
                        """el => Array.from(el.options).map(o => ({
                            value: o.value, text: (o.text || '').trim(), selected: o.selected
                        }))"""
                    )
                    if len(opts) <= 1:
                        continue
                    for opt in opts:
                        if opt["selected"]:
                            continue
                        print(f"  [dropdown] {view_name} selecting '{opt['text']}' (value={opt['value']})...")
                        try:
                            with eproc_page.expect_navigation(wait_until="networkidle", timeout=20000):
                                sel.select_option(value=opt["value"])
                        except Exception:
                            eproc_page.wait_for_timeout(2500)
                        scrape_current_view(f"{view_name}:{opt['text']}")
                        # Re-locate select after ASP.NET postback
                        sel = eproc_page.locator("select").nth(si)
            except Exception as exc:
                print(f"[warn] Error on {view_name}: {exc}")

        # Fetch PO detail pages (Read.aspx) for up to 50 POs
        po_details: dict[str, Any] = {}
        if po_detail_urls:
            print(f"[api] Fetching {min(len(po_detail_urls), 50)} PO detail pages...")
            for idx, (tag, po_url) in enumerate(po_detail_urls[:50], 1):
                try:
                    eproc_page.goto(po_url, wait_until="domcontentloaded", timeout=20000)
                    eproc_page.wait_for_timeout(700)
                    po_details[po_url] = {
                        "tag": tag,
                        "url": po_url,
                        "body_text": eproc_page.inner_text("body")[:8000],
                    }
                except Exception as exc:
                    po_details[po_url] = {"tag": tag, "url": po_url, "error": str(exc)}
                if idx % 10 == 0:
                    print(f"  progress: {idx}/{min(len(po_detail_urls), 50)} PO details")
            print(f"[api] Captured {len(po_details)} PO detail pages.")

        context.close()

    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "lionbridge_eprocurement",
        "page_snapshots": page_snapshots,
        "po_details": po_details,
    }
    dest = out_dir / "lionbridge_eprocurement.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved eProcurement data ({len(page_snapshots)} view snapshots, {len(po_details)} PO details) to {dest}")
    return dest


def fetch_welocalize_tasks(
    out_dir: Path,
    profile_dir: Path,
    timeout_sec: int = 300,
) -> Path:
    """Open Welocalize Junction, wait for Okta SSO, and auto-paginate hypnos.welocalize.tools task history."""
    sync_playwright = _require_playwright()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)

    captured_headers: dict[str, str] = {}
    ready = {"ok": False}

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        def handle_request(req: Any) -> None:
            if "hypnos.welocalize.tools" in req.url.lower():
                auth = req.headers.get("authorization") or req.headers.get("Authorization")
                if auth:
                    captured_headers["Authorization"] = auth

        def handle_response(resp: Any) -> None:
            if "hypnos.welocalize.tools/v" in resp.url.lower() and resp.status == 200:
                if not ready["ok"]:
                    print(f"[detected] Authenticated hypnos.welocalize.tools session ({resp.url[:80]})")
                ready["ok"] = True

        context.on("request", handle_request)
        context.on("response", handle_response)

        print("Opening https://junction.welocalize.com/vendor-portal/tasks ...")
        print("Complete Okta SSO login if prompted. Waiting automatically for hypnos.welocalize.tools...")
        page.goto("https://junction.welocalize.com/vendor-portal/tasks", wait_until="domcontentloaded")

        deadline = time.time() + timeout_sec
        while time.time() < deadline and not ready["ok"]:
            page.wait_for_timeout(1000)

        if not ready["ok"]:
            context.close()
            raise TimeoutError(f"Timed out after {timeout_sec}s waiting for Welocalize Junction login.")

        page.wait_for_timeout(2000)

        # Auto-paginate ALL completed tasks from 2026-05-01 through 2026-12-31
        all_tasks: dict[int, dict[str, Any]] = {}
        offset = 0
        limit = 100
        print("Fetching ALL Welocalize completed tasks (2026-05-01 through 2026-12-31)...")
        for _ in range(30):
            url = (
                "https://hypnos.welocalize.tools/v2/task-list/history"
                f"?%24limit={limit}&%24offset={offset}&%24order_by=dueDate&%24order_dir=desc"
                "&%24min.completedDate=2026-05-01T00%3A00%3A00.000Z"
                "&%24max.completedDate=2026-12-31T23%3A59%3A59.999Z"
            )
            body = None
            try:
                res = page.evaluate(
                    """async ([u, hdrs]) => {
                        const r = await fetch(u, { credentials: 'include', headers: hdrs });
                        const text = await r.text();
                        return { ok: r.ok, status: r.status, text };
                    }""",
                    [url, captured_headers],
                )
                if res.get("ok"):
                    body = json.loads(res["text"])
                else:
                    print(f"  [fetch] offset={offset} -> HTTP {res.get('status')}")
            except Exception as exc:
                print(f"  [fetch] offset={offset} failed ({exc}); falling back to direct tab navigation...")

            if body is None:
                # Top-level navigation avoids CORS preflight completely
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                raw_txt = page.inner_text("body")
                try:
                    body = json.loads(raw_txt)
                except Exception:
                    print(f"  [goto] offset={offset} non-JSON response: {raw_txt[:200]}")
                    break

            rows = body.get("data", []) if isinstance(body, dict) else (body if isinstance(body, list) else [])
            meta = body.get("meta", {}) if isinstance(body, dict) else {}
            for r in rows:
                tid = r.get("taskId")
                if tid is not None:
                    all_tasks[int(tid)] = r
            print(f"  [api] offset={offset}: fetched {len(rows)} rows (total unique: {len(all_tasks)}, meta={meta})")
            if len(rows) < limit:
                break
            offset += limit

        context.close()

    tasks_list = sorted(all_tasks.values(), key=lambda x: str(x.get("completedDate") or ""))
    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "welocalize_junction",
        "tasks_count": len(tasks_list),
        "tasks": tasks_list,
    }
    dest = out_dir / "welocalize_tasks.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved {len(tasks_list)} Welocalize completed tasks to {dest}")
    return dest
