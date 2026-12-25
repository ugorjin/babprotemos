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
    """Open Lionbridge Job Board in headed Chromium, capture auth & completed-jobs JSON."""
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
                    print(f"[captured] {url} (size={size})")
                except Exception:
                    pass

        page.on("request", handle_request)
        page.on("response", handle_response)

        print("Opening https://lcx-jobboard.lionbridge.com/completed-jobs ...")
        print("1. Complete SSO login in the Chromium window.")
        print("2. Make sure you are on the Completed Jobs page (scroll/load months if needed).")
        print("3. When you see your completed jobs (or [captured] lines below), press ENTER here.")
        page.goto("https://lcx-jobboard.lionbridge.com/completed-jobs", wait_until="domcontentloaded")

        # Wait for user confirmation so they can finish SSO & browse/load completed jobs
        try:
            input("\n>>> Press ENTER in this terminal once Completed Jobs has loaded... ")
        except EOFError:
            # Non-interactive fallback: wait up to timeout_sec for token/responses
            deadline = time.time() + timeout_sec
            while time.time() < deadline and not captured_token["value"] and not captured_responses:
                tok = _extract_token_from_storage(page)
                if tok:
                    captured_token["value"] = tok.replace("Bearer ", "").strip()
                    break
                time.sleep(1.5)

        if not captured_token["value"]:
            tok = _extract_token_from_storage(page)
            if tok:
                captured_token["value"] = tok.replace("Bearer ", "").strip()

        api_results: dict[str, Any] = {}
        token = captured_token["value"]
        if token:
            for base in (
                "https://lcx-marketplace.lionbridge.com",
                "https://lcx-jobboard.lionbridge.com",
            ):
                endpoint = f"{base}/jobs/api/v1/completed"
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
                        api_results[endpoint] = resp.json()
                        print(f"[api] Fetched {endpoint} (HTTP {resp.status})")
                        break
                    else:
                        print(f"[api] {endpoint} -> HTTP {resp.status}")
                except Exception as exc:
                    print(f"[api] {endpoint} failed: {exc}")
        else:
            print("[note] No Bearer token found in headers/storage; saving intercepted XHR responses only.")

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
    print(f"Saved Lionbridge data ({len(captured_responses)} intercepted responses, {len(api_results)} API calls) to {dest}")
    return dest


def fetch_symfonie_tasks(
    out_dir: Path,
    profile_dir: Path,
    since_date: str = "2026-05-01",
    timeout_sec: int = 300,
) -> Path:
    """Open RWS Symfonie in headed Chromium, wait for SSO login, and fetch V4 Tasks & TaskAmounts."""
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
            if any(k in url.lower() for k in ("task", "amount", "project", "api/")):
                try:
                    data = resp.json()
                    captured_responses.append({"url": url, "data": data})
                    print(f"[captured] {url[:100]}")
                except Exception:
                    pass

        page.on("request", handle_request)
        page.on("response", handle_response)

        print("Opening https://projects.moravia.com/ ...")
        print("1. Complete RWS/Moravia SSO login in the Chromium window.")
        print("2. Once you see the Symfonie dashboard/tasks, press ENTER here.")
        page.goto("https://projects.moravia.com/", wait_until="domcontentloaded")

        try:
            input("\n>>> Press ENTER in this terminal once Symfonie has loaded... ")
        except EOFError:
            deadline = time.time() + timeout_sec
            while time.time() < deadline:
                cur = page.url.lower()
                if cur.startswith("https://projects.moravia.com/") and "signin" not in cur and "login" not in cur:
                    break
                time.sleep(1.5)

        headers: dict[str, str] = {"Accept": "application/json"}
        if captured_token["value"]:
            headers["Authorization"] = f"Bearer {captured_token['value']}"

        def fetch_odata_collection(endpoint: str, max_pages: int = 20) -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            next_url: str | None = endpoint
            pages = 0
            while next_url and pages < max_pages:
                resp = context.request.get(next_url, headers=headers, timeout=60000)
                if not resp.ok:
                    print(f"GET {next_url} -> HTTP {resp.status}: {resp.text()[:200]}")
                    break
                body = resp.json()
                if isinstance(body, list):
                    items.extend(body)
                    break
                batch = body.get("value", [])
                items.extend(batch)
                next_url = body.get("@odata.nextLink")
                pages += 1
                print(f"  {endpoint}: fetched page {pages} ({len(items)} total)")
            return items

        base = "https://projects.moravia.com/api/V4"
        print("Querying Symfonie V4 API using authenticated browser session...")
        tasks = fetch_odata_collection(f"{base}/Tasks?$top=500&$orderby=Id desc")
        task_amounts = fetch_odata_collection(f"{base}/TaskAmounts?$top=500&$orderby=Id desc")

        context.close()

    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "rws_symfonie",
        "since_date": since_date,
        "tasks_count": len(tasks),
        "task_amounts_count": len(task_amounts),
        "tasks": tasks,
        "task_amounts": task_amounts,
        "intercepted_responses": captured_responses,
    }
    dest = out_dir / "symfonie_tasks.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved Symfonie data ({len(tasks)} tasks, {len(task_amounts)} amounts, {len(captured_responses)} intercepted) to {dest}")
    return dest
