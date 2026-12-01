"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { sendWithTokenRetry } from "@/lib/customer-request-retry";
import { readAccessToken, refreshAccessToken } from "@/lib/customer-session";
import { parseServiceResponse, ServiceRequestError } from "@/lib/marketplace-api";
import QRCode from "qrcode";
import { formatVerificationCode, requestWaybill, waybillVerificationUrl, type Waybill, type WaybillSide } from "@/lib/service-waybill";
import { formatServiceDateTime } from "@/lib/service-status";

const NOT_RECORDED = "No informado";
const CURRENCY = new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP" });
const WEIGHT = new Intl.NumberFormat("es-CL", { maximumFractionDigits: 2 });
const ROLES = { customer: "Cargador", provider: "Porteador" } as const;

function loadWaybill(serviceId: string, side: WaybillSide, init?: RequestInit) {
  return sendWithTokenRetry((token) => requestWaybill(token, side, serviceId, init), readAccessToken, refreshAccessToken)
    .then((response) => parseServiceResponse<Waybill>(response));
}

function waybillKey(serviceId: string, side: WaybillSide) {
  return ["service-waybill", serviceId, side] as const;
}

function useWaybill(serviceId: string, side: WaybillSide) {
  return useQuery({
    queryKey: waybillKey(serviceId, side),
    queryFn: ({ signal }) => loadWaybill(serviceId, side, { signal }),
    gcTime: 0,
    retry: false,
  });
}

function date(value: string | null) {
  return value ? formatServiceDateTime(value) : NOT_RECORDED;
}

function WaybillFacts({ waybill, withSignatures = true }: { waybill: Waybill; withSignatures?: boolean }) {
  const item = waybill.content;
  const parties = [
    ["Cargador", item.customer], ["Porteador", item.carrier], ["Consignatario", item.consignee],
  ] as const;
  const cargo = [
    ["Descripción de la carga", item.description], ["Peso total", item.weightKg ? `${WEIGHT.format(Number(item.weightKg))} kg` : null],
    ["Número de bultos", item.packageCount], ["Origen", item.origin], ["Destino", item.destination],
    ["Plazo de entrega", date(item.deliveryAt)], ["Precio del flete (IVA incluido)", item.freightPrice ? CURRENCY.format(Number(item.freightPrice)) : null],
    ["Quién paga", item.payer], ["Lugar de otorgamiento", item.issuePlace], ["Fecha de otorgamiento", date(item.issuedAt)],
  ] as const;
  return <>
    <p>N.º {waybill.number}</p>
    <dl className="waybill-facts">
      {parties.map(([role, person]) => <div key={role}>
        <dt>{role}</dt>
        <dd>{person.name}</dd>
        <dd>RUT: {person.rut || NOT_RECORDED}</dd>
        <dd>Domicilio: {person.address || NOT_RECORDED}</dd>
      </div>)}
      {cargo.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? NOT_RECORDED}</dd></div>)}
      <div><dt>Conductor y patente</dt><dd>{item.assignments.length > 0
        ? item.assignments.map(({ driver, plate }) => [driver, plate].filter(Boolean).join(" · ")).join("; ")
        : NOT_RECORDED}</dd></div>
      {withSignatures && (["customer", "provider"] as const).map((role) => {
        const signature = waybill.signatures.find((entry) => entry.role === role);
        return <div key={role}><dt>Firma del {ROLES[role].toLowerCase()}</dt>
          {signature ? <><dd>{signature.name}</dd><dd>{date(signature.signedAt)}</dd></> : <dd>Pendiente</dd>}
        </div>;
      })}
    </dl>
  </>;
}

const SIGNATURE_NOTICE = "Firmado electrónicamente en Amira (firma electrónica simple, Ley 19.799)";

function WaybillSignatures({ waybill }: { waybill: Waybill }) {
  return <section aria-label="Firmas" className="waybill-signatures">
    <h2>Firmas</h2>
    {(["customer", "provider"] as const).map((role) => {
      const signature = waybill.signatures.find((entry) => entry.role === role);
      return <div key={role} data-testid={`signature-${role}`}>
        <p><strong>{ROLES[role]}</strong></p>
        {signature ? <>
          <p>{signature.name}</p>
          <p>RUT: {signature.rut || NOT_RECORDED}</p>
          <p>{date(signature.signedAt)}</p>
          <p>{SIGNATURE_NOTICE}</p>
        </> : <p>Pendiente de firma</p>}
      </div>;
    })}
  </section>;
}

function QrCode({ value }: { value: string }) {
  const { size, data } = QRCode.create(value, { errorCorrectionLevel: "M" }).modules;
  const margin = 2;
  const cells: string[] = [];
  for (let index = 0; index < data.length; index += 1) {
    if (data[index]) cells.push(`M${(index % size) + margin} ${Math.floor(index / size) + margin}h1v1h-1z`);
  }
  const full = size + margin * 2;
  return <svg className="waybill-qr" viewBox={`0 0 ${full} ${full}`} role="img" aria-label="Código QR de verificación" shapeRendering="crispEdges">
    <rect width={full} height={full} fill="#fff" /><path d={cells.join("")} fill="#000" />
  </svg>;
}

function WaybillVerificationBlock({ waybill }: { waybill: Waybill }) {
  const code = waybill.verificationCode ?? formatVerificationCode(waybill.verificationHash);
  if (!code || !waybill.verificationToken) return null;
  const site = process.env.NEXT_PUBLIC_SITE_URL || window.location.origin;
  return <section aria-label="Verificación" className="waybill-verification">
    <p>Código de verificación: {code}</p>
    <QrCode value={waybillVerificationUrl(site, waybill.verificationToken)} />
    <p>Escanea para verificar esta carta</p>
  </section>;
}

export function ServiceWaybillPanel({ serviceId, side }: { serviceId: string; side: Exclude<WaybillSide, "admin"> }) {
  const queryClient = useQueryClient();
  const query = useWaybill(serviceId, side);
  const [consentedRevision, setConsentedRevision] = useState<string | null>(null);
  const sign = useMutation({
    mutationFn: (revision: string) => loadWaybill(serviceId, side, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: true, revision }),
    }),
    gcTime: 0,
    onSuccess: (waybill) => queryClient.setQueryData(waybillKey(serviceId, side), waybill),
    onError: () => { setConsentedRevision(null); void query.refetch(); },
  });
  const waybill = query.data;
  const signError = sign.error instanceof ServiceRequestError && sign.error.detail
    ? sign.error.detail : "No pudimos registrar la firma. Inténtalo nuevamente.";

  return <section aria-label="Carta de porte" className="waybill-panel">
    <h2>Carta de porte</h2>
    {query.isPending && <p role="status">Cargando carta de porte…</p>}
    {query.isError && <p>No pudimos cargar la carta de porte. <button type="button" onClick={() => void query.refetch()}>Reintentar</button></p>}
    {waybill && <>
      <WaybillFacts waybill={waybill} />
      {waybill.canSign && <div className="waybill-controls">
        <label><input type="checkbox" checked={consentedRevision === waybill.revision} disabled={sign.isPending || query.isFetching}
          onChange={(event) => setConsentedRevision(event.target.checked ? waybill.revision : null)} /> Firmo la carta de porte</label>
        <button className="button button-primary" type="button"
          disabled={sign.isPending || query.isFetching || consentedRevision !== waybill.revision}
          onClick={() => sign.mutate(waybill.revision)}>Firmar</button>
      </div>}
      {sign.isError && <p role="alert">{signError}</p>}
      <Link href={`/cuenta/servicios/${encodeURIComponent(serviceId)}/carta-de-porte?as=${side}`}>Ver carta imprimible</Link>
    </>}
  </section>;
}

export function PrintableServiceWaybill({ serviceId, side }: { serviceId: string; side: WaybillSide }) {
  const query = useWaybill(serviceId, side);
  return <main className="waybill-print-page">
    <article className="document-receipt waybill-print-document">
      <header className="document-receipt-header"><h1>Carta de porte</h1></header>
      {query.isPending && <p role="status">Cargando carta de porte…</p>}
      {query.isError && <p role="alert">No pudimos cargar la carta de porte para esta cuenta.</p>}
      {query.data && <>
        <WaybillFacts waybill={query.data} withSignatures={false} />
        <WaybillSignatures waybill={query.data} />
        <WaybillVerificationBlock waybill={query.data} />
        <p>El conductor debe portar esta carta durante el traslado.</p>
        <div className="document-receipt-actions">
          <button className="button button-primary" onClick={() => window.print()} type="button">Imprimir</button>
        </div>
      </>}
    </article>
  </main>;
}
