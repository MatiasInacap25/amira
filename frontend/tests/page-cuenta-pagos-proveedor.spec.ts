import { expect, test, type Page } from "@playwright/test";
import { mockCatalogs } from "./support/catalog-fixtures";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "apikey, authorization, content-type, x-client-info",
  "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
};

const user = {
  id: "user-payout-1",
  aud: "authenticated",
  role: "authenticated",
  email: "persona@example.test",
  email_confirmed_at: "2026-10-01T12:00:00.000Z",
  confirmed_at: "2026-10-01T12:00:00.000Z",
  app_metadata: { provider: "email", providers: ["email"] },
  user_metadata: {},
  created_at: "2026-10-01T11:00:00.000Z",
};

type Role = "independent_driver" | "company_owner" | "company_driver" | "client";
type Status = "pending" | "active" | "rejected" | "disabled";
type Account = {
  bank: string; account_type: string; account_number_masked: string; holder_rut: string; status: Status;
  payouts_enabled: boolean; created_at: string; updated_at: string;
};
type PayoutView = { profile_rut: string | null; banks: string[]; account: Account | null; active_account: Account | null };

const BANKS = ["Banco de Chile", "Banco Estado", "Banco Santander", "Scotiabank"];
const COMPANY_RUT = "76111222-8";
const SOLO_RUT = "11111111-1";

const account = (overrides: Partial<Account> = {}): Account => ({
  bank: "Banco de Chile", account_type: "corriente", account_number_masked: "****7890", holder_rut: COMPANY_RUT,
  status: "active", payouts_enabled: true, created_at: "2026-11-29T12:00:00Z", updated_at: "2026-11-29T12:00:00Z", ...overrides,
});

function accessToken() {
  const payload = Buffer.from(JSON.stringify({ aal: "aal2", exp: 2000000000, sub: user.id })).toString("base64url");
  return `eyJhbGciOiJub25lIn0.${payload}.payout-access-token`;
}

function session() {
  return {
    access_token: accessToken(), token_type: "bearer", expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600, refresh_token: "refresh-test-token", user,
  };
}

// Fake Auth, account role, catalogs and a stateful payout-account API that mirrors the backend rules.
async function installMocks(page: Page, options: { role: Role; view?: Partial<PayoutView>; rejection?: { detail: unknown } }) {
  const profileRut = options.role === "company_owner" ? COMPANY_RUT : SOLO_RUT;
  const state = {
    view: { profile_rut: profileRut, banks: BANKS, account: null, active_account: null, ...options.view } as PayoutView,
    puts: [] as Array<Record<string, string>>,
    reads: 0,
  };

  await page.route("**/auth/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace("/auth/v1", "");
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    if (path === "/token") return route.fulfill({ headers: corsHeaders, json: session() });
    if (path === "/user") return route.fulfill({ headers: corsHeaders, json: { ...user, factors: [] } });
    return route.fulfill({ status: 404, headers: corsHeaders, json: { msg: `Unexpected fake Auth request: ${path}` } });
  });
  await mockCatalogs(page);
  await page.route("**/api/chats/unread", async (route) => route.fulfill({ headers: corsHeaders, json: { total: 0 } }));
  await page.route("**/api/account/me", async (route) => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    return route.fulfill({ headers: corsHeaders, json: { user_id: "account-payout-1", role: options.role, profile_id: null } });
  });
  await page.route("**/api/provider/profile**", async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname;
    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    if (path === "/api/provider/profile/payout-account") {
      if (method === "GET") {
        state.reads += 1;
        return route.fulfill({ headers: corsHeaders, json: state.view });
      }
      const body = request.postDataJSON() as Record<string, string>;
      state.puts.push(body);
      if (options.rejection) return route.fulfill({ status: 422, headers: corsHeaders, json: options.rejection });
      const first = state.view.account === null;
      const matches = body.holder_rut === profileRut;
      const saved = account({
        bank: body.bank, account_type: body.account_type, account_number_masked: `****${body.account_number.slice(-4)}`,
        holder_rut: body.holder_rut, status: first && matches ? "active" : "pending", payouts_enabled: first && matches,
      });
      const active = state.view.account?.status === "active" ? state.view.account : state.view.active_account;
      state.view = { ...state.view, account: saved, active_account: saved.status === "active" ? null : active };
      return route.fulfill({ headers: corsHeaders, json: state.view });
    }
    if (path === "/api/provider/profile/tax-data") {
      return route.fulfill({ headers: corsHeaders, json: {
        legal_name: null, tax_id: profileRut, activity_code: null, activity_description: null, tax_address: null,
        tax_commune_code: null, activity_start_date: null, declares_active_activities: false, status: null,
        boleta_enabled_declared: false, boleta_enabled_declared_at: null,
        rejection_reason: null, reviewed_at: null,
      } });
    }
    // This page also renders the contract and insurance sections; they are not under test here.
    if (path === "/api/provider/profile/contract") {
      return route.fulfill({ headers: corsHeaders, json: {
        version: "2026-11-29", title: "Contrato", body: "Texto", notice: "Borrador", accepted: true, accepted_at: "2026-11-29T15:30:00Z",
      } });
    }
    if (path === "/api/provider/profile/insurance-policies") {
      return route.fulfill({ headers: corsHeaders, json: { policies: [], expires_in_days: null } });
    }
    return route.fulfill({ headers: corsHeaders, json: {
      name: "Demo", kind: options.role === "company_owner" ? "company" : "independent_driver", description: null,
      commune_code: null, service_type_ids: [], published: false, missing: [],
    } });
  });
  return state;
}

async function signIn(page: Page) {
  const tokenRequest = page.waitForRequest((request) => request.url().includes("/auth/v1/token") && request.method() === "POST");
  await page.goto("/login");
  await page.getByLabel("Correo electrónico").fill("persona@example.test");
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await tokenRequest;
}

const section = (page: Page) => page.getByRole("region", { name: "Datos para recibir pagos" });

test("a company without an account sees the empty state, the prefilled RUT and the simulation note", async ({ page }) => {
  await installMocks(page, { role: "company_owner" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(section(page).getByText("Agrega una cuenta para recibir tus pagos.")).toBeVisible();
  await expect(section(page).getByLabel("RUT del titular")).toHaveValue(COMPANY_RUT);
  await expect(section(page).getByText("La cuenta debe pertenecer al RUT del perfil.")).toBeVisible();
  await expect(section(page).getByText(/pagos son simulados/i)).toBeVisible();
  await expect(section(page).getByRole("combobox", { name: "Banco" }).locator("option")).toHaveText(["Selecciona un banco", ...BANKS]);
});

test("the company registers its first account and it shows as Activa with a masked number", async ({ page }) => {
  const state = await installMocks(page, { role: "company_owner" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await section(page).getByRole("combobox", { name: "Banco" }).selectOption("Banco de Chile");
  await section(page).getByRole("combobox", { name: "Tipo de cuenta" }).selectOption("corriente");
  await section(page).getByLabel("Número de cuenta").fill("001234567890");
  await section(page).getByRole("button", { name: "Guardar cuenta" }).click();

  await expect(section(page).getByRole("status").filter({ hasText: "Activa" })).toBeVisible();
  await expect(section(page).getByText("****7890")).toBeVisible();
  expect(state.puts).toEqual([{ bank: "Banco de Chile", account_type: "corriente", account_number: "001234567890", holder_rut: COMPANY_RUT }]);
  await expect(section(page).getByLabel("Número de cuenta")).toHaveValue("");
  await expect(page.getByText("001234567890")).toHaveCount(0);
});

test("an independent driver can type another RUT and the account waits for review", async ({ page }) => {
  const state = await installMocks(page, { role: "independent_driver" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(section(page).getByLabel("RUT del titular")).toHaveValue(SOLO_RUT);
  await section(page).getByLabel("RUT del titular").fill("12345678-5");
  await section(page).getByRole("combobox", { name: "Banco" }).selectOption("Banco Estado");
  await section(page).getByRole("combobox", { name: "Tipo de cuenta" }).selectOption("vista");
  await section(page).getByLabel("Número de cuenta").fill("9876543210");
  await section(page).getByRole("button", { name: "Guardar cuenta" }).click();

  await expect(section(page).getByRole("status").filter({ hasText: "Pendiente de revisión" })).toBeVisible();
  expect(state.puts[0]).toMatchObject({ holder_rut: "12345678-5", account_type: "vista" });
});

test("a pending change keeps showing the account that still receives payouts", async ({ page }) => {
  await installMocks(page, { role: "company_owner", view: {
    account: account({ bank: "Banco Estado", account_number_masked: "****1111", status: "pending", payouts_enabled: false }),
    active_account: account(),
  } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(section(page).getByRole("status").filter({ hasText: "Pendiente de revisión" })).toBeVisible();
  await expect(section(page).getByText(/Banco Estado · /)).toBeVisible();
  await expect(section(page).getByText(/Cuenta que recibe tus pagos/)).toBeVisible();
  await expect(section(page).getByText("****7890")).toBeVisible();
});

for (const [status, label] of [["rejected", "Rechazada"], ["disabled", "Deshabilitada"], ["active", "Activa"], ["pending", "Pendiente de revisión"]] as const) {
  test(`the ${status} status chip reads ${label}`, async ({ page }) => {
    await installMocks(page, { role: "company_owner", view: { account: account({ status, payouts_enabled: status === "active" }) } });
    await signIn(page);
    await page.goto("/cuenta/perfil");

    await expect(section(page).getByRole("status").filter({ hasText: label })).toBeVisible();
  });
}

test("an invalid RUT is rejected in the browser without calling the API", async ({ page }) => {
  const state = await installMocks(page, { role: "company_owner" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await section(page).getByLabel("RUT del titular").fill("12345678-9");
  await section(page).getByRole("combobox", { name: "Banco" }).selectOption("Banco de Chile");
  await section(page).getByRole("combobox", { name: "Tipo de cuenta" }).selectOption("corriente");
  await section(page).getByLabel("Número de cuenta").fill("001234567890");
  await section(page).getByRole("button", { name: "Guardar cuenta" }).click();

  await expect(section(page).getByRole("alert")).toHaveText("Ingresa un RUT chileno válido.");
  expect(state.puts).toHaveLength(0);
});

test("server validation messages are shown", async ({ page }) => {
  await installMocks(page, { role: "company_owner", rejection: { detail: [{ loc: ["body", "account_number"], msg: "Ingresa un número de cuenta de 4 a 20 dígitos.", type: "value_error" }] } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await section(page).getByRole("combobox", { name: "Banco" }).selectOption("Banco de Chile");
  await section(page).getByRole("combobox", { name: "Tipo de cuenta" }).selectOption("corriente");
  await section(page).getByLabel("Número de cuenta").fill("001234567890");
  await section(page).getByRole("button", { name: "Guardar cuenta" }).click();

  await expect(section(page).getByRole("alert")).toHaveText("Ingresa un número de cuenta de 4 a 20 dígitos.");
});

for (const role of ["company_driver", "client"] as const) {
  test(`${role} does not see the payout section nor call the API`, async ({ page }) => {
    const state = await installMocks(page, { role });
    await signIn(page);
    await page.goto("/cuenta/perfil");

    await expect(page.getByRole("heading", { name: "Configuración del perfil" })).toBeVisible();
    await expect(page.getByRole("main").getByText("Nombre", { exact: true })).toBeVisible();
    await expect(section(page)).toHaveCount(0);
    expect(state.reads).toBe(0);
  });
}

for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
  test(`the contract accept controls stay compact at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await installMocks(page, { role: "company_owner" });
    // Registered last, so it takes precedence over the accepted contract of installMocks.
    await page.route("**/api/provider/profile/contract", async (route) => {
      if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
      return route.fulfill({ headers: corsHeaders, json: {
        version: "2026-11-29", title: "Contrato", body: "Texto", notice: "Borrador", accepted: false, accepted_at: null,
      } });
    });
    await signIn(page);
    await page.goto("/cuenta/perfil");

    const checkbox = page.getByRole("checkbox", { name: "He leído y acepto el contrato" });
    const button = page.getByRole("button", { name: "Aceptar contrato" });
    await expect(button).toBeVisible();
    await expect(page.getByText("Borrador")).toHaveCount(0);
    if (process.env.AMIRA_SHOT_DIR) {
      await page.locator(".provider-contract-check").scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${process.env.AMIRA_SHOT_DIR}/contract-${viewport.width}.png` });
    }
    const box = await checkbox.boundingBox();
    const buttonBox = await button.boundingBox();
    console.log(`SIZES ${viewport.width} checkbox=${box?.width}x${box?.height} button=${buttonBox?.width}x${buttonBox?.height}`);
    expect(box!.width).toBeLessThanOrEqual(24);
    expect(box!.height).toBeLessThanOrEqual(24);
    expect(buttonBox!.width).toBeLessThan(300);
    expect(buttonBox!.height).toBeLessThanOrEqual(56);
    const labelBox = await page.locator(".provider-contract-check").boundingBox();
    expect(Math.abs(box!.x - labelBox!.x)).toBeLessThan(2);
    expect(Math.abs(buttonBox!.x - labelBox!.x)).toBeLessThan(2);
  });
}
