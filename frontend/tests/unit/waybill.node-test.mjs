import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

register("../support/alias-loader.mjs", import.meta.url);
const { waybillStartError } = await import("../../src/lib/service-waybill.ts");

test("only the waybill conflict preserves the backend start instruction", () => {
  const message = "Falta firmar la carta de porte.";
  assert.equal(waybillStartError(409, message), message);
  assert.equal(waybillStartError(403, message), null);
  assert.equal(waybillStartError(409, "Other conflict"), null);
});
