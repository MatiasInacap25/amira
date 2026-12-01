import { authenticatedApiFetch, resolveApiBaseUrl } from "@/lib/auth/account-api";

export type WaybillSide = "customer" | "provider" | "admin";
type Party = Exclude<WaybillSide, "admin">;
type WaybillPerson = { name: string; rut: string | null; address: string | null };

export type Waybill = {
  number: string;
  revision: string;
  canSign: boolean;
  content: {
    customer: WaybillPerson;
    carrier: WaybillPerson;
    consignee: WaybillPerson;
    description: string | null;
    weightKg: string | null;
    packageCount: number | null;
    origin: string | null;
    destination: string | null;
    deliveryAt: string | null;
    freightPrice: string | null;
    payer: string;
    issuePlace: string | null;
    issuedAt: string;
    assignments: { driver: string | null; plate: string | null }[];
  };
  signatures: { role: Party; userId: string; name: string; rut?: string | null; signedAt: string }[];
  // Null until the carta is frozen (first signature).
  verificationHash?: string | null;
  verificationCode?: string | null;
  verificationToken?: string | null;
};

export type PublicWaybillVerification = {
  number: string;
  issuedAt: string;
  status: string;
  signatures: { role: Party; name: string; signedAt: string }[];
  originCommune: string | null;
  destinationCommune: string | null;
  verificationCode: string;
  verificationHash: string;
  unmodified: boolean;
  message: string;
};

// First 12 hex characters of the SHA-256, uppercase, grouped as XXXX-XXXX-XXXX (same rule as the backend).
export function formatVerificationCode(hash: string | null | undefined): string | null {
  if (!hash) return null;
  const head = hash.slice(0, 12).toUpperCase();
  return `${head.slice(0, 4)}-${head.slice(4, 8)}-${head.slice(8, 12)}`;
}

export function waybillVerificationUrl(siteUrl: string, token: string): string {
  return `${siteUrl.replace(/\/+$/, "")}/verificar/carta/${encodeURIComponent(token)}`;
}

// Public endpoint: no credentials are sent.
export function requestPublicWaybill(token: string, init?: RequestInit) {
  return fetch(`${resolveApiBaseUrl(process.env.NEXT_PUBLIC_API_URL)}/api/public/waybills/${encodeURIComponent(token)}`, {
    ...init, headers: { Accept: "application/json" }, cache: "no-store",
  });
}

export function requestWaybill(token: string, side: WaybillSide, serviceId: string, init?: RequestInit) {
  const prefix = side === "admin" ? "/api/admin/operations" : `/api/${side}`;
  return authenticatedApiFetch(`${prefix}/services/${encodeURIComponent(serviceId)}/waybill`,
    token, process.env.NEXT_PUBLIC_API_URL, init);
}

export function waybillStartError(status: number, detail: string | null) {
  return status === 409 && detail === "Falta firmar la carta de porte." ? detail : null;
}
