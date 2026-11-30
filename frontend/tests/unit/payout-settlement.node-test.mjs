import assert from "node:assert/strict";
import { test } from "node:test";
import { settlementAccountLabel, SETTLEMENT_NOTE } from "../../src/lib/payout-settlement.ts";

test("joins bank, account type and the masked number, never a full number", () => {
  assert.equal(
    settlementAccountLabel({ bank: "Banco de Chile", accountTypeLabel: "Cuenta corriente", accountNumberMasked: "****6789" }),
    "Banco de Chile · Cuenta corriente · ****6789",
  );
});

test("skips a missing bank and a missing account type label", () => {
  assert.equal(settlementAccountLabel({ bank: null, accountTypeLabel: "", accountNumberMasked: "****6789" }), "****6789");
  assert.equal(settlementAccountLabel({ bank: "Banco Estado", accountTypeLabel: "", accountNumberMasked: "" }), "Banco Estado");
});

test("states the statement is informative and simulated", () => {
  assert.equal(SETTLEMENT_NOTE, "Comprobante informativo, no es un documento tributario. Pagos simulados.");
});
