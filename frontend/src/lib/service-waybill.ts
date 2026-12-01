import { authenticatedApiFetch } from "@/lib/auth/account-api";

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
  signatures: { role: Party; userId: string; name: string; signedAt: string }[];
};

export function requestWaybill(token: string, side: WaybillSide, serviceId: string, init?: RequestInit) {
  const prefix = side === "admin" ? "/api/admin/operations" : `/api/${side}`;
  return authenticatedApiFetch(`${prefix}/services/${encodeURIComponent(serviceId)}/waybill`,
    token, process.env.NEXT_PUBLIC_API_URL, init);
}

export function waybillStartError(status: number, detail: string | null) {
  return status === 409 && detail === "Falta firmar la carta de porte." ? detail : null;
}
