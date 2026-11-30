import { join } from "node:path";
import { mkdirSync } from "node:fs";
import { expect, test, type Page, type Request } from "@playwright/test";
import { mockCatalogs } from "./support/catalog-fixtures";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "apikey, authorization, content-type, x-client-info",
  "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
};

const user = {
  id: "user-profile-1",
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
type ProfileBody = {
  name: string;
  kind: string;
  description: string | null;
  commune_code: string | null;
  service_type_ids: string[];
  published: boolean;
  missing: string[];
};

type TaxData = {
  legal_name: string | null;
  tax_id: string;
  activity_code: string | null;
  activity_description: string | null;
  tax_address: string | null;
  tax_commune_code: string | null;
  activity_start_date: string | null;
  declares_active_activities: boolean;
  status: "pending" | "verified" | "rejected" | null;
  rejection_reason: string | null;
  reviewed_at: string | null;
};

const verifiedTaxData: TaxData = {
  legal_name: "Transportes Cordillera SpA",
  tax_id: "76111222-3",
  activity_code: "492300",
  activity_description: "Transporte de carga por carretera",
  tax_address: "Avenida de prueba 120",
  tax_commune_code: "13101",
  activity_start_date: "2020-01-02",
  declares_active_activities: true,
  status: "verified",
  rejection_reason: null,
  reviewed_at: "2026-11-26T12:00:00Z",
};

const emptyCompanyTaxData: TaxData = {
  ...verifiedTaxData, legal_name: null, activity_code: null, activity_description: null,
  tax_address: null, tax_commune_code: null, activity_start_date: null, declares_active_activities: false,
  status: null, reviewed_at: null,
};

// The profile page reads the session, so the fake session must be AAL2 (SMS-verified), as on the other private pages.
function accessToken() {
  const payload = Buffer.from(JSON.stringify({ aal: "aal2", exp: 2000000000, sub: user.id })).toString("base64url");
  return `eyJhbGciOiJub25lIn0.${payload}.profile-access-token`;
}

function session() {
  return {
    access_token: accessToken(),
    token_type: "bearer",
    expires_in: 3600,
    expires_at: Math.floor(Date.now() / 1000) + 3600,
    refresh_token: "refresh-test-token",
    user,
  };
}

const completeProfile: ProfileBody = {
  name: "Conductor Demo",
  kind: "independent_driver",
  description: "Mudanzas en Santiago con camioneta.",
  commune_code: "13101",
  service_type_ids: ["service-type-1"],
  published: false,
  missing: [],
};

// Company owners are stored with kind "company"; only they can set a name.
const companyProfile: ProfileBody = { ...completeProfile, kind: "company" };

// The backend returns a null description for a profile that never saved one.
const incompleteProfile: ProfileBody = {
  ...completeProfile,
  description: null,
  commune_code: null,
  service_type_ids: [],
  missing: ["description", "commune", "service_types"],
};

// Mirrors the backend's missing-item rules, in its order, so the saved profile reports its own checklist.
function missingFor(profile: ProfileBody) {
  const missing: string[] = [];
  if (!profile.description?.trim()) missing.push("description");
  if (!profile.commune_code) missing.push("commune");
  if (profile.service_type_ids.length === 0) missing.push("service_types");
  return missing;
}

// Rejection bodies are the exact JSON the backend's provider profile routes return on 422.
type MockOptions = {
  role: Role | null;
  profile?: ProfileBody;
  taxData?: TaxData;
  saveRejection?: { detail: unknown };
  publishRejection?: { detail: unknown };
  // "unauthorized" answers the PUT with 401, "forbidden" with 403; "network" aborts it before any response.
  saveFailure?: "unauthorized" | "forbidden" | "network";
};

// Fake Supabase Auth, account role, catalogs, and a stateful provider profile API. Returns the request log the tests assert on.
async function installProfileMocks(page: Page, options: MockOptions) {
  const state = {
    profile: { ...(options.profile ?? completeProfile) },
    putBodies: [] as Array<Record<string, unknown>>,
    // Ordered log of provider profile calls, so tests can assert that a save precedes a publish.
    calls: [] as string[],
    publishCalls: 0,
    unpublishCalls: 0,
    // Counts profile reads, so tests can assert that the page refetched the saved profile.
    getCalls: 0,
    taxData: {
      ...verifiedTaxData,
      ...(options.role === "independent_driver" ? { legal_name: "Dana Test", tax_id: "11111111-1" } : {}),
      ...options.taxData,
    },
    taxBodies: [] as Array<Record<string, unknown>>,
    taxReads: 0,
    // When true, profile reads answer 500, so a test can fail a background refetch after the page loaded.
    failReads: false,
  };

  await page.route("**/auth/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname.replace("/auth/v1", "");
    const method = request.method();

    if (method === "OPTIONS") {
      await route.fulfill({ status: 204, headers: corsHeaders });
      return;
    }
    if (path === "/token" && url.searchParams.get("grant_type") === "password") {
      await route.fulfill({ headers: corsHeaders, json: session() });
      return;
    }
    if (path === "/user" && method === "GET") {
      await route.fulfill({ headers: corsHeaders, json: { ...user, factors: [] } });
      return;
    }
    await route.fulfill({ status: 404, headers: corsHeaders, json: { msg: `Unexpected fake Auth request: ${method} ${path}` } });
  });

  await mockCatalogs(page);
  await page.route("**/api/chats/unread", async (route) => route.fulfill({ headers: corsHeaders, json: { total: 0 } }));
  await page.route("**/api/account/me", async (route) => {
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    return route.fulfill({ headers: corsHeaders, json: { user_id: "account-profile-1", role: options.role, profile_id: null } });
  });

  await page.route("**/api/provider/profile**", async (route) => {
    const request = route.request();
    const method = request.method();
    const path = new URL(request.url()).pathname;

    if (method === "OPTIONS") return route.fulfill({ status: 204, headers: corsHeaders });
    if (path === "/api/provider/profile/tax-data") {
      if (method === "GET") state.taxReads += 1;
      if (method === "PUT") {
        const body = request.postDataJSON() as Record<string, unknown>;
        state.taxBodies.push(body);
        state.taxData = { ...state.taxData, ...body, status: "pending", rejection_reason: null, reviewed_at: null };
      }
      return route.fulfill({ headers: corsHeaders, json: state.taxData });
    }
    if (path === "/api/provider/profile/payout-account") {
      return route.fulfill({ headers: corsHeaders, json: { profile_rut: "76111222-8", banks: [], account: null, active_account: null } });
    }
    if (method === "GET") {
      state.getCalls += 1;
      if (state.failReads) return route.fulfill({ status: 500, headers: corsHeaders, json: { detail: "Internal error" } });
      const missing = state.taxData.status === "verified" ? state.profile.missing : [...state.profile.missing, "tax_verification"];
      return route.fulfill({ headers: corsHeaders, json: { ...state.profile, missing } });
    }
    state.calls.push(`${method} ${path}`);

    if (method === "PUT") {
      const body = request.postDataJSON() as Record<string, unknown>;
      state.putBodies.push(body);
      if (options.saveFailure === "network") return route.abort("failed");
      if (options.saveFailure === "unauthorized") {
        return route.fulfill({ status: 401, headers: corsHeaders, json: { detail: "Not authenticated" } });
      }
      if (options.saveFailure === "forbidden") {
        return route.fulfill({ status: 403, headers: corsHeaders, json: { detail: "Forbidden" } });
      }
      if (options.saveRejection) {
        return route.fulfill({ status: 422, headers: corsHeaders, json: options.saveRejection });
      }
      state.profile = {
        ...state.profile,
        description: body.description as string,
        commune_code: body.commune_code as string | null,
        service_type_ids: body.service_type_ids as string[],
        ...(typeof body.name === "string" ? { name: body.name } : {}),
      };
      state.profile.missing = missingFor(state.profile);
      // Backend rule: a PUT that leaves a published profile incomplete unpublishes it.
      if (state.profile.published && state.profile.missing.length > 0) state.profile.published = false;
      return route.fulfill({ headers: corsHeaders, json: state.profile });
    }

    if (path.endsWith("/publish")) {
      state.publishCalls += 1;
      if (options.publishRejection) {
        return route.fulfill({ status: 422, headers: corsHeaders, json: options.publishRejection });
      }
      state.profile = { ...state.profile, published: true };
      return route.fulfill({ headers: corsHeaders, json: state.profile });
    }

    if (path.endsWith("/unpublish")) {
      state.unpublishCalls += 1;
      state.profile = { ...state.profile, published: false };
      return route.fulfill({ headers: corsHeaders, json: state.profile });
    }

    return route.fulfill({ status: 404, headers: corsHeaders, json: { detail: "Unexpected provider profile request" } });
  });

  return state;
}

// Signs in through the real login form so the Supabase client stores the session the profile page reads.
async function signIn(page: Page) {
  const tokenRequest = page.waitForRequest((request) => request.url().includes("/auth/v1/token") && request.method() === "POST");
  await page.goto("/login");
  await page.getByLabel("Correo electrónico").fill("persona@example.test");
  await page.locator("#auth-password").fill("un-password-seguro");
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await tokenRequest;
}

// Scoped to <main> so header links do not collide with the form controls.
const main = (page: Page) => page.getByRole("main");
const publicProfile = (page: Page) => main(page).getByRole("region", { name: "Perfil público" });

test("independent driver edits the profile and the saved PUT body matches the form", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver", profile: incompleteProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toBeVisible();
  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta y ayudantes.");
  await publicProfile(page).getByRole("combobox", { name: "Comuna", exact: true }).selectOption("13114");
  await main(page).getByRole("checkbox", { name: "Mudanzas", exact: true }).check();

  const saveRequest = page.waitForRequest((request: Request) => new URL(request.url()).pathname === "/api/provider/profile" && request.method() === "PUT");
  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();
  const request = await saveRequest;

  expect(request.postDataJSON()).toEqual({
    description: "Mudanzas con camioneta y ayudantes.",
    commune_code: "13114",
    service_type_ids: ["service-type-1"],
  });
  await expect(main(page).getByText("Cambios guardados.")).toBeVisible();
  expect(state.putBodies).toHaveLength(1);
});

test("missing checklist is shown while the profile is incomplete", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: incompleteProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByText("Falta para publicar tu perfil:")).toBeVisible();
  await expect(main(page).getByRole("listitem")).toHaveText([
    "Escribe una descripción",
    "Elige tu comuna",
    "Elige al menos un tipo de servicio",
  ]);
  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
});

test("a null description from the backend renders as an empty textarea", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: incompleteProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true })).toHaveValue("");
  await expect(main(page).getByText("null")).toHaveCount(0);
});

test("publish saves unsaved edits first (PUT) and then publishes (POST), with the edited body", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver", profile: completeProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta y ayudantes.");
  await main(page).getByRole("button", { name: "Publicar perfil" }).click();

  await expect(main(page).getByText("Tu perfil está publicado y aparece cuando un usuario busca un servicio.")).toBeVisible();
  expect(state.calls).toEqual(["PUT /api/provider/profile", "POST /api/provider/profile/publish"]);
  expect(state.putBodies[0]).toEqual({
    description: "Mudanzas con camioneta y ayudantes.",
    commune_code: "13101",
    service_type_ids: ["service-type-1"],
  });
});

test("a publish that fails after the save still refetches the saved profile and shows the publish error", async ({ page }) => {
  const state = await installProfileMocks(page, {
    role: "independent_driver",
    profile: incompleteProfile,
    publishRejection: { detail: { message: "Profile is incomplete.", missing: ["service_types"] } },
  });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta y ayudantes.");
  await publicProfile(page).getByRole("combobox", { name: "Comuna", exact: true }).selectOption("13101");
  await main(page).getByRole("checkbox", { name: "Mudanzas", exact: true }).check();
  const readsBeforePublish = state.getCalls;
  await main(page).getByRole("button", { name: "Publicar perfil" }).click();

  await expect(main(page).getByRole("alert")).toHaveText("Para publicar tu perfil falta: Elige al menos un tipo de servicio.");
  expect(state.calls).toEqual(["PUT /api/provider/profile", "POST /api/provider/profile/publish"]);
  expect(state.getCalls).toBeGreaterThan(readsBeforePublish);
  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
});

test("a failed background refetch keeps unsaved edits and shows a non-blocking alert", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver", profile: completeProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toBeVisible();
  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta y ayudantes.");
  state.failReads = true;
  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByRole("alert")).toHaveText("No pudimos actualizar tu perfil. Tus cambios sin guardar se mantienen.");
  await expect(publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true })).toHaveValue("Mudanzas con camioneta y ayudantes.");
  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toBeVisible();
});

test("a save rejected with 401 shows the session message, not the connection message", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: completeProfile, saveFailure: "unauthorized" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByRole("alert")).toHaveText("Tu sesión expiró. Inicia sesión nuevamente para continuar.");
  await expect(main(page).getByText("No pudimos conectar con el servidor. Inténtalo nuevamente.")).toHaveCount(0);
});

test("a save rejected with 403 shows the permission message, not the session message", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: completeProfile, saveFailure: "forbidden" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByRole("alert")).toHaveText("No tienes permiso para modificar este perfil.");
  await expect(main(page).getByText("Tu sesión expiró. Inicia sesión nuevamente para continuar.")).toHaveCount(0);
});

test("a save that never reaches the server keeps the connection message", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: completeProfile, saveFailure: "network" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByRole("alert")).toHaveText("No pudimos conectar con el servidor. Inténtalo nuevamente.");
});

test("a failed save does not publish and shows the save error", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver", profile: completeProfile, saveRejection: { detail: "Unknown commune." } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Publicar perfil" }).click();

  await expect(main(page).getByRole("alert")).toHaveText("La comuna elegida no existe.");
  expect(state.calls).toEqual(["PUT /api/provider/profile"]);
  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
});

test("publish is disabled while the form is incomplete and enabled once it is filled", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: incompleteProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  const publish = main(page).getByRole("button", { name: "Publicar perfil" });
  await expect(publish).toBeDisabled();

  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta.");
  await expect(publish).toBeDisabled();
  await publicProfile(page).getByRole("combobox", { name: "Comuna", exact: true }).selectOption("13101");
  await expect(publish).toBeDisabled();
  await main(page).getByRole("checkbox", { name: "Mudanzas", exact: true }).check();
  await expect(publish).toBeEnabled();
});

test("the checklist follows the form, not the saved profile", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: incompleteProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await publicProfile(page).getByRole("textbox", { name: "Descripción", exact: true }).fill("Mudanzas con camioneta.");
  await expect(main(page).getByRole("listitem")).toHaveText(["Elige tu comuna", "Elige al menos un tipo de servicio"]);
});

test("company owner cannot publish with a blank company name", async ({ page }) => {
  await installProfileMocks(page, { role: "company_owner", profile: { ...companyProfile, name: "" } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByRole("button", { name: "Publicar perfil" })).toBeDisabled();
  await expect(main(page).getByRole("listitem")).toHaveText(["Escribe el nombre de la empresa"]);
});

test("a save that unpublishes a published profile says so", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver", profile: { ...completeProfile, published: true } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByText("Tu perfil está publicado y aparece cuando un usuario busca un servicio.")).toBeVisible();
  await publicProfile(page).getByRole("combobox", { name: "Comuna", exact: true }).selectOption("");
  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByText("Tu perfil dejó de ser público porque le faltan datos.")).toBeVisible();
  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
  expect(state.putBodies).toHaveLength(1);
});

test("publish sends POST publish and the status changes to published", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "independent_driver" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
  const publishRequest = page.waitForRequest((request: Request) => request.url().includes("/api/provider/profile/publish") && request.method() === "POST");
  await main(page).getByRole("button", { name: "Publicar perfil" }).click();
  await publishRequest;

  await expect(main(page).getByText("Tu perfil está publicado y aparece cuando un usuario busca un servicio.")).toBeVisible();
  await expect(main(page).getByRole("button", { name: "Ocultar perfil" })).toBeVisible();
  expect(state.publishCalls).toBe(1);
});

test("a 422 on publish lists the missing items in Spanish, never the English backend message", async ({ page }) => {
  await installProfileMocks(page, {
    role: "independent_driver",
    profile: completeProfile,
    publishRejection: { detail: { message: "Profile is incomplete.", missing: ["service_types", "commune"] } },
  });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Publicar perfil" }).click();

  await expect(main(page).getByRole("alert")).toHaveText("Para publicar tu perfil falta: Elige al menos un tipo de servicio, Elige tu comuna.");
  await expect(main(page).getByText("Profile is incomplete.")).toHaveCount(0);
  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
});

test("a 422 on save maps the backend's unknown commune to Spanish copy", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: completeProfile, saveRejection: { detail: "Unknown commune." } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  await expect(main(page).getByRole("alert")).toHaveText("La comuna elegida no existe.");
  await expect(main(page).getByText("Unknown commune.")).toHaveCount(0);
});

test("unpublish sends POST unpublish and the status changes to unpublished", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "company_owner", profile: { ...companyProfile, published: true } });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByText("Tu perfil está publicado y aparece cuando un usuario busca un servicio.")).toBeVisible();
  const unpublishRequest = page.waitForRequest((request: Request) => request.url().includes("/api/provider/profile/unpublish") && request.method() === "POST");
  await main(page).getByRole("button", { name: "Ocultar perfil" }).click();
  await unpublishRequest;

  await expect(main(page).getByText("Tu perfil no está publicado.")).toBeVisible();
  await expect(main(page).getByRole("button", { name: "Publicar perfil" })).toBeVisible();
  expect(state.unpublishCalls).toBe(1);
});

test("company owner sees the company name field and saves it", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "company_owner", profile: companyProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByLabel("Nombre de la empresa")).toHaveValue("Conductor Demo");
  await main(page).getByLabel("Nombre de la empresa").fill("Mudanzas Demo SpA");
  const saveRequest = page.waitForRequest((request: Request) => new URL(request.url()).pathname === "/api/provider/profile" && request.method() === "PUT");
  await main(page).getByRole("button", { name: "Guardar", exact: true }).click();

  const body = (await saveRequest).postDataJSON();
  expect(body).toMatchObject({ name: "Mudanzas Demo SpA" });
  // The backend rejects a PUT that omits any of these fields, so the form must always send every one of them.
  expect(body).toHaveProperty("description");
  expect(body).toHaveProperty("commune_code");
  expect(body).toHaveProperty("service_type_ids");
  await expect(main(page).getByText("Cambios guardados.")).toBeVisible();
  expect(state.putBodies).toHaveLength(1);
});

test("independent driver does not see the company name field", async ({ page }) => {
  await installProfileMocks(page, { role: "independent_driver", profile: completeProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toBeVisible();
  await expect(main(page).getByLabel("Nombre de la empresa")).toHaveCount(0);
});

test("client keeps the read-only view without the provider form", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "client" });
  await signIn(page);
  await page.goto("/cuenta/perfil");
  await expect(main(page).getByText("Correo", { exact: true })).toBeVisible();
  await expect(main(page).getByText("Tipo de cuenta")).toHaveCount(0);
  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toHaveCount(0);
  await expect(main(page).getByRole("region", { name: "Datos tributarios" })).toHaveCount(0);
  expect(state.taxReads).toBe(0);
  await expect(main(page).getByRole("button", { name: "Guardar", exact: true })).toHaveCount(0);
});

test("company driver does not see the provider form", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "company_driver" });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByText("Correo", { exact: true })).toBeVisible();
  await expect(main(page).getByText("Tipo de cuenta")).toHaveCount(0);
  await expect(main(page).getByRole("heading", { name: "Perfil público" })).toHaveCount(0);
  await expect(main(page).getByRole("region", { name: "Datos tributarios" })).toHaveCount(0);
  expect(state.taxReads).toBe(0);
  await expect(main(page).getByRole("button", { name: "Publicar perfil" })).toHaveCount(0);
});

const taxForm = (page: Page) => main(page).getByRole("region", { name: "Datos tributarios" });
const taxSave = (page: Page) => taxForm(page).getByRole("button", { name: "Guardar datos tributarios" });

test("company owner submits tax data with legal name, read-only RUT and SII declaration", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "company_owner", profile: companyProfile, taxData: emptyCompanyTaxData });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  const tax = taxForm(page);
  const legalName = tax.getByLabel("Razón social");
  const declaration = tax.getByRole("checkbox", { name: "Declaro tener inicio de actividades vigente en el SII" });
  await expect(tax.getByLabel("RUT empresa")).toHaveValue("76111222-3");
  await expect(tax.getByLabel("RUT empresa")).not.toBeEditable();
  await expect(tax.getByLabel("Código de giro")).toHaveValue("492300");
  await tax.getByLabel("Descripción del giro").fill("Transporte especial");
  await tax.getByLabel("Dirección tributaria").fill("Avenida tributaria 40");
  await tax.getByLabel("Región tributaria").selectOption("13");
  await tax.getByLabel("Comuna tributaria").selectOption({ label: "Santiago" });
  await tax.getByLabel("Fecha de inicio de actividades").fill("2020-01-02");

  await taxSave(page).click();
  expect(state.taxBodies).toHaveLength(0);
  await legalName.fill("Transportes Cordillera SpA");
  await taxSave(page).click();
  expect(state.taxBodies).toHaveLength(0);
  await declaration.check();
  await taxSave(page).click();
  await expect(tax.getByText("Pendiente de revisión", { exact: true })).toBeVisible();
  expect(state.taxBodies).toEqual([{
    legal_name: "Transportes Cordillera SpA",
    activity_code: "492300", activity_description: "Transporte especial",
    tax_address: "Avenida tributaria 40", tax_commune_code: "13101", activity_start_date: "2020-01-02",
    declares_active_activities: true,
  }]);
});

test("editing only a verified company legal name returns it and the publish checklist to pending", async ({ page }) => {
  const state = await installProfileMocks(page, { role: "company_owner", profile: companyProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  const tax = taxForm(page);
  const publish = main(page).getByRole("button", { name: "Publicar perfil" });
  await expect(tax.getByText("Verificado", { exact: true })).toBeVisible();
  await expect(publish).toBeEnabled();
  await expect(tax.getByLabel("Comuna tributaria")).toHaveValue("13101");
  await tax.getByLabel("Razón social").fill("Cordillera Transporte SpA");
  await taxSave(page).click();

  await expect(tax.getByText("Pendiente de revisión", { exact: true })).toBeVisible();
  await expect(main(page).getByRole("listitem").filter({ hasText: "Datos tributarios verificados" })).toBeVisible();
  await expect(publish).toBeDisabled();
  expect(state.taxBodies).toEqual([{
    legal_name: "Cordillera Transporte SpA",
    activity_code: verifiedTaxData.activity_code, activity_description: verifiedTaxData.activity_description,
    tax_address: verifiedTaxData.tax_address, tax_commune_code: verifiedTaxData.tax_commune_code,
    activity_start_date: verifiedTaxData.activity_start_date, declares_active_activities: true,
  }]);
});

test("independent driver sees the rejection, cannot edit identity, and omits legal name", async ({ page }) => {
  const state = await installProfileMocks(page, {
    role: "independent_driver",
    taxData: { ...verifiedTaxData, legal_name: "Dana Test", tax_id: "11111111-1", status: "rejected", rejection_reason: "Confirma la dirección." },
  });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  const tax = taxForm(page);
  await expect(tax.getByText("Rechazado: Confirma la dirección.", { exact: true })).toBeVisible();
  await expect(tax.getByLabel("Nombre completo")).toHaveValue("Dana Test");
  await expect(tax.getByLabel("Nombre completo")).not.toBeEditable();
  await expect(tax.getByLabel("RUT", { exact: true })).toHaveValue("11111111-1");
  await expect(tax.getByLabel("RUT", { exact: true })).not.toBeEditable();
  await expect(tax.getByLabel("Razón social")).toHaveCount(0);

  await tax.getByLabel("Dirección tributaria").fill("Nueva dirección 20");
  await taxSave(page).click();
  await expect(tax.getByText("Pendiente de revisión", { exact: true })).toBeVisible();
  expect(state.taxBodies).toEqual([{
    activity_code: verifiedTaxData.activity_code, activity_description: verifiedTaxData.activity_description,
    tax_address: "Nueva dirección 20", tax_commune_code: verifiedTaxData.tax_commune_code,
    activity_start_date: verifiedTaxData.activity_start_date, declares_active_activities: true,
  }]);
});

if (process.env.AMIRA_PROVIDER_TAX_SCREENSHOT_DIR) {
  test("capture provider tax settings at 1440px and 390px", async ({ page }) => {
    const output = process.env.AMIRA_PROVIDER_TAX_SCREENSHOT_DIR!;
    mkdirSync(output, { recursive: true });
    await installProfileMocks(page, {
      role: "company_owner", profile: companyProfile,
      taxData: { ...verifiedTaxData, status: "pending", reviewed_at: null },
    });
    await signIn(page);
    await page.goto("/cuenta/perfil");
    for (const [width, height] of [[1440, 1000], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await expect(taxForm(page).getByText("Pendiente de revisión", { exact: true })).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      await taxForm(page).screenshot({
        path: join(output, `provider-tax-${width}.png`),
        animations: "disabled", caret: "hide",
        style: "nextjs-portal { display: none }",
      });
    }
  });
}

for (const role of ["independent_driver", "company_owner", "company_driver"] as const) {
  test(`${role} sees a "Volver al panel" link to /panel above the profile heading`, async ({ page }) => {
    await installProfileMocks(page, { role, profile: completeProfile });
    await signIn(page);
    await page.goto("/cuenta/perfil");

    const back = main(page).getByRole("link", { name: "Volver al panel" });
    await expect(back).toHaveAttribute("href", "/panel");
    const backBox = await back.boundingBox();
    const headingBox = await main(page).getByRole("heading", { level: 1 }).boundingBox();
    expect(backBox!.y).toBeLessThan(headingBox!.y);
  });
}

test("a customer profile has no link back to the provider panel", async ({ page }) => {
  await installProfileMocks(page, { role: "client", profile: completeProfile });
  await signIn(page);
  await page.goto("/cuenta/perfil");

  await expect(main(page).getByRole("heading", { level: 1, name: "Configuración del perfil" })).toBeVisible();
  await expect(main(page).getByRole("link", { name: "Volver al panel" })).toHaveCount(0);
});
