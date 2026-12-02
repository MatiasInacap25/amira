"use client";

import { SignedDocument } from "@/components/shared/signed-document";
import { useRef, useState, type ChangeEvent } from "react";
import { sendWithTokenRetry } from "@/lib/customer-request-retry";
import { readAccessToken, refreshAccessToken } from "@/lib/customer-session";
import { parseServiceResponse, ServiceRequestError } from "@/lib/marketplace-api";
import {
  MERCHANDISE_DOCUMENT_ACCEPT, merchandiseDocumentRejection, requestMerchandiseDocumentLink, uploadMerchandiseDocument,
  type MerchandiseDocumentLink, type MerchandiseDocumentSide,
} from "@/lib/merchandise-document";
import { formatServiceDateTime } from "@/lib/service-status";

type Props = {
  serviceId: string;
  side: MerchandiseDocumentSide;
  uploadedAt: string | null;
  // The customer can add or replace the document only while the service is confirmed.
  canUpload: boolean;
  onChanged: () => void;
};

const LOAD_ERROR = "No pudimos abrir el documento. Inténtalo nuevamente.";
const UPLOAD_ERROR = "No pudimos subir el documento. Inténtalo nuevamente.";

/** Guía de despacho or factura of a merchandise service. Request a signed link on demand. */
export function ServiceMerchandiseDocument({ serviceId, side, uploadedAt, canUpload, onChanged }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [link, setLink] = useState<MerchandiseDocumentLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function open() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await sendWithTokenRetry((token) => requestMerchandiseDocumentLink(token, side, serviceId), readAccessToken, refreshAccessToken);
      setLink(await parseServiceResponse<MerchandiseDocumentLink>(response));
    } catch {
      setError(LOAD_ERROR);
    } finally {
      setBusy(false);
    }
  }

  async function choose(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file || busy) return;
    const rejection = merchandiseDocumentRejection(file);
    if (rejection) { setError(rejection); return; }
    setBusy(true);
    setError("");
    try {
      const response = await sendWithTokenRetry((token) => uploadMerchandiseDocument(token, serviceId, file), readAccessToken, refreshAccessToken);
      await parseServiceResponse(response);
      setLink(null);
      onChanged();
    } catch (cause) {
      setError(cause instanceof ServiceRequestError && cause.status === 409 && cause.detail ? cause.detail : UPLOAD_ERROR);
    } finally {
      setBusy(false);
    }
  }

  const customer = side === "customer";
  return <section aria-label="Guía de despacho o factura" className="waybill-panel">
    <h2>Guía de despacho o factura</h2>
    {customer && <p>La emite el dueño de la mercadería. El conductor debe llevarla durante el traslado.</p>}
    {uploadedAt && <p>Documento subido el {formatServiceDateTime(uploadedAt)}.</p>}
    {!uploadedAt && !customer && <p>Falta la guía o factura del cliente.</p>}
    {uploadedAt && <button className="button button-secondary" disabled={busy} onClick={() => void open()} type="button">
      {customer ? "Ver documento" : "Ver guía o factura"}
    </button>}
    {uploadedAt && link && <SignedDocument title="Vista previa de la guía o factura" url={link.url}
      kind={link.kind} expiresAt={link.expiresAt} empty="Sin documento disponible." />}
    {customer && canUpload && <>
      <input accept={MERCHANDISE_DOCUMENT_ACCEPT} aria-label="Archivo de la guía de despacho o factura" disabled={busy} hidden
        onChange={(event) => void choose(event)} ref={input} type="file" />
      <button className="button button-primary" disabled={busy} onClick={() => input.current?.click()} type="button">
        {uploadedAt ? "Reemplazar documento" : "Subir documento"}
      </button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
