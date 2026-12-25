"""Safety guards preventing accidental modification of invoiced or valid receivables."""

from __future__ import annotations

from typing import Any

# Default cutoff: P3155 (2026-05-27)
DEFAULT_MIN_LOCAL_ID = 3155

# Known cloned/dummy receivable signatures identified from P3155+ audit:
# (client_id, float(unit_amount), float(unit_price))
KNOWN_DUMMY_SIGNATURES: set[tuple[int, float, float]] = {
    (303688, 101.15, 0.11),    # Welocalize Igbo clone
    (303688, 1939.95, 0.12),   # Welocalize Oromo clone
    (303687, 123.0, 0.11),     # Lionbridge Samsung HO960 clone
}


def is_known_dummy_receivable(rec: dict[str, Any]) -> bool:
    """Return True if a receivable matches a known cloned/dummy signature."""
    try:
        cid = int(rec["client_id"])
        amt = round(float(rec.get("unit_amount") or 0), 4)
        price = round(float(rec.get("unit_price") or 0), 4)
    except (KeyError, TypeError, ValueError):
        return False
    return (cid, amt, price) in KNOWN_DUMMY_SIGNATURES


def validate_write_target(
    *,
    action: str,
    project: dict[str, Any],
    existing_receivable: dict[str, Any] | None = None,
    min_local_id: int = DEFAULT_MIN_LOCAL_ID,
    allow_non_dummy_overwrite: bool = False,
) -> list[str]:
    """Return a list of blocking safety violations (empty list = safe to proceed)."""
    errors: list[str] = []

    local_id = int(project.get("local_id") or 0)
    if local_id < min_local_id:
        errors.append(
            f"Project P{local_id} is older than cutoff P{min_local_id}."
        )

    if project.get("canceled_at"):
        errors.append(f"Project P{local_id} is canceled.")

    if project.get("free_of_charge"):
        errors.append(f"Project P{local_id} is marked free_of_charge.")

    if action == "update":
        if existing_receivable is None:
            errors.append(f"Project P{local_id}: update requires an existing receivable.")
        else:
            if existing_receivable.get("invoice_id") is not None:
                errors.append(
                    f"Receivable PR{existing_receivable.get('local_id')} is already invoiced "
                    f"(invoice_id={existing_receivable.get('invoice_id')})."
                )
            if not allow_non_dummy_overwrite and not is_known_dummy_receivable(
                existing_receivable
            ):
                errors.append(
                    f"Receivable PR{existing_receivable.get('local_id')} does not match a known "
                    f"dummy signature (unit_amount={existing_receivable.get('unit_amount')}, "
                    f"unit_price={existing_receivable.get('unit_price')}). Pass --allow-non-dummy to override."
                )

    return errors
