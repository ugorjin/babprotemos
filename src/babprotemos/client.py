"""Thin stdlib client for the Protemos v1 REST API."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


BASE_URL = "https://api.protemos.com/v1"


def load_api_key(env_path: Path | None = None) -> str:
    """Resolve PROTEMOS_API_KEY from environment or a local .env file."""
    key = os.environ.get("PROTEMOS_API_KEY", "").strip()
    if key:
        return key
    candidate = env_path or Path.cwd() / ".env"
    if candidate.exists():
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == "PROTEMOS_API_KEY":
                val = v.strip().strip('"').strip("'")
                if val:
                    return val
    raise RuntimeError(
        "PROTEMOS_API_KEY not found. Set PROTEMOS_API_KEY in your environment or .env file."
    )


class ProtemosError(RuntimeError):
    """Raised when the Protemos API returns an HTTP or network error."""

    def __init__(self, status: int | None, message: str, body: str = "") -> None:
        super().__init__(f"Protemos API error (status={status}): {message}")
        self.status = status
        self.body = body


class ProtemosClient:
    """Client for read and write calls against https://api.protemos.com/v1/."""

    def __init__(self, api_key: str | None = None, timeout: int = 60) -> None:
        self.api_key = api_key or load_api_key()
        self.timeout = timeout

    def _build_url(self, path: str, query: dict[str, Any] | None = None) -> str:
        params: dict[str, Any] = {"api_key": self.api_key}
        if query:
            for k, v in query.items():
                if v is not None:
                    params[k] = v
        clean_path = path.lstrip("/")
        return f"{BASE_URL}/{clean_path}?{urllib.parse.urlencode(params)}"

    def _request(
        self,
        method: str,
        path: str,
        query: dict[str, Any] | None = None,
        form: dict[str, Any] | None = None,
    ) -> Any:
        url = self._build_url(path, query)
        data: bytes | None = None
        headers: dict[str, str] = {"Accept": "application/json"}
        if form is not None:
            filtered = {k: v for k, v in form.items() if v is not None}
            data = urllib.parse.urlencode(filtered).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            msg = body
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and "message" in parsed:
                    msg = str(parsed["message"])
            except Exception:
                pass
            raise ProtemosError(exc.code, msg, body) from exc
        except urllib.error.URLError as exc:
            raise ProtemosError(None, str(exc.reason)) from exc

    def get(self, path: str, query: dict[str, Any] | None = None) -> Any:
        return self._request("GET", path, query=query)

    def get_all_pages(self, path: str, page_size: int = 10000) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page = 0
        while True:
            chunk = self.get(path, {"page": page})
            if not chunk:
                break
            results.extend(chunk)
            if len(chunk) < page_size:
                break
            page += 1
        return results

    def post(
        self,
        path: str,
        query: dict[str, Any] | None = None,
        form: dict[str, Any] | None = None,
    ) -> Any:
        return self._request("POST", path, query=query, form=form or {})

    # --- High-level receivable operations ---

    def view_receivable(self, receivable_id: int) -> dict[str, Any]:
        return self.get("receivable/view", {"id": receivable_id})

    def update_receivable(
        self, receivable_id: int, fields: dict[str, Any]
    ) -> dict[str, Any]:
        return self.post("receivable/update", query={"id": receivable_id}, form=fields)

    def create_unit_receivable(
        self, project_id: int, fields: dict[str, Any]
    ) -> dict[str, Any]:
        return self.post(
            "receivable/create-unit-based", query={"id": project_id}, form=fields
        )

    def create_flat_receivable(
        self, project_id: int, fields: dict[str, Any]
    ) -> dict[str, Any]:
        return self.post(
            "receivable/create-flat-rate", query={"id": project_id}, form=fields
        )
