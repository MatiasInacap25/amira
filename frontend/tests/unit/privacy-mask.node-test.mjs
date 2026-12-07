import assert from "node:assert/strict";
import test from "node:test";
import { maskEmail, maskRut } from "../../src/lib/privacy/mask.ts";
import { adminRut } from "../../src/lib/admin/formatters.ts";

test("maskRut keeps only the last 4 digits/verifier and the separators", () => {
  assert.equal(maskRut("12.345.678-5"), "**.***.678-5");
  assert.equal(maskRut("12345678-5"), "**.***.678-5");
  assert.equal(maskRut("123456785"), "**.***.678-5");
  assert.equal(maskRut("7.654.321-K"), "*.***.321-K");
});

test("maskRut masks short and non-standard values without exposing more than 4 characters", () => {
  assert.equal(maskRut("1-9"), "1-9");
  assert.equal(maskRut("12.345-6"), "**.345-6");
  assert.equal(maskRut("abc"), "abc");
});

test("maskRut returns null, undefined and empty values as they are", () => {
  assert.equal(maskRut(null), null);
  assert.equal(maskRut(undefined), undefined);
  assert.equal(maskRut(""), "");
});

test("maskEmail keeps first and last character of the local part and the domain", () => {
  assert.equal(maskEmail("matias@gmail.com"), "m***s@gmail.com");
  assert.equal(maskEmail("ab@x.cl"), "a***b@x.cl");
  assert.equal(maskEmail("m@x.cl"), "m***@x.cl");
  assert.equal(maskEmail("no-at-sign"), "n***n");
});

test("maskEmail returns null, undefined and empty values as they are", () => {
  assert.equal(maskEmail(null), null);
  assert.equal(maskEmail(undefined), undefined);
  assert.equal(maskEmail(""), "");
});

test("adminRut shows the masked formatted RUT", () => {
  assert.equal(adminRut("123456789"), "**.***.678-9");
  assert.equal(adminRut(null), "Sin dato");
});
