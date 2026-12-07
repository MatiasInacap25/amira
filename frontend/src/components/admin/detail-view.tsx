"use client";

import Link from "next/link";
import { adminDate, adminEmail, adminRut } from "@/lib/admin/formatters";
import { signedTaxEvidenceHref } from "@/lib/tax-evidence-link";
import { formatClp } from "@/lib/chat-quotations";
import type { AdminResource, AdminRow } from "@/lib/admin/resources";
import { adminDetailLayouts, liveLocationSection, type DetailField, type DetailSection } from "@/lib/admin/detail-layouts";
import { CopyIdentifier, UUID } from "./copy-identifier";
import { StatusBadge } from "./status-badge";

const enumLabels: Record<string, string> = {
  company: "Empresa", independent_driver: "Conductor independiente", independent: "Independiente",
  active: "Activo", suspended: "Suspendido", blocked: "Bloqueado", disabled: "Deshabilitado",
  in_review: "En revisión", verified: "Verificado", rejected: "Rechazado", missing: "Sin documento",
  pending: "Pendiente", not_submitted: "Sin enviar", approved: "Aprobado", paid: "Pagado", completed: "Completado",
  in_progress: "En curso", disputed: "En reclamo", cancelled: "Cancelado", open: "Abierto",
  resolved: "Resuelto", expired: "Expirado", accepted: "Aceptado", revoked: "Revocado",
  simulated: "Simulado", mercado_pago: "Mercado Pago", customer: "Cliente", provider: "Proveedor",
  admin: "Administrador", criminal_record: "Certificado de antecedentes", driver_record: "Hoja de vida",
  register: "Registro", fines: "Multas", none: "Ninguno", claim: "Reclamo", window: "Plazo vigente",
  bank_account: "Cuenta bancaria", payment: "Pago", true: "Sí", false: "No",
  responsabilidad_civil: "Responsabilidad civil", carga: "Carga",
};

function localized(value: unknown): string {
  if (value === true) return "Sí";
  if (value === false) return "No";
  if (typeof value === "number") return String(value);
  if (typeof value !== "string") return "—";
  return enumLabels[value] ?? value.replaceAll("_", " ");
}

function fieldFor(key: string, resource: AdminResource, field?: DetailField): DetailField {
  if (field) return field;
  const configured = resource.fields.find((candidate) => candidate.key === key);
  if (configured) return configured;
  const label = key.endsWith("_at") ? "Fecha"
    : key.endsWith("_id") || key === "id" ? "Identificador"
      : key === "name" ? "Nombre"
        : key === "status" ? "Estado" : "Dato";
  return { key, label, format: key.endsWith("_at") ? "date" : key === "status" ? "status" : undefined };
}

function linkHref(field: DetailField, row: AdminRow): string | undefined {
  if (!field.link) return undefined;
  const id = row[field.linkKey ?? field.key];
  if (typeof id !== "string" || !id) return undefined;
  const queryKey = field.link === "servicios" ? "detail"
    : field.link === "solicitudes" ? "detail"
      : field.link === "cotizaciones" ? "detail"
        : field.link === "pagos" ? "detail"
          : field.link === "conductores" ? "detail"
            : field.link === "vehiculos" ? "detail"
              : field.link === "proveedores" ? "detail"
                : field.link === "reembolsos" ? "detail"
                  : field.link === "desembolsos" ? "detail"
                    : field.link === "reclamos" ? "detail"
                      : field.link === "chats" ? "detail"
                        : field.link === "rutas-compartidas" ? "detail" : "detail";
  return `/admin/${field.link}?${queryKey}=${encodeURIComponent(id)}`;
}

function FormattedValue({ value, field, row }: { value: unknown; field: DetailField; row: AdminRow }) {
  if (field.format === "taxEvidence") {
    if (value !== true) return <>Sin comprobante</>;
    const href = signedTaxEvidenceHref(row.evidence_url);
    return href ? <a className="underline" href={href} target="_blank" rel="noopener noreferrer">Ver</a> : <>Enlace no disponible</>;
  }
  if (value == null || value === "") return <>—</>;
  if (field.format === "location") {
    const names = [row.commune_name, row.region_name].filter((part): part is string => typeof part === "string" && Boolean(part));
    return names.length ? names.join(", ") : "—";
  }
  if (field.format === "date") return <>{adminDate(String(value))}</>;
  if (field.format === "money") return <>{formatClp(Number(value))}</>;
  if (field.format === "rut") return <>{adminRut(String(value))}</>;
  if (field.format === "email") return <>{adminEmail(String(value))}</>;
  if (field.format === "status") return <StatusBadge status={String(value)} label={localized(value)} />;
  if (field.format === "yesno" || typeof value === "boolean" || field.key === "is_exclusive") {
    return <>{field.key === "is_exclusive" ? value ? "Exclusivo" : "Compartido" : localized(value)}</>;
  }
  if (typeof value === "object") return <>—</>;
  const text = String(value);
  if (UUID.test(text)) {
    return <span className="admin-id-cell" title={text}>{text.slice(0, 8)}…<CopyIdentifier label={field.label} value={text} /></span>;
  }
  return <>{text}</>;
}

function definition(key: string, section: DetailSection, resource: AdminResource): DetailField {
  const configured = section.recordStatus?.key === key ? section.recordStatus
    : section.fields.find((entry) => typeof entry !== "string" && entry.key === key);
  return fieldFor(key, resource, typeof configured === "string" ? undefined : configured);
}

function FieldValue({ name, value, section, resource, row }: {
  name: string; value: unknown; section: DetailSection; resource: AdminResource; row: AdminRow;
}) {
  const field = definition(name, section, resource);
  const href = linkHref(field, row);
  return <div className="admin-detail-field">
    <dt>{field.label}</dt>
    <dd className="break-words">{href
      ? <Link className="underline" href={href}><FormattedValue value={value} field={field} row={row} /></Link>
      : <FormattedValue value={value} field={field} row={row} />}
    </dd>
  </div>;
}

function DetailSectionView({ section, resource, row }: { section: DetailSection; resource: AdminResource; row: AdminRow }) {
  if (section.record) {
    const value = row[section.record];
    const record = value && typeof value === "object" && !Array.isArray(value) ? value as AdminRow : null;
    const status = section.recordStatus && row[section.recordStatus.key] != null ? section.recordStatus : null;
    if (!record && !status) return null;
    return <section className="admin-detail-section" aria-label={section.title}>
      <h3>{section.title}</h3>
      <dl className="admin-detail-grid">
        {status && <FieldValue name={status.key} value={row[status.key]} section={section} resource={resource} row={row} />}
        {record && section.fields.map((entry) => {
          const field = typeof entry === "string" ? fieldFor(entry, resource) : entry;
          return <FieldValue key={field.key} name={field.key} value={record[field.key]} section={section} resource={resource} row={record} />;
        })}
      </dl>
    </section>;
  }

  if (section.collection) {
    const collection = row[section.collection];
    if (!Array.isArray(collection) || collection.length === 0) return null;
    return <section className="admin-detail-section" aria-label={section.title}>
      <h3>{section.title}</h3>
      <ul className="admin-detail-records">
        {collection.map((record, index) => {
          const item: AdminRow = typeof record === "object" && record !== null && !Array.isArray(record)
            ? record as AdminRow
            : { id: String(record), value: record };
          const entries = section.fields.filter((entry) => typeof entry !== "string");
          const fields = entries.length ? entries as DetailField[] : [{ key: "value", label: "Identificador" }];
          const itemKey = typeof item.id === "string" ? item.id : `${section.collection}-${index}`;
          return <li key={itemKey} className="admin-detail-record">
            <dl className="admin-detail-grid">{fields.map((field) => <FieldValue
              key={field.key} name={field.key} value={item[field.key]} section={section} resource={resource} row={item} />)}</dl>
          </li>;
        })}
      </ul>
    </section>;
  }

  const keys = section.fields.map((entry) => typeof entry === "string" ? entry : entry.key);
  const visible = [...new Set(keys)].filter((key) => key in row);
  if (!visible.length) return null;
  return <section className="admin-detail-section" aria-label={section.title}>
    <h3>{section.title}</h3>
    <dl className="admin-detail-grid">{visible.map((key) =>
      <FieldValue key={key} name={key} value={row[key]} section={section} resource={resource} row={row} />)}</dl>
  </section>;
}

export function DetailView({ resource, row }: { resource: AdminResource; row: AdminRow }) {
  const configured = adminDetailLayouts[resource.path];
  const sections = configured?.sections ?? [{
    title: "Información",
    fields: resource.fields.map(({ key }) => key).filter((key) => key !== "id"),
  }];
  const identifier = typeof row.id === "string" ? row.id : undefined;
  return <div className="admin-detail-content">
    <header className="admin-detail-header">
      {row.status != null && <StatusBadge status={String(row.status)}
        label={resource.path === "/api/admin/review/tax-data" && row.status === "verified" ? "Aprobado" : localized(row.status)} />}
      {identifier && <div className="admin-detail-identity">
        <span>{UUID.test(identifier) ? `${identifier.slice(0, 8)}…` : identifier}</span>
        {UUID.test(identifier) && <CopyIdentifier label="ID" value={identifier} />}
      </div>}
    </header>
    {sections.map((section) => <DetailSectionView key={section.title} section={section} resource={resource} row={row} />)}
    {resource.path.endsWith("/operations/services") && row.last_location != null &&
      <DetailSectionView section={liveLocationSection} resource={resource} row={row} />}
  </div>;
}
