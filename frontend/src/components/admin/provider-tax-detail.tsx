import { adminDate, adminRut } from "@/lib/admin/formatters";

const fields = [
  ["legal_name", "Razón social o nombre legal"],
  ["tax_id", "RUT tributario"],
  ["activity_code", "Código de giro"],
  ["activity_description", "Descripción del giro"],
  ["tax_address", "Dirección tributaria"],
  ["tax_commune_code", "Código de comuna tributaria"],
  ["activity_start_date", "Fecha de inicio de actividades"],
  ["declares_active_activities", "Declaración de inicio de actividades vigente"],
  ["reviewed_at", "Fecha de revisión"],
  ["rejection_reason", "Motivo de rechazo"],
] as const;

export function ProviderTaxDetail({ data }: { data: unknown }) {
  if (!data || typeof data !== "object") return null;
  const tax = data as Record<string, unknown>;

  return <section className="admin-card mb-4">
    <h3 className="font-semibold">Datos tributarios</h3>
    <dl className="grid gap-2">
      {fields.map(([key, label]) => {
        const value = tax[key];
        const display = typeof value === "boolean" ? (value ? "Sí" : "No")
          : typeof value !== "string" || !value ? "Sin dato"
          : key === "tax_id" ? adminRut(value) : key === "reviewed_at" ? adminDate(value) : value;
        return <div key={key}><dt className="font-semibold">{label}</dt><dd className="break-words">{display}</dd></div>;
      })}
    </dl>
  </section>;
}
