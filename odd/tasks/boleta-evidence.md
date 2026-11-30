# Electronic boleta enablement evidence file

Objective: the provider can attach an optional evidence file (e.g. a screenshot of the SII electronic boleta system) to back the boleta enablement declaration; the admin sees it while reviewing the tax data. Branch `feat/boleta-evidence` (worktree `amira-worktrees/boleta-evidence`, from `origin/develop` d892761). Delivery: one PR to develop, then main; deploy needs a private bucket, its env var on Render, and `alembic upgrade head` if a migration is added. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decision (verbatim)
- User: "hazlo igual, el limite de codex se reinicia en 4 horas, no importa si se acaba", about: "el comprobante, un archivo que el transportista podría adjuntar para respaldar esa declaración, por ejemplo una captura del sistema de boletas del SII. El admin lo vería antes de aprobar, igual que hace con el PDF de la póliza."
- Builds on the shipped declaration (`20261130_0003`, provider tax data `GET/PUT /api/provider/profile/tax-data`).

### S1. Backend
- Optional evidence file on the provider tax data: PDF, JPEG, PNG or WebP, checked by magic bytes, size cap via setting (default 5 MB), stored in a private bucket named by a new setting `TAX_EVIDENCE_BUCKET` (no default: unset → upload endpoint answers 503 and writes nothing; reading tax data still works), under `tax-evidence/{profileId}/{uuid}.{ext}`, reusing the existing private evidence storage adapter and its test fake (same pattern as insurance policy PDFs).
- Owner-only endpoints (employed driver 403): upload/replace the evidence (multipart), delete it, and get a short-lived signed URL (TTL setting, default 300 s). Uploading, replacing or deleting the evidence returns the tax data to `pending` (same rule as any tax data change). Replacing deletes the previous object best-effort after commit.
- Storage of the key and upload timestamp: additive migration after the single head `20261130_0003` (RLS/revoke pattern; update migration graph tests).
- The file stays optional: publishing rules do not change.
- Admin tax data review (existing admin provider detail) exposes whether evidence exists and a signed URL to view it.

### S2. Frontend
- In "Datos tributarios", under the boleta declaration checkbox: optional upload "Comprobante (opcional)" with help "Por ejemplo, una captura del sistema de boleta electrónica del SII.", showing the current file with "Ver comprobante" and "Quitar".
- Admin provider detail: "Comprobante de boleta electrónica" with a "Ver" link when present, "Sin comprobante" otherwise.

### S3. Tests and docs
- Backend: upload valid types, reject wrong type (415) and oversize (413), unset bucket 503, owner-only (driver 403), upload returns tax data to pending, signed URL only for owner/admin, delete, replace; existing tax data/publish tests keep passing.
- Frontend: Playwright for upload/view/remove and the admin link; node unit test for any helper.
- `backend/README.md`: document the bucket and settings like the other private buckets.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3 | Codex (herdr, user request) | implementation complete; release review pending | This commit |

## Log
- L1 (2026-11-30) User request: "hazlo igual, el limite de codex se reinicia en 4 horas, no importa si se acaba".
- L2 (2026-11-30) Risk high: private documents and permissions (item 2), migration (item 1) → native review before shipping.
- L3 (2026-11-30) Implemented S1–S3 inline. Migration `20261130_0004` adds nullable private object metadata after `20261130_0003`. Save the declaration before attaching evidence; the file stays optional for publishing. Replacement and removal reopen review before best-effort cleanup. Admin detail and owner URL responses are not cacheable.
- L4 (2026-11-30) RED: 12 initial backend cases, two Playwright scenarios and one Node unit test failed before their implementation. A separate RED reproduced replacement deleting a referenced file after lost commit acknowledgement; GREEN preserves both objects in that case. Backend GREEN: 111 focused tests passed. Full backend: 1,496 passed, 202 skipped, 1 xfailed; the sole failure was the known `test_payment_composition_root_constructs_configured_adapter`. Alembic had one head; upgrade and downgrade SQL rendered offline. Node unit tests: 275 passed, 1 existing TODO, no failures.
- L5 (2026-11-30) Playwright GREEN: 82 passed across admin, provider profile and provider payout specs (ports 3192 and 54342). Frontend lint and production build passed. Browser and build runs used bundled Geist through a temporary offline fixture; no fixture was committed. Restored tracked output PNGs and passed `git diff --check`. No live database, live storage, dotenv, or remote Git operations were used.
