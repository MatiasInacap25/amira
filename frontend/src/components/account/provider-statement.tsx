"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { formatClp } from "@/lib/chat-quotations";
import { requestStatement, requestStatementCsv, statementErrorMessage } from "@/lib/provider-statement-api";
import {
  currentMonth,
  STATEMENT_EMPTY,
  STATEMENT_NOTE,
  STATEMENT_PAGE_SIZE,
  statementAmountLabel,
  statementCsvFilename,
  statementMonthOptions,
  statementStateLabel,
  type StatementRow,
} from "@/lib/provider-statement";
import { formatServiceDateTime, serviceRouteLabel } from "@/lib/service-status";

const SHORT_DATE = new Intl.DateTimeFormat("es-CL", { dateStyle: "medium", timeZone: "America/Santiago" });

function shortDate(value: string | null) {
  return value ? SHORT_DATE.format(new Date(value)) : "—";
}

function Totals({ totals }: { totals: { collected: number; commission: number; transferred: number; pendingRelease: number; withheld: number } }) {
  const cards: Array<[string, number]> = [
    ["Cobrado", totals.collected],
    ["Comisión Amira", totals.commission],
    ["Transferido", totals.transferred],
    ["Por liberar", totals.pendingRelease],
    ["Retenido por reclamo", totals.withheld],
  ];
  return (
    <dl aria-label="Totales del período" className="statement-totals">
      {cards.map(([label, amount]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{formatClp(amount)}</dd>
        </div>
      ))}
    </dl>
  );
}

function StatementTableRow({ row }: { row: StatementRow }) {
  const refunded = row.refunded > 0 ? ` · reembolsado ${formatClp(row.refunded)}` : "";
  return (
    <tr>
      <td>{shortDate(row.paidAt)}</td>
      <td>
        <Link href={`/cuenta/servicios/${row.serviceId}`}>{row.serviceTypeName}</Link>
        <span className="statement-route">
          {serviceRouteLabel(row.originCommune, row.destinationCommune)} · {formatServiceDateTime(row.serviceAt)}
        </span>
      </td>
      <td>{formatClp(row.collected)}</td>
      <td>{statementAmountLabel(formatClp(row.commission), row.estimated)}</td>
      <td>{statementAmountLabel(formatClp(row.transferred), row.estimated)}</td>
      <td>
        <span className={`statement-chip statement-chip-${row.state}`}>{statementStateLabel(row.state)}</span>
        <span className="statement-route">{row.payoutDate ? `Transferido ${shortDate(row.payoutDate)}` : ""}{refunded}</span>
      </td>
    </tr>
  );
}

export function ProviderStatement({ token }: { token: string }) {
  const [month, setMonth] = useState(currentMonth());
  const [offset, setOffset] = useState(0);
  const [downloadError, setDownloadError] = useState("");
  const statement = useQuery({
    queryKey: ["provider-statement", token, month, offset],
    queryFn: ({ signal }) => requestStatement(token, month, { limit: STATEMENT_PAGE_SIZE, offset }, signal),
    retry: false,
  });

  async function download() {
    setDownloadError("");
    try {
      const blob = await requestStatementCsv(token, month);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = statementCsvFilename(month);
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      setDownloadError(statementErrorMessage(error));
    }
  }

  const data = statement.data;
  return (
    <>
      <div className="statement-toolbar">
        <label>
          Mes
          <select onChange={(event) => { setMonth(event.target.value); setOffset(0); }} value={month}>
            {month === "" && <option value="">Todo el historial</option>}
            {statementMonthOptions().map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
        <button className="button button-secondary" disabled={month === ""} onClick={() => { setMonth(""); setOffset(0); }} type="button">
          Ver todo el historial
        </button>
        <button className="button button-primary" onClick={() => void download()} type="button">Descargar CSV</button>
      </div>
      {downloadError && <p role="alert" className="auth-error">{downloadError}</p>}
      {statement.isPending && <p role="status">Cargando tu estado de cuenta…</p>}
      {statement.isError && (
        <div className="marketplace-state marketplace-error" role="alert">
          <p>{statementErrorMessage(statement.error)}</p>
          <button className="button button-secondary" onClick={() => void statement.refetch()} type="button">Reintentar</button>
        </div>
      )}
      {data && (
        <>
          <Totals totals={data.totals} />
          {data.items.length === 0 ? (
            <p className="account-service-empty" role="status">{STATEMENT_EMPTY}</p>
          ) : (
            <div className="statement-table-wrap">
              <table className="statement-table">
                <thead>
                  <tr><th>Fecha</th><th>Servicio</th><th>Cobrado</th><th>Comisión</th><th>Transferido</th><th>Estado</th></tr>
                </thead>
                <tbody>{data.items.map((row) => <StatementTableRow key={row.serviceId} row={row} />)}</tbody>
              </table>
            </div>
          )}
          {data.total > STATEMENT_PAGE_SIZE && (
            <div className="statement-toolbar">
              <button className="button button-secondary" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - STATEMENT_PAGE_SIZE))} type="button">Anterior</button>
              <button className="button button-secondary" disabled={offset + STATEMENT_PAGE_SIZE >= data.total} onClick={() => setOffset(offset + STATEMENT_PAGE_SIZE)} type="button">Siguiente</button>
            </div>
          )}
        </>
      )}
      <p className="account-service-empty">{STATEMENT_NOTE}</p>
    </>
  );
}
