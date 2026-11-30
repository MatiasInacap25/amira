# Mercado Pago refunds

Objective: every place that refunds a customer payment works with the Mercado Pago adapter (sandbox in the demo), not only with the simulated one. Branch `feat/mercado-pago-refunds` (worktree `amira-worktrees/mercado-pago-refunds`, from `origin/develop` dcf73e7). Delivery: one PR to develop, then main. Runner: `uv run pytest` (backend); frontend only if messages change.

## Specs

### S0. User decisions (verbatim)
- User: "pásale a codex el reembolso de mercado pago", after approving: "Después, como tarea aparte para Codex: agregar el reembolso de Mercado Pago al adaptador. Eso arregla de una vez las cancelaciones, los reembolsos del admin y este caso borde."
- Context: the demo runs on Mercado Pago sandbox (`PAYMENT_PROVIDER=mercado_pago`). Today `mercado_pago_provider.py` has no refund; refunds are simulation-only (e.g. admin `refund_payment` answers 503 "Solo se pueden reembolsar pagos simulados.").

### S1. Port and adapters
- Add a refund operation to the `PaymentProvider` port (`payment_provider.py`): refund a captured payment by amount (full or partial) with an idempotency key, returning the provider refund id and status, raising a typed error on failure.
- Mercado Pago adapter: `POST /v1/payments/{provider_payment_id}/refunds` with body `{"amount": <amount>}` (omit for full refund if that is the documented form) and header `X-Idempotency-Key`; map success, already-refunded, insufficient-funds/invalid and transport errors to the typed result/error. Verify the request/response shape against the official Mercado Pago docs (cite the URL in a code comment or the README) and keep using the existing `_request`/transport so tests inject a fake transport — never call the real API in tests.
- Simulated adapter: implement the same operation with the current simulated behavior (no behavior change for the simulator).
- The composition root keeps choosing the adapter (`payment_routes.py`); domain services receive the port and never pick an adapter.

### S2. Refund sites use the port
Route every existing refund through the port so they work with both adapters, preserving each site's current business rules and amounts:
- customer/provider cancellation (`service_cancellation.py`, e.g. client keeps 10 % retention, provider cancellation refunds 100 %);
- admin cancellation of a confirmed service (100 %) in `admin/operations.py`;
- admin refund action (`admin/transactions.py` `refund_payment`) — remove the "solo simulados" 503 for Mercado Pago;
- claim resolution in favor of the customer (`admin/claim_service.py`);
- shared-trip capacity overflow at payment confirmation (`payment_service.py`): captured Mercado Pago payments are now refunded automatically instead of going to manual review.
- Persist each refund in the existing `Reembolso` table with the provider refund id and status. Safety order: create the `Reembolso` row as pending with a deterministic idempotency key and commit, then call the provider, then mark it completed (or failed with the reason). A retry with the same key must not refund twice. If the provider call fails, the service/payment state must stay consistent and the API answers a clear Spanish error (no silent success); a failed refund can be retried by the admin.
- Keep the `APP_ENV` fail-closed rules for the simulated adapter unchanged.

### S3. Tests and docs
- Adapter tests with a fake transport: full refund, partial refund, idempotency header sent, provider error mapped, already refunded.
- One test per refund site with the Mercado Pago adapter (fake transport) proving the refund is requested with the right amount and recorded; one test per site proving the simulated behavior is unchanged.
- Idempotency: retrying the same refund does not call the provider twice / does not create two completed refunds.
- Failure: provider error leaves state consistent and returns the Spanish error.
- Update `backend/README.md` (payments/refunds section) to describe Mercado Pago refunds.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3 | Direct inline (user request) | Implemented and checked offline | This commit (`feat(payments): refund Mercado Pago payments through the payment port`) |

## Log
- L1 (2026-11-30) User request: "pásale a codex el reembolso de mercado pago".
- L2 (2026-11-30) Risk high: money movement and payment state (items 1, 4), external API → native review before shipping. Codex weekly limit was at 21 %.
- L3 (2026-11-30) S1 RED: six refund cases failed on the absent port/error/adapter operations. GREEN: 92 focused adapter/payment tests passed. Full suite: 1,461 passed, 202 skipped, 1 xfailed, and only the allowed `test_payment_composition_root_constructs_configured_adapter` failure. Diff check passed. No real payment API or database used.
- L4 (2026-11-30) S2 needs a cancellation rounding decision: the current formula retains exactly 10% to four decimal places even for whole-peso captures. Mercado Pago's Chilean refund guidance specifies whole-peso amounts; for 10,001 CLP, the existing calculated refund is 9,000.90 CLP. No refund call site has been changed.
- L5 (2026-11-30) User decision: "for Mercado Pago refunds, round the retained 10 % to the nearest whole peso (half up) and refund the remainder, so every Mercado Pago refund amount is a whole CLP amount; leave simulator amounts unchanged." Example: 10,001 CLP → 1,000 retained, 9,001 refunded.
- L6 (2026-11-30) S2 RED: the durable intent/rounding cases failed before implementation; five integrated refund actions rejected Mercado Pago or lacked provider injection; a captured shared-trip overflow remained approved rather than refunded. GREEN: 206 focused tests passed, covering both adapters, whole-CLP retention, pending intent before transport, idempotent replay, and admin retry after failure without creating a service. Simulation remains atomic because it does not call an external transport. Ambiguous captured transactions fail closed.
- L7 (2026-11-30) Verification: full pytest 1,471 passed, 202 skipped, one expected xfail, and only the allowed `test_payment_composition_root_constructs_configured_adapter` failure. Alembic single head `20261130_0002` and offline upgrade SQL passed. Frontend lint passed. Playwright 37 passed, plus four final admin checks (ports 3190 and 54340). Restored tracked output PNGs. Graphify update and diff checks passed. No provider API or live database used.
