# Tow service: vehicle data instead of cargo data, no carta de porte gate

Objective: tow requests ("Servicios de grúa", slug `grua`) ask for the towed vehicle's make, model and plate instead of weight and bultos, and tow services skip the carta de porte (no waybill, no signature gate to start). Branch `feat/merchandise-document` (worktree `amira-worktrees/merchandise-document`, on top of the merchandise document task). Delivery: same PR as the merchandise document; demo DB needs `alembic upgrade head`. Runners: `uv run pytest` (backend), Playwright + `node --test tests/unit/*.mjs` (frontend).

## Specs

### S0. User decision (verbatim)
- User: "y que paso con los servicios de grua?", then "si", approving: "La solicitud de grúa no exige peso ni bultos. En su lugar pide marca, modelo y patente del vehículo." "La grúa no lleva el bloqueo por firmas de la carta de porte." "Si después la consulta legal dice que sí aplica, se vuelve a activar."
- Basis: the legal research did not cover towing; whether a towed vehicle is "carga de terceros" requiring a carta de porte is unverified.

### S1. Request data
- For `grua` requests, weight and bultos are not required (they may stay empty). Instead the request requires the towed vehicle's make, model and plate (Chilean plate format validated with the existing plate validator if there is one; otherwise non-empty trimmed text up to 10 chars, uppercased). Spanish 422 messages, e.g. "Ingresa la patente del vehículo a remolcar.". Other service types keep the weight and bultos rules unchanged.
- Additive migration for the three nullable columns after the current single head (RLS/revoke pattern; update migration graph tests).
- The request form shows "Marca", "Modelo" and "Patente del vehículo" instead of weight and bultos when the service type is grúa. Provider views of the request and service show the vehicle data.

### S2. No carta de porte for tow services
- `grua` services have no waybill: the waybill endpoints answer 404 "Este servicio no requiere carta de porte." (or the existing not-found pattern), the customer and provider UIs hide the carta de porte section, and starting a `grua` service does not check signatures. The gate for every other service type is unchanged.
- Keep the switch in one place (e.g. a set of service type slugs exempt from the waybill) so it can be re-enabled later.

### S3. Tests and docs
- Backend: grúa request without weight/bultos accepted with vehicle data; grúa request without plate 422; non-grúa still requires weight and bultos; grúa service starts without signatures; non-grúa still blocked; grúa waybill endpoint answers as specified.
- Frontend: Playwright for the grúa form fields and the hidden carta section.
- `backend/README.md`: note the tow exemption in the waybill section.

## Tasks
| ID | Specs | Route | Status | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1–S3 | Delegated (Sonnet subagent, after the merchandise document task) | done | see git log: `feat(services): exempt tow services from the carta de porte` |

## Log
- L1 (2026-11-30) User request: "y que paso con los servicios de grua?", then "si".
- L2 (2026-11-30) Risk high: migration (item 1), service start gate (item 3) → native review before shipping, together with the merchandise document.
- L3 (2026-11-30) T1 implemented. Switch lives in `backend/src/amira_api/service_rules.py` (`WAYBILL_EXEMPT_SLUGS`). No plate validator existed, so the plate is trimmed, uppercased, max 10 chars. Public profile services now expose `slug` (additive) so the request form can detect tow. RED: `tests/test_tow_exemption.py` 9 failed / 1 passed before code; 3 new Playwright tests plus the tow detail tests failed before the UI change (non-tow dialog test passed as the previous-behavior check). GREEN: `uv run pytest -q` 1538 passed, 1 failed (known unrelated `test_payment_composition_root_constructs_configured_adapter`); `alembic heads` single head `20261201_0002`, offline SQL = three `ADD COLUMN` on `Formulario_servicio`; existing fake-session request tests gained a slug result because the route now looks the service type slug up.
