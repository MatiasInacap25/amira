import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

register("../support/alias-loader.mjs", import.meta.url);
const { MERCHANDISE_DOCUMENT_MAX_BYTES, merchandiseDocumentRejection, merchandiseStartError } =
  await import("../../src/lib/merchandise-document.ts");

test("documents accept PDF and the three image types up to the backend limit", () => {
  for (const type of ["application/pdf", "image/jpeg", "image/png", "image/webp"]) {
    assert.equal(merchandiseDocumentRejection({ type, size: 1024 }), null);
  }
  assert.equal(MERCHANDISE_DOCUMENT_MAX_BYTES, 5 * 1024 * 1024);
  assert.equal(merchandiseDocumentRejection({ type: "application/pdf", size: MERCHANDISE_DOCUMENT_MAX_BYTES }), null);
});

test("other types and oversize documents are rejected with Spanish copy", () => {
  assert.equal(merchandiseDocumentRejection({ type: "text/plain", size: 10 }), "El documento debe ser un PDF, JPEG, PNG o WebP.");
  assert.equal(
    merchandiseDocumentRejection({ type: "application/pdf", size: MERCHANDISE_DOCUMENT_MAX_BYTES + 1 }),
    "El documento supera el tamaño máximo de 5 MB.",
  );
});

test("only the missing-document conflict keeps the backend start instruction", () => {
  const message = "Falta la guía de despacho o factura de la mercadería.";
  assert.equal(merchandiseStartError(409, message), message);
  assert.equal(merchandiseStartError(403, message), null);
  assert.equal(merchandiseStartError(409, "Other conflict"), null);
});
