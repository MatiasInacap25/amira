import { join } from "node:path";
import { mkdirSync } from "node:fs";
import { expect, test, type BrowserContext } from "@playwright/test";

// The admin specs exercise and capture scrollbars even in headless Chromium.
test.use({
  launchOptions: {
    executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    ignoreDefaultArgs: ["--hide-scrollbars"],
  },
});

for (const path of ["/admin", "/admin/auditoria"]) {
  test(`sign-in is required for ${path}`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveURL(/\/login\?next=%2Fadmin$|\/login\?next=\/admin$/);
  });
}


const authOrigin = `http://127.0.0.1:${process.env.AMIRA_TEST_AUTH_PORT ?? "54329"}`;
const appOrigin = `http://127.0.0.1:${process.env.AMIRA_TEST_APP_PORT ?? "3179"}`;

async function login(context: BrowserContext, admin: boolean) {
  const response = await context.request.get(`${authOrigin}/__admin_session?admin=${admin}`);
  const value = Buffer.from(JSON.stringify(await response.json())).toString("base64url");
  await context.addCookies([{ name: "sb-127-auth-token", value: `base64-${value}`, url: appOrigin }]);
}

test("a signed-in non-admin sees the server-side denial", async ({ page, context }) => {
  await login(context, false);
  await page.goto("/admin/auditoria");
  await expect(page.getByRole("heading", { name: "No tienes acceso al panel de administración." })).toBeVisible();
  await expect(page.getByRole("link", { name: "Volver a Amira" })).toHaveAttribute("href", "/");
  await expect(page.getByRole("table")).toHaveCount(0);
});

test("audit filters reach the backend and results link to their entity", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/auditoria");
  await page.getByLabel("Acción").fill("rating.hide");
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page).toHaveURL(/action=rating.hide/);
  await expect(page.getByRole("cell", { name: "rating.hide", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "rating: rating-1" })).toHaveAttribute("href", "/admin/valoraciones?detail=rating-1");
});

test("row actions float above the table and restore keyboard focus", async ({ page, context }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await login(context, true);
  await page.goto("/admin/pagos");
  const row = page.getByRole("row").nth(1);
  const trigger = row.getByRole("button", { name: /^Acciones:/ });
  const menu = page.getByRole("menu");
  const details = menu.getByRole("menuitem", { name: "Ver detalle" });
  await trigger.evaluate((button) => button.scrollIntoView({ behavior: "instant", block: "nearest", inline: "nearest" }));
  const before = (await row.boundingBox())!.height;
  await expect(trigger).toHaveAttribute("aria-haspopup", "menu");
  await trigger.focus();
  await trigger.press("Enter");
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(details).toBeFocused();
  expect((await row.boundingBox())!.height).toBe(before);
  expect(await menu.evaluate((element) => element.closest(".admin-table-scroll"))).toBeNull();
  const popupStyle = await menu.evaluate((element) => {
    const { backgroundColor, borderTopWidth } = getComputedStyle(element);
    return { backgroundColor, borderWidth: parseFloat(borderTopWidth) };
  });
  expect.soft(popupStyle.backgroundColor).toBe("rgb(255, 255, 255)");
  expect.soft(popupStyle.borderWidth).toBeGreaterThan(0);
  await page.keyboard.press("ArrowDown");
  await expect(menu.getByRole("menuitem", { name: "Ver transacciones del proveedor" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.press("Space");
  await expect(menu).toBeVisible();
  const heading = (await page.getByRole("heading", { name: "Pagos", exact: true }).boundingBox())!;
  await page.mouse.click(heading.x + 10, heading.y + 10);
  await expect(menu).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await details.click();
  await expect(page.getByRole("dialog")).toBeVisible();
});

test.describe("admin table scrollbars", () => {
  for (const width of [1440, 390]) {
    test(`wide payment tables expose all columns at ${width}px`, async ({ page, context }) => {
      await page.setViewportSize({ width, height: 844 });
      await login(context, true);
      await page.goto("/admin/pagos");
      const scroller = page.locator(".admin-table-scroll");
      const lastCell = scroller.getByRole("row").nth(1).getByRole("cell").last();
      const expectPageToFit = async () => {
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      };
      await expectPageToFit();
      await expect(lastCell).not.toBeInViewport();

      const bar = await scroller.evaluate((node: HTMLElement) => {
        const rect = node.getBoundingClientRect();
        const borderBottom = parseFloat(getComputedStyle(node).borderBottomWidth);
        return {
          left: rect.left + node.clientLeft,
          right: rect.left + node.clientLeft + node.clientWidth,
          bottom: rect.bottom - borderBottom,
          height: node.offsetHeight - node.clientHeight - node.clientTop - borderBottom,
          overflow: node.scrollWidth - node.clientWidth,
        };
      });
      expect(bar.overflow).toBeGreaterThan(0);
      expect(bar.height).toBeGreaterThan(0);
      expect(bar.height).toBeLessThanOrEqual(12);
      const y = bar.bottom - bar.height / 2;
      await page.mouse.move(bar.left + 16, y);
      await page.mouse.down();
      await page.mouse.move(bar.right - 2, y, { steps: 10 });
      await page.mouse.up();

      await expect(lastCell).toBeInViewport({ ratio: 0.99 });
      expect(await scroller.evaluate((node) => node.scrollWidth - node.clientWidth - node.scrollLeft)).toBeLessThanOrEqual(1);
      await expectPageToFit();
      await lastCell.getByRole("button", { name: /^Acciones:/ }).click();
      await expect(page.getByRole("menu").getByRole("menuitem", { name: "Ver detalle" })).toBeVisible();
    });
  }

  test("tables that fit do not reserve a scrollbar", async ({ page, context }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await login(context, true);
    await page.goto("/admin/finanzas");
    const scroller = page.locator(".admin-table-scroll").first();
    await expect(scroller.getByRole("table")).toBeVisible();
    expect(await scroller.evaluate((node: HTMLElement) => ({
      horizontalOverflow: node.scrollWidth - node.clientWidth,
      scrollbarHeight: node.offsetHeight - node.clientHeight - node.clientTop - parseFloat(getComputedStyle(node).borderBottomWidth),
    }))).toEqual({ horizontalOverflow: 0, scrollbarHeight: 0 });
  });
});

test("admin sidebar follows navigation and browser history", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin");
  const sidebar = page.getByRole("navigation", { name: "Administración" });
  await expect(sidebar.getByRole("link", { name: "Principal" })).toHaveAttribute("aria-current", "page");
  await expect(sidebar.getByLabel("2 pendientes")).toBeVisible();
  await sidebar.getByRole("link", { name: "Auditoría" }).click();
  await expect(page).toHaveURL(/\/admin\/auditoria$/);
  await expect(page.getByRole("heading", { name: "Auditoría" })).toBeVisible();
  await page.goBack();
  await expect(sidebar.getByRole("link", { name: "Principal" })).toHaveAttribute("aria-current", "page");
});

test("admin design tokens style the frame, page header and active navigation", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin");
  const frame = page.locator(".admin-frame");
  const header = page.getByRole("heading", { name: "Principal" }).locator("..");
  const nav = page.getByRole("navigation", { name: "Administración" });
  const active = nav.getByRole("link", { name: "Principal" });
  await expect(frame).toHaveCSS("background-color", "rgb(244, 247, 247)");
  await expect(header).toHaveCSS("border-bottom-width", "1px");
  await expect(active).toHaveCSS("border-inline-start-color", "rgb(184, 72, 36)");
  await expect(active).toHaveCSS("outline-style", "none");
  await page.getByRole("link", { name: "Amira Admin" }).focus();
  await page.keyboard.press("Tab");
  await expect(active).toBeFocused();
  await expect(active).toHaveCSS("outline-style", "solid");
  await expect(nav.getByLabel("2 pendientes")).toHaveCSS("color", "rgb(184, 72, 36)");
});

test("mobile opens and dismisses the menu without page overflow", async ({ page, context }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(context, true);
  await page.goto("/admin/auditoria");
  await expect(page.getByRole("navigation", { name: "Administración" })).not.toBeVisible();
  await page.getByRole("button", { name: "Abrir menú" }).click();
  await expect(page.getByRole("dialog", { name: "Menú de administración" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "Menú de administración" })).not.toBeVisible();
  const layout = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    pageWidth: document.documentElement.scrollWidth,
    tableViewport: document.querySelector(".admin-table-scroll")?.clientWidth ?? 0,
    tableWidth: document.querySelector(".admin-table-scroll")?.scrollWidth ?? 0,
  }));
  expect(layout.pageWidth).toBe(layout.viewport);
  expect(layout.tableWidth).toBeGreaterThan(layout.tableViewport);
});

test("finance pages show mandate-model VAT and read-only settings", async ({ page, context }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await login(context, true);
  await page.goto("/admin?period=today");
  await expect(page.getByRole("heading", { name: "IVA débito de Amira" }).locator("..")).toContainText("$1.277");
  await expect(page.getByRole("link", { name: /Documentos de conductores/ }).last())
    .toHaveAttribute("href", "/admin/documentos?status=in_review");
  await page.getByRole("link", { name: "Comisiones e IVA" }).click();
  await expect(page.getByText("Base de cálculo para el F29. Validar con el contador.")).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "Transportista de prueba" })).toBeVisible();
  await page.getByRole("link", { name: "Configuración" }).click();
  await expect(page.getByRole("main")).toContainText("24 horas");
  expect(errors).toEqual([]);
});

test("dashboard groups KPI cards and adapts their columns to the viewport", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin");
  const groups = ["Dinero", "Transportistas", "Operación"].map((name) => page.getByRole("region", { name, exact: true }));
  for (const [index, count] of [5, 2, 6].entries()) {
    await expect(groups[index].getByRole("heading", { level: 3 })).toHaveCount(count);
    await expect(groups[index].locator(".admin-card").first()).toHaveCSS("background-color", "rgb(255, 255, 255)");
  }
  for (const [width, columns] of [[1440, 4], [768, 2], [390, 1]]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(groups[0].locator(".admin-kpi-grid")).toHaveCSS("grid-template-columns", new RegExp(`^(\\S+px ?){${columns}}$`));
  }
  const apply = page.getByRole("button", { name: "Aplicar", exact: true });
  await expect(apply).toHaveCSS("background-color", "rgb(184, 72, 36)");
  await page.getByLabel("Período").selectOption("today");
  await apply.click();
  await expect(page).toHaveURL(/period=today/);
  const chart = page.getByRole("img", { name: "Gráfico diario de recaudación y comisiones" });
  await expect(chart.locator("rect").nth(0)).toHaveCSS("fill", "rgb(23, 57, 75)");
  await expect(chart.locator("rect").nth(1)).toHaveCSS("fill", "rgb(184, 72, 36)");
  await expect(chart.locator("line")).toHaveCSS("stroke", "rgb(56, 82, 95)");
});

test("people pages expose the customer directory and its filters", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/clientes");
  await expect(page.getByRole("heading", { name: "Clientes", exact: true })).toBeVisible();
  await expect(page.getByRole("searchbox", { name: "Buscar" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Exportar CSV" })).toBeVisible();
  await expect(page.getByText("No hay resultados con estos filtros")).toBeVisible();
});

test("provider location labels preserve the region filter and commune edit codes", async ({ page, context }) => {
  await login(context, true);
  const id = "56789012-1234-4234-8234-123456789abc";
  let sentCommune: unknown;
  await page.route(`**/api/admin/people/providers/${id}/edit`, async (route) => {
    sentCommune = route.request().postDataJSON().fields.commune_code;
    await route.fulfill({ json: { status: "updated" } });
  });
  await page.goto("/admin/proveedores");
  await expect(page.getByRole("cell", { name: "Providencia, Región Metropolitana", exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Región", exact: true }).selectOption({ label: "Región Metropolitana" });
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page).toHaveURL(/region=13/);
  await page.getByRole("button", { name: "Acciones: Transportista de prueba" }).click();
  await page.getByRole("menuitem", { name: "Editar", exact: true }).click();
  const form = page.getByRole("dialog", { name: "Editar: Transportista de prueba" });
  const commune = form.getByRole("combobox", { name: "Comuna", exact: true });
  await expect(commune).toHaveValue("13123");
  await commune.selectOption({ label: "Santiago, Región Metropolitana" });
  await form.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(form).toBeHidden();
  expect(sentCommune).toBe("13101");
});

test("a region filter can still be cleared when the location catalog is unavailable", async ({ page, context }) => {
  await login(context, true);
  await page.route("**/api/locations", (route) => route.fulfill({ status: 503, json: {} }));
  await page.goto("/admin/proveedores?region=13");
  await expect(page.getByText("No se pudieron cargar las ubicaciones.")).toBeVisible();
  const region = page.getByRole("combobox", { name: "Región", exact: true });
  await expect(region).toHaveValue("13");
  await expect(region).toBeEnabled();
  await region.selectOption("");
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page).toHaveURL(/\/admin\/proveedores$/);
});

test("a provider edit can retry the catalog and clear a commune", async ({ page, context }) => {
  await login(context, true);
  let catalogAvailable = false;
  await page.route("**/api/locations", (route) => catalogAvailable ? route.continue() : route.fulfill({ status: 503, json: {} }));
  let sentCommune: unknown;
  await page.route("**/api/admin/people/providers/*/edit", async (route) => {
    sentCommune = route.request().postDataJSON().fields.commune_code;
    await route.fulfill({ json: { status: "updated" } });
  });
  await page.goto("/admin/proveedores");
  await page.getByRole("button", { name: "Acciones: Transportista de prueba" }).click();
  await page.getByRole("menuitem", { name: "Editar", exact: true }).click();
  const form = page.getByRole("dialog", { name: "Editar: Transportista de prueba" });
  await expect(form.getByText("No se pudieron cargar las ubicaciones.")).toBeVisible();
  const commune = form.getByRole("combobox", { name: "Comuna", exact: true });
  await expect(commune).toHaveValue("13123");
  await expect(commune).toBeEnabled();
  await commune.selectOption("");
  catalogAvailable = true;
  await form.getByRole("button", { name: "Reintentar carga de ubicaciones" }).click();
  await expect(commune.getByRole("option", { name: "Santiago, Región Metropolitana" })).toHaveCount(1);
  await expect(commune).toHaveValue("");
  await form.getByRole("button", { name: "Guardar cambios" }).click();
  await expect(form).toBeHidden();
  expect(sentCommune).toBeNull();
});

test("provider details group localized fields, expose copy, and fit on a phone", async ({ page, context }) => {
  await login(context, true);
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const id = "56789012-1234-4234-8234-123456789abc";
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`/admin/proveedores?detail=${id}`);
  const drawer = page.getByRole("dialog", { name: "Transportista de prueba" });
  await expect(drawer.getByText("Activo", { exact: true })).toBeVisible();
  await expect(drawer.getByRole("heading", { name: "Perfil", exact: true })).toBeVisible();
  await expect.soft(drawer.getByText("d***s@example.test", { exact: true })).toBeVisible();
  await expect(drawer.getByText("dispatch_ops@example.test")).toHaveCount(0);
  await expect.soft(drawer.getByRole("region", { name: "Datos tributarios" }).getByText("Pendiente", { exact: true })).toHaveClass("admin-status");
  const location = drawer.getByRole("region", { name: "Ubicación" });
  await expect(location).toContainText("Providencia, Región Metropolitana");
  await expect(drawer).not.toContainText("13123");
  await expect(drawer).not.toContainText("commune_code");
  await expect(drawer.getByText("Sí", { exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: `Copiar ID: ${id}` }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(id);
  const grid = drawer.getByRole("region", { name: "Perfil" }).locator("dl");
  await expect(grid).toHaveCSS("grid-template-columns", /^\S+px \S+px$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(grid).toHaveCSS("grid-template-columns", /^\S+px$/);
});

test("capture admin detail and floating menu screenshots", async ({ page, context }) => {
  await login(context, true);
  const output = join(process.cwd(), "..", "output", "admin-ui-details");
  mkdirSync(output, { recursive: true });
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 });
    await page.goto("/admin/pagos");
    const row = page.getByRole("row").nth(1);
    await row.getByRole("button", { name: /^Acciones:/ }).click();
    await expect(page.getByRole("menu")).toBeVisible();
    await page.screenshot({ path: join(output, `row-menu-${width}.png`), fullPage: true });

    await page.goto(`/admin/proveedores?detail=56789012-1234-4234-8234-123456789abc`);
    await expect(page.getByRole("dialog", { name: "Transportista de prueba" }).getByRole("heading", { name: "Perfil" })).toBeVisible();
    await page.screenshot({ path: join(output, `provider-detail-${width}.png`), fullPage: true });

    await page.goto("/admin/conductores?detail=driver-1");
    const driver = page.getByRole("dialog", { name: "Conductor de prueba" });
    await expect(driver.getByRole("heading", { name: "Datos personales" })).toBeVisible();
    await page.screenshot({ path: join(output, `driver-detail-${width}.png`), fullPage: true });
  }
});

test("payment table separates cells and copies UUIDs without changing detail links", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await login(context, true);
  await page.goto("/admin/pagos");
  const row = page.getByRole("row").nth(1);
  const id = "12345678-1234-4234-8234-123456789abc";
  const service = "23456789-1234-4234-8234-123456789abc";
  const copy = row.getByRole("button", { name: `Copiar N°: ${id}` });
  await expect(row.getByTitle(id)).toHaveText("12345678…");
  const serviceLink = row.getByRole("link", { name: "23456789…" });
  await expect(serviceLink).toHaveAttribute("href", `/admin/servicios?detail=${service}`);
  await expect(serviceLink.getByTitle(service)).toBeVisible();
  await expect(row.getByRole("cell").nth(1)).toHaveCSS("border-inline-start-width", "1px");
  await expect(row.getByRole("cell").nth(5)).toHaveCSS("text-align", "right");
  await expect(row.getByRole("cell").nth(11)).toHaveCSS("white-space", "nowrap");
  await expect(row.getByRole("cell").last()).toHaveCSS("text-align", "right");
  await expect(page.getByRole("navigation", { name: "Paginación" })).toContainText("Mostrando 1–1 de 1");
  await copy.click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(id);
  await expect(page).toHaveURL(/\/admin\/pagos$/);
  await row.getByRole("button", { name: "12345678…" }).click();
  await expect(page).toHaveURL(new RegExp(`detail=${id}`));
});

test("payment disclosure keeps primary filters visible and preserves advanced query fields", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/pagos");
  const state = page.getByRole("combobox", { name: "Estado", exact: true });
  const since = page.getByLabel("Desde");
  const minimum = page.getByLabel("Monto mínimo");
  await expect(page.getByRole("searchbox", { name: "Buscar" })).toBeVisible();
  await expect(state).toBeVisible();
  await expect(since).toBeVisible();
  await expect(page.getByLabel("Hasta")).toBeVisible();
  await expect(minimum).toBeHidden();
  await page.getByText("Más filtros", { exact: true }).click();
  await expect(minimum).toBeVisible();
  await expect(minimum).toHaveCSS("height", "40px");
  await expect(state).toHaveCSS("height", "40px");
  await state.selectOption("approved");
  await since.fill("2026-11-01");
  await minimum.fill("500");
  await page.getByText("Más filtros", { exact: true }).click();
  const apply = page.getByRole("button", { name: "Aplicar filtros" });
  await expect(apply).toHaveCSS("background-color", "rgb(184, 72, 36)");
  await apply.click();
  await expect.poll(() => Object.fromEntries(new URL(page.url()).searchParams)).toEqual({
    status: "approved", start: "2026-11-01", minimum_amount: "500",
  });
  await expect(minimum).toHaveValue("500");
  await page.getByRole("button", { name: "Limpiar filtros" }).click();
  await expect(page).toHaveURL(/\/admin\/pagos$/);
  await expect(minimum).toBeHidden();
});

test("admin layout fits the phone viewport and scrolls wide tables locally", async ({ page, context }) => {
  test.setTimeout(60_000);
  await login(context, true);
  const screenshotDir = process.env.AMIRA_ADMIN_SCREENSHOT_DIR;
  const pages = [
    { path: "/admin", slug: "principal", title: "Principal" },
    { path: "/admin/clientes", slug: "clientes", title: "Clientes" },
    { path: "/admin/pagos", slug: "pagos", title: "Pagos" },
  ];
  const phone = { name: "phone", width: 390, height: 844 };
  const desktop = { name: "desktop", width: 1440, height: 1000 };
  for (const route of pages) {
    for (const { name, width, height } of screenshotDir ? [desktop, phone] : [phone]) {
      await page.setViewportSize({ width, height });
      await page.goto(route.path);
      await expect(page.getByRole("heading", { name: route.title, level: 1, exact: true })).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      if (name === "phone") {
        const fit = await page.evaluate(() => {
          const main = document.querySelector("main")!;
          const table = main.querySelector(".admin-table-scroll");
          return {
            page: document.documentElement.scrollWidth === document.documentElement.clientWidth,
            main: main.scrollWidth === main.clientWidth,
            tableScrolls: Boolean(table && table.scrollWidth > table.clientWidth),
          };
        });
        expect(fit.page, route.path).toBe(true);
        expect(fit.main, route.path).toBe(true);
        if (route.slug === "pagos") expect(fit.tableScrolls).toBe(true);
      }
      if (screenshotDir) {
        await page.screenshot({
          path: join(screenshotDir, `after-${route.slug}-${name}.png`),
          fullPage: true,
          animations: "disabled",
          caret: "initial",
          style: "nextjs-portal { display: none }",
        });
      }
    }
  }
});

test("admin provider tax detail shows a signed evidence link or an empty state", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/proveedores?detail=provider-1");
  let tax = page.getByRole("dialog", { name: "Transportista tributario" }).getByRole("region", { name: "Datos tributarios" });
  await expect(tax.getByText("Comprobante de boleta electrónica", { exact: true })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Transportista tributario" })
    .getByRole("link", { name: "Revisar datos tributarios" })).toHaveAttribute("href", "/admin/datos-tributarios?detail=provider-1");
  const link = tax.getByRole("link", { name: "Ver", exact: true });
  await expect(link).toHaveAttribute("href", "https://storage.example.test/boleta.pdf?token=test");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");

  await page.goto("/admin/proveedores?detail=provider-2");
  tax = page.getByRole("dialog", { name: "Transportista sin enviar" }).getByRole("region", { name: "Datos tributarios" });
  await expect(tax.getByText("Sin comprobante", { exact: true })).toBeVisible();
  await expect(tax.getByRole("link", { name: "Ver", exact: true })).toHaveCount(0);
});

test("admin filters provider tax data and sends approval and rejection with a reason", async ({ page, context }) => {
  await login(context, true);
  const submitted: { action: string; body: unknown }[] = [];
  await page.route("**/api/admin/people/providers/provider-1/*_tax_data", async (route) => {
    const action = new URL(route.request().url()).pathname.split("/").at(-1)!;
    submitted.push({ action, body: route.request().postDataJSON() });
    await route.fulfill({ json: { status: "updated" } });
  });
  await page.goto("/admin/proveedores");
  await expect(page.getByRole("columnheader", { name: "Datos tributarios" })).toBeVisible();
  const filter = page.getByRole("combobox", { name: "Datos tributarios" });
  await filter.selectOption("pending");
  await page.getByRole("button", { name: "Aplicar filtros" }).click();
  await expect(page).toHaveURL(/tax_status=pending/);
  await expect(page.getByText("Transportista sin enviar")).toHaveCount(0);
  const provider = page.getByRole("button", { name: "Transportista tributario", exact: true });
  await expect(page.getByRole("row").filter({ has: provider }).getByText("Pendiente", { exact: true })).toBeVisible();
  await provider.click();
  const drawer = page.getByRole("dialog", { name: "Transportista tributario" });
  await expect(drawer.getByRole("heading", { name: "Datos tributarios" })).toBeVisible();
  const tax = drawer.getByRole("region", { name: "Datos tributarios" });
  await expect(tax.getByText("Transportes Tributarios SpA")).toBeVisible();
  await expect(tax.getByText("Pendiente", { exact: true })).toHaveClass("admin-status");
  await expect(tax.getByText("**.***.222-3", { exact: true })).toBeVisible();
  await expect(tax.getByText("76.111.222-3")).toHaveCount(0);
  await expect(tax.getByText("2021-06-01", { exact: true })).toBeVisible();
  await expect(tax.getByText("Declaración de habilitación de boleta electrónica", { exact: true })).toBeVisible();
  await expect(tax.getByText("Sí", { exact: true })).toHaveCount(2);
  await expect(tax.getByText("30-11-2026 09:00", { exact: true })).toBeVisible();
  await expect.soft(tax.getByText("TRANSPORTE_CARGA", { exact: true })).toBeVisible();
  await expect.soft(tax.getByText("Santiago, Región Metropolitana", { exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: "Cerrar", exact: true }).click();
  await expect(drawer).not.toBeVisible();

  const menu = page.getByLabel("Acciones: Transportista tributario");
  await menu.click();
  await page.getByRole("menuitem", { name: "Aprobar datos tributarios" }).click();
  const approve = page.getByRole("dialog", { name: "Aprobar datos tributarios: Transportista tributario" });
  await approve.getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => submitted).toEqual([{ action: "approve_tax_data", body: {} }]);
  await expect(approve).not.toBeVisible();

  await menu.click();
  await page.getByRole("menuitem", { name: "Rechazar datos tributarios" }).click();
  const reject = page.getByRole("dialog", { name: "Rechazar datos tributarios: Transportista tributario" });
  await reject.getByRole("button", { name: "Confirmar" }).click();
  expect(submitted).toHaveLength(1);
  await reject.getByLabel("Motivo").fill("X");
  await reject.getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => submitted).toEqual([
    { action: "approve_tax_data", body: {} },
    { action: "reject_tax_data", body: { reason: "X" } },
  ]);
});

test("request details preserve an explicit zero quotation count", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/solicitudes?detail=request-1");
  const drawer = page.getByRole("dialog");
  const summary = drawer.getByRole("region", { name: "Solicitud", exact: true });
  await expect(summary.getByText("N° cotizaciones", { exact: true }).locator("+ dd")).toHaveText("0");
});

test("document rejection requires a reason and opens the next pending document", async ({ page, context }) => {
  await login(context, true);
  let sentReason: string | undefined;
  await page.route("**/api/admin/review/documents/doc-1/reject", async (route) => {
    sentReason = route.request().postDataJSON().reason;
    await route.fulfill({ status: 200, json: { status: "updated" } });
  });
  await page.goto("/admin/documentos?detail=doc-1");
  const drawer = page.getByRole("dialog", { name: "Conductor de prueba" });
  await expect(drawer.getByRole("heading", { name: "Anotaciones" })).toBeVisible();
  await expect(drawer.getByRole("region", { name: "Anotaciones" })).toContainText("Multas");
  await expect(drawer).toContainText("23-11-2026 09:00");
  await drawer.getByRole("button", { name: "Rechazar" }).click();
  const confirmation = page.getByRole("dialog", { name: "Rechazar: Conductor de prueba" });
  await confirmation.getByRole("button", { name: "Confirmar" }).click();
  expect(sentReason).toBeUndefined();
  await confirmation.getByLabel("Motivo").fill("El certificado está incompleto.");
  await confirmation.getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByRole("dialog", { name: "Segundo conductor" })).toBeVisible();
  expect(sentReason).toBe("El certificado está incompleto.");
});

test("an unclaimed chat does not request the transcript until a reason is entered", async ({ page, context }) => {
  await login(context, true);
  let reason: string | undefined;
  await page.route("**/api/admin/operations/chats/chat-1/transcript", async (route) => {
    reason = route.request().postDataJSON().reason;
    await route.fulfill({ json: { items: [{ id: "message", sender: "Cliente", text: "Mensaje privado", created_at: "2026-11-23T10:00:00Z" }], before: null } });
  });
  await page.goto("/admin/chats?detail=chat-1");
  await expect(page.getByText("Mensaje privado")).toHaveCount(0);
  await page.getByRole("button", { name: "Abrir conversación" }).click();
  expect(reason).toBeUndefined();
  await page.getByLabel("Motivo de acceso").fill("Investigar la solicitud de soporte.");
  await page.getByRole("button", { name: "Abrir conversación" }).click();
  await expect(page.getByText("Mensaje privado")).toBeVisible();
  expect(reason).toBe("Investigar la solicitud de soporte.");
});

test("payout release requires confirmation and shows the simulator summary", async ({ page, context }) => {
  await login(context, true);
  let releases = 0;
  await page.route("**/api/admin/transactions/payouts/release", async (route) => {
    releases += 1;
    await route.fulfill({ json: { due: 2, released: 1, missing_account: 1, missing_payment: 0, skipped: 0, failed: 0 } });
  });
  await page.goto("/admin/desembolsos");
  await page.getByRole("button", { name: "Liberar desembolsos vencidos" }).click();
  expect(releases).toBe(0);
  await page.getByRole("dialog").getByRole("button", { name: "Confirmar" }).click();
  await expect(page.getByText(/Liberados: 1/)).toBeVisible();
  expect(releases).toBe(1);
  await page.getByRole("link", { name: "Pagados" }).click();
  await expect(page).toHaveURL(/tab=paid/);
  await expect(page.getByRole("button", { name: "Liberar desembolsos vencidos" })).toHaveCount(0);
});

test("catalog offers creation for service types but not for fixed roles", async ({ page, context }) => {
  await login(context, true);
  let name: string | undefined;
  await page.route("**/api/admin/catalog/service-types", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    name = route.request().postDataJSON().name;
    await route.fulfill({ status: 201, json: { id: "fixture" } });
  });
  await page.goto("/admin/catalogos");
  await page.getByRole("button", { name: "Crear tipo de servicio" }).click();
  await page.getByRole("dialog").getByLabel("Nombre").fill("Transporte especial");
  await page.getByRole("dialog").getByRole("button", { name: "Crear", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(name).toBe("Transporte especial");
  await page.getByRole("link", { name: "Roles", exact: true }).click();
  await expect(page.getByRole("cell", { name: "client", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Crear tipo de servicio" })).toHaveCount(0);
});

test("insurance policies are listed with their pending badge and can be approved", async ({ page, context }) => {
  await login(context, true);
  const decisions: string[] = [];
  await page.route("**/api/admin/review/insurance-policies/pol-1/approve", async (route) => {
    decisions.push(`approve ${JSON.stringify(route.request().postDataJSON())}`);
    await route.fulfill({ status: 200, json: { status: "updated" } });
  });
  await page.goto("/admin/polizas");
  await expect(page.getByRole("heading", { name: "Pólizas de seguro", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: /Pólizas de seguro/ }).last().getByLabel("1 pendientes")).toBeVisible();
  await expect(page.getByRole("cell", { name: "POL-pol-1", exact: true })).toBeVisible();

  await page.goto("/admin/polizas?detail=pol-1");
  const drawer = page.getByRole("dialog", { name: "POL-pol-1" });
  await expect(drawer.getByTitle("Póliza PDF")).toBeVisible();
  await drawer.getByRole("button", { name: "Aprobar" }).click();
  await page.getByRole("dialog", { name: "Aprobar: POL-pol-1" }).getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => decisions).toEqual(["approve {}"]);
});

test("a policy rejection needs a reason and sends it", async ({ page, context }) => {
  await login(context, true);
  let sentReason: string | undefined;
  await page.route("**/api/admin/review/insurance-policies/pol-1/reject", async (route) => {
    sentReason = route.request().postDataJSON().reason;
    await route.fulfill({ status: 200, json: { status: "updated" } });
  });
  await page.goto("/admin/polizas?detail=pol-1");
  const drawer = page.getByRole("dialog", { name: "POL-pol-1" });
  await drawer.getByRole("button", { name: "Rechazar" }).click();
  const confirmation = page.getByRole("dialog", { name: "Rechazar: POL-pol-1" });
  await confirmation.getByRole("button", { name: "Confirmar" }).click();
  expect(sentReason).toBeUndefined();
  await confirmation.getByLabel("Motivo").fill("PDF ilegible");
  await confirmation.getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => sentReason).toBe("PDF ilegible");
});

test("provider detail shows the accepted contract and the counting policy", async ({ page, context }) => {
  await login(context, true);
  await page.goto("/admin/proveedores?detail=provider-1");
  const drawer = page.getByRole("dialog");
  const contract = drawer.getByRole("region", { name: "Contrato aceptado" });
  await expect(contract).toContainText("2026-11-29");
  await expect(contract).toContainText("203.0.113.9");
  const policy = drawer.getByRole("region", { name: "Póliza vigente" });
  await expect(policy).toContainText("Seguros Andes");
  await expect(policy).toContainText("POL-9");
});

test("tax review filters providers, previews signed documents and records decisions", async ({ page, context }) => {
  await login(context, true);
  await page.clock.install();
  await page.route("**/__policy.pdf?token=test", (route) => route.fulfill({
    contentType: "application/pdf", body: "%PDF-1.4\n",
  }));
  await page.route("**/__boleta-image?token=test", (route) => route.fulfill({
    contentType: "image/png",
    body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aS1sAAAAASUVORK5CYII=", "base64"),
  }));
  const decisions: { key: string; body: unknown }[] = [];
  await page.route(/\/api\/admin\/review\/tax-data\/tax-\d\/(approve|reject)$/, (route) => {
    decisions.push({ key: new URL(route.request().url()).pathname.split("/").slice(-2).join("/"), body: route.request().postDataJSON() });
    return route.fulfill({ json: { status: "updated" } });
  });

  await page.goto("/admin/datos-tributarios");
  await expect(page.getByRole("heading", { name: "Datos tributarios", level: 1 })).toBeVisible();
  const status = page.getByRole("combobox", { name: "Estado" });
  const apply = page.getByRole("button", { name: "Aplicar filtros" });
  await status.selectOption("verified");
  await apply.click();
  const approved = page.getByRole("button", { name: "Fletes aprobados", exact: true });
  await expect(page.getByRole("row").filter({ has: approved }).getByText("Aprobado", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Transportista tributario", exact: true })).toHaveCount(0);
  await status.selectOption("pending");
  await apply.click();
  await page.getByRole("button", { name: "Transportista tributario", exact: true }).click();

  const company = page.getByRole("dialog", { name: "Transportista tributario" });
  for (const value of ["Empresa", "**.***.222-3", "Transportes Tributarios SpA", "492300", "Transporte de carga",
    "Calle de prueba 10", "2021-06-01", "30-11-2026 09:00"]) {
    await expect(company.getByText(value, { exact: true })).toBeVisible();
  }
  await expect(company.getByTitle("Certificado de inicio de actividades")).toBeVisible();
  await expect(company.getByText("76.111.222-3")).toHaveCount(0);
  const image = company.getByRole("img", { name: "Comprobante de boleta electrónica" });
  await expect(image).toBeVisible();
  await expect.poll(() => image.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBe(1);
  await expect(company.getByRole("link", { name: "Abrir en otra pestaña" })).toHaveCount(2);
  await page.clock.fastForward(61_000);
  await expect(company.getByText("El enlace expiró. Vuelve a cargar la página.", { exact: true })).toHaveCount(2);
  await expect(company.getByRole("link", { name: "Abrir en otra pestaña" })).toHaveCount(0);
  await page.reload();
  await expect(company.getByTitle("Certificado de inicio de actividades")).toBeVisible();
  await company.getByRole("button", { name: "Aprobar", exact: true }).click();
  await page.getByRole("dialog", { name: "Aprobar: Transportista tributario" }).getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => decisions).toEqual([{ key: "tax-1/approve", body: {} }]);

  await page.goto("/admin/datos-tributarios?detail=tax-2");
  const independent = page.getByRole("dialog", { name: "Transportista sin certificado" });
  await expect(independent.getByText("Sin comprobante", { exact: true })).toBeVisible();
  await expect(independent.getByRole("button", { name: "Aprobar", exact: true })).toBeDisabled();
  await independent.getByRole("button", { name: "Rechazar", exact: true }).click();
  const rejection = page.getByRole("dialog", { name: "Rechazar: Transportista sin certificado" });
  await rejection.getByRole("button", { name: "Confirmar" }).click();
  expect(decisions).toHaveLength(1);
  await rejection.getByLabel("Motivo").fill("Falta el certificado.");
  await rejection.getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => decisions).toEqual([
    { key: "tax-1/approve", body: {} }, { key: "tax-2/reject", body: { reason: "Falta el certificado." } },
  ]);
});

test("driver and policy details share the inline PDF viewer and fallback link", async ({ page, context }) => {
  await login(context, true);
  await page.route("**/__policy.pdf", (route) => route.fulfill({ contentType: "application/pdf", body: "%PDF-1.4\n" }));
  for (const [path, title] of [["/admin/documentos?detail=doc-1", "Certificado PDF"], ["/admin/polizas?detail=pol-1", "Póliza PDF"]]) {
    await page.goto(path);
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByTitle(title)).toBeVisible();
    const fallback = drawer.getByRole("link", { name: "Abrir en otra pestaña" });
    await expect(fallback).toHaveAttribute("href", /__policy\.pdf$/);
    await expect(fallback).toHaveAttribute("rel", "noopener noreferrer");
  }
  const policy = page.getByRole("dialog", { name: "POL-pol-1" });
  for (const value of ["Seguros Andes", "POL-pol-1", "01-11-2026", "01-11-2027"]) {
    await expect(policy.getByText(value, { exact: true }).last()).toBeVisible();
  }
});
