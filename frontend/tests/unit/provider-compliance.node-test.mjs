import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

register("../support/alias-loader.mjs", import.meta.url);
const { COVERAGE_TYPES, contractAcceptedLabel, dateOnly, expiryWarning, hasPdfHeader, policyChip, policyFormErrors } = await import(
  "../../src/lib/provider-compliance.ts"
);
const { missingProfileLabels } = await import("../../src/lib/provider-profile-api.ts");

const draft = {
  insurer: "Seguros Andes", policyNumber: "POL-1", coverageType: "carga", insuredAmount: "50000000",
  validFrom: "2026-11-01", validTo: "2027-11-01", pdfName: "poliza.pdf",
};

test("a complete policy draft has no errors", () => {
  assert.deepEqual(policyFormErrors(draft), {});
});

test("each invalid policy field reports its own Spanish message", () => {
  assert.deepEqual(policyFormErrors({ ...draft, insurer: "  " }), { insurer: "Ingresa la aseguradora." });
  assert.deepEqual(policyFormErrors({ ...draft, policyNumber: "" }), { policyNumber: "Ingresa el número de póliza." });
  assert.deepEqual(policyFormErrors({ ...draft, coverageType: "vida" }), { coverageType: "Selecciona un tipo de cobertura." });
  for (const insuredAmount of ["", "0", "-5", "12,5", "abc"]) {
    assert.deepEqual(policyFormErrors({ ...draft, insuredAmount }), { insuredAmount: "Ingresa un monto asegurado mayor que cero." }, insuredAmount);
  }
  assert.deepEqual(policyFormErrors({ ...draft, validFrom: "" }), { validFrom: "Ingresa la vigencia desde." });
  assert.deepEqual(policyFormErrors({ ...draft, validTo: "2026-11-01" }), { validTo: "La vigencia hasta debe ser posterior a la vigencia desde." });
  assert.deepEqual(policyFormErrors({ ...draft, pdfName: "" }), { pdf: "Adjunta el PDF de la póliza." });
});

test("coverage types are the two the backend accepts", () => {
  assert.deepEqual(COVERAGE_TYPES.map((type) => type.value), ["responsabilidad_civil", "carga"]);
});

test("the status chip distinguishes pending, approved, rejected and expired policies", () => {
  const base = { status: "approved", rejection_reason: null, expired: false };
  assert.deepEqual(policyChip({ ...base, status: "pending" }), { label: "Pendiente de revisión", tone: "pending" });
  assert.deepEqual(policyChip(base), { label: "Aprobada", tone: "verified" });
  assert.deepEqual(policyChip({ ...base, expired: true }), { label: "Vencida", tone: "rejected" });
  assert.deepEqual(policyChip({ ...base, status: "rejected", rejection_reason: "Ilegible" }), { label: "Rechazada: Ilegible", tone: "rejected" });
  assert.deepEqual(policyChip({ ...base, status: "rejected", rejection_reason: null }), { label: "Rechazada", tone: "rejected" });
});

test("the expiry warning names the days left and is absent without a warning", () => {
  assert.equal(expiryWarning(20), "Tu póliza vence en 20 días.");
  assert.equal(expiryWarning(1), "Tu póliza vence en 1 día.");
  assert.equal(expiryWarning(0), "Tu póliza vence hoy.");
  assert.equal(expiryWarning(null), null);
});

test("the contract acceptance label shows the date in Chile time", () => {
  assert.equal(contractAcceptedLabel("2026-11-29T15:30:00Z"), "Aceptado el 29-11-2026");
  assert.equal(contractAcceptedLabel("2026-11-30T02:00:00Z"), "Aceptado el 29-11-2026");
});

test("only bytes that start with the PDF signature pass the file check", () => {
  assert.equal(hasPdfHeader(new TextEncoder().encode("%PDF-1.7 ...")), true);
  assert.equal(hasPdfHeader(new TextEncoder().encode("<html>")), false);
  assert.equal(hasPdfHeader(new Uint8Array()), false);
});

test("the publish checklist names the contract and insurance requirements", () => {
  assert.deepEqual(missingProfileLabels(["contract", "insurance"]), [
    "Aceptar el contrato vigente",
    "Póliza de seguro aprobada y vigente",
  ]);
});

test("a date-only value keeps its calendar day with no timezone shift", () => {
  assert.equal(dateOnly("2026-11-01"), "01-11-2026");
  assert.equal(dateOnly("2027-01-31"), "31-01-2027");
});
