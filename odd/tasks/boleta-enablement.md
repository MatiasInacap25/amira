# Electronic boleta enablement declaration

Objective: in scheme A the carrier issues the boleta (DTE 39) to the customer, so a provider must declare they are enabled to issue electronic boletas in the SII; the admin reviews it with the tax data, and publishing requires it. Branch `feat/boleta-enablement` (worktree `amira-worktrees/boleta-enablement`, from `origin/develop` 45f2051). Delivery: one PR to develop, then main; demo DB needs `alembic upgrade head` if a migration is added. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decision (verbatim)
- User: "listo", approving: "En "Datos tributarios", una declaración: "Estoy habilitado para emitir boleta electrónica en el SII"." "El admin la revisa junto con los datos tributarios que ya aprueba." "Sin esa declaración aprobada, el transportista no puede publicar. Los perfiles ya publicados no se tocan." "no conecta con el SII. La verificación sigue siendo manual".
- Basis (tax research): "Inicio de actividades y habilitación para emitir el DTE correspondiente no son lo mismo."
- Scope decision by the coordinator: no evidence file upload in this task (declaration only), to keep it small.

### S1. Data and API (backend)
- Add the declaration to the provider tax data (the existing provider tax data model/endpoints in `provider_profile_routes.py`, `GET/PUT /api/provider/profile/tax-data`): a boolean `boleta_enabled_declared` plus the timestamp when it was declared (additive migration after the single head `20261130_0002` if a column is needed; RLS/revoke pattern; update migration graph tests).
- Saving tax data requires the declaration to be true (422 with the Spanish message "Debes declarar que estás habilitado para emitir boleta electrónica en el SII."), following the existing rule that any change returns the tax data to `pending` for admin review.
- The tax data response includes the declaration and its timestamp. Legacy tax data rows without the declaration count as not declared.

### S2. Publishing and admin
- Publishing requires verified tax data that includes the declaration: a profile whose verified tax data lacks it shows the existing tax missing item (or a dedicated `boleta_enablement` item with label "Declarar habilitación de boleta electrónica") and cannot publish. Already published profiles are not unpublished.
- Admin tax data review (existing admin provider tax data list/detail) shows the declaration and its date, so the admin approves it together with the tax data.

### S3. Provider UI
- In the "Datos tributarios" section (`/cuenta/perfil`), a required checkbox "Estoy habilitado para emitir boleta electrónica en el SII" with a short help text: "Las boletas a tus clientes se emiten a tu nombre. Puedes usar el sistema gratuito del SII o un software autorizado." The publish checklist shows the new item when applicable.

### S4. Tests
- Backend: saving without the declaration 422; saving with it stores it and returns to pending; verified tax data without the declaration (legacy) blocks publishing; with it, publishing proceeds; admin detail shows it; existing tax data and publish tests keep passing.
- Frontend: Playwright for the checkbox (required, saved, checklist item) and the admin detail; node unit test for any helper.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S4 | Codex (herdr, user request) | implementation complete; release review pending | This commit |

## Log
- L1 (2026-11-30) User request: "bien, abre codex y cuando te diga le pasas la tarea", then "listo" for the boleta enablement declaration.
- L2 (2026-11-30) Risk high if a migration is added (item 1) and publish rule changes (item 3) → native review before shipping.
- L3 (2026-11-30) Implemented S1–S4 inline. Revision `20261130_0003` extends `20261130_0002` with a private flag and first-declared UTC timestamp. Legacy rows start undeclared; they stay published if already live. A valid save returns tax data to pending, and admin approval and new publication require the declaration. No SII integration.
- L4 (2026-11-30) RED before implementation: 10 backend cases, one checklist-label unit test, and three Playwright cases failed on the missing behavior. Backend GREEN: 170 passed, 1 PostgreSQL test skipped in the focused run. Full `uv run pytest -q`: 1,484 passed, 202 skipped, 1 xfailed, and only the known `test_payment_composition_root_constructs_configured_adapter` failure without dotenv. Alembic reported a single head; offline upgrade and downgrade SQL rendered successfully. Frontend lint passed; Node unit suite: 274 passed, 1 existing TODO, no failures. Production build passed. The default Playwright server startup timed out; browser and build checks used the bundled Geist font through a temporary local fixture. No live database, dotenv file, or remote Git was used.
- L5 (2026-11-30) Playwright GREEN: 80 passed across the admin, provider profile, and provider payout specs on app port 3191 and fake auth port 54341. Restored tracked screenshots. `git diff --check` passed. Native review is a pre-release follow-up, not part of this local implementation handoff.
