# Carta de porte: signature details and verification QR

Objective: the printed carta de porte shows who signed, when, and a verification code, plus a QR that opens a public page where anyone (e.g. a roadside inspector) can check that the carta is authentic and unchanged. Branch `feat/waybill-verification` (worktree `amira-worktrees/waybill-verification`, from `origin/develop` 2b4d504). Delivery: one PR to develop, then main; demo DB needs `alembic upgrade head` if a migration is added. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decision (verbatim)
- User: "agrega los datos de la firma y el QR", approving: "**Datos de la firma en la carta impresa:** el nombre, el RUT, la fecha y hora de cada firma, y un código de verificación, que sería el hash del contenido." and "**Un QR en la carta impresa** que lleve a una página pública de verificación. Así el inspector comprueba que la carta es auténtica y que no cambió."
- Basis: signing is a firma electrónica simple (Ley 19.799); this adds evidence, it does not change the signing mechanism. SMS confirmation at signing is out of scope.

### S1. Signature details and verification code (backend)
- For each signature, the waybill response includes: signer full name, signer RUT (customer: the user's national ID; provider side: the signing user's national ID; null if not stored), role (cargador / porteador), and signed-at timestamp.
- Verification code: SHA-256 over a canonical serialization of the frozen snapshot (sorted keys, stable encoding; crew is not part of the snapshot). Expose the full hex digest and a short display code (first 12 hex chars, uppercase, grouped as `XXXX-XXXX-XXXX`). Only present once the carta is frozen (first signature).
- Public verification token: an unguessable random token (≥ 128 bits, URL-safe) created when the carta is frozen and stored with the waybill (additive migration after the single current head; RLS/revoke pattern; update migration graph tests). Never derive it from the service ID.

### S2. Public verification endpoint and page
- `GET /api/public/waybills/{token}` (no auth): unknown token → 404 "No encontramos esta carta de porte."; otherwise returns only: carta number, issue date, status ("Firmada por ambas partes" / "Pendiente de firma"), each signature's role, signer name masked to first name + last-name initial (e.g. "Juan C."), signed-at, origin and destination communes only (no street addresses), the short and full verification code. No RUT, prices, phone, email or street addresses on the public page (privacy). Rate-limit or cap like other public endpoints if a pattern exists; responses not cacheable.
- Recompute the hash from the stored snapshot on every request and report `"La carta no ha sido modificada"` when it matches the stored code; if it ever mismatches, report "Esta carta fue modificada después de firmarse." (defensive; covered by a test that tampers the stored snapshot).
- Frontend public page `/verificar/carta/[token]` (Spanish copy above), no login required, works on a phone.

### S3. Printed carta
- The printable carta (`/cuenta/servicios/[serviceId]/carta-de-porte`) shows a "Firmas" block: for each party, role, name, RUT, date and time (Chile time), and "Firmado electrónicamente en Amira (firma electrónica simple, Ley 19.799)"; unsigned parties show "Pendiente de firma".
- Shows "Código de verificación: XXXX-XXXX-XXXX" and a QR encoding the absolute URL of the public verification page (built from the configured public site URL), with the caption "Escanea para verificar esta carta". QR and code appear only once the carta is frozen.
- QR generation: add the `qrcode` npm package (pin exact version, update package-lock) and render SVG; no external QR service.

### S4. Tests and docs
- Backend: signature details in the response; code stable across reads and unchanged when crew changes; token created at first signature and unguessable format; public endpoint 404 unknown token; public payload contains no RUT/price/street/email (assert absent keys/values); tamper test; existing waybill tests keep passing.
- Frontend: Playwright for the "Firmas" block, code and QR present after signing and absent before; public page valid, unknown token and tampered states; node unit test for the code formatting helper.
- `backend/README.md`: document the verification code, token and public endpoint.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1–S4 | Delegated (Sonnet subagent, user request pattern) | done (pending independent review) | see L3 |

## Log
- L1 (2026-12-01) User request: "esta bien que firmar la carta de porte sea con un boton nomas?", then "agrega los datos de la firma y el QR".
- L2 (2026-12-01) Risk high: migration (item 1), new public unauthenticated endpoint exposing signed-document data (item 2), new dependency `qrcode` (item 5) → independent review before shipping.
- L3 (2026-12-01) T1 implemented. Backend RED: 6 new tests failed (missing rut/verification fields, token column, public route) before code; GREEN after: `uv run pytest -q` 1544 passed, only the allowed `test_payment_composition_root_constructs_configured_adapter` failing. Migration `20261201_0003` (token + hash columns, legacy backfill online; offline SQL backfills token only). Frontend unit RED: 2 of 3 failed (`formatVerificationCode`, `waybillVerificationUrl` missing) then 3/3 GREEN; Playwright specs for the Firmas block and public page were written after the components (no RED observed) and pass. `qrcode` 1.5.4 + `@types/qrcode` 1.5.6 pinned. Public endpoint omits street addresses and RUT; communes read live from the request form (not part of the frozen snapshot). Commit hash: recorded in git history for `feat(services): show waybill signatures and a verification QR`.
- L4 (2026-12-01) Review follow-up. Fixed: the migration backfill now uses the app's `snapshot_hash` (snapshot normalized through `WaybillContent`, crew excluded); the public route persists a missing hash (e.g. after offline SQL) and then verifies. RED: 2 new tests failed, GREEN after; `uv run pytest -q` 1547 passed, only the allowed payment composition test failing. Known limitations left as is: origin/destination communes are read live from the request form; the RUT of signatures made before this change is read live from the user; a carta with a NULL hash is trusted once on first public read.
