# Payout settlement statement (rendición)

Objective: when a payout is released, the carrier (and the admin) can see a settlement statement: amount collected on the carrier's behalf, Amira's commission invoice, and the amount transferred. Not a tax document. Branch `feat/payout-settlement` (worktree `amira-worktrees/payout-settlement`, from `origin/develop` d3e1d73). Delivery: one PR to develop, then main. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User request and basis (verbatim)
- User: "si, agrégalo" answering "¿Agrego el comprobante de rendición al desembolso, visible para el transportista en el detalle del servicio y para el admin?"
- Tax research the user brought (scheme A, mandate of collection): "Desembolso | Rendición y comprobante de transferencia; sin nuevo DTE por la mera remesa | Plataforma → transportista | **$72.000**: $80.000 cobrados por su cuenta menos $8.000 de comisión. Conciliá el cobro, el folio y el desembolso."

### S1. Settlement data (backend, shared builder)
- One builder (e.g. `payout_settlement.py`) that reads STORED records only, never recomputes the commission from the current `PAYOUT_COMMISSION_PERCENT` setting:
  - collected: approved `Pago.amount` of the service (with its boleta folio, issuer legal name and tax id from the stored boleta `TaxDocument`);
  - commission: the stored `factura_comision` `TaxDocument` of the service (folio, total, net, IVA, issue date);
  - transferred: `Desembolso.net_amount`, `provider_payout_id` (transfer reference), confirmed/created date, status;
  - payout account: bank, account type, masked number (`****1234`), holder RUT from the `CuentaDesembolso` linked to the payout;
  - service id, carrier legal name / tax id (same rule as tax documents), `simulated: true`.
- Invariant check: collected − commission total == transferred; if the stored data does not reconcile, the builder flags it (e.g. `reconciled: false`) instead of hiding it.
- No migration, no new persisted data.

### S2. Provider endpoint
- `GET /api/provider/services/{service_id}/settlement`, same authorization as `GET /api/provider/services/{service_id}/documents` (`provider_service_routes.py:258`): not visible → 404, employed driver → 403. Service without a released payout → 404 with a Spanish message ("Aún no se libera el pago de este servicio.").

### S3. Admin
- The existing admin payout receipt (`admin/transactions.py` `payout_receipt`, route `/payouts/{record_id}/receipt`) uses the S1 builder so it shows the commission invoice folio, transfer reference and masked account, and stops recomputing the commission from settings. Keep the route, title "Comprobante de desembolso" and existing labels that still apply; add "Rendición" wording only if natural.

### S4. Provider UI
- In the provider service detail (where the boleta / factura de comisión are shown for the owner), a "Rendición del pago" block once the payout is released: Total cobrado por tu cuenta, Comisión Amira (factura N° folio, with net and IVA), Transferido a tu cuenta (bank + masked number), Referencia de transferencia, Fecha. Printable like the existing receipt (reuse its print styles). Note: "Comprobante informativo, no es un documento tributario. Pagos simulados."
- Hidden for employed drivers and before the payout is released.

### S5. Tests
- Backend: builder reconciles 80.000 / 8.000 / 72.000 from stored rows; uses the stored commission even if the setting changes; flags non-reconciling data; provider endpoint owner 200, driver 403, foreign 404, no payout 404; admin receipt shows folio and masked account (and existing receipt test still passes).
- Frontend: Playwright for the block (released vs not released, owner vs driver); node unit test for any formatting helper.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S5 backend | delegated (Sonnet subagent, user request) | done (RED 7 failed/1 passed, GREEN 8 passed) | see git log: feat(payouts) |
| T2 | S4, S5 frontend | delegated (same subagent) | done (RED unit import failure + 4 of 5 Playwright failed, GREEN all pass) | see git log: feat(provider) |

## Log
- L1 (2026-11-29) User request: "si, agrégalo" (settlement statement for the carrier and admin, scheme A per the tax research the user pasted).
- L2 (2026-11-29) Found existing admin `payout_receipt` with a breakdown recomputed from settings; S3 makes it read stored records. Risk: item 2 adjacent (money data exposure, owner-only), no migration.
- L3 T1: RED `tests/test_payout_settlement.py` 7 failed, 1 passed (module/route missing). GREEN: 8 passed; admin+tax suites 64 passed; full `uv run pytest -q` 1381 passed, 1 failed (known `test_payment_composition_root_constructs_configured_adapter`, no .env). Existing admin receipt test unchanged and passing.
- L4 T2: RED node unit (module missing) and Playwright 4 failed/1 passed (customer-hidden passes trivially). GREEN: spec file 67 passed; `node --test tests/unit/*.mjs` 256 pass, 0 fail; `npm run lint` clean; `npm run build` ok. Receipt dialog extracted as `ReceiptDialog` and reused (same print styles).
