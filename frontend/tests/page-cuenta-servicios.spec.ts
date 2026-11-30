import { expect, test, type Page, type Route } from "@playwright/test";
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

type CustomerRating = { rating: number; comment: string | null; createdAt: string };

// The list item carries the schedule and route, and the rating only as a flag for the chip. The rating itself is read on the detail page.
function customerService(overrides: Record<string, unknown> = {}) {
  return {
    serviceId: "service-1",
    providerProfileId: "provider-profile-1",
    providerName: "Transportes Andes",
    serviceTypeName: "Mudanzas",
    status: "completed",
    completedAt: "2026-10-10T00:00:00Z",
    scheduledAt: "2026-10-20T13:00:00Z",
    origin: "Santiago",
    destination: "Valparaíso",
    rating: null as CustomerRating | null,
    ...overrides,
  };
}

function customerPage(items: unknown[], total = items.length, offset = 0) {
  return { items, total, limit: 20, offset };
}

function providerService(overrides: Record<string, unknown> = {}) {
  return {
    serviceId: "service-provider-1",
    status: "confirmed",
    serviceTypeName: "Mudanzas",
    serviceAt: "2026-10-20T13:00:00Z",
    amount: 45000,
    currency: "CLP",
    originCommune: "Santiago",
    destinationCommune: "Valparaíso",
    isExclusive: false,
    counterpartName: "Ana Pérez",
    assignmentCount: 1,
    ...overrides,
  };
}

// Only the auth calls the login and MFA steps need. Mirrors the sign-in flow used in page-solicitudes.spec.ts.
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

// Signs in through the real login form and lands on /cuenta/servicios with the given account role.
async function signInTo(page: Page, role: string) {
  await mockSmsVerifiedAuth(page);
  await page.route("**/api/account/me", async (route) => route.fulfill({ json: { user_id: "account-test-1", role, profile_id: null } }));
  await page.goto("/login?next=%2Fcuenta%2Fservicios");
  await page.locator("#auth-email").fill("persona@example.test");
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.locator("form.auth-form button[type=submit]").click();
  await page.locator("#auth-code").fill("246810");
  await page.locator("form.auth-form button[type=submit]").click();
  await expect(page).toHaveURL(/\/cuenta\/servicios$/);
}

// Answers GET /api/customer/services with the handler and records every query string it receives.
async function mockCustomerServices(page: Page, respond: (url: URL, route: Route) => Promise<void>) {
  const queries: URLSearchParams[] = [];
  await page.route("**/api/customer/services?*", async (route) => {
    const url = new URL(route.request().url());
    queries.push(url.searchParams);
    await respond(url, route);
  });
  return queries;
}

// Answers GET /api/provider/services with the handler and records every query string it receives.
async function mockProviderServices(page: Page, respond: (url: URL, route: Route) => Promise<void>) {
  const queries: URLSearchParams[] = [];
  await page.route("**/api/provider/services?*", async (route) => {
    const url = new URL(route.request().url());
    queries.push(url.searchParams);
    await respond(url, route);
  });
  return queries;
}

test("signed-out visitor sees a sign-in prompt and no service list is requested", async ({ page }) => {
  const queries = await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([]) }));

  await page.goto("/cuenta/servicios");

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "No pudimos verificar tu sesión" })).toBeVisible();
  await expect(alert.getByRole("link", { name: "Iniciar sesión" })).toHaveAttribute("href", "/login?next=%2Fcuenta%2Fservicios");
  expect(queries).toHaveLength(0);
});

test("a failed role lookup shows a retryable error and never the customer list", async ({ page }) => {
  let roleFails = false;
  let roleAttempts = 0;
  await mockSmsVerifiedAuth(page);
  await page.route("**/api/account/me", async (route) => {
    if (!roleFails) {
      await route.fulfill({ json: { user_id: "account-test-1", role: "client", profile_id: null } });
      return;
    }
    roleAttempts += 1;
    await route.fulfill({ status: 500, json: { detail: "Internal error" } });
  });
  const queries = await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService()]) }));
  await page.goto("/login?next=%2Fcuenta%2Fservicios");
  await page.locator("#auth-email").fill("persona@example.test");
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.locator("form.auth-form button[type=submit]").click();
  await page.locator("#auth-code").fill("246810");
  await page.locator("form.auth-form button[type=submit]").click();
  await expect(page).toHaveURL(/\/cuenta\/servicios$/);
  // The healthy first load requests the list after the URL changes. Wait for it to render so its request is not counted below.
  await expect(page.locator(".customer-service-row")).toHaveCount(1);

  roleFails = true;
  queries.length = 0;
  await page.reload();

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "No pudimos cargar tus servicios" })).toBeVisible();
  await expect(page.locator(".customer-service-list")).toHaveCount(0);
  expect(queries).toHaveLength(0);

  const attemptsBeforeRetry = roleAttempts;
  await alert.getByRole("button", { name: "Reintentar" }).click();
  await expect.poll(() => roleAttempts).toBeGreaterThan(attemptsBeforeRetry);
});

test("intro asks the customer to review services and open a completed one to rate it", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService()], 1) }));
  await signInTo(page, "client");

  await expect(page.locator(".customer-services-intro")).toHaveText("Revisa tus servicios. Entra a un servicio completado para valorarlo.");
});

test("customer sees each service with type, provider, date, time and origin to destination", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService()], 1) }));
  await signInTo(page, "client");

  const row = page.locator(".customer-service-card");
  await expect(row).toHaveAccessibleName("Mudanzas, 20-10-2026 · 10:00");
  await expect(row).toHaveAttribute("href", "/cuenta/servicios/service-1");
  await expect(row.getByRole("heading", { name: "Mudanzas" })).toBeVisible();
  await expect(row.getByText("Transportes Andes", { exact: false })).toBeVisible();
  await expect(row.getByText("20-10-2026 · 10:00", { exact: true })).toBeVisible();
  await expect(row.getByText("Santiago → Valparaíso", { exact: true })).toBeVisible();
  await expect(row.locator(".account-service-status")).toHaveText("Finalizado");
});

test("every row shows its service status badge, and the rating chip only for completed services", async ({ page }) => {
  const confirmed = customerService({ serviceId: "service-2", serviceTypeName: "Fletes", status: "confirmed", completedAt: null });
  const cancelled = customerService({ serviceId: "service-3", serviceTypeName: "Bodegaje", status: "cancelled", completedAt: null });
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService(), confirmed, cancelled], 3) }));
  await signInTo(page, "client");

  await expect(page.getByRole("link", { name: "Mudanzas, 20-10-2026 · 10:00" }).locator(".account-service-status")).toHaveText("Finalizado");
  await expect(page.getByRole("link", { name: "Mudanzas, 20-10-2026 · 10:00" }).locator(".customer-service-chip")).toHaveText("Pendiente de valorar");
  await expect(page.getByRole("link", { name: "Fletes, 20-10-2026 · 10:00" }).locator(".account-service-status")).toHaveText("Confirmado");
  await expect(page.getByRole("link", { name: "Fletes, 20-10-2026 · 10:00" }).locator(".customer-service-chip")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Bodegaje, 20-10-2026 · 10:00" }).locator(".account-service-status")).toHaveText("Cancelado");
  await expect(page.getByRole("link", { name: "Bodegaje, 20-10-2026 · 10:00" }).locator(".customer-service-chip")).toHaveCount(0);
});

test("service without a date or addresses shows the placeholders", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) =>
    route.fulfill({ json: customerPage([customerService({ scheduledAt: null, origin: null, destination: null })], 1) }),
  );
  await signInTo(page, "client");

  const row = page.locator(".customer-service-card");
  await expect(row).toHaveAccessibleName("Mudanzas, Fecha por confirmar");
  await expect(row.getByText("Fecha por confirmar", { exact: true })).toBeVisible();
  await expect(row.getByText("Sin dirección → Sin dirección", { exact: true })).toBeVisible();
});

test("a disputed service with a completion date shows no rating chip, matching the detail which offers no rating", async ({ page }) => {
  const disputed = customerService({ serviceId: "service-disputed", serviceTypeName: "Fletes", status: "disputed", completedAt: "2026-10-10T00:00:00Z" });
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([disputed], 1) }));
  await signInTo(page, "client");

  const row = page.getByRole("link", { name: "Fletes, 20-10-2026 · 10:00" });
  await expect(row.locator(".account-service-status")).toHaveText("En reclamo");
  await expect(row.locator(".customer-service-chip")).toHaveCount(0);
});

test("list shows no rating form or stars, and marks completed services as pending or rated", async ({ page }) => {
  const rated = customerService({ serviceId: "service-2", serviceTypeName: "Fletes", rating: { rating: 4, comment: "Muy bien.", createdAt: "2026-10-12T12:00:00Z" } });
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService(), rated], 2) }));
  await signInTo(page, "client");

  const pending = page.getByRole("link", { name: "Mudanzas, 20-10-2026 · 10:00" });
  await expect(pending.locator(".customer-service-chip", { hasText: "Pendiente de valorar" })).toBeVisible();
  const valued = page.getByRole("link", { name: "Fletes, 20-10-2026 · 10:00" });
  await expect(valued.locator(".customer-service-chip", { hasText: "Valorado" })).toBeVisible();

  await expect(page.locator(".customer-rating-form")).toHaveCount(0);
  await expect(page.getByRole("img", { name: /Valoración:/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Enviar valoración" })).toHaveCount(0);
});

test("clicking a service row opens that service's detail page", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([customerService()], 1) }));
  await signInTo(page, "client");

  await page.locator(".customer-service-card").click();
  await expect(page).toHaveURL(/\/cuenta\/servicios\/service-1$/);
});

test("empty customer list shows the no-services state with a search link", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) => route.fulfill({ json: customerPage([]) }));
  await signInTo(page, "client");

  const empty = page.locator(".customer-services-wrap .marketplace-empty");
  await expect(empty.getByRole("heading", { name: "Aún no tienes servicios" })).toBeVisible();
  await expect(empty.getByRole("link", { name: "Buscar servicios" })).toHaveAttribute("href", "/servicios");
});

test("a failed list request shows a retryable error that recovers the list", async ({ page }) => {
  let attempts = 0;
  await mockCustomerServices(page, async (_url, route) => {
    attempts += 1;
    if (attempts === 1) await route.fulfill({ status: 500, json: { detail: "Internal error" } });
    else await route.fulfill({ json: customerPage([customerService()], 1) });
  });
  await signInTo(page, "client");

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "No pudimos cargar tus servicios" })).toBeVisible();
  await expect(page.locator(".customer-service-list")).toHaveCount(0);

  await alert.getByRole("button", { name: "Reintentar" }).click();
  await expect(page.locator(".customer-service-card")).toHaveCount(1);
  await expect(page.locator(".customer-services-wrap [role=alert]")).toHaveCount(0);
});

test("load more requests the next offset and appends the following services", async ({ page }) => {
  const firstPage = Array.from({ length: 20 }, (_, index) => customerService({ serviceId: `service-${index + 1}`, serviceTypeName: `Servicio ${index + 1}` }));
  const secondPage = [customerService({ serviceId: "service-21", serviceTypeName: "Servicio 21" })];
  const queries = await mockCustomerServices(page, async (url, route) => {
    const offset = Number(url.searchParams.get("offset"));
    if (offset === 0) await route.fulfill({ json: customerPage(firstPage, 21, 0) });
    else await route.fulfill({ json: customerPage(secondPage, 21, 20) });
  });
  await signInTo(page, "client");

  await expect(page.locator(".customer-service-card")).toHaveCount(20);
  await page.getByRole("button", { name: "Cargar más servicios" }).click();
  await expect(page.locator(".customer-service-card")).toHaveCount(21);
  await expect(page.getByRole("button", { name: "Cargar más servicios" })).toHaveCount(0);

  expect(queries.some((params) => params.get("offset") === "20")).toBe(true);
});

test("customer list fits a phone-width viewport without horizontal page scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockCustomerServices(page, async (_url, route) =>
    route.fulfill({
      json: customerPage([
        customerService({ rating: { rating: 4, comment: "Un comentario bastante largo para revisar el ajuste en pantallas pequeñas.", createdAt: "2026-10-12T12:00:00Z" } }),
        customerService({ serviceId: "service-2", completedAt: null, origin: "Una dirección de origen bastante larga para revisar el ajuste", destination: "Una dirección de destino igual de larga para revisar" }),
      ], 2),
    }),
  );
  await signInTo(page, "client");

  await expect(page.locator(".customer-service-card")).toHaveCount(2);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("provider sees status filters and each service's status badge", async ({ page }) => {
  await mockProviderServices(page, async (_url, route) =>
    route.fulfill({ json: { items: [providerService()], total: 1, limit: 20, offset: 0 } }),
  );
  await signInTo(page, "independent_driver");

  const filters = page.getByRole("group", { name: "Filtrar servicios por estado" });
  await expect(filters.getByRole("button", { name: "Todos" })).toHaveAttribute("aria-pressed", "true");
  await expect(filters.getByRole("button", { name: "Confirmado" })).toHaveAttribute("aria-pressed", "false");
  await expect(filters.getByRole("button", { name: "En reclamo" })).toBeVisible();

  const card = page.locator(".account-service-card");
  await expect(card.getByRole("heading", { name: "Mudanzas" })).toBeVisible();
  await expect(card.getByText("Cliente: Ana Pérez", { exact: true })).toBeVisible();
  await expect(card.locator(".account-service-status")).toHaveText("Confirmado");
  await expect(card.getByRole("link", { name: "Mudanzas" })).toHaveAttribute("href", "/cuenta/servicios/service-provider-1");
});

test("provider filter requests that status and shows its own empty state", async ({ page }) => {
  const queries = await mockProviderServices(page, async (url, route) => {
    const status = url.searchParams.get("status");
    const items = status === "confirmed" ? [] : [providerService()];
    await route.fulfill({ json: { items, total: items.length, limit: 20, offset: 0 } });
  });
  await signInTo(page, "independent_driver");

  await expect(page.locator(".account-service-card")).toHaveCount(1);
  await page.getByRole("group", { name: "Filtrar servicios por estado" }).getByRole("button", { name: "Confirmado" }).click();

  await expect(page.getByRole("button", { name: "Confirmado" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".marketplace-empty").getByRole("heading", { name: "No tienes servicios confirmados" })).toBeVisible();
  expect(queries.some((params) => params.get("status") === "confirmed")).toBe(true);
});

test("provider whose list is forbidden sees the provider-only message", async ({ page }) => {
  await mockProviderServices(page, async (_url, route) => route.fulfill({ status: 403, json: { detail: "Forbidden" } }));
  await signInTo(page, "independent_driver");

  const alert = page.locator(".customer-services-wrap [role=alert]");
  await expect(alert.getByRole("heading", { name: "Esta cuenta no tiene servicios de prestador" })).toBeVisible();
  await expect(alert.getByText("Los servicios como prestador solo están disponibles para conductores y empresas de transporte.", { exact: true })).toBeVisible();
});

test("provider service card route area selects the detail and its title remains keyboard accessible", async ({ page }) => {
  await mockProviderServices(page, async (_url, route) => route.fulfill({ json: { items: [providerService()], total: 1, limit: 20, offset: 0 } }));
  await signInTo(page, "independent_driver");
  const card = page.locator(".account-service-card");
  const link = card.getByRole("link", { name: "Mudanzas" });
  await link.focus();
  await expect(link).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/cuenta\/servicios\/service-provider-1$/);
  await page.goto("/cuenta/servicios");
  const routeArea = await card.locator("dd").first().boundingBox();
  await page.mouse.click(routeArea!.x + 10, routeArea!.y + 10);
  await expect(page).toHaveURL(/\/cuenta\/servicios\/service-provider-1$/);
});

test("provider sees a back-to-panel link with a left arrow above the services heading", async ({ page }) => {
  await mockProviderServices(page, async (_url, route) =>
    route.fulfill({ json: { items: [providerService()], total: 1, limit: 20, offset: 0 } }),
  );
  await signInTo(page, "independent_driver");

  const back = page.locator("main").getByRole("link", { name: "Volver al panel" });
  await expect(back).toHaveAttribute("href", "/panel");
  const backBox = await back.boundingBox();
  const headingBox = await page.getByRole("heading", { level: 1, name: "Mis servicios" }).boundingBox();
  expect(backBox!.y).toBeLessThan(headingBox!.y);
  const arrow = await back.evaluate((el) => getComputedStyle(el, "::before").content);
  expect(arrow).toContain("←");
});

test("customer services page has no link back to the provider panel", async ({ page }) => {
  await mockCustomerServices(page, async (_url, route) =>
    route.fulfill({ json: { items: [], total: 0, limit: 20, offset: 0 } }),
  );
  await signInTo(page, "client");

  await expect(page.getByRole("heading", { level: 1, name: "Mis servicios" })).toBeVisible();
  await expect(page.locator("main").getByRole("link", { name: "Volver al panel" })).toHaveCount(0);
});
