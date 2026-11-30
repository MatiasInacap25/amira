# Provider contract acceptance and insurance policy

Objective: a provider owner must accept the current mandate contract (stored with version, date, IP and user agent) and have an admin-approved, valid insurance policy before publishing their profile. Branch `feat/provider-contract-insurance` (worktree `amira-worktrees/provider-contract-insurance`, from `origin/develop` d86802d). Delivery: one PR to develop, then main; demo DB needs `alembic upgrade head` afterwards. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User request (verbatim) and approved design
- User: "lanza el sub agente para el punto 1", after approving this explanation (Spanish, verbatim excerpts):
  - Contrato: "El transportista acepta el contrato de mandato con Amira, donde Amira cobra por su cuenta. El contrato fija: la comisión del 10 % con IVA incluido; el plazo de reclamo antes de liberar el pago; las responsabilidades sobre la carga." "Cada aceptación se guarda con versión del contrato, fecha, IP y navegador" "Lo pondría en el panel, como pasa con los datos tributarios, y no en `/registro`" "Sin aceptar la versión vigente, no puede publicar el perfil. Si sale una versión nueva, tiene que volver a aceptarla." "El texto sería un borrador que redacto yo para la demo, marcado como \"no revisado por un abogado\"."
  - Póliza: "aseguradora, número, tipo de cobertura (responsabilidad civil o carga), monto asegurado, vigencia desde y hasta, y el PDF en almacenamiento privado." "El admin la revisa (aprueba o rechaza) desde el panel de administración, igual que los documentos de los choferes." "Sin una póliza aprobada y vigente, no puede publicar. En el panel aparece un aviso cuando faltan 30 días o menos para que venza." "Si vence, aparece como pendiente para publicar, pero no despublico automáticamente a los que ya están publicados."
- Only the profile owner (company owner or independent driver) accepts the contract and manages policies; employed drivers get 403 and do not see the sections.

### S1. Data model (migration)
- One additive Alembic migration chained after the single head `20261127_0001` (RLS enabled and privileges revoked from anon/authenticated like previous migrations; update migration graph / public DB test expectations).
- Contract acceptances table (Spanish DB names, English Python names): profile, accepting user, contract version, accepted_at, IP, user agent (bounded length). Insert-only from the API; unique (profile, version).
- Insurance policies table: profile, insurer, policy number, coverage type (`responsabilidad_civil` | `carga`), insured amount (CLP integer > 0), valid_from, valid_to (valid_to > valid_from), PDF object key in private storage, status (`pending` | `approved` | `rejected`), rejection reason, reviewed_at, reviewer, created_at.

### S2. Contract (backend)
- The current contract (version string, e.g. `2026-11-29`, title and body text) lives in code as a constant module; body is a demo draft in neutral Spanish covering: Amira acts as collection agent (mandataria de cobro) for the carrier, who is the provider of the freight and issues the boleta to the customer; commission 10 % of the service price with IVA included, invoiced by Amira to the carrier; payment released after service completion and the claim window (or customer conformity), to the carrier's registered bank account of the same RUT; carrier responsible for the cargo, its insurance policy, vehicle and drivers; claims withhold the payout until resolved. It shows the notice "Borrador para la demo, no revisado por un abogado."
- Owner-only `GET` (current version, text, whether the profile accepted it, accepted_at) and `POST` accept (body: the version being accepted; 409 if it is not the current version; idempotent if already accepted). IP from the request (respect the proxy header the app already trusts, if any; otherwise the client host), user agent from the header.

### S3. Insurance policy (backend)
- Owner-only create (multipart with the PDF, size/type limits like the existing driver certificate upload, private storage reusing `supabase_evidence_storage.py` / the existing evidence storage adapter and its test fake), list own policies, and a short-lived signed URL to view the PDF (owner and admin).
- New submission is `pending`. Admin review in the existing admin review section (same pattern and audit as driver documents / bank accounts): list with filters, view PDF, approve, reject with reason 1–500 chars, admin badge count for pending policies.
- A policy "counts" when `approved` and today (Chile date) is within valid_from..valid_to.

### S4. Publishing rule
- `_missing_items` in `provider_profile_routes.py` adds `contract` (current version not accepted) and `insurance` (no counting policy). Already published profiles are not unpublished. The provider panel shows a warning when the counting policy expires in 30 days or less ("Tu póliza vence en N días"), and a missing item when it expired.

### S5. Provider UI
- In the provider panel profile settings (next to "Datos tributarios" and "Datos para recibir pagos"): section "Contrato" (shows title, version, scrollable text, the draft notice, checkbox "He leído y acepto el contrato" + button "Aceptar contrato"; after acceptance shows "Aceptado el <fecha>") and section "Póliza de seguro" (form with the S1 fields and PDF upload; list of policies with status chip "Pendiente de revisión" / "Aprobada" / "Rechazada: <motivo>" / "Vencida", link to view the PDF, expiry warning).
- The publish checklist shows the two new missing items with Spanish labels ("Aceptar el contrato vigente", "Póliza de seguro aprobada y vigente").

### S6. Admin UI
- Admin panel review section for policies (list, filters, PDF view, approve/reject dialog), following the driver documents review UI; provider detail shows contract acceptance (version, date, IP) and the counting policy.

### S7. Tests
- Backend: migration graph; contract accept stores version/IP/user agent, stale version 409, idempotent, driver 403; new contract version requires re-acceptance for publishing; policy validation (dates, amount, coverage, PDF type/size), owner-only, signed URL authorization; admin approve/reject + audit + badge; publish blocked without contract / without counting policy / with expired or pending policy, allowed with both; existing published profiles stay published.
- Frontend: Playwright for both provider sections (accept flow, policy upload and chips, expiry warning, checklist items) and the admin approve/reject flow; node unit tests for new helpers.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S4, S7 backend | delegated (Sonnet subagent, user request) | done | 085dc05 |
| T2 | S5, S6, S7 frontend | delegated (same subagent) | done | see git log (feat(provider): add contract and insurance settings) |

## Log
- L1 (2026-11-29) User request: "lanza el sub agente para el punto 1" (contrato y póliza del transportista, requisitos 10 y 13), after approving the design in S0.
- L2 (2026-11-29) User decided not to deploy the payout cron ("no es necesario el cron, ya que tengo que presentar el proyecto en vivo").
- L3 (2026-11-29) Risk high: migration (item 1), permissions and private documents (item 2) → native review per commit before shipping.
- L4 (2026-11-29) T1 backend done. RED observed first (collection ImportError for the new test module; migration graph, badges and migration-content tests failing), then GREEN: `uv run pytest -q` 1438 passed, 201 skipped, 1 xfailed, 1 failed (known `test_payment_composition_root_constructs_configured_adapter`, no .env); `alembic heads` = 20261129_0001 only; offline `upgrade head --sql` ok. Migration `20261129_0001`. Existing publish tests got a `_comply` fixture helper (contract + approved policy), assertions unchanged except `missing` now also lists `contract`, `insurance`.
- L5 (2026-11-29) T2 frontend done. Unit helpers RED (module missing) then GREEN (`node --test tests/unit/*.mjs`: 269 pass, 0 fail). Playwright specs for the provider sections, admin review and provider detail were written after the components (not RED-first). Observed: `npm run lint` clean; `NEXT_TELEMETRY_DISABLED=1 npm run build` ok; full `npx playwright test` 549 passed. Admin provider detail now returns `contract_acceptance` and `counting_policy` (backend README updated). `INSURANCE_POLICIES_BUCKET` must be created as a private bucket and set in the backend env before policy uploads work (503 otherwise).
