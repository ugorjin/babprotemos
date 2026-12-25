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
            "  playwright install chromium"
        ) from exc
    return sync_playwright


def fetch_lionbridge_completed_jobs(
    out_dir: Path,
    profile_dir: Path,
    timeout_sec: int = 300,
) -> Path:
    """Open Lionbridge Job Board in headed Chromium, wait for SSO login, and save completed jobs."""
    sync_playwright = _require_playwright()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)

    captured_responses: list[dict[str, Any]] = []

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        def handle_response(resp: Any) -> None:
            url = resp.url
            if "/jobs/api/" in url and "completed" in url.lower() and resp.status == 200:
                try:
                    data = resp.json()
                    captured_responses.append({"url": url, "data": data})
                except Exception:
                    pass

        page.on("response", handle_response)

        print("Opening https://lcx-jobboard.lionbridge.com/completed-jobs ...")
        print("Complete SSO login in the browser window. Waiting up to "
              f"{timeout_sec}s for authentication...")
        page.goto("https://lcx-jobboard.lionbridge.com/completed-jobs", wait_until="domcontentloaded")

        deadline = time.time() + timeout_sec
        token: str | None = None
        while time.time() < deadline:
            try:
                if "lcx-jobboard.lionbridge.com" in page.url:
                    raw = page.evaluate("() => window.localStorage.getItem('access_token')")
                    if raw and len(str(raw)) > 20:
                        token = str(raw).replace("Bearer ", "").strip()
                        break
            except Exception:
                pass
            time.sleep(1.5)

        if not token and not captured_responses:
            context.close()
            raise TimeoutError(
                f"Timed out after {timeout_sec}s waiting for Lionbridge Job Board login."
            )

        # Give the SPA a moment to finish initial completed-jobs XHR calls
        time.sleep(3.0)

        api_results: dict[str, Any] = {}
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
                        print(f"Fetched {endpoint} (HTTP {resp.status})")
                        break
                    else:
                        print(f"Probe {endpoint} -> HTTP {resp.status}")
                except Exception as exc:
                    print(f"Probe {endpoint} failed: {exc}")

        context.close()

    payload = {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "lionbridge_jobboard",
        "api_results": api_results,
        "intercepted_responses": captured_responses,
    }
    dest = out_dir / "lionbridge_completed_jobs.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved Lionbridge data to {dest}")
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

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 860},
        )
        page = context.pages[0] if context.pages else context.new_page()

        print("Opening https://projects.moravia.com/ ...")
        print(f"Complete RWS/Moravia SSO login in the browser window. Waiting up to {timeout_sec}s...")
        page.goto("https://projects.moravia.com/", wait_until="domcontentloaded")

        deadline = time.time() + timeout_sec
        logged_in = False
        while time.time() < deadline:
            cur = page.url.lower()
            if cur.startswith("https://projects.moravia.com/") and "signin" not in cur and "login" not in cur:
                logged_in = True
                break
            time.sleep(1.5)

        if not logged_in:
            context.close()
            raise TimeoutError(f"Timed out after {timeout_sec}s waiting for Symfonie login.")

        # Let post-login redirects / cookies settle
        time.sleep(3.0)

        def fetch_odata_collection(endpoint: str, max_pages: int = 20) -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            next_url: str | None = endpoint
            pages = 0
            while next_url and pages < max_pages:
                resp = context.request.get(
                    next_url,
                    headers={"Accept": "application/json"},
                    timeout=60000,
                )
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
    }
    dest = out_dir / "symfonie_tasks.json"
    dest.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved Symfonie data ({len(tasks)} tasks, {len(task_amounts)} amounts) to {dest}")
    return dest
