"""Snapshot and pre-write backup utilities for Protemos data."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .client import ProtemosClient

DATASETS: list[tuple[str, str, bool]] = [
    ("projects", "project/index", True),
    ("clients", "client/index", True),
    ("receivables", "receivable/index", True),
    ("payables", "payable/index", True),
    ("services", "service/index", False),
    ("units", "unit/index", False),
    ("currencies", "currency/index", False),
    ("lang_pairs", "language-pair/index", False),
    ("client_prices", "client-price/index", True),
]


def pull_snapshot(client: ProtemosClient, out_dir: Path) -> Path:
    """Download a complete read-only snapshot of Protemos entities into out_dir."""
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, Any] = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "counts": {},
    }
    for name, path, paged in DATASETS:
        data = client.get_all_pages(path) if paged else client.get(path)
        (out_dir / f"{name}.json").write_text(
            json.dumps(data, indent=2), encoding="utf-8"
        )
        meta["counts"][name] = len(data)
    (out_dir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out_dir


def backup_receivables(client: ProtemosClient, backup_root: Path) -> Path:
    """Save a timestamped backup of all current receivables before any write."""
    backup_root.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = backup_root / f"receivables_backup_{ts}.json"
    receivables = client.get_all_pages("receivable/index")
    dest.write_text(json.dumps(receivables, indent=2), encoding="utf-8")
    return dest


def load_snapshot(snapshot_dir: Path) -> dict[str, Any]:
    """Load all cached snapshot datasets from snapshot_dir."""
    out: dict[str, Any] = {}
    for name, _, _ in DATASETS:
        p = snapshot_dir / f"{name}.json"
        if not p.exists():
            raise FileNotFoundError(
                f"Missing snapshot file {p}. Run `babprotemos snapshot` first."
            )
        out[name] = json.loads(p.read_text(encoding="utf-8"))
    return out
