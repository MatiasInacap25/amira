# Admin Row Menus and Detail Views

Objective: in every admin table the ⋮ button opens a styled floating menu, record details are shown in a structured layout, and location codes are shown as names.
Branch: `feat/admin-ui-details` from `develop` (worktree `/mnt/data/projects/amira-worktrees/admin-ui-details`). Mostly frontend; backend only to expose names. Runners: backend `uv run pytest` (from `backend/`); frontend `npm run lint`, `npx tsc --noEmit`, `node --test tests/unit/*.mjs`, `npm run build`, `npx playwright test`. Read `frontend/node_modules/next/dist/docs/` before writing Next.js code. Builds on the admin-ui-polish styles (`frontend/src/app/admin/admin.css`).

## Specs

### S1. Floating row menu
- User request: "que en la tablas la parte de los 3 punto despliegue un menu flotante con las opciones, y que tenga algo de diseno el menu".
- The ⋮ trigger (`components/admin/data-table.tsx`, `.admin-row-menu`) opens a floating popover anchored to the button (positioned over the table, not pushing rows or expanding the row height; not clipped by `.admin-table-scroll` overflow — use a portal/fixed positioning or the native Popover API), flipping upwards near the bottom of the viewport.
- Design: white surface, border, radius, shadow, min-width ~200px, 4–6px padding; each option a full-width row with icon (existing icon set) + label, hover/focus background; destructive options (reject, cancel, block, deactivate…) in red and separated by a divider; disabled options greyed with the existing reason/tooltip.
- Behaviour/accessibility: button `aria-haspopup="menu"` + `aria-expanded`; `role="menu"`/`menuitem`; opens on click, Enter/Space; arrow keys move focus; Escape and outside click close it and return focus to the trigger; only one menu open at a time. The trigger is a visible icon button (hover background, 32px hit area).
- Existing actions, their dialogs and test ids keep working.

### S2. Structured detail view
- User request: "cuando se presiona un conductor, proveedor o lo que sea, cuando salgan sus datos, salgan mejor estructurados".
- The detail drawer (`components/admin/dialogs.tsx` `.admin-detail` and the per-resource detail rendering) shows: a header (name/title, status badge, secondary line such as RUT or id with copy), then sections with headings (e.g. "Datos personales", "Contacto", "Perfil", "Ubicación", "Actividad", "Finanzas", "Documentos", "Historial" — pick the ones that fit each resource), each a two-column label/value grid (label small and muted, value normal; one column on phones), and related records as compact lists/tables with links.
- Values are formatted: dates `dd-mm-aaaa HH:mm` (America/Santiago), money with `formatClp`, booleans "Sí"/"No", empty "—", ids shortened with copy (reuse the S3 helper from admin-ui-polish), enums as Spanish labels and status badges. No raw JSON or raw keys (`commune_code`, `created_at`, …) shown to the user.
- Applies to every resource with a detail (clientes, proveedores, conductores, invitaciones, vehículos, documentos, cuentas bancarias, reclamos, valoraciones, solicitudes, cotizaciones, servicios, rutas compartidas, chats, pagos, reembolsos, desembolsos). Prefer one generic section/field renderer driven by the resource config in `lib/admin/resources.ts` over per-page copies.

### S3. Names instead of location codes
- User request: "que datos como la comuna, salga la comuna como tal y no el codigo de la comuna".
- Anywhere the admin shows a commune or region (tables, filters, detail, edit forms), show the name (e.g. "Providencia, Región Metropolitana"), never the bare code. The backend admin list/detail responses add `commune_name` (and `region_name` where useful) next to the existing codes by joining `Comunas`/`Regiones` (codes stay in the response for compatibility).
- The provider edit form field "Código de comuna" becomes a "Comuna" selector by name (reuse the existing commune selector/catalog used elsewhere in the app); it still sends the code.
- Backend tests: list and detail include the names; null when the code is null.

### S4. Verification
- lint, tsc, node unit, build, backend suite and Playwright pass (only `tests/test_whitebox_critical.py::test_payment_composition_root_constructs_configured_adapter` may fail, known env issue). Add Playwright checks: menu opens floating with menuitems, Escape closes and restores focus, detail shows section headings and a commune name instead of a code.
- Screenshots of an open row menu and of a provider and a driver detail (1440px and 390px) in `output/admin-ui-details/`.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S1 | inline | verified | `04b72c0` |
| T2 | S3 | inline after delegated mapping | verified with accepted advisory | `502e265` |
| T3 | S2 | inline | verified | `7d400ae` |
| T4 | S4 | inline | verified with documented environment failure | `7f87420` |

Route reason: T1 is an inline shared-table change. Independent read-only mapping identified the shared provider projection and existing location catalog for T2, and the detail payloads for T3. Delivery is four local work-unit commits; no remote Git operations.

## Log

- L1 (2026-11-27, user): "en el panel coloca que en las talas la parte de los 3 punto despliegue un menu flotante con las opciones, y que tenga algo de diseno el menu, y que cuando se presiona un conductor, proveedor o lo que sea, cuando salgan sus datos, salgan mejor estructurados y que datos como la comuna, salga la comuna como tal y no el codigo de la comuna"
- L2: Coordination: `feat/provider-tax-data` (main checkout) also touches the admin provider section; whichever merges second resolves conflicts in `lib/admin/resources.ts` and the provider detail.
- L3: T1/S1 uses the existing Base UI menu with a fixed, portaled positioner. The Playwright regression was RED against the in-row disclosure and GREEN for the floating menu, keyboard and pointer dismissal, focus restoration, and the existing detail action. Lint, Next route type generation, TypeScript, Node unit tests (28), and the admin Playwright suite (18) passed.
- L4: T2–T4 are pending. The required mapping worker could not launch with its configured model; no T2 source changes were made.
- L5 (2026-11-27, user): "Yes: use gpt-6.2-sol (the model you are running on) for the mapping step instead of gpt-6.1-luna/gpt-6-luna, then continue with T2–T4 of odd/tasks/admin-ui-details.md, one conventional commit per task, no attribution, no remote git."
- L6: T2/S3 adds nullable named locations to provider list/detail while preserving codes, region filtering and CSV headers. The admin selectors reuse the marketplace catalog and submit codes. Backend and Playwright regressions reproduced the missing names before implementation; 33 backend admin tests, 19 admin Playwright tests, lint and TypeScript passed. T1 native assessment: medium, under budget.
- L7 (2026-11-27, user): "No, do not add the catalog-outage fallback (user decision: out of scope for the demo; record it in the spec Log as an accepted advisory). Keep 502e265 as is and continue with T3 and T4 of odd/tasks/admin-ui-details.md. Quota is low: prioritize T3 implementation + its checks, then T4 screenshots; one conventional commit per task, no attribution, no remote git."
- L8: Accepted advisory: a sustained, uncached catalog outage prevents selecting a different commune by name; clearing and retry remain available. The two outage regressions passed (21 admin Playwright tests total), as did TypeScript and changed-file lint. T2's native review stopped without approval; the user accepted this known demo limitation and left its commit unchanged.
- L9: T3/S2 replaces generic flattened detail output with resource-configured sections and compact related records, including localized dates, money, booleans, enums, status badges and copyable IDs. Specialized PDF, evidence and transcript workflows remain separate. The provider detail and document annotation regressions were RED before implementation and GREEN afterward; all 22 admin Playwright tests, changed-file lint, TypeScript and `git diff --check` passed. `graphify update .` completed (SQL extractor warning: `tree_sitter_sql` unavailable). Commit `7d400ae`; native assessment medium, under budget.
- L10: T4/S4 adds Playwright screenshot capture for a floating row menu and provider/driver detail drawers at 1440px and 390px; all six screenshots are in `output/admin-ui-details/`. The admin Playwright suite passed (23/23); full frontend lint, TypeScript, node unit tests (246 pass, 0 fail, 1 existing TODO failure), and production build passed. Backend suite ran to completion with the one explicitly allowed `tests/test_whitebox_critical.py::test_payment_composition_root_constructs_configured_adapter` environment failure and one xfail. Screenshots were generated via the passing Playwright capture test.
- L11: T4 review was granted and acknowledged as approved; its non-blocking reliability advisory noted the screenshot test reuses the payment-row menu because the fixture does not define destructive actions. Visually inspected all six screenshot artifacts; menu and detail views render at both viewport sizes.
- L12 (2026-11-29, user): "agrega en todas las tablas del panel admin una barra para hacer scroll horizontal para ver todas la columnas". Payments already overflowed inside the table wrapper at 1440px and 390px; scrollbar visibility depended on browser defaults, not ancestor sizing. Added shared scrollbar styling without changing the layout. Playwright was RED before styling and GREEN when dragging to the last column and opening its menu at both widths; a fitting finance table reserves no scrollbar. Lint, TypeScript, production build, all 26 admin Playwright tests, and the Node unit suite (246 pass, 0 fail, 1 existing TODO) passed. Refreshed only screenshots with a visible table-scrollbar change.
