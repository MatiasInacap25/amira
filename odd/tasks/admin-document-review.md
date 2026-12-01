# Activity-start certificate and admin document review pages

Objective: providers upload their SII activity-start certificate with their tax data, and the admin panel gets one review page per document type that needs approval, where the admin sees the file inline next to its data and approves or rejects it. Branch `feat/admin-document-review` (worktree `amira-worktrees/admin-document-review`, from `origin/develop` b08ce11). Delivery: one PR to develop, then main; demo DB needs `alembic upgrade head`. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User request (verbatim)
- "ultimos cambios para la demo
  1. el proveedor ademas de la razon social y el rut de empresa debe subir un certificado de inicio de actividades
  2. en el panel de admin debe haber una pagina para cada documento que deba aprobarse donde el admin pueda ver el archivo para aprobarlo o rechazarlo, en caso del inicio de actividades debe salir tambien la razon social y el inicio de actividades(hacer los mismo con otros archivos si corresponde)"
- Current state (develop b08ce11): tax data (`Perfil`: `Rut_Empresa`, `Razon_Social`, giro, `Direccion_Tributaria`, `Fecha_Inicio_Actividades`, boleta declaration, optional boleta evidence `Clave_Comprobante_Boleta`, `Estado_Tributario`) is reviewed only inside the admin provider detail (`admin/people.py`, `people_routes.py`). Dedicated admin review pages already exist for driver documents (`documentos`), bank accounts (`cuentas-bancarias`) and insurance policies (`polizas`) via `admin/review.py` / `review_routes.py` (`/{resource}`, `/{resource}/{id}`, `/{resource}/{id}/{action}`), but files open only as links.
- Coordinator assumptions (to confirm with the user): the certificate is required for every provider kind (company and independent driver), because both issue boletas; already-published profiles are not unpublished (same rule as the boleta declaration).

### S1. Activity-start certificate (provider)
- In "Datos tributarios" (`/cuenta/perfil`), a required upload "Certificado de inicio de actividades" (PDF, JPEG, PNG or WebP, magic-byte check, size cap via setting, default 5 MB) with help "Descárgalo desde el sitio del SII (Situación tributaria de terceros o Carpeta tributaria)." Show the current file with "Ver certificado" and allow replacing it.
- Stored privately in the existing `TAX_EVIDENCE_BUCKET` under `activity-certificates/{profileId}/{uuid}.{ext}`, reusing the private evidence storage adapter and its test fake (same pattern as the boleta evidence). Uploading or replacing returns the tax data to `pending`; replacing deletes the old object best-effort after commit.
- Store key and upload timestamp on `Perfil` (additive migration after the single current head; RLS/revoke pattern; update migration graph tests).
- Saving tax data for review requires the certificate (422 "Debes subir el certificado de inicio de actividades."). Publishing requires verified tax data that includes the certificate: profiles without it show the tax missing item and cannot publish; already-published profiles are not unpublished.

### S2. Admin review page per document type
- New admin section "Datos tributarios" (slug `datos-tributarios`, under the existing review group next to "Documentos de conductores", "Cuentas bancarias", "Pólizas de seguro"): list of providers with tax data, filterable by status (pendiente / aprobado / rechazado), pending first.
- Its detail shows: provider name, kind, RUT (company RUT or owner RUT), razón social, giro (code and description), dirección tributaria, fecha de inicio de actividades, boleta declaration and its date, and the files: "Certificado de inicio de actividades" (required) and "Comprobante de boleta electrónica" (optional, "Sin comprobante" otherwise). Actions "Aprobar" and "Rechazar" (rejection requires a reason), reusing the existing tax review logic and audit; approving is not possible while the certificate is missing.
- Same file viewing on the existing document pages: "Documentos de conductores" (certificate PDF) and "Pólizas de seguro" (policy PDF, insurer, policy number, validity dates) show the file inline in the detail, not only as a link. "Cuentas bancarias" has no file; keep it as is.
- Inline viewer: one shared component that renders PDFs in an embedded viewer and images as an image, from the short-lived signed URL, with an "Abrir en otra pestaña" fallback link and a clear message if the URL expired ("El enlace expiró. Vuelve a cargar la página."). Signed URLs are only issued to admins; responses not cacheable.
- The provider detail keeps linking to the new tax data page instead of duplicating the approve/reject actions there (or keeps both if removing breaks existing tests; no duplicated logic).

### S3. Tests and docs
- Backend: certificate upload valid types / 415 / 413 / owner-only (driver 403); upload returns to pending; saving for review without certificate 422; approving without certificate rejected; admin list/detail of tax data includes all S2 fields and signed URLs only for admins (non-admin 403); existing tax data, boleta evidence and publish tests keep passing.
- Frontend: Playwright for the provider upload, the new admin page (list filter, detail fields, inline viewer for PDF and image, approve, reject with reason), and inline viewer on driver documents and policies; node unit test for any helper.
- `backend/README.md`: document the certificate, the bucket prefix and the new admin page.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1 | Codex (herdr, user request) | complete | `090f9ad` |
| T2 | S2, S3 | Codex (herdr, user request) | complete; broader Playwright failures noted below | `feat/admin-document-review^{/add dedicated admin document review}` |

## Log
- L1 (2026-12-01) User request: see S0, plus "realiza el plan y abre codex pero no le pases el plan todavia".
- L2 (2026-12-01) Risk high: migration (item 1), private documents and admin permissions (item 2), publish rule (item 3) → native review before shipping.
- L3: The user approved S0: every provider kind must upload the certificate; existing publication is preserved. Implementation is local, without workers, dotenv, or live services.
- L4 (T1): RED — `uv run --offline pytest -q tests/test_provider_tax_evidence.py tests/test_provider_profile_routes.py -k 'activity_certificate or without_certificate'`: 8 failures (upload route absent; submission and publication unguarded). Playwright's company tax submission test failed because the upload input did not exist.
- L5 (T1): GREEN — focused backend certificate, profile, compliance and migration graph suites: 146 passed. Playwright `page-cuenta-perfil-proveedor.spec.ts`: 38 passed. Additive migration `20261201_0004` follows `20261201_0003`.
- L6 (T1): The combined legacy case was RED when both requirements were absent and only `boleta_enablement` was listed. GREEN after reporting both missing items; the 146 focused backend tests passed again. Alembic offline upgrade SQL confirmed both columns, RLS and revocations without connecting to PostgreSQL.
- L7 (T2): RED — the two focused backend tests failed because `tax-data` was not an admin review resource. Both new Playwright tests failed: the dedicated page and document fallback link did not exist.
- L8 (T2): GREEN — focused admin/insurance backend tests: 66 passed. Full backend suite with `PAYMENT_PROVIDER=simulated` and database URLs unset: 1,560 passed, 202 skipped, 1 expected failure. The initial full run without that override hit the existing payment composition test's Mercado Pago default. `node --test tests/unit/*.mjs`: 285 passed, 1 existing TODO; `npx next build --webpack`, ESLint on changed frontend files, and `graphify update .` passed.
- L9 (T2): Full Playwright (`AMIRA_TEST_APP_PORT=3881 AMIRA_TEST_AUTH_PORT=54881 npx playwright test --workers=4`): 566 passed, 14 failed. The provider upload, new admin tax list/detail/actions, expiry state, and shared PDF previews passed. A targeted rerun of the 14 failures gave 6 passes and 8 failures. Four of those eight reproduced on baseline `1d71c2a`: the provider contract date assertion, two provider request-detail cases, and the visitor quote sign-in case. The remaining four did not reproduce on baseline: the service retry case, two vehicle form cases, and the chat preview case. Their cause was not established; no unrelated fixes were made.
- L10 (shipping follow-up): Ran each of the four previously unclassified Playwright tests alone three times on branch `4ac435a` and three times on detached baseline `1d71c2a`. Each invocation used `AMIRA_TEST_APP_PORT=3881 AMIRA_TEST_AUTH_PORT=54881 npx playwright test <spec> --workers=1 --retries=0 --grep <exact-title>` and fresh local test servers. Outcomes below are in run order.
  - Service detail retry: branch **FAIL, PASS, PASS**; baseline **PASS, PASS, PASS**. Intermittent on the branch in this sample; baseline flakiness was not observed. The failed run recovered to the “Mudanzas” detail, but the final broad alert-count assertion picked up a separate document-loading alert. No consistent branch-only regression established.
  - Vehicle registration with photo: branch **PASS, PASS, PASS**; baseline **PASS, PASS, PASS**. Earlier failure not reproduced in isolation.
  - Duplicate vehicle plate (409): branch **PASS, PASS, PASS**; baseline **PASS, PASS, PASS**. Earlier failure not reproduced in isolation.
  - Chat preview on a page that never loaded the list: branch **PASS, PASS, PASS**; baseline **PASS, PASS, PASS**. Earlier failure not reproduced in isolation.
  - No application or test changes and no fix commit. The temporary baseline worktree and generated frontend folders were removed.
- L11 (R3-001/R4-003): Certificate-only uploads now persist the attachment without setting tax status. Uploading or replacing the certificate still returns already-submitted tax data to pending, using the same submitted-data predicate as boleta evidence. RED: all four first-upload format cases returned `pending` instead of `None`. GREEN: all 16 tax evidence tests passed, including submitted replacement. Full `uv run pytest -q`: 1,559 passed, 202 skipped, 1 expected failure, and only the allowed `test_payment_composition_root_constructs_configured_adapter` failure. `git diff --check` passed.
