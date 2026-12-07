import type { AdminResource, ResourceField } from "./resources";

export type DetailField = Omit<ResourceField, "format"> & {
  format?: ResourceField["format"] | "taxEvidence";
  link?: string;
  linkKey?: string;
};
export type DetailSection = { title: string; fields: (string | DetailField)[]; collection?: string; record?: string; recordStatus?: DetailField };
type DetailLayout = { title: string; sections: DetailSection[] };

const group = (title: string, ...fields: DetailSection["fields"]): DetailSection => ({ title, fields });
const list = (title: string, collection: string, ...fields: DetailField[]): DetailSection => ({ title, collection, fields });
const nested = (title: string, record: string, ...fields: DetailField[]): DetailSection => ({ title, record, fields });
const field = (key: string, label: string, format?: DetailField["format"]): DetailField => ({ key, label, format });
const link = (key: string, label: string, section: string, linkKey?: string): DetailField => ({ key, label, link: section, linkKey });
const provider = link("provider", "Proveedor", "proveedores", "provider_id");
const service = link("service_id", "Servicio", "servicios");
const request = link("request_id", "Solicitud", "solicitudes");
const quote = link("quotation_id", "Cotización", "cotizaciones");
const payment = link("payment_id", "Pago", "pagos");
const date = (key: string, label: string) => field(key, label, "date");
const money = (key: string, label: string) => field(key, label, "money");
const status = (key: string, label: string) => field(key, label, "status");
const recentServices = list("Servicios recientes", "recent_services", link("id", "Servicio", "servicios"),
  status("status", "Estado"), date("service_at", "Fecha del servicio"));
const tripSections = [
  list("Paradas", "ordered_stops", field("order", "Orden"), field("role", "Tipo de parada"),
    field("address", "Dirección"), date("estimated_at", "Hora estimada")),
  list("Servicios vinculados", "linked_services", link("id", "Servicio", "servicios"),
    field("customer", "Cliente"), status("status", "Estado")),
  list("Equipo del viaje", "assigned_crew", field("driver", "Conductor"), field("plate", "Patente"),
    field("brand", "Marca"), field("model", "Modelo")),
];

export const adminDetailLayouts: Partial<Record<AdminResource["path"], DetailLayout>> = {
  "/api/admin/people/customers": { title: "Cliente", sections: [
    group("Datos personales", "name", field("national_id", "RUT", "rut"), "created_at"), group("Contacto", field("email", "Correo", "email"), "phone"),
    group("Actividad", "services", field("claims", "Reclamos")), group("Finanzas", "paid", money("refunded", "Total reembolsado")),
    list("Servicios por estado", "service_counts", status("status", "Estado"), field("count", "Cantidad")), recentServices,
  ] },
  "/api/admin/people/providers": { title: "Proveedor", sections: [
    group("Perfil", "kind", field("company_tax_id", "RUT empresa", "rut"), "published", date("created_at", "Fecha de registro"), field("description", "Descripción")),
    group("Contacto", "owner", field("owner_email", "Correo del dueño", "email")), group("Ubicación", "commune_name"),
    { ...nested("Datos tributarios", "tax_data",
      field("legal_name", "Razón social o nombre legal"), field("tax_id", "RUT tributario", "rut"),
      field("activity_code", "Código de giro"), field("activity_description", "Descripción del giro"),
      field("tax_address", "Dirección tributaria"), field("commune_name", "Comuna tributaria", "location"),
      field("activity_start_date", "Fecha de inicio de actividades"),
      field("declares_active_activities", "Declaración de inicio de actividades vigente", "yesno"),
      field("boleta_enabled_declared", "Declaración de habilitación de boleta electrónica", "yesno"),
      date("boleta_enabled_declared_at", "Fecha de declaración de habilitación"),
      field("has_evidence", "Comprobante de boleta electrónica", "taxEvidence"),
      date("reviewed_at", "Fecha de revisión"), field("rejection_reason", "Motivo de rechazo")),
      recordStatus: status("tax_status", "Estado tributario") },
    nested("Contrato aceptado", "contract_acceptance", field("version", "Versión"), date("accepted_at", "Aceptado el"),
      field("ip", "Dirección IP"), field("current", "Es la versión vigente", "yesno")),
    nested("Póliza vigente", "counting_policy", field("insurer", "Aseguradora"), field("policy_number", "N° de póliza"),
      field("coverage_type", "Cobertura", "status"), money("insured_amount", "Monto asegurado"),
      date("valid_from", "Vigencia desde"), date("valid_to", "Vigencia hasta")),
    group("Actividad", "drivers", "vehicles", "services", field("open_services", "Servicios abiertos"), "rating", field("claims", "Reclamos")),
    group("Finanzas", money("paid_out", "Desembolsos recibidos"), status("bank_status", "Cuenta bancaria")),
    recentServices, list("Conductores", "driver_list", link("name", "Nombre", "conductores", "id")),
    list("Vehículos", "vehicle_list", link("plate", "Patente", "vehiculos", "id"), field("brand", "Marca"), field("model", "Modelo")),
    list("Valoraciones", "rating_list", link("id", "Valoración", "valoraciones"), field("rating", "Nota"),
      field("comment", "Comentario"), date("created_at", "Fecha")),
    list("Servicios ofrecidos", "service_types", link("id", "Tipo de servicio", "catalogos")),
  ] },
  "/api/admin/people/drivers": { title: "Conductor", sections: [
    group("Datos personales", "name", field("national_id", "RUT", "rut"), date("created_at", "Fecha de registro")),
    group("Contacto", field("email", "Correo", "email"), field("phone", "Teléfono")), group("Perfil", "kind", provider, field("type_name", "Tipo de licencia")),
    group("Actividad", "services", "last_service"), group("Documentos", "verification"),
    list("Historial de verificaciones", "verifications", link("id", "Verificación", "documentos"),
      status("status", "Estado"), date("created_at", "Fecha")),
    list("Asignaciones", "assignments", service, link("vehicle_id", "Vehículo", "vehiculos")),
  ] },
  "/api/admin/people/invitations": { title: "Invitación", sections: [
    group("Invitación", field("email", "Correo invitado", "email"), provider, "attempts"), group("Historial", "created_at", "expires_at",
      date("accepted_at", "Aceptada"), date("revoked_at", "Revocada")),
  ] },
  "/api/admin/people/vehicles": { title: "Vehículo", sections: [
    group("Vehículo", "plate", "brand", "model", field("year", "Año"), "maximum_weight", provider),
    group("Actividad", "services", "created_at"),
  ] },
  "/api/admin/review/tax-data": { title: "Datos tributarios", sections: [
    group("Información tributaria", field("name", "Proveedor"), status("kind", "Tipo de proveedor"),
      field("tax_id", "RUT", "rut"), field("legal_name", "Razón social o nombre legal"), field("activity_code", "Código de giro"),
      field("activity_description", "Descripción del giro"), field("tax_address", "Dirección tributaria"),
      field("activity_start_date", "Fecha de inicio de actividades"),
      field("boleta_enabled_declared", "Declaración de habilitación de boleta electrónica", "yesno"),
      date("boleta_enabled_declared_at", "Fecha de declaración de habilitación")),
    group("Revisión", date("reviewed_at", "Fecha de revisión"), field("rejection_reason", "Motivo de rechazo")),
  ] },
  "/api/admin/review/documents": { title: "Documento", sections: [
    group("Documento", "driver", field("national_id", "RUT", "rut"), "provider", "document_type", "created_at", "result"),
    group("Revisión", "reviewer", "reviewed_at", field("review_reason", "Motivo de la revisión")),
    list("Anotaciones", "annotations", field("register", "Registro"), field("fines", "Multas")),
  ] },
  "/api/admin/review/bank-accounts": { title: "Cuenta bancaria", sections: [
    group("Cuenta bancaria", provider, "bank_name", status("account_type", "Tipo de cuenta"), "masked_number",
      field("payouts_enabled", "Desembolsos habilitados")),
    group("Titularidad", field("holder_rut", "RUT titular", "rut"), field("profile_rut", "RUT del perfil", "rut"), "matches", "created_at"),
  ] },
  "/api/admin/review/insurance-policies": { title: "Póliza de seguro", sections: [
    group("Póliza", provider, "insurer", "policy_number", status("coverage_type", "Cobertura"), money("insured_amount", "Monto asegurado"),
      date("valid_from", "Vigencia desde"), date("valid_to", "Vigencia hasta"), "created_at"),
    group("Revisión", date("reviewed_at", "Revisada el"), field("rejection_reason", "Motivo del rechazo")),
  ] },
  "/api/admin/review/claims": { title: "Reclamo", sections: [
    group("Reclamo", service, "customer", provider, "reason", "amount"),
    group("Resolución", status("resolution", "Resolución"), field("resolution_reason", "Motivo")),
    group("Historial", "created_at", "open_days", date("resolved_at", "Resuelto el"),
      date("started_at", "Inicio del servicio"), date("completed_at", "Fin del servicio"), date("cancelled_at", "Cancelación")),
    group("Registros vinculados", status("service_status", "Estado del servicio"), status("payment_status", "Estado del pago"),
      status("payout_status", "Estado del desembolso"), link("chat_id", "Conversación", "chats")),
  ] },
  "/api/admin/review/ratings": { title: "Valoración", sections: [
    group("Valoración", provider, "customer", service, "rating", "comment", "created_at"),
    group("Moderación", "visible", date("hidden_at", "Ocultada el"), field("hidden_reason", "Motivo")),
  ] },
  "/api/admin/operations/requests": { title: "Solicitud", sections: [
    group("Solicitud", "customer", provider, "service_type", field("description", "Descripción"), "requested_at",
      "created_at", "quotes", field("is_exclusive", "Exclusivo")),
    group("Ubicación", "origin", "destination", field("origin_address", "Dirección de origen"), field("destination_address", "Dirección de destino")),
    group("Carga", field("cargo_measurements", "Medidas"), field("estimated_weight", "Peso estimado"), field("estimated_volume", "Volumen estimado")),
    list("Cotizaciones vinculadas", "linked_quotes", link("id", "Cotización", "cotizaciones"),
      money("amount", "Monto"), status("status", "Estado")),
  ] },
  "/api/admin/operations/quotations": { title: "Cotización", sections: [
    group("Cotización", request, "customer", provider, "origin", "destination", field("description", "Descripción"),
      field("is_exclusive", "Exclusivo"), "expires_at", "created_at"),
    group("Finanzas", "amount", "net", "iva", "commission", money("carrier_amount", "Neto del transportista"), payment),
  ] },
  "/api/admin/operations/services": { title: "Servicio", sections: [
    group("Servicio", "customer", provider, field("is_exclusive", "Exclusivo"), "drivers", "vehicles"),
    group("Ubicación", "origin", "destination"),
    group("Historial", "starts_at", "completed_at", date("service_at", "Programado para"), date("created_at", "Creado"),
      date("payment_confirmed_at", "Pago confirmado"), date("cancelled_at", "Cancelado el")),
    group("Finanzas", "amount", money("net", "Neto"), money("iva", "IVA"), money("commission", "Comisión"),
      money("carrier_amount", "Neto del transportista"), "payment_status", "payout_status"),
    group("Registros vinculados", request, quote, payment, link("payout_id", "Desembolso", "desembolsos", undefined),
      link("claim_id", "Reclamo", "reclamos"), link("chat_id", "Conversación", "chats"), link("trip_id", "Viaje compartido", "rutas-compartidas")),
    list("Asignaciones", "assignments", link("driver_first_name", "Conductor", "conductores", "driver_id"),
      link("vehicle_label", "Vehículo", "vehiculos", "vehicle_id"), field("plate", "Patente")),
    ...tripSections,
  ] },
  "/api/admin/operations/trips": { title: "Viaje compartido", sections: [
    group("Viaje", provider, "departure_at", "published", "accepts_requests", "services", "stops", date("created_at", "Creado")),
    group("Ubicación", "origin", "destination"), ...tripSections,
  ] },
  "/api/admin/operations/chats": { title: "Conversación", sections: [
    group("Conversación", "participants", "messages", "last_message_at", "created_at", field("has_claim", "Con reclamo")),
    group("Registros vinculados", service, request),
  ] },
  "/api/admin/transactions/payments": { title: "Pago", sections: [
    group("Pago", "customer", provider, "payment_provider", "external_id", "created_at", "confirmed_at"),
    group("Finanzas", "amount", "net", "iva", money("commission", "Comisión"), money("carrier_amount", "Neto del transportista"),
      field("already_paid_out", "Desembolsado"), field("already_refunded", "Reembolsado")),
    group("Registros vinculados", service, quote, status("service_status", "Estado del servicio")),
    list("Transacciones", "transactions", field("provider_transaction_id", "ID de transacción"), money("amount", "Monto"),
      status("status", "Estado"), field("status_detail", "Detalle del estado"), field("live_mode", "Modo de producción"), date("created_at", "Fecha")),
    list("Reembolsos", "refunds", link("id", "Reembolso", "reembolsos"), money("amount", "Monto"),
      status("status", "Estado"), date("created_at", "Fecha")),
  ] },
  "/api/admin/transactions/refunds": { title: "Reembolso", sections: [
    group("Reembolso", "customer", "amount", "retained", "reason", "actor", "created_at"),
    group("Registros vinculados", payment, service),
  ] },
  "/api/admin/transactions/payout-candidates": { title: "Desembolso pendiente", sections: [
    group("Desembolso", service, provider, "account_status", "blocked_by", field("due", "Listo para desembolso"), "completed_at"),
    group("Finanzas", "amount", "commission", "net_amount"),
  ] },
  "/api/admin/transactions/payouts": { title: "Desembolso", sections: [
    group("Desembolso", service, provider, "external_id", date("created_at", "Creado"), "confirmed_at"),
    group("Finanzas", "amount", "commission", "net_amount"),
  ] },
};

export const liveLocationSection = nested("Última ubicación", "last_location", field("latitude", "Latitud"),
  field("longitude", "Longitud"), field("accuracy_meters", "Precisión (m)"), date("updated_at", "Actualizada el"));
