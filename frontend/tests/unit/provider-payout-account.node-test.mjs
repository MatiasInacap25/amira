import assert from "node:assert/strict";
import { test } from "node:test";
import {
  payoutAccountErrors,
  payoutStatusChip,
  PAYOUT_ACCOUNT_TYPES,
} from "../../src/lib/provider-payout-account.ts";

const valid = { bank: "Banco de Chile", banks: ["Banco de Chile", "Banco Estado"], accountType: "corriente", accountNumber: "001234567890", holderRutValid: true };

test("a complete draft has no errors", () => {
  assert.deepEqual(payoutAccountErrors(valid), {});
});

test("each invalid field reports its own Spanish message", () => {
  assert.deepEqual(payoutAccountErrors({ ...valid, bank: "" }), { bank: "Selecciona un banco de la lista." });
  assert.deepEqual(payoutAccountErrors({ ...valid, bank: "Banco Inventado" }), { bank: "Selecciona un banco de la lista." });
  assert.deepEqual(payoutAccountErrors({ ...valid, accountType: "ahorros" }), { accountType: "Selecciona un tipo de cuenta válido." });
  assert.deepEqual(payoutAccountErrors({ ...valid, holderRutValid: false }), { holderRut: "Ingresa un RUT chileno válido." });
});

test("the account number must be 4 to 20 digits", () => {
  const message = "Ingresa un número de cuenta de 4 a 20 dígitos.";
  for (const accountNumber of ["", "123", "1".repeat(21), "12ab34", "12 34"]) {
    assert.deepEqual(payoutAccountErrors({ ...valid, accountNumber }), { accountNumber: message }, accountNumber);
  }
  assert.deepEqual(payoutAccountErrors({ ...valid, accountNumber: "1234" }), {});
  assert.deepEqual(payoutAccountErrors({ ...valid, accountNumber: "1".repeat(20) }), {});
});

test("status chips use the Spanish labels and a visual tone", () => {
  assert.deepEqual(payoutStatusChip("pending"), { label: "Pendiente de revisión", tone: "pending" });
  assert.deepEqual(payoutStatusChip("active"), { label: "Activa", tone: "verified" });
  assert.deepEqual(payoutStatusChip("rejected"), { label: "Rechazada", tone: "rejected" });
  assert.deepEqual(payoutStatusChip("disabled"), { label: "Deshabilitada", tone: "rejected" });
});

test("the account types match the backend values", () => {
  assert.deepEqual(PAYOUT_ACCOUNT_TYPES.map((type) => type.value), ["corriente", "vista", "ahorro"]);
});
