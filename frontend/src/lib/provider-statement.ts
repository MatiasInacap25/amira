export type StatementState = "pagado" | "por_liberar" | "retenido" | "reembolsado";

export type StatementRow = {
  serviceId: string;
  serviceAt: string | null;
  serviceTypeName: string;
  originCommune: string | null;
  destinationCommune: string | null;
  paidAt: string;
  collected: number;
  commission: number;
  transferred: number;
  refunded: number;
  payoutDate: string | null;
  state: StatementState;
  estimated: boolean;
};

export type StatementTotals = {
  collected: number;
  commission: number;
  transferred: number;
  pendingRelease: number;
  withheld: number;
};

export type StatementPage = { items: StatementRow[]; total: number; limit: number; offset: number; totals: StatementTotals };

export const STATEMENT_PAGE_SIZE = 20;
export const STATEMENT_NOTE = "Pagos simulados en esta demo.";
export const STATEMENT_EMPTY = "Aún no tienes pagos en este período.";

const STATE_LABELS: Record<StatementState, string> = {
  pagado: "Pagado",
  por_liberar: "Por liberar",
  retenido: "Retenido por reclamo",
  reembolsado: "Reembolsado",
};

export function statementStateLabel(state: StatementState): string {
  return STATE_LABELS[state];
}

// Calendar bounds of a "YYYY-MM" month, both inclusive; null for a missing or malformed month (no period filter).
export function monthRange(month: string): { from: string; to: string } | null {
  const match = /^(\d{4})-(0[1-9]|1[0-2])$/.exec(month);
  if (!match) return null;
  const year = Number(match[1]);
  const monthNumber = Number(match[2]);
  const lastDay = new Date(Date.UTC(year, monthNumber, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${String(lastDay).padStart(2, "0")}` };
}

export function currentMonth(now: Date = new Date()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

const MONTH_NAMES = [
  "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
];

// Month choices (newest first) labelled in Spanish; a native month input follows the browser locale instead.
export function statementMonthOptions(now: Date = new Date(), count = 24): { value: string; label: string }[] {
  return Array.from({ length: count }, (_, index) => {
    const date = new Date(now.getFullYear(), now.getMonth() - index, 1);
    return { value: currentMonth(date), label: `${MONTH_NAMES[date.getMonth()]} de ${date.getFullYear()}` };
  });
}

// Query string for the statement endpoints; the CSV export takes the same period but no paging.
export function statementQuery(month: string, paging?: { limit: number; offset: number }): string {
  const params = new URLSearchParams();
  const range = monthRange(month);
  if (range) {
    params.set("from", range.from);
    params.set("to", range.to);
  }
  if (paging) {
    params.set("limit", String(paging.limit));
    params.set("offset", String(paging.offset));
  }
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function statementCsvFilename(month: string): string {
  return monthRange(month) ? `estado-de-cuenta-${month}.csv` : "estado-de-cuenta.csv";
}

// Estimated rows are projections from the current commission, never stored amounts, so the table says so.
export function statementAmountLabel(formatted: string, estimated: boolean): string {
  return estimated ? `${formatted} (estimado)` : formatted;
}
