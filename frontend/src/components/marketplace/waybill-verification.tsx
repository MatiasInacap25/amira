"use client";

import { useQuery } from "@tanstack/react-query";
import { parseServiceResponse, ServiceRequestError } from "@/lib/marketplace-api";
import { requestPublicWaybill, type PublicWaybillVerification } from "@/lib/service-waybill";
import { formatServiceDateTime } from "@/lib/service-status";

const ROLES = { customer: "Cargador", provider: "Porteador" } as const;

export function WaybillVerification({ token }: { token: string }) {
  const query = useQuery({
    queryKey: ["public-waybill", token],
    queryFn: ({ signal }) => requestPublicWaybill(token, { signal }).then((response) => parseServiceResponse<PublicWaybillVerification>(response)),
    gcTime: 0,
    retry: false,
  });
  const data = query.data;
  const notFound = query.error instanceof ServiceRequestError && query.error.status === 404;
  return <main className="waybill-verify-page">
    <article className="waybill-verify-card">
      <h1>Verificación de carta de porte</h1>
      {query.isPending && <p role="status">Verificando carta de porte…</p>}
      {notFound && <p role="alert">No encontramos esta carta de porte.</p>}
      {query.isError && !notFound && <p role="alert">No pudimos verificar la carta de porte. <button type="button" onClick={() => void query.refetch()}>Reintentar</button></p>}
      {data && <>
        <p role="status" className={data.unmodified ? "waybill-verify-ok" : "waybill-verify-bad"}>{data.message}</p>
        <dl className="waybill-facts">
          <div><dt>N.º</dt><dd>{data.number}</dd></div>
          <div><dt>Fecha de emisión</dt><dd>{formatServiceDateTime(data.issuedAt)}</dd></div>
          <div><dt>Estado</dt><dd>{data.status}</dd></div>
          <div><dt>Origen</dt><dd>{data.originCommune ?? "No informado"}</dd></div>
          <div><dt>Destino</dt><dd>{data.destinationCommune ?? "No informado"}</dd></div>
          <div><dt>Código de verificación</dt><dd>{data.verificationCode}</dd></div>
          {data.signatures.map((signature) => <div key={signature.role}>
            <dt>Firma del {ROLES[signature.role].toLowerCase()}</dt>
            <dd>{signature.name}</dd><dd>{formatServiceDateTime(signature.signedAt)}</dd>
          </div>)}
        </dl>
      </>}
    </article>
  </main>;
}
