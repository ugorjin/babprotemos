# babprotemos

Safe, auditable tooling for auditing and updating Protemos client receivables across Babelos projects (starting from `P3155`, May 27, 2026).

## Setup

1. Copy `.env.example` to `.env` and set `PROTEMOS_API_KEY`:
   ```bash
   cp .env.example .env
   ```
2. Run commands with `PYTHONPATH=src python3 -m babprotemos.cli ...` (pure Python 3.12 stdlib, no external dependencies required).

## Workflow

1. **Take a read-only snapshot:**
   ```bash
   PYTHONPATH=src python3 -m babprotemos.cli snapshot
   ```
2. **Audit projects from P3155 onward:**
   ```bash
   PYTHONPATH=src python3 -m babprotemos.cli audit
   ```
3. **Generate Welocalize dry-run preview (CSV + JSON):**
   ```bash
   PYTHONPATH=src python3 -m babprotemos.cli plan-welocalize
   ```
4. **Dry-run apply (no writes):**
   ```bash
   PYTHONPATH=src python3 -m babprotemos.cli apply --plan previews/welocalize_plan.json --limit 2
   ```
5. **Pilot execute on 1–2 projects (creates a full receivables backup first):**
   ```bash
   PYTHONPATH=src python3 -m babprotemos.cli apply --plan previews/welocalize_plan.json --projects P3179 --execute
   ```

## Safety Guardrails
- Refuses to touch any project older than `P3155` unless `--min-local-id` is overridden.
- Refuses to modify any receivable with an existing `invoice_id`.
- Refuses to overwrite non-dummy receivables unless `--allow-non-dummy` is explicitly passed.
- Skips `REVIEW`-flagged items unless `--include-unapproved` is passed or the item is marked `approved: true`.
- Automatically backs up all live receivables to `snapshots/receivables_backup_<timestamp>.json` before any `--execute` run.

## Local Interactive SSO Fetchers (Lionbridge & RWS Symfonie)

Because Lionbridge Job Board and RWS Symfonie require interactive browser SSO/MFA, run these commands on your local computer:

```bash
pip install -r requirements-fetch.txt
playwright install chromium

# Opens a Chromium window for Lionbridge Job Board SSO, saves data/external/lionbridge_completed_jobs.json
PYTHONPATH=src python3 -m babprotemos.cli fetch-lionbridge

# Opens a Chromium window for RWS Symfonie SSO, saves data/external/symfonie_tasks.json
PYTHONPATH=src python3 -m babprotemos.cli fetch-symfonie
```

Browser profiles are persisted under `data/browser_profile/` (gitignored) so subsequent runs reuse your session.

