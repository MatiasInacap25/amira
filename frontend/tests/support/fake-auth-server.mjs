import { createServer } from "node:http";
import { generateKeyPairSync, randomUUID, sign } from "node:crypto";

const host = "127.0.0.1";
const port = Number(process.env.AMIRA_TEST_AUTH_PORT ?? 54329);
const issuer = `http://${host}:${port}/auth/v1`;
const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const publicJwk = { ...publicKey.export({ format: "jwk" }), kid: "amira-e2e", alg: "RS256", use: "sig" };

const user = {
  id: "user-confirmed-e2e",
  aud: "authenticated",
  role: "authenticated",
  email: "confirmed@example.test",
  email_confirmed_at: "2026-10-01T12:00:00.000Z",
  confirmed_at: "2026-10-01T12:00:00.000Z",
  app_metadata: { provider: "email", providers: ["email"] },
  user_metadata: {},
  created_at: "2026-10-01T11:00:00.000Z",
  factors: [],
};

function base64url(value) {
  return Buffer.from(typeof value === "string" ? value : JSON.stringify(value)).toString("base64url");
}

function makeToken() {
  const issuedAt = Math.floor(Date.now() / 1000);
  const header = base64url({ alg: "RS256", typ: "JWT", kid: "amira-e2e" });
  const payload = base64url({
    iss: issuer,
    jti: randomUUID(),
    sub: user.id,
    aud: "authenticated",
    role: "authenticated",
    email: user.email,
    aal: "aal1",
    iat: issuedAt,
    exp: issuedAt + 3600,
  });
  const content = `${header}.${payload}`;
  return `${content}.${sign("RSA-SHA256", Buffer.from(content), privateKey).toString("base64url")}`;
}

function send(response, status, body) {
  response.writeHead(status, {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "apikey, authorization, content-type, x-client-info",
    "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
    "Content-Type": "application/json",
  });
  response.end(body === undefined ? "" : JSON.stringify(body));
}

const adminTokens = new Set();
const adminProvider = {
  id: "56789012-1234-4234-8234-123456789abc", name: "Transportista de prueba",
  kind: "company", company_tax_id: "76123456-0", owner: "Dueña de prueba", owner_email: "dispatch_ops@example.test",
  published: true, status: "active", tax_status: "pending", tax_review_pending: false, description: "Traslados y mudanzas", drivers: 1, vehicles: 1, services: 2,
  commune_code: "13123", commune_name: "Providencia", region_name: "Región Metropolitana",
};

const server = createServer((request, response) => {
  const url = new URL(request.url ?? "/", issuer);
  if (request.method === "OPTIONS") return send(response, 204);
  if (url.pathname === "/__health" && request.method === "GET") return send(response, 200, { ok: true });
  if (url.pathname === "/api/locations" && request.method === "GET") return send(response, 200, { regions: [
    { code: "13", name: "Región Metropolitana", communes: [{ code: "13123", name: "Providencia" }, { code: "13101", name: "Santiago" }] },
  ] });
  if (url.pathname === "/__admin_session" && request.method === "GET") {
    const admin = url.searchParams.get("admin") === "true";
    const token = makeToken();
    if (admin) adminTokens.add(token);
    return send(response, 200, { access_token: token, refresh_token: "fake-admin-refresh", expires_at: Math.floor(Date.now() / 1000) + 3600, user });
  }
  if (url.pathname.startsWith("/api/admin/") && request.method === "GET") {
    const token = request.headers.authorization?.replace(/^Bearer /, "");
    if (!token) return send(response, 401, {});
    if (!adminTokens.has(token)) return send(response, 403, { detail: "Admin access required." });
    if (url.pathname === "/api/admin/me") return send(response, 200, { user_id: user.id, email: user.email });
    if (url.pathname === "/api/admin/badges") return send(response, 200, { documentos: 2, reclamos: 1, "cuentas-bancarias": 0, polizas: 1, desembolsos: 0 });
    if (url.pathname === "/api/admin/finance/summary") return send(response, 200, {
      collected: 80000, refunded: 0, net_collected: 80000, payout_due: 72000, payout_due_count: 1,
      payout_blocked_count: 0, payout_paid: 0, commission_gross: 8000, commission_net: 6723, commission_iva: 1277,
      platform_iva: 1277, retained_net: 0, retained_iva: 0,
      service_counts: { in_progress: 0, completed: 1, cancelled: 0 }, pending: { documentos: 2, reclamos: 1 },
    });
    if (url.pathname === "/api/admin/finance/timeseries") return send(response, 200, [
      { day: url.searchParams.get("to"), collected: 80000, commission: 8000 },
    ]);
    if (url.pathname === "/api/admin/finance/movements") return send(response, 200, []);
    if (url.pathname === "/api/admin/finance/providers") return send(response, 200, [
      { provider: "Transportista de prueba", services: 1, gross: 80000, commission: 8000, commission_iva: 1277, net_paid: 0 },
    ]);
    if (url.pathname === "/api/admin/configuration") return send(response, 200, {
      app_env: "test", commission_percent: 15, claim_window_hours: 24, payment_adapter: "simulated", payout_adapter: "simulated",
      admins: [{ user_id: user.id, email: user.email }],
    });
    if (url.pathname.startsWith("/api/admin/review/tax-data")) {
      const summaries = [
        { id: "tax-1", name: "Transportista tributario", kind: "company", tax_id: "76111222-3", status: "pending" },
        { id: "tax-2", name: "Transportista sin certificado", kind: "independent_driver", tax_id: "11111111-1", status: "pending" },
        { id: "tax-3", name: "Fletes aprobados", kind: "company", status: "verified" },
      ];
      const id = url.pathname.split("/")[5];
      if (id) {
        const summary = summaries.find((item) => item.id === id);
        if (!summary) return send(response, 404, {});
        const signed = (path, kind) => ({ url: `${url.origin}/${path}?token=test`, kind, expires_in: 60 });
        const attached = id === "tax-1";
        return send(response, 200, {
          ...summary, legal_name: attached ? "Transportes Tributarios SpA" : "Dana Test",
          activity_code: "492300", activity_description: "Transporte de carga",
          tax_address: "Calle de prueba 10", activity_start_date: "2021-06-01",
          boleta_enabled_declared: true, boleta_enabled_declared_at: "2026-11-30T12:00:00Z",
          has_activity_certificate: attached, activity_certificate: attached ? signed("__policy.pdf", "pdf") : null,
          has_evidence: attached, boleta_evidence: attached ? signed("__boleta-image", "image") : null,
        });
      }
      const status = url.searchParams.get("status");
      const items = summaries.filter((item) => !status || item.status === status);
      return send(response, 200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (url.pathname.startsWith("/api/admin/review/insurance-policies")) {
      const item = (id, provider) => ({ id, provider, provider_id: "provider-1", insurer: "Seguros Andes", policy_number: `POL-${id}`,
        coverage_type: "carga", insured_amount: 50000000, valid_from: "2026-11-01", valid_to: "2027-11-01", status: "pending",
        rejection_reason: null, reviewed_at: null, created_at: "2026-11-28T12:00:00Z" });
      const items = [item("pol-1", "Transportes Norte"), item("pol-2", "Fletes Sur")];
      const id = url.pathname.split("/")[5];
      return id ? send(response, 200, { ...items.find((entry) => entry.id === id), pdf_url: `${url.origin}/__policy.pdf`, pdf_url_expires_in: 300 })
        : send(response, 200, { items, total: 2, limit: 20, offset: 0 });
    }
    if (url.pathname.startsWith("/api/admin/review/documents")) {
      const item = (id, name) => ({ id, driver: name, status: "in_review", document_type: "driver_record",
        created_at: "2026-11-23T12:00:00Z", annotations: [{ register: "Registro", fines: 1 }] });
      const items = [item("doc-1", "Conductor de prueba"), item("doc-2", "Segundo conductor")];
      const id = url.pathname.split("/")[5];
      return id ? send(response, 200, { ...items.find((entry) => entry.id === id), pdf_url: `${url.origin}/__policy.pdf`, pdf_url_expires_in: 300 })
        : send(response, 200, { items, total: 2, limit: 20, offset: 0 });
    }
    if (url.pathname.startsWith("/api/admin/operations/chats")) {
      const item = { id: "chat-1", participants: "Cliente, Conductor", has_claim: false, messages: 1 };
      return url.pathname.endsWith("/chat-1") ? send(response, 200, item)
        : send(response, 200, { items: [item], total: 1, limit: 20, offset: 0 });
    }
    if (["/api/admin/transactions/payout-candidates", "/api/admin/transactions/payouts"].includes(url.pathname)) {
      return send(response, 200, { items: [], total: 0, limit: 20, offset: 0 });
    }
    if (url.pathname.startsWith("/api/admin/catalog/")) {
      const items = url.pathname.endsWith("/roles") ? [{ id: "user:fixture", name: "Cliente", code: "client", kind: "user" }] : [];
      return send(response, 200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (url.pathname === "/api/admin/operations/requests") {
      return send(response, 200, { items: [], total: 0, limit: 20, offset: 0 });
    }
    if (url.pathname === "/api/admin/operations/requests/request-1") {
      return send(response, 200, { id: "request-1", customer: "Cliente de prueba", quotes: 0, linked_quotes: [] });
    }
    if (url.pathname === "/api/admin/transactions/payments") {
      const items = [{
        id: "12345678-1234-4234-8234-123456789abc", service_id: "23456789-1234-4234-8234-123456789abc",
        quotation_id: "34567890-1234-4234-8234-123456789abc", external_id: "45678901-1234-4234-8234-123456789abc",
        customer: "Cliente de prueba", provider: "Transportista de prueba", amount: 80000, net: 67227, iva: 12773,
        status: "approved", payment_provider: "simulated", created_at: "2026-11-20T14:00:00Z", confirmed_at: "2026-11-20T14:05:00Z",
      }];
      return send(response, 200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (url.pathname === "/api/admin/people/providers" || url.pathname === "/api/admin/people/providers/provider-1" || url.pathname === "/api/admin/people/providers/provider-2") {
      const first = { id: "provider-1", name: "Transportista tributario", kind: "company",
        company_tax_id: "76111222-3", published: true, status: "active", tax_status: "pending", tax_review_pending: true };
      const second = { id: "provider-2", name: "Transportista sin enviar", kind: "independent_driver",
        published: false, status: "active", tax_status: "not_submitted", tax_review_pending: false };
      const detail = url.pathname.split("/")[5];
      if (detail === second.id) return send(response, 200, { ...second, tax_data: { has_evidence: false, evidence_url: null } });
      if (detail === first.id) return send(response, 200, { ...first, tax_data: {
        legal_name: "Transportes Tributarios SpA", tax_id: "76111222-3", activity_code: "492300",
        activity_description: "TRANSPORTE_CARGA", tax_address: "Calle de prueba 10",
        tax_commune_code: "13101", commune_name: "Santiago", region_name: "Región Metropolitana", activity_start_date: "2021-06-01", declares_active_activities: true,
        boleta_enabled_declared: true, boleta_enabled_declared_at: "2026-11-30T12:00:00Z",
        has_evidence: true, evidence_url: "https://storage.example.test/boleta.pdf?token=test",
      }, contract_acceptance: { version: "2026-12-02", accepted_at: "2026-11-29T15:30:00Z", ip: "203.0.113.9", current: true },
      counting_policy: { id: "pol-9", insurer: "Seguros Andes", policy_number: "POL-9", coverage_type: "carga", insured_amount: 50000000,
        valid_from: "2026-11-01", valid_to: "2027-11-01" } });
      const status = url.searchParams.get("tax_status");
      const items = [adminProvider, first, second].filter((row) => !status || row.tax_status === status);
      return send(response, 200, { items, total: items.length, limit: 20, offset: 0 });
    }
    if (url.pathname === `/api/admin/people/providers/${adminProvider.id}`) return send(response, 200, adminProvider);
    if (url.pathname === "/api/admin/people/drivers") {
      const driver = { id: "driver-1", name: "Conductor de prueba", national_id: "12345678-9", email: "driver@example.test",
        kind: "independent", verification: "verified", services: 3, last_service: "2026-11-23T12:00:00Z" };
      return send(response, 200, { items: [driver], total: 1, limit: 20, offset: 0 });
    }
    if (url.pathname === "/api/admin/people/drivers/driver-1") return send(response, 200, {
      id: "driver-1", name: "Conductor de prueba", national_id: "12345678-9", email: "driver@example.test",
      kind: "independent", verification: "verified", services: 3, last_service: "2026-11-23T12:00:00Z",
      verifications: [{ id: "verification-1", status: "verified", created_at: "2026-11-20T12:00:00Z" }], assignments: [],
    });
    if (url.pathname === "/api/admin/people/customers") return send(response, 200, { items: [], total: 0, limit: 20, offset: 0 });
    if (url.pathname === "/api/admin/audit") {
      const action = url.searchParams.get("action") ?? "rating.show";
      const items = [{ id: "audit-1", admin_user_id: user.id, action, entity_type: "rating", entity_id: "rating-1", reason: "Fixture", created_at: "2026-11-20T14:00:00Z" }];
      return send(response, 200, { items, total: 1, limit: 20, offset: 0 });
    }
  }
  if (url.pathname === "/auth/v1/.well-known/jwks.json" && request.method === "GET") {
    return send(response, 200, { keys: [publicJwk] });
  }
  if (url.pathname === "/auth/v1/signup" && request.method === "POST") {
    return send(response, 200, { user: { ...user, email_confirmed_at: null, confirmed_at: null }, session: null });
  }
  if (url.pathname === "/auth/v1/token" && request.method === "POST" && url.searchParams.get("grant_type") === "pkce") {
    let body = "";
    request.on("data", (chunk) => { body += chunk; });
    request.on("end", () => {
      const parsed = JSON.parse(body || "{}");
      if (parsed.auth_code !== "valid-confirmation-code" || !parsed.code_verifier) {
        return send(response, 400, { code: "bad_code_verifier", msg: "Invalid confirmation code." });
      }
      return send(response, 200, {
        access_token: makeToken(),
        token_type: "bearer",
        expires_in: 3600,
        expires_at: Math.floor(Date.now() / 1000) + 3600,
        refresh_token: "fake-confirmed-refresh-token",
        user,
      });
    });
    return;
  }
  if (url.pathname === "/auth/v1/user" && request.method === "GET") {
    return send(response, 200, user);
  }
  if (url.pathname === "/auth/v1/factors" && request.method === "GET") {
    return send(response, 200, { all: [], phone: [], totp: [] });
  }
  if (url.pathname === "/auth/v1/logout" && request.method === "POST") return send(response, 204);
  return send(response, 404, { message: `Unexpected local fake auth request: ${request.method} ${url.pathname}` });
});

server.listen(port, host);
