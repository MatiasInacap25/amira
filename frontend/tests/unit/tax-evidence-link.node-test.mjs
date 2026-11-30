import assert from "node:assert/strict";
import { test } from "node:test";
import { signedTaxEvidenceHref } from "../../src/lib/tax-evidence-link.ts";

test("a tax evidence link preserves its signed URL and rejects non-web or credentialed URLs", () => {
  const href = "https://storage.example.test/evidence.pdf?token=signed%2B%3D";
  assert.equal(signedTaxEvidenceHref(href), href);
  assert.equal(signedTaxEvidenceHref("http://127.0.0.1:54321/evidence.pdf"), "http://127.0.0.1:54321/evidence.pdf");
  for (const value of [null, "//example.test", "javascript:alert(1)", "data:text/html,<svg>", "https://u:p@example.test", " https://example.test"]) {
    assert.equal(signedTaxEvidenceHref(value), null);
  }
});
