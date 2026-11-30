# Shared trip capacity (kg and m³)

Objective: shared trips get a weight (kg) and volume (m³) capacity from their vehicle; every service on the trip reserves its declared weight and volume, the public listing shows the remaining capacity, and a join that does not fit is rejected before paying and re-checked under lock when the payment is confirmed. Branch `feat/shared-trip-capacity` (worktree `amira-worktrees/shared-trip-capacity`, from `origin/develop` b1451d1). Delivery: one PR to develop, then main; demo DB needs `alembic upgrade head`. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decisions (verbatim)
- User: "vamor primero con el 6, ahora las cotizaciones tendrian y el registrar vehiculos tendria que ser obligatorio el kg y m3?" then approved this design with "listo" (requirements 47–49 of `docs/requisitos/modelo-b-lo-que-falta.md`, axle weight of DS 158 excluded):
  - "Registro de vehículos … Obligatorio kg y m³ para vehículos nuevos. Los vehículos que ya existen sin esos datos siguen funcionando, pero no se pueden usar para publicar un viaje compartido hasta completarlos."
  - "Solicitud del cliente (el formulario) … Obligatorios solo si el cliente acepta compartir o se suma a un viaje compartido. En un servicio exclusivo siguen opcionales"
  - "Cotización … No hace falta. La cotización es el precio del transportista; el peso y el volumen salen de la solicitud."
  - Capacity rules: "Al publicar un viaje compartido, su capacidad es el kg y los m³ del vehículo asignado. El servicio base ya ocupa su parte, y se rechaza si no cabe." "En /rutas-compartidas se muestra la capacidad restante de cada viaje." "Al sumarse: si el peso o el volumen del cliente supera lo que queda, se rechaza antes de pagar, con un mensaje claro." "Al confirmar el pago, se vuelve a verificar con el viaje bloqueado … Si ya no cabe, el pago se rechaza y se reembolsa." "Si un cliente cancela, la capacidad que ocupaba se libera."
  - Excluded: "el peso por eje del DS 158 (punto 49)".
- Note: `backend/README.md` and `DATABASE_REVIEW.md` currently say capacity is decided by the provider and automatic m³ reservation is not an approved requirement; this feature changes that decision — update both docs.

### S1. Data model (migration)
- One additive Alembic migration after the single head `20261129_0001` (RLS/revoke pattern of previous migrations; update migration graph tests).
- `Vehiculo`: new nullable `Volumen_maximo` (m³, Numeric, > 0 when set); existing `Peso_maximo` stays nullable in the DB (legacy rows) with a CHECK > 0 when set.
- Capacity reserved per service on a trip: store the weight and volume each service reserves (copied from its request at the moment it joins / is the base service), so later edits of the request do not change a confirmed reservation. Choose the minimal place (e.g. columns on `Servicio` or on the trip-service link) and explain it.

### S2. Vehicle registration
- `POST /api/provider/vehicles` requires `maximum_weight` (kg, > 0) and `maximum_volume` (m³, > 0); 422 with Spanish messages when missing or invalid. Existing vehicles are untouched; list/detail responses expose both values (null for legacy). If an edit endpoint exists, allow completing them; otherwise add the minimal owner-only way to complete kg/m³ of an existing vehicle.
- Frontend `/cuenta/vehiculos`: both fields required in the form, with units "kg" and "m³"; legacy vehicles show "Completa peso y volumen para usarlo en viajes compartidos".

### S3. Customer request (quote modal)
- `POST /api/service-requests`: `estimated_weight` and `estimated_volume` become required (> 0) when `acceptsSharing` is true or `requestedTripId` is set; optional otherwise (unchanged behavior for exclusive requests). Spanish 422 messages.
- Frontend quote modal: the fields become required (with units) when the customer chooses to share or is joining a trip; otherwise stay optional as today.

### S4. Trip capacity
- Publishing a shared trip (`POST /api/provider/services/{serviceId}/shared-trip`): the assigned vehicle must have kg and m³ (409 with a Spanish message otherwise); trip capacity = vehicle kg and m³; the base service reserves its weight/volume; 409 if it does not fit.
- Public listing and trip detail (`/rutas-compartidas` and its API) show total and remaining kg and m³.
- Join request with `requestedTripId`: rejected (409, Spanish message saying how much is left) when its weight or volume exceeds the remaining capacity at request time.
- Payment confirmation of a join (existing linking path in the payment service, which already locks the trip `FOR UPDATE`): re-check under the lock; if it no longer fits, the join is not linked and the payment is refunded (simulated provider) or sent to manual review (Mercado Pago). Concurrency: two simultaneous payments for the last space → exactly one fits.
- Cancelling a service on a trip (existing cancellation path) releases its reservation; closing a trip keeps history.

### S5. Tests
- Backend: vehicle create requires kg/m³ (422), legacy vehicle cannot publish a trip (409); request validation for sharing/joining vs exclusive; publish reserves the base service and rejects overflow; remaining capacity in the public API; join rejected over capacity (weight and volume separately); payment re-check rejects and refunds when it no longer fits; concurrent last-space payments (one wins, following the existing concurrency test style); cancellation releases capacity; existing shared-trip, payment and vehicle tests still pass.
- Frontend: Playwright for vehicle form required fields, quote modal conditional required fields, remaining capacity on `/rutas-compartidas` and the over-capacity error; node unit tests for any helper.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S4, S5 backend | Direct inline (user clarified no implementation workers) | Implemented; offline checks complete | `1157d0d` |
| T2 | S2, S3, S4, S5 frontend | Direct inline (user clarified no implementation workers) | Implemented; checks complete | This commit (`feat: show and validate shared trip capacity`) |

## Log
- L1 (2026-11-29) User request: "vamor primero con el 6, ahora las cotizaciones tendrian y el registrar vehiculos tendria que ser obligatorio el kg y m3?"; clarified that the request (Formulario_servicio, customer's quote modal) and the quotation (Cotizacion, provider's price) are different; user approved with "listo". Earlier: "los siguientes puntos los hara codex".
- L2 (2026-11-29) Risk high: migration (item 1), concurrency on capacity (item 4), payment/refund path → native review per commit before shipping.
- L3 (2026-11-30) User decision: “when the payment re-check finds the join no longer fits, (a) with the simulated payment provider (the one the demo runs on), use the existing simulation refund helper so the payment ends refunded and no service is linked; (b) with captured Mercado Pago payments, reuse the existing manual-review flow exactly as the current join-conflict handler does (payment stays for admin review/refund, no service created). In both cases the trip capacity must not be exceeded.” No new Mercado Pago refund integration.
- L4 (2026-11-30) T1 RED: 6 vehicle/dimension validation cases, 4 capacity/migration cases, 2 payment branches, and the public-detail route failed before their relevant implementation. GREEN: 215 focused tests passed, including competing pending payments with the PostgreSQL SQL lock verified before capacity is read. Full suite: 1,452 passed, 202 skipped, 1 xfailed, and only the known `test_payment_composition_root_constructs_configured_adapter` failure. The added simultaneous PostgreSQL test is among the skips; no live DB was used. One Alembic head, `20261130_0001`; offline head SQL and `git diff --check` passed. Graphify AST update completed. T2 has not started.
- L5 (2026-11-30) T1 native assessment: medium, under budget, no review started. A separate post-implementation publish-overflow probe verified 409 and no trip or reservation; it was not added as a committed regression.
- L6 (2026-11-30) T2 RED: Playwright failed the required vehicle/sharing inputs and remaining capacity checks before implementation; the join 409 showed a generic error instead of the remaining capacity; the refund-state unit test returned pending. GREEN: Playwright passed 134 tests in the affected suites and a 15-test follow-up for the final detail, legacy vehicle, and payment result paths (ports 3189 and 54339). Node: 273 passed, one pre-existing TODO. Lint, production build, Graphify AST update, and diff checks passed. Tracked PNGs under `output/` restored before commit.
