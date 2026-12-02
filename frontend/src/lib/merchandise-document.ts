import { authenticatedApiFetch } from "@/lib/auth/account-api";

// Mirrors the backend (MERCHANDISE_DOCUMENT_MAX_BYTES default and the PDF/JPEG/PNG/WebP magic-byte check).
export const MERCHANDISE_DOCUMENT_MAX_BYTES = 5 * 1024 * 1024;
export const MERCHANDISE_DOCUMENT_ACCEPT = "application/pdf,image/jpeg,image/png,image/webp";
const TYPES: readonly string[] = ["application/pdf", "image/jpeg", "image/png", "image/webp"];
export const MERCHANDISE_MISSING_MESSAGE = "Falta la guía de despacho o factura de la mercadería.";

export type MerchandiseDocumentSide = "customer" | "provider";
export type MerchandiseDocumentLink = { url: string; expiresAt: string; kind: "pdf" | "image" };

export function merchandiseDocumentRejection(document: Pick<File, "type" | "size">): string | null {
  if (!TYPES.includes(document.type)) return "El documento debe ser un PDF, JPEG, PNG o WebP.";
  if (document.size > MERCHANDISE_DOCUMENT_MAX_BYTES) return "El documento supera el tamaño máximo de 5 MB.";
  return null;
}

export function merchandiseStartError(status: number, detail: string | null) {
  return status === 409 && detail === MERCHANDISE_MISSING_MESSAGE ? detail : null;
}

function path(side: MerchandiseDocumentSide, serviceId: string) {
  return `/api/${side}/services/${encodeURIComponent(serviceId)}/merchandise-document`;
}

export function requestMerchandiseDocumentLink(token: string, side: MerchandiseDocumentSide, serviceId: string) {
  return authenticatedApiFetch(path(side, serviceId), token, process.env.NEXT_PUBLIC_API_URL,
    { headers: { Accept: "application/json" }, cache: "no-store" });
}

export function uploadMerchandiseDocument(token: string, serviceId: string, document: File) {
  const body = new FormData();
  body.append("document", document);
  return authenticatedApiFetch(path("customer", serviceId), token, process.env.NEXT_PUBLIC_API_URL,
    { method: "POST", headers: { Accept: "application/json" }, body });
}
