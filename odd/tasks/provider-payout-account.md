# Provider payout account (simulated)

Objective: let the provider owner register the bank account that receives payouts, from their account panel; the payout rail stays simulated. Branch `feat/provider-payout-account` (worktree `amira-worktrees/provider-payout-account`, from `origin/develop` 8fdb4cb). Delivery: single PR to develop, then main. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User request (verbatim)
"agrega que el transportista en el panel tenga una parte donde agregar sus datos para recibir los pagos(por debajo que este simulado)"

### S1. Existing pieces to reuse (do not duplicate)
- Model `CuentaDesembolso` (`models.py:820`) already has `Rut_Titular`, `Banco`, `Tipo_Cuenta`, `Numero_Cuenta`, `Estado_Registro`, `Habilitada_Desembolsos`, `Proveedor`, `ID_Cuenta_Proveedor`. No migration is expected; if one turns out necessary, chain it after the single head `20261127_0001`.
- Admin review already exists: `admin/review.py` bank-accounts approve/reject/disable (approve requires holder RUT == profile RUT and sets `active` + `payouts_enabled`), admin badge `cuentas-bancarias` counts `pending`.
- `payout_service.py` picks the profile's `active` + `payouts_enabled` account and returns `missing_account` otherwise.

### S2. Provider API (backend)
- `GET` and `PUT` (or `POST`) on the provider's own payout account, in the provider profile area, owner-only (same authorization as the provider tax data endpoints; employed drivers get 403, no profile 404).
- Body: `bank` (one of a fixed list of Chilean banks), `account_type` (`corriente`, `vista`, `ahorro`), `account_number` (digits, 4–20), `holder_rut` (typed by the provider, valid Chilean RUT with check digit, normalized before storing). The profile RUT is: company owner `Perfil.company_tax_id`; independent driver owner `Usuario.national_id`.
- Every saved row: `Proveedor = "simulated"`, generated unique `ID_Cuenta_Proveedor`.
- First account of the profile (no previous non-replaced row): saved directly as `Estado_Registro = "active"`, `Habilitada_Desembolsos = true`, when `holder_rut` matches the profile RUT. If it does not match, it is saved as `pending` (the admin sees the mismatch; admin approve already refuses a mismatch).
- Changing to a different account (any later save while the profile already has an account): saved as `pending`, `Habilitada_Desembolsos = false`; the admin must approve it in the existing bank-accounts review. Any other `pending` row of the same profile becomes `replaced`. The current `active` account keeps receiving payouts until the new one is approved.
- When the admin approves an account, every other `active` account of that profile becomes `disabled` with `payouts_enabled = false` (audited in the same admin audit entry or an equivalent one), so exactly one account is active.
- `GET` returns the latest non-replaced account: bank, account type, masked number (`****1234`), holder RUT, status (`pending`/`active`/`rejected`/`disabled`), whether payouts are enabled, created/updated dates, plus the currently active account if it differs from the latest one. Never return the full account number to the browser after saving.

### S3. Provider UI (frontend)
- In the provider account panel (next to "Datos tributarios"), a section "Datos para recibir pagos": bank select, account type select, account number, holder RUT input prefilled with the profile RUT, editable, with the note that the account must belong to the profile RUT.
- Status chip: "Pendiente de revisión", "Activa", "Rechazada", "Deshabilitada". When there is no account: "Agrega una cuenta para recibir tus pagos."
- A short note that payouts are simulated in this demo (no real transfer is made).
- Only the profile owner sees the section; employed drivers do not.

### S4. Tests
- Backend: first account with matching RUT is active and payouts enabled; first account with a different RUT is pending; a second account is pending and the first stays active until admin approval; invalid RUT 422; owner-only (driver 403); invalid bank/type/number 422; resubmit replaces pending; admin approve disables previous active; `GET` masks the number; payout release uses the newly approved account.
- Frontend: Playwright for the form (company and independent), status chips and no-account state; node unit test for any new validation helper.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S4 backend | bounded writer | done (backend) | see git log: feat(provider): register simulated payout account |
| T2 | S3, S4 frontend | bounded writer | done | see git log: feat(provider): add payout account settings |

## Log
- L1 (2026-11-29) User request: "agrega que el transportista en el panel tenga una parte donde agregar sus datos para recibir los pagos(por debajo que este simulado)"
- L2 (2026-11-29) Assumptions: holder RUT is not typed, it is the profile RUT (requirement 9 "Cuenta bancaria del mismo RUT"); new accounts go through the existing admin review before payouts use them. Risk high: payout data and permissions → native review per commit before shipping.
- L3 (2026-11-29) User correction (verbatim): "cambia que el rut si se pueda escribir, que la primera cuenta que se registra quede como activa y que el cambiar a una distinta lo tenga que ver el admin". S2, S3, S4 rewritten: holder RUT is typed; first account active immediately (if its RUT matches the profile RUT, otherwise pending); later changes are pending for admin approval. T1/T2 reopened for these points.

- L4 (T1) RED: new route tests 20 failed (404) and release test picked old account; GREEN: tests/test_provider_payout_account_routes.py + test_payout_release.py 44 passed; `uv run pytest -q` 1373 passed, 1 failed (known test_payment_composition_root_constructs_configured_adapter), 201 skipped.
- L5 (T2) RED: unit test ERR_MODULE_NOT_FOUND, Playwright new spec 10 of 12 failed before the UI; GREEN: `node --test tests/unit/*.mjs` 253 pass; new spec 12 passed; page-cuenta-perfil-proveedor.spec.ts 24 passed; lint clean; build ok.
