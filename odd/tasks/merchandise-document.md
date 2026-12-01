# Merchandise tax document before pickup

Objective: for the "Transporte de mercadería" service type, the customer uploads the goods' tax document (guía de despacho or factura, issued by the owner of the goods) in the app, and the carrier cannot start the service without it. The carta de porte stays required for every service. Branch `feat/merchandise-document` (worktree `amira-worktrees/merchandise-document`, based on `fix/carta-de-porte-crew-commune` b40380c). Delivery: one PR to develop (together with the crew/commune fix), then main; demo DB needs `alembic upgrade head`. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decision (verbatim)
- User: "no correspondria que se cree la carte de porte en la mayoria de los servicios y que para el transporte de mercaderia si hacer la guia de despacho", then "si, agrégalo", approving: "**Exigir la guía o factura de la pyme:** que el cliente la **suba en la app antes del retiro**, y que el transportista no pueda iniciar el servicio sin ese documento."
- Basis: the guía de despacho is issued by the owner of the goods, not by Amira or the carrier; the carta de porte is still required for every service, including merchandise.
- User kept the merchandise service: "mantenlo".

### S1. Backend
- Applies only to services whose request service type has slug `mercaderia` ("Transporte de mercadería").
- The service's customer uploads one document: PDF, JPEG, PNG or WebP checked by magic bytes, size cap via setting (default 5 MB), stored privately in the existing `service_evidence_bucket` under `merchandise-documents/{serviceId}/{uuid}.{ext}`, reusing the existing private evidence storage adapter and its test fake. Allowed once the service is confirmed/paid and until it starts; replacing deletes the previous object best-effort after commit.
- Store the storage key and upload timestamp on the service (additive migration after the single current head; RLS/revoke pattern; update migration graph tests).
- Short-lived signed URL (TTL setting, default 300 s) readable by the customer, the service's provider side (owner and assigned driver, following existing permissions) and admins; others 403/404 following existing patterns.
- Starting a `mercaderia` service without the document answers 409 "Falta la guía de despacho o factura de la mercadería." (in addition to the carta de porte gate). Other service types are unaffected.

### S2. Frontend
- Customer service detail, only for merchandise services: section "Guía de despacho o factura" with upload/replace, help "La emite el dueño de la mercadería. El conductor debe llevarla durante el traslado.", and "Ver documento" when present.
- Provider service view: "Ver guía o factura" when present; otherwise "Falta la guía o factura del cliente." and the start action surfaces the 409 message.

### S3. Terms
- In `frontend/src/lib/legal/terms.ts` and `docs/legal/terminos-y-condiciones.md`, section 6 item 5 becomes: "Si la carga es mercadería de un negocio, contratar el servicio de Transporte de mercadería y subir en la app, antes del retiro, la guía de despacho o la factura que corresponda. El Cliente responde por no entregar ese documento cuando la ley lo exija." Bump the terms version to "2026-12-01" in `terms.ts` and `backend/src/amira_api/terms.py` and the tests that hardcode it.

### S4. Tests and docs
- Backend: upload valid types, wrong type 415, oversize 413, only the service customer can upload, not allowed after start, signed URL permissions, start 409 without document for mercaderia, start unaffected for other types, replace.
- Frontend: Playwright for the customer upload and the provider view; terms unit test for the new text.
- `backend/README.md`: document the merchandise document and the start gate.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1–S4 | Delegated (Sonnet subagent, user request) | done | see Log L3 |

## Log
- L1 (2026-11-30) User request: "no correspondria que se cree la carte de porte en la mayoria de los servicios y que para el transporte de mercaderia si hacer la guia de despacho"; then "si, agrégalo".
- L2 (2026-11-30) Risk high: migration (item 1), private document access (item 2), service start gate (item 3) → native review before shipping.
- L3 (2026-11-30) T1 implemented. RED: `tests/test_merchandise_document.py` 12 failed / 2 passed (previous-behavior tests) before code; terms version tests (`test_terms_acceptance.py`, `terms-content.node-test.mjs`) failed on "2026-11-30" and the old item 5 text before the bump; `merchandise-document.node-test.mjs` failed on missing module. GREEN: `uv run pytest -q` 1528 passed, 202 skipped, 1 xfailed, 1 failed (known unrelated `test_payment_composition_root_constructs_configured_adapter`); `alembic heads` shows single head `20261201_0001`; offline SQL renders two nullable `Servicio` columns; `node --test tests/unit/*.mjs` 280 pass; `npm run lint` clean; `next build --webpack` ok (turbopack refuses the symlinked node_modules); Playwright `page-cuenta-servicio-detalle.spec.ts` + `auth.spec.ts` all pass (5 new tests). Migration adds columns to the existing RLS-protected `Servicio` table, so no new RLS table. Commit: recorded in git (`feat(services): require merchandise tax document before start`).
