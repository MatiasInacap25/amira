# Provider Tax Data

Objective: providers (company owners and independent drivers) register the tax data a carrier needs to issue boletas under the mandate model, the admin verifies it, publishing requires it, and simulated tax documents use the legal name instead of the public name.
Branch: `feat/provider-tax-data` (already checked out, based on `feat/admin-ui-polish`). Delivery: one local commit per task; no branch changes or remote operations. Runners: backend `uv run pytest` (from `backend/`); frontend `npm run lint`, `npx tsc --noEmit`, `node --test tests/unit/*.mjs`, `npm run build`, `npx playwright test`.
Requirements source: `docs/requisitos/modelo-b-lo-que-falta.md` rows 1–4. Read `frontend/node_modules/next/dist/docs/` before writing Next.js code.

## Specs

### S0. Fixed business rules (do not change)
- The customer is always a natural person and always receives a boleta; there is no customer factura and no company customer (user decision 2026-11-27).
- The carrier sells the freight (mandate model): the boleta issuer is the carrier; the commission factura recipient is the carrier.
- Company owner: legal name = razón social (new field), tax id = existing `Perfil.company_tax_id` (Rut_Empresa).
- Independent driver: legal name = the owner `Usuario` full name, tax id = the owner's personal RUT (`national_id`). They do NOT enter a razón social or a company RUT (keep the existing rule that rejects `company_tax_id` for non-company roles).

### S1. Data model (backend)
- Additive Alembic migration chained after `20261125_0005` (single head; RLS stays enabled and privileges revoked like previous migrations; update `test_public_db.py`/migration graph expectations).
- New nullable `Perfil` columns (Spanish DB names, English Python names): `Razon_Social` (String(160), company only), `Giro_Codigo` (String(6), six digits), `Giro_Descripcion` (String(200)), `Direccion_Tributaria` (String(200)), `Codigo_Comuna_Tributaria` (FK `Comunas.Codigo`), `Fecha_Inicio_Actividades` (date), `Estado_Tributario` (String(20), CHECK `pending | verified | rejected`, nullable = not submitted), `Motivo_Rechazo_Tributario` (String(500)), `Fecha_Revision_Tributaria` (timestamptz). Existing rows are not modified.
- Assumption (logged): activity code is free six-digit input with `492300` ("Transporte de carga por carretera") preselected as suggestion; no SII API integration (row 2's SII API needs a formal request), the admin reviews manually.

### S2. Provider API (backend)
- `GET/PUT` on the provider's own tax data (reuse the provider profile router and its owner-only authorization; employed drivers cannot read or edit it). Body: `legal_name` (required for company owners, rejected for independent drivers), `activity_code`, `activity_description`, `tax_address`, `tax_commune_code`, `activity_start_date` (not in the future), and `declares_active_activities: true` (required true, the provider declares having inicio de actividades vigente in the SII). Spanish 422 messages per field, same detail-list shape the profile routes already use.
- Saving sets `Estado_Tributario = pending`, clears rejection reason; editing after `verified` returns it to `pending`.
- Response includes the computed `legal_name` and `tax_id` (S0 rule), the fields above, `status`, `rejection_reason`, `reviewed_at`.

### S3. Publishing rule (backend)
- `_missing_items` in `provider_profile_routes.py` adds a missing item when tax data is not `verified` (message e.g. "Datos tributarios verificados"). Publishing is blocked until then.
- Already published profiles are NOT unpublished automatically (demo data must keep working); the admin panel shows their tax status as pending.

### S4. Admin review (backend + admin panel)
- Admin endpoints (under the existing admin router, `require_admin`, audited like the other admin mutations): list/filter providers by tax status, approve (`verified`) and reject (`rejected` + required reason, 1–500 chars).
- Admin panel: in the "Proveedores" section add the columns/filter "Datos tributarios" (Pendiente / Verificado / Rechazado / Sin enviar) and row actions "Aprobar datos tributarios" / "Rechazar datos tributarios" (reason dialog), plus the data in the provider detail. Follow the existing admin table/dialog patterns and the admin-ui-polish styles.

### S5. Tax documents use the legal name
- `tax_document_service.py`: boleta issuer and factura-de-comisión recipient use the S0 legal name and tax id; for company owners, when `Razon_Social` is null (legacy profiles) fall back to `Perfil.name` as today. Already issued documents are not rewritten.

### S6. Provider UI (frontend)
- In the provider profile settings (`components/account/provider-profile-form.tsx` or a sibling section on the same page), a "Datos tributarios" section: company owners enter and can correct the required Razón social; RUT empresa remains read-only, from registration. Independent drivers see their name + RUT (read-only) and neither see nor submit Razón social. Saving changes, including a Razón social correction, returns the submission to "Pendiente de revisión" even if it was verified. Both edit Giro (code + description), Dirección tributaria + comuna (existing commune selector), Fecha de inicio de actividades, and a required checkbox "Declaro tener inicio de actividades vigente en el SII".
- Status chip: "Pendiente de revisión", "Verificado", "Rechazado: <motivo>". The publish checklist shows the S3 missing item.
- Registration (`auth-panel.tsx`) is unchanged.

### S7. Tests
- Backend: company vs independent validation (legal_name required/rejected), future start date 422, declaration false 422, save → pending, edit after verified → pending, employed driver forbidden, publish blocked until verified and allowed after, admin approve/reject with audit row and reason validation, boleta/factura use razón social and fall back for legacy, independent uses owner name + personal RUT, migration head.
- Frontend: Playwright for the provider tax form (company and independent variants, status chips, publish checklist item) and the admin approve/reject flow; node unit tests for any new validation helper.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S0, S1, S2, S3, S5, S7 (backend) | inline (Codex) | complete | `190276a` |
| T2 | S4 | inline (Codex) | complete | `feat(admin): review submitted provider tax data` |
| T3 | S6, S7 (frontend) | inline (Codex) | complete | `feat(provider): add tax data settings` |

Route: sequential inline implementation, delegated read-only mapping and high-risk independent verification. The migration, owner authorization, admin mutation and document changes require high-risk checks. Approximate authored change forecast exceeds 400 lines across the three local work units; PR delivery is out of scope.

## Log

- L1 (2026-11-27, user): "quiero que el cliente siempre sea una persona natural, tambien revisa si en las tareas esta el agregar la razon social (y otros datos)  los que se le exigen a los proveedores (y revisa si se le piden a todos o solo a los duenos de empresa y no a los conducotres independientes)"
- L2: Findings: client is already natural-person only (`account_schemas.py:83`). Providers: company owners must give `company_tax_id`; independent drivers cannot. Nobody gives razón social, giro, tax address or inicio de actividades; requirements rows 1–4 list it but no task existed. The simulated boleta uses `Perfil.name` (public name) as issuer.
- L3 (2026-11-27, user): "si, ármala y pásasela a codex cuando termine" (proposal: company → razón social, giro, dirección; independent → giro, dirección; both → inicio de actividades reviewed by admin, required to publish; documents use legal name).
- L4 (2026-11-27, user): New task. Work in /mnt/data/projects/amira on the already-checked-out branch feat/provider-tax-data (created from feat/admin-ui-polish so the admin styles are available; do not switch branches, no remote git operations, no repo-wide formatters or installs). Spec: odd/tasks/provider-tax-data.md (untracked; commit it with T1) — read it fully until ## Log, then implement T1, T2, T3 in order covering S0-S7. Keep a single Alembic head chained after 20261125_0005. Test-first where a runnable test exists. After each task run its checks, make one conventional commit (no AI attribution, no Co-Authored-By) and update the Tasks table/Log in the spec file. Known env failure allowed: tests/test_whitebox_critical.py::test_payment_composition_root_constructs_configured_adapter. At the end report commits, S# covered, and check results (backend full suite, alembic heads, lint, tsc, node unit, build, Playwright).
- L5 (2026-11-27, user): Yes: use gpt-6.2-sol (the model you are running on) for the read-only mapping step, then continue with T1–T3 of odd/tasks/provider-tax-data.md as instructed, one conventional commit per task, no attribution, no remote git.
- Mapping: starting Alembic head `20261125_0005`; the shared profile completeness helper gates both publish routes and also drives the existing profile edit auto-unpublish path. Tax verification gates new publication but is excluded only from auto-unpublish on ordinary edits. Legacy publish state and issued document snapshots remain unchanged.
- T1: owner-only tax data GET/PUT; proof of declaration is inferred from actual submission state (no additional column); start dates use the Chilean calendar day. Saving resets review status and does not alter prior publication. The shared legal identity is used for future simulated documents, with the public-name fallback only for legacy companies. `20261127_0001` is the single head after `20261125_0005`; offline PostgreSQL upgrade/downgrade passed. RED: 21 failures on the new behavior assertions before source changes. GREEN: 124 focused tests passed, one PostgreSQL test skipped. Independent scratch verification: 7 extra probes passed (including rejection preserving current data, owner isolation and no public exposure); full backend: 1342 passed, 201 skipped, 1 xfailed, only the explicitly allowed payment composition-root failure (also reproduced on baseline). No live disposable PostgreSQL was configured.
- T2: admins filter effective tax status, open protected submission detail, and review only actually submitted pending records. Legacy published/no-submission rows display pending without review actions, and approval/rejection never alters publication. List/CSV omit the private submission; review and its audit event commit together. Existing moderation stays at 10–500 characters; tax rejection alone accepts 1–500. RED: four backend and one browser check failed before implementation. GREEN: 90 focused backend and all 18 admin browser checks passed; lint, tsc and Node units passed (246 + one existing TODO). Independent checks: 9 probes, one focused browser check, and full backend suite (1350 passed, 201 skipped, 1 xfailed, only the explicitly allowed failure). T1 native assessment: medium, under budget.
- L6 (2026-11-29, user): "si, que sea editable y que quede en revision si los cambia".
- L7: T3 follows the Step 0 merge `2f2db08` and approved correction `8a7360b`. The owner-only settings form implements both variants, keeps registered RUT read-only, and restores the publication checklist after a tax edit. The backend already requeues a legal-name-only PUT; a new regression asserts persisted pending status, cleared review timestamp and the added checklist item without production backend changes. Registration is unchanged.
- L8: New provider Playwright checks failed before implementation and passed afterward. Full Playwright coverage: 483 non-profile checks plus all 25 profile checks on the corrected selectors (508 total), including admin approve/reject; an earlier shard had six profile locator timeouts. Lint, TypeScript, build, and Node unit checks (248 passed, one existing TODO) passed. Independent owner-access probes passed. Full backend: 1352 passed, 201 skipped, one xfail, and only the allowed payment composition-root failure; sole Alembic head `20261127_0001`. Reviewed screenshots in `output/provider-tax-data/` at 1440px and 390px viewports.
