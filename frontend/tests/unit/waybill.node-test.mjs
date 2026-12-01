import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

register("../support/alias-loader.mjs", import.meta.url);
const { waybillStartError, formatVerificationCode, waybillVerificationUrl } = await import("../../src/lib/service-waybill.ts");

test("only the waybill conflict preserves the backend start instruction", () => {
  const message = "Falta firmar la carta de porte.";
  assert.equal(waybillStartError(409, message), message);
  assert.equal(waybillStartError(403, message), null);
  assert.equal(waybillStartError(409, "Other conflict"), null);
});

test("the verification code groups the first 12 hex characters of the hash in uppercase", () => {
  assert.equal(formatVerificationCode("0123abcdef45" + "0".repeat(52)), "0123-ABCD-EF45");
  assert.equal(formatVerificationCode(null), null);
});

test("the QR URL is absolute, built from the site URL without a trailing slash, and escapes the token", () => {
  assert.equal(waybillVerificationUrl("https://amira.cl/", "ab_-12"), "https://amira.cl/verificar/carta/ab_-12");
  assert.equal(waybillVerificationUrl("https://amira.cl", "a/b"), "https://amira.cl/verificar/carta/a%2Fb");
});
