import { expect, test } from "@playwright/test";

const verification = {
  number: "CP-service-1", issuedAt: "2026-11-29T15:00:00Z", status: "Firmada por ambas partes",
  signatures: [
    { role: "customer", name: "Juan C.", signedAt: "2026-11-30T13:00:00Z" },
    { role: "provider", name: "Pat O.", signedAt: "2026-11-30T14:00:00Z" },
  ],
  originCommune: "Santiago", destinationCommune: "Valparaíso",
  verificationCode: "0123-ABCD-EF45", verificationHash: "0123abcdef45" + "0".repeat(52),
  unmodified: true, message: "La carta no ha sido modificada",
};

test("public page verifies a valid carta without logging in", async ({ page }) => {
  await page.route("**/api/public/waybills/tok_valid", (route) => route.fulfill({ json: verification }));
  await page.goto("/verificar/carta/tok_valid");
  await expect(page.getByRole("heading", { name: "Verificación de carta de porte" })).toBeVisible();
  await expect(page.getByText("La carta no ha sido modificada")).toBeVisible();
  await expect(page.getByText("Firmada por ambas partes")).toBeVisible();
  await expect(page.getByText("0123-ABCD-EF45")).toBeVisible();
  await expect(page.getByText("Juan C.")).toBeVisible();
  await expect(page.getByText("Santiago", { exact: true })).toBeVisible();
  await expect(page.getByText("RUT")).toHaveCount(0);
});

test("public page reports an unknown token", async ({ page }) => {
  await page.route("**/api/public/waybills/missing", (route) => route.fulfill({
    status: 404, json: { detail: "No encontramos esta carta de porte." },
  }));
  await page.goto("/verificar/carta/missing");
  await expect(page.getByText("No encontramos esta carta de porte.")).toBeVisible();
});

test("public page reports a tampered carta", async ({ page }) => {
  await page.route("**/api/public/waybills/tok_bad", (route) => route.fulfill({ json: {
    ...verification, unmodified: false, message: "Esta carta fue modificada después de firmarse.",
  } }));
  await page.goto("/verificar/carta/tok_bad");
  await expect(page.getByText("Esta carta fue modificada después de firmarse.")).toBeVisible();
  await expect(page.getByText("La carta no ha sido modificada")).toHaveCount(0);
});
