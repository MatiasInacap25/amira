# Provider account statement (estado de cuenta)

Objective: the provider owner sees, in one page, every paid service with what was collected on their behalf, Amira's commission, what was transferred and the state of each payout, with period totals and CSV export. Branch `feat/provider-statement` (worktree `amira-worktrees/provider-statement`, from `origin/develop` 123a2fc). Delivery: one PR to develop, then main. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User request (verbatim)
- "si, hazlo con un subagente y súbelo a develop y main" answering "¿Hago el estado de cuenta del transportista?", where the statement was described as: "cada servicio, con lo cobrado, la comisión y lo transferido; el estado de cada pago: por liberar (completado pero en plazo de reclamo), retenido por reclamo o pagado; totales por período y exportación a CSV."
- Tax scheme A (mandate of collection): no carrier invoice to Amira; no "pendiente de factura" state.

### S1. Backend statement
- Owner-only endpoint (same authorization as `GET /api/provider/services/{id}/settlement` in `provider_service_routes.py`: employed driver 403; no provider profile 404), e.g. `GET /api/provider/statement?from=YYYY-MM-DD&to=YYYY-MM-DD&page=&page_size=`, reusing the existing pagination caps.
- One row per service of the profile that has an approved payment (`Pago`): service id, service date / route summary already used in the provider services list, collected (approved `Pago.amount`), commission, transferred, payout date, state.
- State: `pagado` (released `Desembolso`; amounts from the stored settlement builder `payout_settlement.py`, never recomputed), `retenido` (open claim / service `disputed`), `por_liberar` (paid, not yet released, no open claim; commission and transferred shown as estimates from `commission_for` + the current setting and flagged `estimated: true`), `reembolsado` (fully refunded, collected/commission/transferred reflect the refund; if refunds are partial show the refunded amount). Cancelled services without payment are excluded.
- Totals for the filtered period: collected, commission, transferred, pending to release (sum of `por_liberar`), withheld (sum of `retenido`). Period filters by payment approval date.
- CSV export endpoint for the same filter (same authorization), Spanish headers, amounts as integers CLP, no account numbers.

### S2. Provider UI
- New page `/cuenta/pagos` "Estado de cuenta": month/period filter, totals cards, table (date, service with link to `/cuenta/servicios/{id}`, cobrado, comisión, transferido, estado chip "Pagado" / "Por liberar" / "Retenido por reclamo" / "Reembolsado", estimated values marked "estimado"), "Descargar CSV" button, empty state "Aún no tienes pagos en este período.", note "Pagos simulados en esta demo."
- At the top, the back link exactly as the other provider pages: `<Link className="auth-back-link" href="/panel">Volver al panel</Link>` (a parallel branch is restyling this link; keep this exact markup).
- `/panel` gets an entry to "Estado de cuenta" for provider owners only (not employed drivers, not customers), following the existing panel entries.

### S3. Tests
- Backend: each state with its amounts (pagado uses stored invoice even if the commission setting changes; por_liberar estimated; retenido; reembolsado), totals, period filter, owner 200 / driver 403 / customer 403-or-404 per existing pattern, CSV content and authorization.
- Frontend: Playwright for the page (totals, states, empty state, CSV link, owner-only panel entry); node unit test for any formatting helper.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S3 backend | delegated (Sonnet subagent, user request; parallel with back-links unit) | done | see git log (feat(provider): add account statement endpoint) |
| T2 | S2, S3 frontend | delegated (same subagent) | done | see git log (feat(provider): add account statement page) |

## Log
- L1 (2026-11-29) User request: "si, hazlo con un subagente y súbelo a develop y main" (estado de cuenta del transportista).
- L2 (2026-11-29) Parallel unit on another branch adds back arrows to provider pages; this branch must not edit existing provider pages other than `/panel`.
- L3 T1 observed: tests/test_provider_statement.py 12 tests RED (router unwired, 12 failed) then GREEN 12 passed; full `uv run pytest -q` 1393 passed, only known test_payment_composition_root_constructs_configured_adapter failed (no .env). Totals semantics: collected = all rows; commission/transferred = released payouts only; pendingRelease/withheld = estimated transfer. Partial refund on an unreleased row keeps its state and reduces the estimate.
- L4 T2 observed: Playwright tests/page-cuenta-pagos.spec.ts RED (5 failed, existing-panel-entries test passed), then GREEN 6 passed; panel + pagos + servicio-detalle specs 80 passed; `node --test tests/unit/*.mjs` 261 pass 0 fail; lint clean; build compiled and lists /cuenta/pagos. Unit helper tests were written after the helpers (no RED observed).
