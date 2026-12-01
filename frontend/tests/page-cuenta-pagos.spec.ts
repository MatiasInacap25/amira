import { readFile } from "node:fs/promises";
import { expect, test, type Page } from "@playwright/test";

const user = {
  id: "user-statement-1",
  aud: "authenticated",
  role: "authenticated",
  email: "empresa@example.test",
  email_confirmed_at: "2026-10-01T12:00:00.000Z",
  confirmed_at: "2026-10-01T12:00:00.000Z",
  app_metadata: { provider: "email", providers: ["email"] },
  user_metadata: {},
  created_at: "2026-10-01T11:00:00.000Z",
};
const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "apikey, authorization, content-type, x-client-info",
  "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
};

function session() {
  const payload = Buffer.from(JSON.stringify({ aal: "aal2", exp: 2000000000, sub: user.id })).toString("base64url");
  return {
    access_token: `eyJhbGciOiJub25lIn0.${payload}.statement-token`,
    token_type: "bearer",
    expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600,
    refresh_token: "refresh-test-token",
    user,
  };
}

type Row = {
  serviceId: string; serviceAt: string | null; serviceTypeName: string; originCommune: string | null;
  destinationCommune: string | null; paidAt: string; collected: number; commission: number; transferred: number;
  refunded: number; payoutDate: string | null; state: string; estimated: boolean;
};

function row(overrides: Partial<Row>): Row {
  return {
    serviceId: "service-1", serviceAt: "2026-10-20T15:00:00Z", serviceTypeName: "Mudanzas", originCommune: "Santiago",
    destinationCommune: "Valparaíso", paidAt: "2026-10-10T12:00:00Z", collected: 80000, commission: 8000,
    transferred: 72000, refunded: 0, payoutDate: "2026-10-25T12:00:00Z", state: "pagado", estimated: false, ...overrides,
  };
}

const rows = [
  row({}),
  row({ serviceId: "service-2", collected: 50000, commission: 5000, transferred: 45000, payoutDate: null, state: "por_liberar", estimated: true }),
  row({ serviceId: "service-3", collected: 20000, commission: 2000, transferred: 18000, payoutDate: null, state: "retenido", estimated: true }),
  row({ serviceId: "service-4", collected: 0, commission: 0, transferred: 0, refunded: 30000, payoutDate: null, state: "reembolsado" }),
];
const totals = { collected: 150000, commission: 8000, transferred: 72000, pendingRelease: 45000, withheld: 18000 };

async function installMocks(page: Page, role: string, statement: { items: Row[]; total: number; totals: typeof totals }) {
  const requests: string[] = [];
  await page.route("**/auth/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/auth/v1", "");
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    if (path === "/token") return route.fulfill({ headers: corsHeaders, json: session() });
    if (path === "/user") return route.fulfill({ headers: corsHeaders, json: { ...user, factors: [] } });
    return route.fulfill({ status: 404, headers: corsHeaders, json: { msg: `Unexpected fake Auth request: ${path}` } });
  });
  await page.route("**/api/locations", async (route) => route.fulfill({ json: { regions: [] } }));
  await page.route("**/api/chats/unread", async (route) => route.fulfill({ json: { total: 0 } }));
  await page.route("**/api/account/me", async (route) => route.fulfill({ json: { user_id: "account-1", role, profile_id: null } }));
  await page.route("**/api/provider/services**", async (route) => route.fulfill({ json: { items: [], offset: 0, limit: 20, total: 0 } }));
  await page.route("**/api/provider/statement/export.csv**", async (route) => {
    requests.push(route.request().url());
    await route.fulfill({ contentType: "text/csv", body: "Fecha de pago,Servicio\n2026-10-10,service-1\n" });
  });
  await page.route(/\/api\/provider\/statement(\?.*)?$/, async (route) => {
    requests.push(route.request().url());
    await route.fulfill({ json: { ...statement, limit: 20, offset: 0 } });
  });
  const tokenRequest = page.waitForRequest((request) => request.url().includes("/auth/v1/token") && request.method() === "POST");
  await page.goto("/login");
  await page.getByLabel("Correo electrónico").fill(user.email);
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await tokenRequest;
  return requests;
}

test("shows totals, the four states and marks estimated amounts", async ({ page }) => {
  await installMocks(page, "company_owner", { items: rows, total: 4, totals });
  await page.goto("/cuenta/pagos");

  await expect(page.getByRole("heading", { name: "Estado de cuenta" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Volver al panel" })).toHaveAttribute("href", "/panel");
  const summary = page.getByLabel("Totales del período");
  await expect(summary).toContainText("$150.000");
  await expect(summary).toContainText("$8.000");
  await expect(summary).toContainText("$72.000");
  await expect(summary).toContainText("$45.000");
  await expect(summary).toContainText("$18.000");

  const table = page.getByRole("table");
  await expect(table.getByRole("row")).toHaveCount(5);
  const states = ["Pagado", "Por liberar", "Retenido por reclamo", "Reembolsado"];
  for (const state of states) await expect(table.getByText(state, { exact: true })).toBeVisible();
  await expect(table.getByRole("row", { name: /Por liberar/ })).toContainText("$5.000 (estimado)");
  await expect(table.getByRole("row", { name: /Pagado/ })).not.toContainText("estimado");
  await expect(table.getByRole("link", { name: "Mudanzas" }).first()).toHaveAttribute("href", "/cuenta/servicios/service-1");
  await expect(page.getByText("Pagos simulados en esta demo.")).toBeVisible();
});

test("filters by month and downloads the CSV for the same period", async ({ page }) => {
  const requests = await installMocks(page, "company_owner", { items: rows, total: 4, totals });
  await page.goto("/cuenta/pagos");
  await expect(page.getByRole("table")).toBeVisible();

  await page.getByLabel("Mes").selectOption({ label: "octubre de 2026" });
  await expect(() => expect(requests.at(-1)).toContain("from=2026-10-01&to=2026-10-31")).toPass();

  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "Descargar CSV" }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("estado-de-cuenta-2026-10.csv");
  expect(await readFile(await download.path(), "utf8")).toContain("Fecha de pago,Servicio");
  expect(requests.some((url) => url.includes("/export.csv?from=2026-10-01&to=2026-10-31"))).toBe(true);
});

test("shows the empty state when the period has no payments", async ({ page }) => {
  await installMocks(page, "company_owner", {
    items: [], total: 0, totals: { collected: 0, commission: 0, transferred: 0, pendingRelease: 0, withheld: 0 },
  });
  await page.goto("/cuenta/pagos");

  await expect(page.getByText("Aún no tienes pagos en este período.")).toBeVisible();
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("company owner sees the statement entry in the panel", async ({ page }) => {
  await installMocks(page, "company_owner", { items: [], total: 0, totals });
  await page.goto("/panel");
  await expect(page.getByRole("main").getByRole("link", { name: "Estado de cuenta" })).toHaveAttribute("href", "/cuenta/pagos");
});

test("panel hides the statement from employed drivers and keeps their entries", async ({ page }) => {
  await installMocks(page, "company_driver", { items: [], total: 0, totals });
  await page.goto("/panel");
  await expect(page.getByRole("main").getByRole("link", { name: "Mi perfil" })).toBeVisible();
  await expect(page.getByRole("main").getByRole("link", { name: "Estado de cuenta" })).toHaveCount(0);
});

test("independent driver sees the statement entry next to the existing entries", async ({ page }) => {
  await installMocks(page, "independent_driver", { items: [], total: 0, totals });
  await page.goto("/panel");
  const main = page.getByRole("main");
  await expect(main.getByRole("link", { name: "Estado de cuenta" })).toHaveAttribute("href", "/cuenta/pagos");
  await expect(main.getByRole("link", { name: "Vehículos" })).toBeVisible();
});
