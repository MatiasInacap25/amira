// Data masking for read-only displays (ISO/IEC 27002 A.8.11). Editable inputs keep the full value.

const MASK = "*";

function formatRut(value: string) {
  const clean = value.replace(/[.\s-]/g, "").toUpperCase();
  if (!/^\d{1,8}[\dK]$/.test(clean)) return value;
  return `${clean.slice(0, -1).replace(/\B(?=(\d{3})+(?!\d))/g, ".")}-${clean.at(-1)}`;
}

/**
 * Rule: format the RUT as 12.345.678-5, keep the last 4 letters/digits (last 3 body digits plus the
 * verifier) and replace every other letter/digit with "*". Separators stay: "12.345.678-5" -> "**.***.678-5".
 * Values with 4 or fewer letters/digits have nothing to hide and are returned formatted. Null, undefined and "" pass through.
 */
export function maskRut<T extends string | null | undefined>(value: T): T | string {
  if (!value) return value;
  const formatted = formatRut(value);
  const total = formatted.replace(/[^0-9A-Za-z]/g, "").length;
  let seen = 0;
  return formatted.replace(/[0-9A-Za-z]/g, (char) => (++seen <= total - 4 ? MASK : char));
}

/**
 * Rule: keep the first and last character of the local part, hide the middle with "***" and keep the domain:
 * "matias@gmail.com" -> "m***s@gmail.com". A one-character local part gives "m***@domain".
 * Without "@" the whole value is treated as the local part. Null, undefined and "" pass through.
 */
export function maskEmail<T extends string | null | undefined>(value: T): T | string {
  if (!value) return value;
  const at = value.lastIndexOf("@");
  const local = at === -1 ? value : value.slice(0, at);
  const domain = at === -1 ? "" : value.slice(at);
  const chars = Array.from(local);
  const masked = chars.length <= 1 ? `${chars[0] ?? ""}***` : `${chars[0]}***${chars.at(-1)}`;
  return `${masked}${domain}`;
}
