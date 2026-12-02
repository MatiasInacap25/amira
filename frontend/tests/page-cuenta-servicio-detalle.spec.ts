import { expect, test, type Locator, type Page, type Route } from "@playwright/test";
import { locationsResponse } from "./support/catalog-fixtures";

const user = {
  id: "user-test-1",
  aud: "authenticated",
  role: "authenticated",
  email: "persona@example.test",
  email_confirmed_at: "2026-10-01T12:00:00.000Z",
  confirmed_at: "2026-10-01T12:00:00.000Z",
  app_metadata: { provider: "email", providers: ["email"] },
  user_metadata: {},
  created_at: "2026-10-01T11:00:00.000Z",
};

const phoneFactor = { id: "factor-sms-1", factor_type: "phone", status: "verified", phone: "+56912345678" };

// 1x1 PNG, enough for the browser to decode a delivery photo preview or a signed link.
const PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==";

function accessToken(aal: "aal1" | "aal2", id = `${aal}-access-token`) {
  const payload = Buffer.from(JSON.stringify({ aal, exp: 2000000000, sub: user.id })).toString("base64url");
  return `eyJhbGciOiJub25lIn0.${payload}.${id}`;
}

function session(aal: "aal1" | "aal2" = "aal1", tokenId?: string, expiresIn = 3600) {
  return {
    access_token: accessToken(aal, tokenId),
    token_type: "bearer",
    expires_in: expiresIn,
    expires_at: Math.floor(Date.now() / 1000) + expiresIn,
    refresh_token: "refresh-test-token",
    user,
  };
}

function inHours(hours: number) {
  return new Date(Date.now() + hours * 60 * 60 * 1000).toISOString();
}

// Only the auth calls the login and MFA steps need. Mirrors the sign-in flow used in page-cuenta-servicios.spec.ts.
async function mockSmsVerifiedAuth(page: Page) {
  await page.route("**/auth/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace("/auth/v1", "");
    const method = request.method();

    if (path === "/token" && url.searchParams.get("grant_type") === "password") {
      await route.fulfill({ json: session("aal1", "password-aal1-token") });
      return;
    }
    if (path === "/user" && method === "GET") {
      await route.fulfill({ json: { ...user, factors: [phoneFactor] } });
      return;
    }
    if (path === "/factors" && method === "GET") {
      await route.fulfill({ json: { all: [phoneFactor], phone: [phoneFactor], totp: [] } });
      return;
    }
    if (path === "/factors/factor-sms-1/challenge" && method === "POST") {
      await route.fulfill({ json: { id: "challenge-1", expires_at: Date.now() + 300000 } });
      return;
    }
    if (path === "/factors/factor-sms-1/verify" && method === "POST") {
      await route.fulfill({ json: session("aal2", "verified-aal2-token") });
      return;
    }
    await route.fulfill({ status: 404, json: { msg: `Unexpected fake Auth request: ${method} ${path}` } });
  });

  await page.route("**/api/locations", async (route) => route.fulfill({ json: locationsResponse }));
}

// Signs in through the real login form. The list page it lands on is answered empty so only the detail page is under test.
async function signInTo(page: Page, role: string) {
  await mockSmsVerifiedAuth(page);
  await page.route("**/api/account/me", async (route) => route.fulfill({ json: { user_id: "account-test-1", role, profile_id: null } }));
  await page.route("**/api/customer/services?*", async (route) => route.fulfill({ json: { items: [], total: 0, limit: 20, offset: 0 } }));
  await page.route("**/api/provider/services?*", async (route) => route.fulfill({ json: { items: [], total: 0, limit: 20, offset: 0 } }));
  await page.goto("/login?next=%2Fcuenta%2Fservicios");
  await page.locator("#auth-email").fill("persona@example.test");
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.locator("form.auth-form button[type=submit]").click();
  await page.locator("#auth-code").fill("246810");
  await page.locator("form.auth-form button[type=submit]").click();
  await expect(page).toHaveURL(/\/cuenta\/servicios$/);
}

function serviceDetail(overrides: Record<string, unknown> = {}) {
  return {
    serviceId: "service-1",
    status: "completed",
    serviceTypeName: "Mudanzas",
    serviceAt: "2026-10-20T13:00:00Z",
    amount: 45000,
    amountBreakdown: {
      total: 45000,
      net: 37815,
      iva: 7185,
      commission: null,
      commissionNet: null,
      commissionIva: null,
      carrierAmount: null,
    },
    currency: "CLP",
    originCommune: "Santiago",
    destinationCommune: "Valparaíso",
    originRegion: "Metropolitana de Santiago",
    destinationRegion: "Valparaíso",
    originAddress: "Av. Siempre Viva 742",
    destinationAddress: "Calle Prat 100",
    isExclusive: false,
    counterpartName: "Transportes Andes",
    assignmentCount: 1,
    chatId: "chat-1",
    description: "Mudanza de dos habitaciones con piano.",
    createdAt: "2026-10-01T10:00:00Z",
    startedAt: "2026-10-20T13:05:00Z",
    completedAt: "2026-10-20T16:00:00Z",
    payoutDeadlineAt: inHours(3),
    viewerRole: "customer",
    canManage: false,
    viewerAssigned: false,
    assignments: [
      { driverId: "driver-1", driverFirstName: "Lucía", vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" },
    ],
    deliveryPhotoAvailable: false,
    customerConsentAt: null,
    claimOpen: false,
    canClaim: true,
    canConsent: true,
    ...overrides,
  };
}

// Answers GET /api/{viewer}/services/service-1 with the handler. Only the detail route is matched, not the list.
async function mockServiceDetail(page: Page, viewer: "customer" | "provider", respond: (route: Route) => Promise<void>) {
  const requests: string[] = [];
  await page.route(`**/api/${viewer}/services/service-1`, async (route) => {
    requests.push(route.request().method());
    await respond(route);
  });
  return requests;
}

test("signed-out visitor sees a sign-in prompt and the detail is never requested", async ({ page }) => {
  const requests = await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));

  await page.goto("/cuenta/servicios/service-1");

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "No pudimos verificar tu sesión" })).toBeVisible();
  await expect(alert.getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", "/login?next=%2Fcuenta%2Fservicios");
  expect(requests).toHaveLength(0);
});

test("unknown service shows the not-found state with a link back to the list", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ status: 404, json: { detail: "Not found" } }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const empty = page.locator(".customer-services-wrap .marketplace-empty");
  await expect(empty.getByRole("heading", { name: "Servicio no encontrado" })).toBeVisible();
  await expect(empty.getByText("Este servicio no existe o no está disponible en tu cuenta.", { exact: true })).toBeVisible();
  await expect(empty.getByRole("link", { name: "Volver a mis servicios" })).toHaveAttribute("href", "/cuenta/servicios");
});

test("a failed detail request shows a retryable error that recovers the service", async ({ page }) => {
  let attempts = 0;
  await mockServiceDetail(page, "customer", async (route) => {
    attempts += 1;
    if (attempts === 1) await route.fulfill({ status: 500, json: { detail: "Internal error" } });
    else await route.fulfill({ json: serviceDetail() });
  });
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "No pudimos cargar este servicio" })).toBeVisible();
  await expect(page.locator(".account-service-detail")).toHaveCount(0);

  await alert.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.locator(".customer-services-wrap [role=alert]")).toHaveCount(0);
});

// Rating lives in the detail page for a completed service; the list only shows whether it is rated.
test("completed unrated service shows the rating form in the detail, and rating it shows Tu valoración", async ({ page }) => {
  const posts: unknown[] = [];
  let stored: { rating: number; comment: string | null; createdAt: string } | null = null;
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ rating: stored }) }));
  await page.route("**/api/customer/services/service-1/rating", async (route) => {
    posts.push(route.request().postDataJSON());
    stored = { rating: 4, comment: "Llegaron puntuales.", createdAt: "2026-10-12T12:00:00Z" };
    await route.fulfill({ status: 201, json: {} });
  });
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const section = page.getByRole("region", { name: "Valora este servicio" });
  await expect(section.getByRole("group", { name: "Calificación" })).toBeVisible();
  await section.getByRole("button", { name: "Enviar valoración" }).click();
  await expect(section.getByText("Elige una calificación de 1 a 5 estrellas.", { exact: true })).toBeVisible();
  expect(posts).toHaveLength(0);

  await section.locator("label.customer-star-option", { hasText: "4 de 5" }).click();
  await section.getByLabel("Comentario (opcional)").fill("  Llegaron puntuales.  ");
  await section.getByRole("button", { name: "Enviar valoración" }).click();

  await expect(section.getByRole("heading", { name: "Tu valoración" })).toBeVisible();
  await expect(section.getByRole("img", { name: "Valoración: 4 de 5 estrellas" })).toBeVisible();
  await expect(section.getByText("Llegaron puntuales.", { exact: true })).toBeVisible();
  await expect(section.getByText("Valorado el 12 de octubre de 2026", { exact: true })).toBeVisible();
  await expect(section.getByRole("group", { name: "Calificación" })).toHaveCount(0);
  expect(posts).toEqual([{ rating: 4, comment: "Llegaron puntuales." }]);
});

test("completed service already rated shows the stored stars and comment read-only", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) =>
    route.fulfill({ json: serviceDetail({ rating: { rating: 3, comment: "Bien, pero llegó tarde.", createdAt: "2026-10-12T12:00:00Z" } }) }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const section = page.getByRole("region", { name: "Valora este servicio" });
  await expect(section.getByRole("heading", { name: "Tu valoración" })).toBeVisible();
  await expect(section.getByRole("img", { name: "Valoración: 3 de 5 estrellas" })).toBeVisible();
  await expect(section.getByText("Bien, pero llegó tarde.", { exact: true })).toBeVisible();
  await expect(section.getByRole("button", { name: "Enviar valoración" })).toHaveCount(0);
});

test("an expired session while rating links back to this service's detail after sign-in", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ rating: null }) }));
  await page.route("**/api/customer/services/service-1/rating", async (route) => route.fulfill({ status: 401, json: { detail: "Unauthorized" } }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  const section = page.getByRole("region", { name: "Valora este servicio" });
  await section.locator("label.customer-star-option", { hasText: "3 de 5" }).click();
  await section.getByRole("button", { name: "Enviar valoración" }).click();

  const link = section.getByRole("link", { name: "Iniciar sesión" });
  await expect(link).toHaveAttribute("href", "/login?next=%2Fcuenta%2Fservicios%2Fservice-1");
});

test("a 409 on rating shows the already-rated message and the stored rating", async ({ page }) => {
  let detailRequests = 0;
  await mockServiceDetail(page, "customer", async (route) => {
    detailRequests += 1;
    const rating = detailRequests > 1 ? { rating: 5, comment: null, createdAt: "2026-10-12T12:00:00Z" } : null;
    await route.fulfill({ json: serviceDetail({ rating }) });
  });
  await page.route("**/api/customer/services/service-1/rating", async (route) => route.fulfill({ status: 409, json: { detail: "Already rated" } }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  const section = page.getByRole("region", { name: "Valora este servicio" });
  await section.locator("label.customer-star-option", { hasText: "5 de 5" }).click();
  await section.getByRole("button", { name: "Enviar valoración" }).click();

  await expect(section.getByRole("img", { name: "Valoración: 5 de 5 estrellas" })).toBeVisible();
  await expect(section.locator(".customer-submit-error")).toHaveText("Este servicio ya fue valorado.");
});

test("a 422 saying the service is not completed shows the completed-service message in the detail", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await page.route("**/api/customer/services/service-1/rating", async (route) =>
    route.fulfill({ status: 422, json: { detail: [{ loc: ["body", "service"], type: "service_not_completed", msg: "x" }] } }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  const section = page.getByRole("region", { name: "Valora este servicio" });
  await section.locator("label.customer-star-option", { hasText: "3 de 5" }).click();
  await section.getByRole("button", { name: "Enviar valoración" }).click();

  await expect(section.locator(".customer-submit-error")).toHaveText("Solo puedes valorar servicios completados.");
});

test("provider detail and a service that is not completed have no rating section", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: serviceDetail({ viewerRole: "provider", canManage: false }) }));
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Valora este servicio" })).toHaveCount(0);
});

test("provider sees the customer's conformity and rating on a completed service", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({
    json: serviceDetail({
      viewerRole: "provider", canManage: false, customerConsentAt: "2026-10-18T15:00:00Z", canConsent: false, canClaim: false,
      rating: { rating: 4, comment: "Todo bien, gracias.", createdAt: "2026-10-19T12:00:00Z" },
    }),
  }));
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  const conformity = page.getByRole("region", { name: "Conformidad del cliente" });
  await expect(conformity).toContainText("Conformidad registrada el");
  const rating = page.getByRole("region", { name: "Valoración del cliente" });
  await expect(rating.getByRole("img", { name: "Valoración: 4 de 5 estrellas" })).toBeVisible();
  await expect(rating.getByText("Todo bien, gracias.", { exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Valora este servicio" })).toHaveCount(0);
});

test("provider sees pending conformity and no rating, or the open claim, on the same sections", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({
    json: serviceDetail({ viewerRole: "provider", canManage: false, canConsent: false, canClaim: false }),
  }));
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("region", { name: "Conformidad del cliente" })).toContainText("El cliente aún no registra su conformidad.");
  await expect(page.getByRole("region", { name: "Valoración del cliente" })).toContainText("Sin valoración");

  await page.unroute("**/api/provider/services/service-1");
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({
    json: serviceDetail({ viewerRole: "provider", status: "disputed", claimOpen: true, canManage: false, canConsent: false, canClaim: false }),
  }));
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("region", { name: "Conformidad del cliente" })).toContainText("Reclamo abierto");
});

test("customer detail of a service not yet completed has no rating section", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ status: "in_progress", completedAt: null }) }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Valora este servicio" })).toHaveCount(0);
});

test("customer sees the counterpart, route, amount, dates, description and a chat link", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const detail = page.locator(".account-service-detail");
  await expect(detail.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(detail.getByText("Prestador: Transportes Andes", { exact: true })).toBeVisible();
  await expect(detail.locator(".account-service-status")).toHaveText("Finalizado");

  const fact = (label: string) => detail.locator(".account-service-detail-facts > div", { has: page.locator("dt", { hasText: label }) }).locator("dd");
  await expect(fact("Ruta")).toHaveText("Santiago → Valparaíso");
  await expect(fact("Origen")).toHaveText("Av. Siempre Viva 742, Santiago, Metropolitana de Santiago");
  await expect(fact("Destino")).toHaveText("Calle Prat 100, Valparaíso, Valparaíso");
  await expect(exactFact(detail, page, "Total (IVA incluido)")).toHaveText("$45.000");
  await expect(exactFact(detail, page, "Neto")).toHaveText("$37.815");
  await expect(exactFact(detail, page, "IVA")).toHaveText("$7.185");
  await expect(detail.getByText("Comisión Amira (IVA incluido)", { exact: true })).toHaveCount(0);
  await expect(detail.getByText("Recibirás", { exact: true })).toHaveCount(0);
  await expect(fact("Exclusivo")).toHaveText("No");
  await expect(fact("Finalizado")).toHaveText(/20-10-2026, 1:00/);
  await expect(detail.getByRole("heading", { name: "Descripción" })).toBeVisible();
  await expect(detail.getByText("Mudanza de dos habitaciones con piano.", { exact: true })).toBeVisible();

  await expect(page.getByRole("link", { name: "Volver a mis servicios" })).toHaveAttribute("href", "/cuenta/servicios");
  await expect(page.getByRole("link", { name: "Abrir conversación" })).toHaveAttribute("href", "/mensajes/chat-1");
});

test("customer sees each assigned driver with vehicle and plate, or an empty note", async ({ page }) => {
  let assignments: unknown[] = serviceDetail().assignments;
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ assignments }) }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  const section = page.locator("section", { has: page.getByRole("heading", { name: "Conductores asignados" }) });
  const driver = section.locator("li").filter({ hasText: "Lucía" });
  await expect(driver.getByText("Lucía", { exact: true })).toBeVisible();
  await expect(driver.getByText("Furgón 3,5 t", { exact: true })).toBeVisible();
  await expect(driver.getByText("KLM12", { exact: true })).toBeVisible();

  assignments = [];
  await page.reload();
  await expect(section.getByText("Aún no hay conductores asignados", { exact: true })).toBeVisible();
});

test("completed service without a chat hides the conversation link", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ chatId: null }) }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Abrir conversación" })).toHaveCount(0);
});

test("customer confirms consent after a confirmation step and the service records it", async ({ page }) => {
  let consented = false;
  const consentRequests: string[] = [];
  await mockServiceDetail(page, "customer", async (route) => {
    const consentedAt = "2026-10-18T15:00:00Z";
    await route.fulfill({
      json: serviceDetail({
        customerConsentAt: consented ? consentedAt : null,
        canConsent: !consented,
        canClaim: !consented,
      }),
    });
  });
  await page.route("**/api/customer/services/service-1/consent", async (route) => {
    consentRequests.push(route.request().method());
    consented = true;
    await route.fulfill({
      json: serviceDetail({ customerConsentAt: "2026-10-18T15:00:00Z", canConsent: false, canClaim: false }),
    });
  });
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await page.getByRole("button", { name: "Todo conforme" }).click();

  const confirm = page.locator("section", { has: page.getByRole("heading", { name: "Confirmar conformidad" }) });
  await expect(confirm.getByText("Al confirmar, el pago al prestador se libera antes del plazo. Después no podrás reclamar este servicio.", { exact: true })).toBeVisible();
  expect(consentRequests).toHaveLength(0);

  await confirm.getByRole("button", { name: "Confirmar conformidad" }).click();

  await expect(page.getByText("Registramos tu conformidad. El pago al prestador se liberará en el próximo proceso.", { exact: true })).toBeVisible();
  await expect(page.locator(".account-service-state-consent")).toBeVisible();
  await expect(page.getByRole("button", { name: "Todo conforme" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Reclamar" })).toHaveCount(0);
  expect(consentRequests).toEqual(["POST"]);
});

test("cancelling the consent confirmation sends nothing and restores the actions", async ({ page }) => {
  const consentRequests: string[] = [];
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await page.route("**/api/customer/services/service-1/consent", async (route) => {
    consentRequests.push(route.request().method());
    await route.fulfill({ status: 500, json: { detail: "Should not be called" } });
  });
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await page.getByRole("button", { name: "Todo conforme" }).click();
  await page.locator("section", { has: page.getByRole("heading", { name: "Confirmar conformidad" }) })
    .getByRole("button", { name: "Cancelar" })
    .click();

  await expect(page.getByRole("button", { name: "Todo conforme" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Todo conforme" })).toBeFocused();
  expect(consentRequests).toHaveLength(0);
});

test("claim form rejects a blank reason, then sends the trimmed reason after confirmation", async ({ page }) => {
  const claimBodies: unknown[] = [];
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await page.route("**/api/customer/services/service-1/claims", async (route) => {
    claimBodies.push(route.request().postDataJSON());
    await route.fulfill({ status: 201, json: serviceDetail({ claimOpen: true, status: "disputed", canClaim: false, canConsent: false }) });
  });
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await page.getByRole("button", { name: "Reclamar" }).click();

  const form = page.locator("section", { has: page.getByRole("heading", { name: "Reclamar el servicio" }) });
  await form.getByRole("button", { name: "Continuar" }).click();
  await expect(form.getByRole("alert")).toHaveText("Escribe el motivo del reclamo.");
  expect(claimBodies).toHaveLength(0);

  await form.getByLabel("Motivo del reclamo (obligatorio)").fill("   ");
  await form.getByRole("button", { name: "Continuar" }).click();
  await expect(form.getByRole("alert")).toHaveText("Escribe el motivo del reclamo.");

  await form.getByLabel("Motivo del reclamo (obligatorio)").fill("  La carga llegó con un mueble roto.  ");
  await form.getByRole("button", { name: "Continuar" }).click();

  const confirm = page.locator("section", { has: page.getByRole("heading", { name: "Confirmar reclamo" }) });
  await expect(confirm.locator("blockquote")).toHaveText("La carga llegó con un mueble roto.");
  await confirm.getByRole("button", { name: "Enviar reclamo" }).click();

  await expect(page.getByText("Reclamo enviado. El pago al prestador queda retenido mientras se revisa.", { exact: true })).toBeVisible();
  expect(claimBodies).toEqual([{ reason: "La carga llegó con un mueble roto." }]);
});

test("a claim refused because the window closed returns to the actions and keeps the typed reason", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await page.route("**/api/customer/services/service-1/claims", async (route) =>
    route.fulfill({ status: 409, json: { detail: "The claim window for this service has closed." } }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await page.getByRole("button", { name: "Reclamar" }).click();
  await page.getByLabel("Motivo del reclamo (obligatorio)").fill("Falta una caja.");
  await page.getByRole("button", { name: "Continuar" }).click();
  await page.locator("section", { has: page.getByRole("heading", { name: "Confirmar reclamo" }) })
    .getByRole("button", { name: "Enviar reclamo" })
    .click();

  const resolution = page.locator(".account-service-resolution");
  await expect(resolution.getByRole("alert")).toHaveText("El plazo para reclamar este servicio ya venció.");
  await expect(resolution.getByRole("button", { name: "Reclamar" })).toBeVisible();

  await resolution.getByRole("button", { name: "Reclamar" }).click();
  await expect(page.getByLabel("Motivo del reclamo (obligatorio)")).toHaveValue("Falta una caja.");
});

test("a disputed service shows its open claim and no consent or claim actions", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) =>
    route.fulfill({ json: serviceDetail({ status: "disputed", claimOpen: true, canClaim: false, canConsent: false }) }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.locator(".account-service-status")).toHaveText("En reclamo");
  await expect(page.getByText("Reclamo abierto. El pago al prestador queda retenido mientras se revisa.", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Conformidad y reclamo" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Todo conforme" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Reclamar" })).toHaveCount(0);
});

test("a service already confirmed by the customer shows the consent date and no actions", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) =>
    route.fulfill({
      json: serviceDetail({ customerConsentAt: "2026-10-18T15:00:00Z", canConsent: false, canClaim: false }),
    }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.locator(".account-service-state-consent")).toContainText("Conformidad registrada el");
  await expect(page.getByRole("button", { name: "Todo conforme" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Reclamar" })).toHaveCount(0);
});

for (const side of ["customer", "provider"] as const) {
  test(`${side} delivery photo loads inline and offers the signed link fallback`, async ({ page }) => {
    const photoUrl = "https://storage.example.test/delivery-photo.png";
    await mockServiceDetail(page, side, async (route) =>
      route.fulfill({ json: serviceDetail({ viewerRole: side, deliveryPhotoAvailable: true }) }));
    await page.route(`**/api/${side}/services/service-1/delivery-photo`, (route) =>
      route.fulfill({ json: { url: photoUrl, expiresAt: inHours(1) } }));
    await page.route(photoUrl, (route) => route.fulfill({ contentType: "image/png", body: Buffer.from(PNG_BASE64, "base64") }));
    await signInTo(page, side === "customer" ? "client" : "company_owner");

    await page.goto("/cuenta/servicios/service-1");
    const photoSection = page.locator("section", { has: page.getByRole("heading", { name: "Foto de entrega", exact: true }) });
    await photoSection.getByRole("button", { name: "Ver foto de entrega" }).click();

    await expect(page.getByRole("img", { name: "Foto de entrega del servicio" })).toBeVisible();
    await expect(photoSection.getByRole("link", { name: "Abrir en otra pestaña" })).toHaveAttribute("href", photoUrl);
    await expect(photoSection.getByRole("button", { name: "Recargar" })).toBeVisible();
  });
}

test("delivery photo that is not uploaded yet explains it and offers no image", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({ deliveryPhotoAvailable: true }) }));
  await page.route("**/api/customer/services/service-1/delivery-photo", async (route) =>
    route.fulfill({ status: 404, json: { detail: "Not found" } }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  const photoSection = page.locator("section", { has: page.getByRole("heading", { name: "Foto de entrega" }) });
  await photoSection.getByRole("button", { name: "Ver foto de entrega" }).click();

  await expect(photoSection.getByRole("alert")).toHaveText("Todavía no hay foto de entrega para este servicio.");
  await expect(page.getByRole("img", { name: "Foto de entrega del servicio" })).toHaveCount(0);
});

test("provider sees the client, the prefilled assignments, and a start action for a confirmed service", async ({ page }) => {
  let status = "confirmed";
  const startRequests: string[] = [];
  const optionsRequests: string[] = [];
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({
      json: serviceDetail({
        status,
        viewerRole: "provider",
        canManage: true,
        counterpartName: "Ana Pérez",
        completedAt: null,
        payoutDeadlineAt: null,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) => {
    optionsRequests.push(route.request().method());
    await route.fulfill({
      json: {
        drivers: [{ driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true }],
        vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }],
      },
    });
  });
  await page.route("**/api/provider/services/service-1/start", async (route) => {
    startRequests.push(route.request().method());
    status = "in_progress";
    await route.fulfill({ json: serviceDetail({ status, viewerRole: "provider", canManage: true, viewerAssigned: true, completedAt: null, payoutDeadlineAt: null }) });
  });
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("Cliente: Ana Pérez", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Conformidad y reclamo" })).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Conductor" })).toHaveValue("driver-1");
  await expect(page.getByRole("combobox", { name: "Vehículo" })).toHaveValue("vehicle-1");
  await expect(page.getByRole("button", { name: "Guardar asignaciones" })).toBeVisible();
  expect(optionsRequests.length).toBeGreaterThan(0);

  await grantDriverLocation(page);
  await page.getByRole("button", { name: "Iniciar servicio" }).click();

  await expect(page.locator(".account-service-status")).toHaveText("En curso");
  await expect(page.getByRole("button", { name: "Iniciar servicio" })).toHaveCount(0);
  expect(startRequests).toEqual(["POST"]);
});

test("a confirmed service without assignments asks for a driver and vehicle before it can start", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({
      json: serviceDetail({
        status: "confirmed",
        viewerRole: "provider",
        canManage: true,
        assignments: [],
        assignmentCount: 0,
        completedAt: null,
        payoutDeadlineAt: null,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) =>
    route.fulfill({
      json: {
        drivers: [{ driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true }],
        vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }],
      },
    }),
  );
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("Asigna al menos un conductor y un vehículo para iniciar el servicio.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Iniciar servicio" })).toHaveCount(0);
});

test("assigned driver completes an in-progress service only after choosing a delivery photo", async ({ page }) => {
  let status = "in_progress";
  const completeRequests: string[] = [];
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({
      json: serviceDetail({
        status,
        viewerRole: "provider",
        canManage: false,
        viewerAssigned: true,
        counterpartName: "Ana Pérez",
        completedAt: null,
        payoutDeadlineAt: null,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await page.route("**/api/provider/services/service-1/complete", async (route) => {
    completeRequests.push(route.request().headers()["content-type"] ?? "");
    status = "completed";
    await route.fulfill({ json: serviceDetail({ status, viewerRole: "provider", viewerAssigned: true, counterpartName: "Ana Pérez", payoutDeadlineAt: null, canClaim: false, canConsent: false }) });
  });
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  const finish = page.getByRole("button", { name: "Finalizar servicio" });
  await expect(finish).toBeDisabled();
  await expect(page.getByLabel("Foto de entrega")).toHaveAttribute("accept", "image/jpeg,image/png,image/webp");

  await page.getByLabel("Foto de entrega").setInputFiles({ name: "entrega.png", mimeType: "image/png", buffer: Buffer.from(PNG_BASE64, "base64") });
  await expect(finish).toBeEnabled();
  await expect(page.getByRole("img", { name: "Vista previa de la foto de entrega seleccionada" })).toBeVisible();

  await finish.click();

  await expect(page.locator(".account-service-status")).toHaveText("Finalizado");
  await expect(page.getByRole("button", { name: "Finalizar servicio" })).toHaveCount(0);
  expect(completeRequests).toHaveLength(1);
  expect(completeRequests[0]).toContain("multipart/form-data");
});

test("a photo that is not JPEG, PNG or WebP is rejected before any upload", async ({ page }) => {
  let completeRequests = 0;
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({
      json: serviceDetail({
        status: "in_progress",
        viewerRole: "provider",
        viewerAssigned: true,
        completedAt: null,
        payoutDeadlineAt: null,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await page.route("**/api/provider/services/service-1/complete", async (route) => {
    completeRequests += 1;
    await route.fulfill({ status: 500, json: { detail: "Should not be called" } });
  });
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");
  await page.getByLabel("Foto de entrega").setInputFiles({ name: "notas.txt", mimeType: "text/plain", buffer: Buffer.from("no es una foto") });

  const form = page.locator(".account-service-complete-form");
  await expect(form.getByRole("alert")).toHaveText("La foto debe ser JPEG, PNG o WebP.");
  await expect(page.getByRole("button", { name: "Finalizar servicio" })).toBeDisabled();
  expect(completeRequests).toBe(0);
});

test("service detail fits a phone-width viewport without horizontal page scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockServiceDetail(page, "customer", async (route) =>
    route.fulfill({
      json: serviceDetail({
        description: "Mudanza de dos habitaciones con piano de cola, escaleras angostas y estacionamiento a más de cien metros del edificio de destino.",
        status: "disputed",
        claimOpen: true,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

// Exact-label lookup of one fact (the label is matched in full, so "IVA" does not match "Total (IVA incluido)").
function exactFact(detail: Locator, page: Page, label: string) {
  const pattern = new RegExp(`^${label.replace(/[()]/g, "\\$&")}$`);
  return detail.locator(".account-service-detail-facts > div", { has: page.locator("dt", { hasText: pattern }) }).locator("dd");
}

const boletaDocument = {
  id: "doc-boleta-1",
  type: "boleta",
  folio: 1,
  issuedAt: "2026-10-20T16:00:00Z",
  issuerName: "Transportes Andes",
  issuerTaxId: "76.123.456-7",
  recipientName: "Persona Test",
  recipientTaxId: "12.345.678-5",
  net: 37815,
  iva: 7185,
  total: 45000,
  currency: "CLP",
  simulated: true,
  serviceId: "service-1",
};

const facturaDocument = {
  id: "doc-factura-1",
  type: "factura_comision",
  folio: 1,
  issuedAt: "2026-10-20T17:00:00Z",
  issuerName: "[DEMO] Amira SpA",
  issuerTaxId: "76.000.000-0",
  recipientName: "Transportes Andes",
  recipientTaxId: "76.123.456-7",
  net: 6723,
  iva: 1277,
  total: 8000,
  currency: "CLP",
  simulated: true,
  serviceId: "service-1",
};

async function mockDocuments(page: Page, viewer: "customer" | "provider", items: unknown[]) {
  await page.route(`**/api/${viewer}/services/service-1/documents`, async (route) => route.fulfill({ json: items }));
}

test("provider sees the commission with IVA and the amount the carrier receives", async ({ page }) => {
  const breakdown = { total: 80000, net: 67227, iva: 12773, commission: 8000, commissionNet: 6723, commissionIva: 1277, carrierAmount: 72000 };
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({ json: providerShareableDetail({ status: "confirmed", amount: 80000, amountBreakdown: breakdown }) }),
  );
  await mockDocuments(page, "provider", [boletaDocument, facturaDocument]);
  await signInTo(page, "company_owner");

  await page.goto("/cuenta/servicios/service-1");

  const detail = page.locator(".account-service-detail");
  await expect(exactFact(detail, page, "Total (IVA incluido)")).toHaveText("$80.000");
  await expect(exactFact(detail, page, "Neto")).toHaveText("$67.227");
  await expect(exactFact(detail, page, "IVA")).toHaveText("$12.773");
  await expect(exactFact(detail, page, "Comisión Amira (IVA incluido)")).toHaveText("$8.000");
  await expect(exactFact(detail, page, "Recibirás")).toHaveText("$72.000");
});

test("customer sees the boleta in the documents section and the factura de comisión is never listed", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await mockDocuments(page, "customer", [boletaDocument]);
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const documents = page.getByRole("region", { name: "Documentos" });
  await expect(documents.getByText("Boleta", { exact: true })).toBeVisible();
  await expect(documents.getByText("Folio 1", { exact: true })).toBeVisible();
  await expect(documents.getByText("$45.000", { exact: true })).toBeVisible();
  await expect(documents.getByText("Factura de comisión", { exact: true })).toHaveCount(0);
});

test("documents section shows the empty state when the service has no documents", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await mockDocuments(page, "customer", []);
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const documents = page.getByRole("region", { name: "Documentos" });
  await expect(documents.getByText("Aún no hay documentos para este servicio.", { exact: true })).toBeVisible();
  await expect(documents.getByRole("button", { name: "Ver", exact: true })).toHaveCount(0);
});

test("documents modal opens as a simulated boleta receipt, prints from it and closes with Escape", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await mockDocuments(page, "customer", [boletaDocument]);
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  const ver = page.getByRole("button", { name: "Ver", exact: true });
  await ver.click();
  const modal = page.getByRole("dialog", { name: "Boleta" });
  await expect(modal).toBeVisible();
  await expect(modal.getByText("DOCUMENTO SIMULADO · SIN VALIDEZ TRIBUTARIA", { exact: true })).toBeVisible();
  await expect(modal.getByText("Folio N° 1", { exact: true })).toBeVisible();
  await expect(modal.getByText("Transportes Andes", { exact: true })).toBeVisible();
  await expect(modal.getByText("76.123.456-7", { exact: true })).toBeVisible();
  await expect(modal.getByText("Persona Test", { exact: true })).toBeVisible();
  await expect(modal.getByText("12.345.678-5", { exact: true })).toBeVisible();
  await expect(modal.getByText("Servicio de transporte", { exact: true })).toBeVisible();
  await expect(modal.getByText("$37.815", { exact: true })).toBeVisible();
  await expect(modal.getByText("IVA 19 %", { exact: true })).toBeVisible();
  await expect(modal.getByText("$7.185", { exact: true })).toBeVisible();
  await expect(modal.getByText("$45.000", { exact: true })).toBeVisible();
  await expect(modal.getByRole("button", { name: "Imprimir" })).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Boleta" })).toHaveCount(0);
  await expect(ver).toBeFocused();
});

// Payout settlement (rendición): owner-only block once the payout is released.
const settlementBody = {
  serviceId: "service-1",
  currency: "CLP",
  simulated: true,
  carrierName: "Transportes Andes",
  carrierTaxId: "76.123.456-7",
  collected: { amount: 80000, boletaFolio: 1, issuerName: "Transportes Andes", issuerTaxId: "76.123.456-7" },
  commission: { folio: 4, net: 6723, iva: 1277, total: 8000, issuedAt: "2026-10-21T10:00:00Z" },
  transferred: {
    amount: 72000,
    reference: "sim_payout_abc123",
    status: "released",
    date: "2026-10-21T10:00:00Z",
    bank: "Banco de Chile",
    accountType: "corriente",
    accountNumberMasked: "****6789",
    holderRut: "76.123.456-7",
  },
  reconciled: true,
};

async function mockSettlement(page: Page, viewer: "customer" | "provider", respond: (route: Route) => Promise<void>) {
  const requests: string[] = [];
  await page.route(`**/api/${viewer}/services/service-1/settlement`, async (route) => {
    requests.push(route.request().method());
    await respond(route);
  });
  return requests;
}

test("owner sees the settlement block once the payout is released and can open the printable statement", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ status: "completed", canManage: true }) }));
  await mockDocuments(page, "provider", [boletaDocument, facturaDocument]);
  await mockSettlement(page, "provider", async (route) => route.fulfill({ json: settlementBody }));
  await signInTo(page, "company_owner");

  await page.goto("/cuenta/servicios/service-1");

  const block = page.getByRole("region", { name: "Rendición del pago" });
  await expect(block.getByText("$80.000", { exact: true })).toBeVisible();
  await expect(block.getByText("Total cobrado por tu cuenta", { exact: true })).toBeVisible();
  await expect(block.getByText("Factura N° 4 · neto $6.723 + IVA $1.277", { exact: true })).toBeVisible();
  await expect(block.getByText("$8.000", { exact: true })).toBeVisible();
  await expect(block.getByText("$72.000", { exact: true })).toBeVisible();
  await expect(block.getByText("Banco de Chile · Cuenta corriente · ****6789", { exact: true })).toBeVisible();
  await expect(block.getByText("sim_payout_abc123", { exact: true })).toBeVisible();
  await expect(block.getByText("Comprobante informativo, no es un documento tributario. Pagos simulados.", { exact: true })).toBeVisible();

  await block.getByRole("button", { name: "Ver comprobante", exact: true }).click();
  const modal = page.getByRole("dialog", { name: "Rendición del pago" });
  await expect(modal.getByText("$72.000", { exact: true })).toBeVisible();
  await expect(modal.getByRole("button", { name: "Imprimir" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Rendición del pago" })).toHaveCount(0);
});

test("settlement block warns when the stored amounts do not reconcile", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ status: "completed", canManage: true }) }));
  await mockDocuments(page, "provider", []);
  await mockSettlement(page, "provider", async (route) => route.fulfill({ json: { ...settlementBody, reconciled: false } }));
  await signInTo(page, "company_owner");

  await page.goto("/cuenta/servicios/service-1");

  const block = page.getByRole("region", { name: "Rendición del pago" });
  await expect(block.getByText("Los montos registrados no cuadran. Contacta a soporte.", { exact: true })).toBeVisible();
});

test("settlement block is hidden before the payout is released", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ status: "completed", canManage: true }) }));
  await mockDocuments(page, "provider", []);
  const requests = await mockSettlement(page, "provider", async (route) =>
    route.fulfill({ status: 404, json: { detail: "Aún no se libera el pago de este servicio." } }),
  );
  await signInTo(page, "company_owner");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect.poll(() => requests.length).toBe(1);
  await expect(page.getByRole("region", { name: "Rendición del pago" })).toHaveCount(0);
  await expect(page.getByText("Aún no se libera el pago de este servicio.")).toHaveCount(0);
});

test("employed driver never requests or sees the settlement", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ status: "completed", canManage: false }) }));
  await mockDocuments(page, "provider", []);
  const requests = await mockSettlement(page, "provider", async (route) => route.fulfill({ json: settlementBody }));
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Rendición del pago" })).toHaveCount(0);
  expect(requests).toHaveLength(0);
});

test("customer never sees the settlement", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await mockDocuments(page, "customer", [boletaDocument]);
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Rendición del pago" })).toHaveCount(0);
});

// Shared trip publishing: provider side of the contracted service.
const publishButtonName = "Publicar como viaje compartido";

function providerShareableDetail(overrides: Record<string, unknown> = {}) {
  return serviceDetail({
    viewerRole: "provider",
    canManage: true,
    counterpartName: "Ana Pérez",
    status: "confirmed",
    startedAt: null,
    completedAt: null,
    payoutDeadlineAt: null,
    canClaim: false,
    canConsent: false,
    isExclusive: false,
    sharedTripId: null,
    ...overrides,
  });
}

test("publish button appears only for a shareable contracted service without a trip", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail() }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("button", { name: publishButtonName })).toBeVisible();
});

test("exclusive service explains the customer did not accept sharing and offers no publish button", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ isExclusive: true }) }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByText("El cliente no aceptó compartir el viaje.")).toBeVisible();
  await expect(page.getByRole("button", { name: publishButtonName })).toHaveCount(0);
});

test("service that already has a shared trip offers no publish button", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ sharedTripId: "trip-9" }) }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { name: "Conductores asignados" })).toBeVisible();
  await expect(page.getByRole("button", { name: publishButtonName })).toHaveCount(0);
});

test("publishing sends the chosen vehicleId and driverId and confirms the trip", async ({ page }) => {
  const bodies: Array<Record<string, unknown>> = [];
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail() }));
  await page.route("**/api/provider/vehicles", async (route) => route.fulfill({
    json: { items: [{ vehicleId: "vehicle-1", plate: "KLM12", brand: "Hyundai", model: "Porter", year: null, maximumWeight: null, url: "https://storage.example.test/v.png", expiresAt: "2026-11-07T12:05:00.000Z" }] },
  }));
  await page.route("**/api/provider/drivers", async (route) => route.fulfill({ json: { items: [{ driverId: "driver-1", name: "Lucía Soto" }] } }));
  await page.route("**/api/provider/services/service-1/shared-trip", async (route) => {
    bodies.push(route.request().postDataJSON());
    await route.fulfill({ status: 201, json: { tripId: "trip-new" } });
  });
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  await page.getByRole("button", { name: publishButtonName }).click();
  const dialog = page.getByRole("dialog", { name: "Publicar viaje compartido" });
  await dialog.getByLabel("Vehículo").selectOption("vehicle-1");
  await dialog.getByLabel("Conductor").selectOption("driver-1");
  await dialog.getByRole("button", { name: "Publicar viaje" }).click();

  await expect(page.getByRole("status").filter({ hasText: "Viaje publicado." })).toBeVisible();
  expect(bodies).toEqual([{ vehicleId: "vehicle-1", driverId: "driver-1" }]);
});

test("a provider without vehicles is told to register one, with a link to the vehicles page", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail() }));
  await page.route("**/api/provider/vehicles", async (route) => route.fulfill({ json: { items: [] } }));
  await page.route("**/api/provider/drivers", async (route) => route.fulfill({ json: { items: [{ driverId: "driver-1", name: "Lucía Soto" }] } }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  await page.getByRole("button", { name: publishButtonName }).click();
  const dialog = page.getByRole("dialog", { name: "Publicar viaje compartido" });
  await expect(dialog.getByText("Aún no tienes vehículos registrados.")).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Registrar un vehículo" })).toHaveAttribute("href", "/cuenta/vehiculos");
});

test("a 409 from publishing explains in Spanish why the service cannot become a trip", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail() }));
  await page.route("**/api/provider/vehicles", async (route) => route.fulfill({
    json: { items: [{ vehicleId: "vehicle-1", plate: "KLM12", brand: "Hyundai", model: "Porter", year: null, maximumWeight: null, url: "https://storage.example.test/v.png", expiresAt: "2026-11-07T12:05:00.000Z" }] },
  }));
  await page.route("**/api/provider/drivers", async (route) => route.fulfill({ json: { items: [{ driverId: "driver-1", name: "Lucía Soto" }] } }));
  await page.route("**/api/provider/services/service-1/shared-trip", async (route) => route.fulfill({ status: 409, json: { detail: "conflict" } }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  await page.getByRole("button", { name: publishButtonName }).click();
  const dialog = page.getByRole("dialog", { name: "Publicar viaje compartido" });
  await dialog.getByLabel("Vehículo").selectOption("vehicle-1");
  await dialog.getByLabel("Conductor").selectOption("driver-1");
  await dialog.getByRole("button", { name: "Publicar viaje" }).click();

  await expect(dialog.getByRole("alert")).toHaveText("No se puede publicar este servicio como viaje compartido. Revisa que el cliente acepte compartir, que no tenga un viaje previo y que tenga fecha y ruta.");
});

test("a service already published as a shared trip links to the shared trips page instead of a publish button", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ sharedTripId: "trip-9" }) }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("Publicado como viaje compartido.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Ver mis viajes compartidos" })).toHaveAttribute("href", "/cuenta/viajes-compartidos");
  await expect(page.getByRole("button", { name: publishButtonName })).toHaveCount(0);
});

// Live service location: the driver shares the position on start and while in progress; the customer follows it on a map.
const driverPosition = { latitude: -33.4489, longitude: -70.6693, accuracy: 12.5 };
const locationRegionName = "Mapa de la ubicación del conductor";
const locationWaitingMessage = "El conductor todavía no comparte su ubicación";

// The map loads OpenStreetMap tiles; answer them with a local empty image so tests never reach the network.
async function mockMapTiles(page: Page) {
  await page.route("**/tile.openstreetmap.org/**", async (route) =>
    route.fulfill({ contentType: "image/png", body: Buffer.from(PNG_BASE64, "base64") }),
  );
}

// Grants the browser location permission and places the device at the driver position.
async function grantDriverLocation(page: Page) {
  await page.context().grantPermissions(["geolocation"]);
  await page.context().setGeolocation(driverPosition);
}

function locationResponse(overrides: Record<string, unknown> = {}) {
  return {
    latitude: -33.4489,
    longitude: -70.6693,
    accuracy: 12.5,
    updatedAt: "2026-10-20T13:20:00Z",
    ...overrides,
  };
}

function inProgressDetail(viewer: "customer" | "provider", overrides: Record<string, unknown> = {}) {
  return serviceDetail({
    status: "in_progress",
    viewerRole: viewer,
    canManage: viewer === "provider",
    viewerAssigned: viewer === "provider",
    counterpartName: viewer === "provider" ? "Ana Pérez" : "Transportes Andes",
    completedAt: null,
    payoutDeadlineAt: null,
    canClaim: false,
    canConsent: false,
    ...overrides,
  });
}

test("driver start sends the browser position with the start request", async ({ page }) => {
  const startBodies: Array<Record<string, unknown>> = [];
  let status = "confirmed";
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({ json: inProgressDetail("provider", { status, startedAt: null, viewerAssigned: true, canManage: true }) }),
  );
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) =>
    route.fulfill({ json: { drivers: [{ driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true }], vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }] } }),
  );
  await page.route("**/api/provider/services/service-1/start", async (route) => {
    startBodies.push(route.request().postDataJSON());
    status = "in_progress";
    await route.fulfill({ json: inProgressDetail("provider", { viewerAssigned: true, canManage: true }) });
  });
  await page.route("**/api/provider/services/service-1/location", async (route) => route.fulfill({ json: locationResponse() }));
  await mockMapTiles(page);
  await signInTo(page, "independent_driver");
  await page.goto("/cuenta/servicios/service-1");

  await grantDriverLocation(page);
  await page.getByRole("button", { name: "Iniciar servicio" }).click();

  await expect(page.locator(".account-service-status")).toHaveText("En curso");
  expect(startBodies).toEqual([{ latitude: driverPosition.latitude, longitude: driverPosition.longitude, accuracy: driverPosition.accuracy }]);
});

test("denied location keeps the service confirmed and explains how to enable location", async ({ page }) => {
  const startRequests: string[] = [];
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({ json: inProgressDetail("provider", { status: "confirmed", startedAt: null, viewerAssigned: true, canManage: true }) }),
  );
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) =>
    route.fulfill({ json: { drivers: [{ driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true }], vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }] } }),
  );
  await page.route("**/api/provider/services/service-1/start", async (route) => {
    startRequests.push(route.request().method());
    await route.fulfill({ json: inProgressDetail("provider") });
  });
  await signInTo(page, "independent_driver");
  await page.goto("/cuenta/servicios/service-1");

  await page.context().clearPermissions();
  await page.context().setGeolocation(null);
  await page.getByRole("button", { name: "Iniciar servicio" }).click();

  await expect(page.getByRole("alert").filter({ hasText: "No puede iniciar el servicio sin compartir tu ubicación" })).toBeVisible();
  await expect(page.locator(".account-service-status")).toHaveText("Confirmado");
  expect(startRequests).toEqual([]);
});

test("in-progress driver sends the position to the location endpoint and sees the sharing notice", async ({ page }) => {
  const locationBodies: Array<Record<string, unknown>> = [];
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: inProgressDetail("provider") }));
  await page.route("**/api/provider/services/service-1/location", async (route) => {
    if (route.request().method() === "PUT") {
      locationBodies.push(route.request().postDataJSON());
      await route.fulfill({ json: locationResponse() });
      return;
    }
    await route.fulfill({ json: locationResponse() });
  });
  await mockMapTiles(page);
  await signInTo(page, "independent_driver");
  await grantDriverLocation(page);
  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("Compartiendo tu ubicación con el cliente")).toBeVisible();
  await expect(page.getByText("La ubicación solo se comparte mientras esta página permanezca abierta.")).toBeVisible();
  await expect.poll(() => locationBodies.length).toBeGreaterThan(0);
  expect(locationBodies[0]).toEqual({ latitude: driverPosition.latitude, longitude: driverPosition.longitude, accuracy: driverPosition.accuracy });
});

test("customer follows the in-progress service on a map with the driver marker and last update time", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: inProgressDetail("customer") }));
  await page.route("**/api/customer/services/service-1/location", async (route) => route.fulfill({ json: locationResponse() }));
  await mockMapTiles(page);
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");

  const map = page.getByRole("region", { name: locationRegionName });
  await expect(map).toBeVisible();
  await expect(map.locator(".leaflet-marker-icon")).toHaveCount(1);
  await expect(map.locator(".leaflet-control-attribution")).toContainText("OpenStreetMap");
  await expect(page.getByText(/Última actualización:/)).toBeVisible();
  await expect(page.getByText(locationWaitingMessage)).toHaveCount(0);
});

test("customer sees the waiting message when the driver has not shared a position yet", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: inProgressDetail("customer") }));
  await page.route("**/api/customer/services/service-1/location", async (route) =>
    route.fulfill({ status: 404, json: { detail: "not_found" } }),
  );
  await mockMapTiles(page);
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText(locationWaitingMessage)).toBeVisible();
  await expect(page.getByRole("region", { name: locationRegionName })).toHaveCount(0);
});

test("completed service shows no map and no sharing notice", async ({ page }) => {
  const locationRequests: string[] = [];
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await page.route("**/api/customer/services/service-1/location", async (route) => {
    locationRequests.push(route.request().method());
    await route.fulfill({ status: 404, json: { detail: "not_found" } });
  });
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("region", { name: locationRegionName })).toHaveCount(0);
  await expect(page.getByText(locationWaitingMessage)).toHaveCount(0);
  expect(locationRequests).toEqual([]);
});

test("assigned driver completes with a delivery photo and sharing and the map stop", async ({ page }) => {
  let status = "in_progress";
  const completeRequests: string[] = [];
  const locationRequests: string[] = [];
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({ json: inProgressDetail("provider", { status, viewerAssigned: true, canManage: false }) }),
  );
  await page.route("**/api/provider/services/service-1/location", async (route) => {
    locationRequests.push(route.request().method());
    await route.fulfill({ json: locationResponse() });
  });
  await page.route("**/api/provider/services/service-1/complete", async (route) => {
    completeRequests.push(route.request().headers()["content-type"] ?? "");
    status = "completed";
    await route.fulfill({ json: serviceDetail({ status, viewerRole: "provider", viewerAssigned: true, counterpartName: "Ana Pérez", payoutDeadlineAt: null, canClaim: false, canConsent: false }) });
  });
  await mockMapTiles(page);
  await signInTo(page, "independent_driver");
  await grantDriverLocation(page);
  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("Compartiendo tu ubicación con el cliente")).toBeVisible();
  await page.getByLabel("Foto de entrega").setInputFiles({ name: "entrega.png", mimeType: "image/png", buffer: Buffer.from(PNG_BASE64, "base64") });
  await page.getByRole("button", { name: "Finalizar servicio" }).click();

  await expect(page.locator(".account-service-status")).toHaveText("Finalizado");
  await expect(page.getByText("Compartiendo tu ubicación con el cliente")).toHaveCount(0);
  await expect(page.getByRole("region", { name: locationRegionName })).toHaveCount(0);
  expect(completeRequests).toHaveLength(1);
  expect(completeRequests[0]).toContain("multipart/form-data");
  const locationCountAtCompletion = locationRequests.length;
  await page.waitForTimeout(200);
  expect(locationRequests).toHaveLength(locationCountAtCompletion);
});

// Replaces navigator.geolocation with a controllable watcher so tests can emit positions and watch errors on demand.
async function installFakeDriverWatch(page: Page) {
  await page.addInitScript(() => {
    const watchers = new Map<number, { success: (position: unknown) => void; error: (error: unknown) => void }>();
    const position = (timestamp: number) => ({ coords: { latitude: -33.4489, longitude: -70.6693, accuracy: 12.5 }, timestamp });
    let nextId = 1;
    const fake = {
      watchPosition(success: (position: unknown) => void, error: (error: unknown) => void) {
        const id = nextId++;
        watchers.set(id, { success, error });
        return id;
      },
      clearWatch(id: number) {
        watchers.delete(id);
      },
      getCurrentPosition(success: (position: unknown) => void) {
        success(position(Date.now()));
      },
    };
    Object.defineProperty(navigator, "geolocation", { configurable: true, get: () => fake });
    Object.defineProperty(window, "emitDriverPosition", {
      value: (timestamp: number) => watchers.forEach((watcher) => watcher.success(position(timestamp))),
    });
    Object.defineProperty(window, "emitDriverWatchError", {
      value: (code: number) => watchers.forEach((watcher) => watcher.error({ code, message: "fake" })),
    });
  });
}

async function emitDriverPosition(page: Page, timestamp: number) {
  await page.evaluate((ts) => (window as unknown as { emitDriverPosition: (t: number) => void }).emitDriverPosition(ts), timestamp);
}

async function emitDriverWatchError(page: Page, code: number) {
  await page.evaluate((c) => (window as unknown as { emitDriverWatchError: (c: number) => void }).emitDriverWatchError(c), code);
}

async function openInProgressDriverWithFakeWatch(page: Page, locationRequests: string[], failingAttempts = 0) {
  await page.clock.install({ time: new Date("2026-11-07T12:00:00Z") });
  await installFakeDriverWatch(page);
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: inProgressDetail("provider") }));
  await page.route("**/api/provider/services/service-1/location", async (route) => {
    locationRequests.push(route.request().method());
    if (locationRequests.length <= failingAttempts) {
      await route.fulfill({ status: 500, json: { detail: "temporary failure" } });
      return;
    }
    await route.fulfill({ json: locationResponse() });
  });
  await mockMapTiles(page);
  await signInTo(page, "independent_driver");
  await page.goto("/cuenta/servicios/service-1");
  // The fake watcher only has listeners once the sharing component has mounted.
  await expect(page.getByText("Compartiendo tu ubicación con el cliente")).toBeVisible();
}

test("after a watch error the driver stops sending and keeps the warning until a fresh position arrives", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests);
  const warning = page.getByRole("alert").filter({ hasText: "Tu ubicación no se está compartiendo con el cliente" });

  await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  await expect.poll(() => locationRequests.length).toBe(1);

  await emitDriverWatchError(page, 2);
  await expect(warning).toBeVisible();
  await page.clock.runFor(30000);
  await page.waitForTimeout(200);
  expect(locationRequests).toHaveLength(1);
  await expect(warning).toBeVisible();

  await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  await expect.poll(() => locationRequests.length).toBeGreaterThan(1);
  await expect(warning).toHaveCount(0);
});

test("a position older than the freshness limit is never sent as current", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests);

  await emitDriverPosition(page, (await page.evaluate(() => Date.now())) - 60000);
  await page.clock.runFor(15000);
  await page.waitForTimeout(200);
  expect(locationRequests).toHaveLength(0);

  await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  await expect.poll(() => locationRequests.length).toBe(1);
});

test("a position whose send failed is retried on the next tick while it is still fresh", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests, 1);

  await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  await expect.poll(() => locationRequests.length).toBe(1);
  await expect(page.getByRole("alert").filter({ hasText: "No pudimos compartir tu ubicación" })).toBeVisible();

  await page.clock.runFor(15000);
  await expect.poll(() => locationRequests.length).toBe(2);
  await expect(page.getByRole("alert").filter({ hasText: "No pudimos compartir tu ubicación" })).toHaveCount(0);
});

test("after a failed send, watch events do not resend; only the 15 second tick retries", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests, 1);

  await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  await expect.poll(() => locationRequests.length).toBe(1);

  for (let step = 0; step < 2; step += 1) {
    await page.clock.runFor(5000);
    await emitDriverPosition(page, await page.evaluate(() => Date.now()));
  }
  await page.waitForTimeout(200);
  expect(locationRequests).toHaveLength(1);

  await page.clock.runFor(5000);
  await expect.poll(() => locationRequests.length).toBe(2);
});

test("a position whose send failed is not retried once it is stale", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests, 1);

  await emitDriverPosition(page, (await page.evaluate(() => Date.now())) - 25000);
  await expect.poll(() => locationRequests.length).toBe(1);

  await page.clock.runFor(15000);
  await page.waitForTimeout(200);
  expect(locationRequests).toHaveLength(1);
});

test("normal sharing keeps sending about every 15 seconds while the position is fresh", async ({ page }) => {
  const locationRequests: string[] = [];
  await openInProgressDriverWithFakeWatch(page, locationRequests);

  for (let step = 0; step < 9; step += 1) {
    await emitDriverPosition(page, await page.evaluate(() => Date.now()));
    await page.clock.runFor(5000);
  }
  await expect.poll(() => locationRequests.length).toBeGreaterThanOrEqual(3);
  await page.waitForTimeout(200);
  expect(locationRequests.length).toBeLessThanOrEqual(4);
});

test("unverified drivers are left out of the assignment choices with a note", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) =>
    route.fulfill({
      json: serviceDetail({
        status: "confirmed",
        viewerRole: "provider",
        canManage: true,
        assignments: [],
        assignmentCount: 0,
        completedAt: null,
        payoutDeadlineAt: null,
        canClaim: false,
        canConsent: false,
      }),
    }),
  );
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) =>
    route.fulfill({
      json: {
        drivers: [
          { driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true, verified: true },
          { driverId: "driver-2", firstName: "Mario", lastName: "Rojas", isOwner: false, verified: false },
        ],
        vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }],
      },
    }),
  );
  await signInTo(page, "company_owner");

  await page.goto("/cuenta/servicios/service-1");

  await expect(page.getByText("1 conductor no aparece porque sus certificados no están verificados.")).toBeVisible();
  const driverSelect = page.locator(".account-service-assignment-row").first().getByLabel("Conductor");
  await expect(driverSelect.locator("option")).toHaveText(["Selecciona un conductor", "Lucía Soto (tú)"]);
});

test("an unverified driver is shown but cannot be chosen for a shared trip", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail() }));
  await page.route("**/api/provider/vehicles", async (route) => route.fulfill({
    json: { items: [{ vehicleId: "vehicle-1", plate: "KLM12", brand: "Hyundai", model: "Porter", year: null, maximumWeight: null, url: "https://storage.example.test/v.png", expiresAt: "2026-11-07T12:05:00.000Z" }] },
  }));
  await page.route("**/api/provider/drivers", async (route) => route.fulfill({
    json: { items: [{ driverId: "driver-1", name: "Lucía Soto", verified: true }, { driverId: "driver-2", name: "Mario Rojas", verified: false }] },
  }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  await page.getByRole("button", { name: publishButtonName }).click();
  const dialog = page.getByRole("dialog", { name: "Publicar viaje compartido" });
  await expect(dialog.getByRole("option", { name: "Mario Rojas (sin verificar)" })).toHaveAttribute("disabled", "");
  await expect(dialog.getByRole("option", { name: "Lucía Soto" })).not.toHaveAttribute("disabled", "");
});

for (const [viewer, simulated] of [["customer", true], ["provider", true], ["customer", false]] as const) {
  test(`${viewer} cancellation confirms refund policy and renders the persisted ${simulated ? "simulated" : "Mercado Pago"} result`, async ({ page }) => {
    let cancelled = false;
    let posts = 0;
    const refund = simulated ? (viewer === "customer" ? 40500.09 : 45000.1) : 9001;
    const retained = simulated ? (viewer === "customer" ? 4500.01 : 0) : 1000;
    const initial = serviceDetail({ status: "confirmed", startedAt: null, completedAt: null, amount: 45000.1,
      viewerRole: viewer, canManage: viewer === "provider", canCancel: true, canClaim: false, canConsent: false });
    const result = { ...initial, status: "cancelled", canCancel: false, cancellation: {
      cancelledAt: "2026-11-16T12:00:00Z", cancelledBy: viewer, refundedAmount: refund,
      retainedAmount: retained, currency: "CLP", simulated,
    } };
    await mockServiceDetail(page, viewer, async (route) => route.fulfill({ json: cancelled ? result : initial }));
    await page.route("**/api/provider/services/service-1/assignment-options", async (route) => route.fulfill({ json: { drivers: [], vehicles: [] } }));
    await page.route(`**/api/${viewer}/services/service-1/cancel`, async (route) => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().postData()).toBeNull();
      posts += 1; cancelled = true;
      await route.fulfill({ json: result });
    });
    await signInTo(page, viewer === "customer" ? "client" : "independent_driver");
    await page.goto("/cuenta/servicios/service-1");
    await page.getByRole("button", { name: "Cancelar servicio", exact: true }).click();
    const confirmation = page.getByRole("region", { name: "Confirmar cancelación" });
    await expect(confirmation).toContainText(viewer === "customer" ? "90 %" : "100 %");
    await expect(confirmation).toContainText(viewer === "customer" ? "10 %" : "sin retención");
    await expect(confirmation).toContainText("El viaje compartido y los servicios de otros clientes no se cancelan");
    expect(posts).toBe(0);
    await confirmation.getByRole("button", { name: "Confirmar cancelación", exact: true }).click();
    await expect(page.locator(".account-service-status")).toHaveText("Cancelado");
    const summary = page.getByRole("region", { name: "Cancelación del servicio" });
    await expect(summary).toContainText(simulated ? (viewer === "customer" ? "40.500,09" : "45.000,1") : "9.001");
    if (simulated) await expect(summary).toContainText("simulado");
    else await expect(summary).not.toContainText("simulado");
    await expect(page.getByRole("button", { name: "Publicar como viaje compartido" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Iniciar servicio" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Cancelar servicio", exact: true })).toHaveCount(0);
    expect(posts).toBe(1);
  });
}

test("cancellation failure stays actionable and never presents a refund as successful", async ({ page }) => {
  const initial = serviceDetail({ status: "confirmed", startedAt: null, completedAt: null, canCancel: true });
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: initial }));
  await page.route("**/api/customer/services/service-1/cancel", async (route) => route.fulfill({ status: 503, json: { detail: "Unavailable" } }));
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");
  await page.getByRole("button", { name: "Cancelar servicio", exact: true }).click();
  await page.getByRole("button", { name: "Confirmar cancelación", exact: true }).click();
  await expect(page.locator(".account-service-form-error[role=alert]")).toContainText("No pudimos procesar el reembolso");
  await expect(page.getByRole("button", { name: "Confirmar cancelación", exact: true })).toBeEnabled();
  await expect(page.getByRole("region", { name: "Cancelación del servicio" })).toHaveCount(0);
});

for (const overrides of [{ status: "in_progress", canCancel: true }, { status: "confirmed", canCancel: false }]) {
  test(`cancellation unavailable for ${JSON.stringify(overrides)}`, async ({ page }) => {
    await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail(overrides) }));
    await signInTo(page, "client");
    await page.goto("/cuenta/servicios/service-1");
    await expect(page.getByRole("heading", { name: "Mudanzas", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Cancelar servicio", exact: true })).toHaveCount(0);
  });
}

for (const state of [
  { status: "completed", startedAt: "2026-11-16T10:00:00Z" },
  { status: "in_progress", startedAt: "2026-11-16T10:00:00Z" },
  { status: "confirmed", startedAt: "2026-11-16T10:00:00Z" },
]) {
  test(`publication requires an unstarted confirmed service: ${state.status}`, async ({ page }) => {
    await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail(state) }));
    await signInTo(page, "company_owner");
    await page.goto("/cuenta/servicios/service-1");
    await expect(page.getByRole("heading", { name: "Mudanzas", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: publishButtonName })).toHaveCount(0);
  });
}

test("cancelled service keeps access to its surviving shared trip without publication", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: providerShareableDetail({ status: "cancelled", sharedTripId: "trip-9" }) }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("link", { name: "Ver mis viajes compartidos" })).toBeVisible();
  await expect(page.getByRole("button", { name: publishButtonName })).toHaveCount(0);
});

test("print without an open receipt keeps the service detail visible; with a receipt open only the receipt prints", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await mockDocuments(page, "customer", [boletaDocument]);
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();

  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".account-service-detail")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();

  await page.emulateMedia({ media: "screen" });
  await page.getByRole("button", { name: "Ver", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Boleta" })).toBeVisible();

  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("dialog", { name: "Boleta" })).toBeVisible();
  await expect(page.locator(".account-service-detail")).toBeHidden();
  await expect(page.locator(".document-receipt-actions")).toBeHidden();
});

test("provider detail shows a back-to-panel link above the back-to-services link", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: serviceDetail({ viewerRole: "provider", canManage: false }) }));
  await signInTo(page, "independent_driver");

  await page.goto("/cuenta/servicios/service-1");
  const panel = page.locator("main").getByRole("link", { name: "Volver al panel" });
  await expect(panel).toHaveAttribute("href", "/panel");
  const services = page.locator("main .account-service-back");
  await expect(services).toHaveAttribute("href", "/cuenta/servicios");
  const panelBox = await panel.boundingBox();
  const servicesBox = await services.boundingBox();
  expect(panelBox!.y).toBeLessThan(servicesBox!.y);
});

test("customer detail has no link back to the provider panel", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await signInTo(page, "client");

  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.locator("main .account-service-back")).toBeVisible();
  await expect(page.locator("main").getByRole("link", { name: "Volver al panel" })).toHaveCount(0);
});

for (const side of ["customer", "provider"] as const) {
  test(`${side} signs the carta de porte and can open the printable page`, async ({ page }) => {
    const person = { name: "Ana Pérez", rut: "12345678-5", address: "Calle Origen 1" };
    const content = {
      customer: person, carrier: { name: "Transportes Demo", rut: null, address: null },
      consignee: { ...person, address: "Calle Destino 2" }, description: "Tres cajas", weightKg: "25.50",
      packageCount: null, origin: "Calle Origen 1", destination: "Calle Destino 2", deliveryAt: "2026-11-30T15:00:00Z",
      issuedAt: "2026-11-29T15:00:00Z", issuePlace: "Calle Origen 1", freightPrice: "45000",
      payer: "Pagado por el cargador a través de Amira", assignments: [{ driver: "Luis Pérez", plate: "ABCD12" }],
    };
    const existingRole = side === "customer" ? "provider" : "customer";
    let signatures = [{ role: existingRole, userId: "previous", name: "Firma previa", signedAt: "2026-11-30T13:00:00Z" }];
    const posts: unknown[] = [];
    await mockServiceDetail(page, side, async (route) => route.fulfill({ json: serviceDetail({
      viewerRole: side, status: "confirmed", canManage: side === "provider", canClaim: false, canConsent: false,
    }) }));
    await page.route(`**/api/${side}/services/service-1/waybill`, async (route) => {
      if (route.request().method() === "POST") {
        posts.push(route.request().postDataJSON());
        signatures = [...signatures, { role: side, userId: "new", name: "Firma nueva", signedAt: "2026-11-30T14:00:00Z" }];
      }
      await route.fulfill({ json: { number: "CP-service-1", content, signatures, canSign: signatures.length === 1, revision: "draft" } });
    });
    await signInTo(page, side === "provider" ? "company_owner" : "client");
    await page.goto("/cuenta/servicios/service-1");
    const panel = page.getByRole("region", { name: "Carta de porte" });
    await expect(panel.getByRole("button", { name: "Firmar", exact: true })).toBeDisabled();
    await panel.getByRole("checkbox", { name: "Firmo la carta de porte" }).check();
    await panel.getByRole("button", { name: "Firmar", exact: true }).click();
    await expect(panel.getByText("Firma nueva")).toBeVisible();
    expect(posts).toEqual([{ confirm: true, revision: "draft" }]);
    await panel.getByRole("link", { name: "Ver carta imprimible" }).click();
    await expect(page.getByRole("heading", { name: "Carta de porte" })).toBeVisible();
    await expect(page.getByText("El conductor debe portar esta carta durante el traslado.")).toBeVisible();
    await expect(page.getByText("No informado", { exact: true }).first()).toBeVisible();
    await expect(page.getByText("Firma previa")).toBeVisible();
    await expect(page.getByText("Firma nueva")).toBeVisible();
    await page.evaluate(() => { window.print = () => { document.body.dataset.printCalled = "yes"; }; });
    await page.getByRole("button", { name: "Imprimir" }).click();
    await expect(page.locator("body")).toHaveAttribute("data-print-called", "yes");
  });
}

const MISSING_DOCUMENT = "Falta la guía de despacho o factura de la mercadería.";

test("customer uploads, views and replaces the guía de despacho of a merchandise service", async ({ page }) => {
  let uploadedAt: string | null = null;
  const uploads: Array<{ contentType: string | undefined; body: string }> = [];
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail({
    status: "confirmed", serviceTypeName: "Transporte de mercadería", canClaim: false, canConsent: false, startedAt: null, completedAt: null,
    payoutDeadlineAt: null, merchandiseDocumentRequired: true, merchandiseDocumentUploadedAt: uploadedAt,
  }) }));
  await page.route("**/api/customer/services/service-1/merchandise-document", async (route) => {
    if (route.request().method() === "POST") {
      uploads.push({ contentType: await route.request().headerValue("content-type") ?? undefined, body: route.request().postData() ?? "" });
      uploadedAt = "2026-11-30T15:00:00Z";
      await route.fulfill({ json: { uploadedAt } });
      return;
    }
    await route.fulfill({ json: { url: "https://storage.example.test/merchandise-documents/guia.pdf", kind: "pdf", expiresAt: inHours(1) } });
  });
  await page.context().route("https://storage.example.test/**", async (route) => route.fulfill({ contentType: "text/plain", body: "documento" }));
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");

  const panel = page.getByRole("region", { name: "Guía de despacho o factura" });
  await expect(panel.getByText("La emite el dueño de la mercadería. El conductor debe llevarla durante el traslado.")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Ver documento" })).toHaveCount(0);

  await panel.getByLabel("Archivo de la guía de despacho o factura").setInputFiles({ name: "guia.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7 guia") });
  await expect(panel.getByRole("button", { name: "Reemplazar documento" })).toBeVisible();
  expect(uploads).toHaveLength(1);
  expect(uploads[0].contentType).toContain("multipart/form-data");
  expect(uploads[0].body).toContain('name="document"; filename="guia.pdf"');

  await panel.getByRole("button", { name: "Ver documento" }).click();
  const documentUrl = "https://storage.example.test/merchandise-documents/guia.pdf";
  await expect(panel.locator('iframe[title="Vista previa de la guía o factura"]')).toHaveAttribute("src", documentUrl);
  await expect(panel.getByRole("link", { name: "Abrir en otra pestaña" })).toHaveAttribute("href", documentUrl);

  await panel.getByLabel("Archivo de la guía de despacho o factura").setInputFiles({ name: "malo.txt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await expect(panel.getByRole("alert")).toHaveText("El documento debe ser un PDF, JPEG, PNG o WebP.");
  expect(uploads).toHaveLength(1);
});

test("the guía section is hidden for services that are not merchandise and upload closes once started", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: serviceDetail() }));
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");
  await expect(page.getByRole("heading", { level: 1, name: "Mudanzas" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Carta de porte" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Guía de despacho o factura" })).toHaveCount(0);
});

test("customer cannot replace the guía once the service is in progress", async ({ page }) => {
  await mockServiceDetail(page, "customer", async (route) => route.fulfill({ json: inProgressDetail("customer", {
    serviceTypeName: "Transporte de mercadería", merchandiseDocumentRequired: true, merchandiseDocumentUploadedAt: "2026-11-30T15:00:00Z",
  }) }));
  await signInTo(page, "client");
  await page.goto("/cuenta/servicios/service-1");
  const panel = page.getByRole("region", { name: "Guía de despacho o factura" });
  await expect(panel.getByRole("button", { name: "Ver documento" })).toBeVisible();
  await expect(panel.getByRole("button", { name: "Reemplazar documento" })).toHaveCount(0);
});

test("provider sees the missing guía and the start action surfaces the backend 409", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: serviceDetail({
    status: "confirmed", viewerRole: "provider", canManage: true, viewerAssigned: true, completedAt: null, payoutDeadlineAt: null,
    canClaim: false, canConsent: false, serviceTypeName: "Transporte de mercadería", merchandiseDocumentRequired: true,
    merchandiseDocumentUploadedAt: null,
  }) }));
  await page.route("**/api/provider/services/service-1/assignment-options", async (route) =>
    route.fulfill({ json: { drivers: [{ driverId: "driver-1", firstName: "Lucía", lastName: "Soto", isOwner: true }], vehicles: [{ vehicleId: "vehicle-1", vehicleLabel: "Furgón 3,5 t", plate: "KLM12" }] } }));
  await page.route("**/api/provider/services/service-1/start", async (route) => route.fulfill({ status: 409, json: { detail: MISSING_DOCUMENT } }));
  await signInTo(page, "independent_driver");
  await page.goto("/cuenta/servicios/service-1");

  const panel = page.getByRole("region", { name: "Guía de despacho o factura" });
  await expect(panel.getByText("Falta la guía o factura del cliente.")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Subir documento" })).toHaveCount(0);
  await grantDriverLocation(page);
  await page.getByRole("button", { name: "Iniciar servicio" }).click();
  await expect(page.getByRole("alert").filter({ hasText: MISSING_DOCUMENT })).toBeVisible();
});

test("provider views the customer's guía inline when it exists", async ({ page }) => {
  await mockServiceDetail(page, "provider", async (route) => route.fulfill({ json: serviceDetail({
    status: "confirmed", viewerRole: "provider", canManage: false, completedAt: null, payoutDeadlineAt: null, canClaim: false, canConsent: false,
    serviceTypeName: "Transporte de mercadería", merchandiseDocumentRequired: true, merchandiseDocumentUploadedAt: "2026-11-30T15:00:00Z",
  }) }));
  const documentUrl = "https://storage.example.test/merchandise-documents/factura.png";
  await page.route("**/api/provider/services/service-1/merchandise-document", (route) =>
    route.fulfill({ json: { url: documentUrl, kind: "image", expiresAt: inHours(1) } }));
  await page.context().route(documentUrl, (route) =>
    route.fulfill({ contentType: "image/png", body: Buffer.from(PNG_BASE64, "base64") }));
  await signInTo(page, "company_owner");
  await page.goto("/cuenta/servicios/service-1");

  const panel = page.getByRole("region", { name: "Guía de despacho o factura" });
  await panel.getByRole("button", { name: "Ver guía o factura" }).click();
  await expect(panel.getByRole("img", { name: "Vista previa de la guía o factura" })).toBeVisible();
  await expect(panel.getByRole("link", { name: "Abrir en otra pestaña" })).toHaveAttribute("href", documentUrl);
});

test.describe("printable carta de porte signatures and verification", () => {
  const person = { name: "Ana Pérez", rut: "12345678-5", address: "Calle Origen 1" };
  const content = {
    customer: person, carrier: { name: "Transportes Demo", rut: null, address: null },
    consignee: { ...person, address: "Calle Destino 2" }, description: "Tres cajas", weightKg: "25.50",
    packageCount: 3, origin: "Calle Origen 1", destination: "Calle Destino 2", deliveryAt: "2026-11-30T15:00:00Z",
    issuedAt: "2026-11-29T15:00:00Z", issuePlace: "Calle Origen 1", freightPrice: "45000",
    payer: "Pagado por el cargador a través de Amira", assignments: [{ driver: "Luis Pérez", plate: "ABCD12" }],
  };
  const hash = "0123abcdef45" + "0".repeat(52);

  test("shows the Firmas block, verification code and QR once the carta is frozen", async ({ page }) => {
    await page.route("**/api/customer/services/service-1/waybill", (route) => route.fulfill({ json: {
      number: "CP-service-1", content, canSign: true, revision: "draft",
      signatures: [{ role: "customer", userId: "u1", name: "Ana Pérez", rut: "12345678-5", signedAt: "2026-11-30T13:00:00Z" }],
      verificationHash: hash, verificationCode: "0123-ABCD-EF45", verificationToken: "tok_abc-123",
    } }));
    await signInTo(page, "client");
    await page.goto("/cuenta/servicios/service-1/carta-de-porte?as=customer");
    const firmas = page.getByRole("region", { name: "Firmas" });
    const customer = firmas.getByTestId("signature-customer");
    await expect(customer.getByText("Ana Pérez", { exact: true })).toBeVisible();
    await expect(customer.getByText("RUT: 12345678-5")).toBeVisible();
    await expect(customer.getByText("Firmado electrónicamente en Amira (firma electrónica simple, Ley 19.799)")).toBeVisible();
    await expect(firmas.getByTestId("signature-provider").getByText("Pendiente de firma")).toBeVisible();
    await expect(page.getByText("Código de verificación: 0123-ABCD-EF45")).toBeVisible();
    await expect(page.getByRole("img", { name: "Código QR de verificación" })).toBeVisible();
    await expect(page.getByText("Escanea para verificar esta carta")).toBeVisible();
  });

  test("shows no code and no QR before the first signature", async ({ page }) => {
    await page.route("**/api/customer/services/service-1/waybill", (route) => route.fulfill({ json: {
      number: "CP-service-1", content, canSign: true, revision: "draft", signatures: [],
      verificationHash: null, verificationCode: null, verificationToken: null,
    } }));
    await signInTo(page, "client");
    await page.goto("/cuenta/servicios/service-1/carta-de-porte?as=customer");
    await expect(page.getByRole("region", { name: "Firmas" }).getByText("Pendiente de firma")).toHaveCount(2);
    await expect(page.getByText("Código de verificación")).toHaveCount(0);
    await expect(page.getByRole("img", { name: "Código QR de verificación" })).toHaveCount(0);
    await expect(page.getByText("Escanea para verificar esta carta")).toHaveCount(0);
  });
});

for (const side of ["customer", "provider"] as const) {
  test(`${side} sees the towed vehicle and no carta de porte for a tow service`, async ({ page }) => {
    const waybillCalls: string[] = [];
    await page.route(`**/api/${side}/services/service-1/waybill`, async (route) => {
      waybillCalls.push(route.request().method());
      await route.fulfill({ status: 404, json: { detail: "Este servicio no requiere carta de porte." } });
    });
    await mockServiceDetail(page, side, async (route) => route.fulfill({ json: serviceDetail({
      viewerRole: side, status: "confirmed", serviceTypeName: "Servicios de grúa", canManage: side === "provider", canClaim: false, canConsent: false,
      waybillRequired: false, towedVehicle: { make: "Toyota", model: "Yaris", plate: "ABCD12" },
    }) }));
    await signInTo(page, side === "provider" ? "company_owner" : "client");
    await page.goto("/cuenta/servicios/service-1");

    await expect(page.getByRole("heading", { level: 1, name: "Servicios de grúa" })).toBeVisible();
    await expect(page.locator(".account-service-detail-facts")).toContainText("Toyota Yaris · ABCD12");
    await expect(page.getByRole("heading", { name: "Carta de porte" })).toHaveCount(0);
    expect(waybillCalls).toEqual([]);
  });
}
