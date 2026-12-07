import { maskEmail, maskRut } from "../privacy/mask.ts";

const money = new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP" });
const time = new Intl.DateTimeFormat("es-CL", {
  timeZone: "America/Santiago", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export function adminMoney(amount: number | null | undefined) {
  return amount == null ? "Sin dato" : money.format(amount);
}

export function adminDate(value: string | null | undefined) {
  if (!value) return "Sin dato";
  // Date-only values (YYYY-MM-DD) are calendar days: parsing them as instants would shift them in Chile time.
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value.split("-").reverse().join("-");
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Sin dato";
  const parts = Object.fromEntries(time.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${parts.day}-${parts.month}-${parts.year} ${parts.hour}:${parts.minute}`;
}

export function adminRut(value: string | null | undefined) {
  if (!value) return "Sin dato";
  return maskRut(value);
}

export function adminEmail(value: string | null | undefined) {
  if (!value) return "Sin dato";
  return maskEmail(value);
}
