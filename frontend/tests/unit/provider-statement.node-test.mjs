import assert from "node:assert/strict";
import { test } from "node:test";
import {
  currentMonth, monthRange, statementAmountLabel, statementCsvFilename, statementMonthOptions, statementQuery, statementStateLabel,
} from "../../src/lib/provider-statement.ts";

test("labels every statement state in Spanish", () => {
  assert.deepEqual(
    ["pagado", "por_liberar", "retenido", "reembolsado"].map(statementStateLabel),
    ["Pagado", "Por liberar", "Retenido por reclamo", "Reembolsado"],
  );
});

test("month range covers the whole calendar month, leap years included", () => {
  assert.deepEqual(monthRange("2026-10"), { from: "2026-10-01", to: "2026-10-31" });
  assert.deepEqual(monthRange("2026-11"), { from: "2026-11-01", to: "2026-11-30" });
  assert.deepEqual(monthRange("2028-02"), { from: "2028-02-01", to: "2028-02-29" });
  assert.equal(monthRange("2026-13"), null);
  assert.equal(monthRange(""), null);
});

test("query string carries the period and paging, and is empty without either", () => {
  assert.equal(statementQuery("2026-10", { limit: 20, offset: 40 }), "?from=2026-10-01&to=2026-10-31&limit=20&offset=40");
  assert.equal(statementQuery("2026-10"), "?from=2026-10-01&to=2026-10-31");
  assert.equal(statementQuery(""), "");
});

test("csv filename and current month are stable", () => {
  assert.equal(statementCsvFilename("2026-10"), "estado-de-cuenta-2026-10.csv");
  assert.equal(statementCsvFilename(""), "estado-de-cuenta.csv");
  assert.equal(currentMonth(new Date(2026, 10, 29)), "2026-11");
});

test("marks estimated amounts and leaves stored amounts alone", () => {
  assert.equal(statementAmountLabel("$9.000", true), "$9.000 (estimado)");
  assert.equal(statementAmountLabel("$9.000", false), "$9.000");
});

test("month options are newest first with Spanish labels, whatever the browser locale", () => {
  assert.deepEqual(statementMonthOptions(new Date(2026, 11, 15), 3), [
    { value: "2026-12", label: "diciembre de 2026" },
    { value: "2026-11", label: "noviembre de 2026" },
    { value: "2026-10", label: "octubre de 2026" },
  ]);
  assert.deepEqual(statementMonthOptions(new Date(2027, 0, 1), 2).map((option) => option.value), ["2027-01", "2026-12"]);
});
