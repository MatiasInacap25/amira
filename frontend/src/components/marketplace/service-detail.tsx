import Link from "next/link";
import type { ReactNode } from "react";
import { StarDisplay } from "@/components/marketplace/service-rating";
import type { ServiceDetail as ServiceDetailData } from "@/lib/marketplace-api";
import {
  formatServiceAmount,
  formatServiceDate,
  formatServiceDateTime,
  serviceRouteLabel,
  serviceStatusLabel,
} from "@/lib/service-status";

type ServiceDetailProps = {
  service: ServiceDetailData;
  // Provider-only slots, supplied by the container. Each is omitted when the viewer cannot use it.
  actions?: ReactNode;
  cancellation?: ReactNode;
  assignmentEditor?: ReactNode;
  deliveryPhoto?: ReactNode;
  // Customer-only slot: claim window, consent and claim actions.
  customerResolution?: ReactNode;
  // Customer-only slot for a completed service: the rating form or the stored rating.
  serviceRating?: ReactNode;
  // Provider-only slot: publish as a shared trip, or the reason it cannot be published.
  sharedTrip?: ReactNode;
  // In-progress slot: the driver's sharing notice, or the customer's live map. Omitted when neither applies.
  locationSharing?: ReactNode;
  // Documents slot: the simulated tax documents of the service, supplied by the container.
  documents?: ReactNode;
  // Owner-only slot: the payout settlement once the payout is released. Omitted otherwise.
  settlement?: ReactNode;
};

const NO_VALUE_LABEL = "No indicado";

function locationLabel(...parts: Array<string | null | undefined>) {
  const present = parts.map((part) => part?.trim()).filter(Boolean);
  return present.length > 0 ? present.join(", ") : NO_VALUE_LABEL;
}

/** Body of a service. The viewer's role decides how the other party is labelled. */
export function ServiceDetail({ service, actions, assignmentEditor, deliveryPhoto, customerResolution, serviceRating, sharedTrip, locationSharing, cancellation, documents, settlement }: ServiceDetailProps) {
  const counterpartLabel = service.viewerRole === "customer" ? "Prestador" : "Cliente";
  const breakdown = service.amountBreakdown ?? null;
  return (
    <article aria-labelledby="account-service-detail-title" className="account-service-detail">
      <header className="account-service-detail-heading">
        <div>
          <p className="account-service-meta">{counterpartLabel}: {service.counterpartName}</p>
          <h1 id="account-service-detail-title">{service.serviceTypeName}</h1>
        </div>
        <span className={`account-service-status account-service-status-${service.status}`}>{serviceStatusLabel(service.status)}</span>
      </header>

      <dl className="account-service-detail-facts">
        <div>
          <dt>Ruta</dt>
          <dd>{serviceRouteLabel(service.originCommune, service.destinationCommune)}</dd>
        </div>
        <div>
          <dt>Origen</dt>
          <dd>{locationLabel(service.originAddress, service.originCommune, service.originRegion)}</dd>
        </div>
        <div>
          <dt>Destino</dt>
          <dd>{locationLabel(service.destinationAddress, service.destinationCommune, service.destinationRegion)}</dd>
        </div>
        {service.towedVehicle && (
          <div>
            <dt>Vehículo a remolcar</dt>
            <dd>{[[service.towedVehicle.make, service.towedVehicle.model].filter(Boolean).join(" "), service.towedVehicle.plate].filter(Boolean).join(" · ")}</dd>
          </div>
        )}
        <div>
          <dt>Fecha del servicio</dt>
          <dd>{formatServiceDateTime(service.serviceAt)}</dd>
        </div>
        <div>
          <dt>Total (IVA incluido)</dt>
          <dd>{formatServiceAmount(breakdown ? breakdown.total : service.amount)}</dd>
        </div>
        <div>
          <dt>Neto</dt>
          <dd>{formatServiceAmount(breakdown ? breakdown.net : null)}</dd>
        </div>
        <div>
          <dt>IVA</dt>
          <dd>{formatServiceAmount(breakdown ? breakdown.iva : null)}</dd>
        </div>
        {service.viewerRole === "provider" && (
          <>
            <div>
              <dt>Comisión Amira (IVA incluido)</dt>
              <dd>{formatServiceAmount(breakdown?.commission ?? null)}</dd>
            </div>
            <div>
              <dt>Recibirás</dt>
              <dd>{formatServiceAmount(breakdown?.carrierAmount ?? null)}</dd>
            </div>
          </>
        )}
        <div>
          <dt>Exclusivo</dt>
          <dd>{service.isExclusive ? "Sí" : "No"}</dd>
        </div>
        <div>
          <dt>Creado</dt>
          <dd>{formatServiceDate(service.createdAt)}</dd>
        </div>
        <div>
          <dt>Iniciado</dt>
          <dd>{formatServiceDateTime(service.startedAt)}</dd>
        </div>
        <div>
          <dt>Finalizado</dt>
          <dd>{formatServiceDateTime(service.completedAt)}</dd>
        </div>
        <div>
          <dt>Plazo de pago</dt>
          <dd>{formatServiceDateTime(service.payoutDeadlineAt)}</dd>
        </div>
      </dl>

      {service.description && (
        <section aria-labelledby="account-service-description-title" className="account-service-section">
          <h2 id="account-service-description-title">Descripción</h2>
          <p className="account-service-description">{service.description}</p>
        </section>
      )}

      <section aria-labelledby="account-service-assignments-title" className="account-service-section">
        <h2 id="account-service-assignments-title">Conductores asignados</h2>
        {assignmentEditor ?? (
          service.assignments.length === 0 ? (
            <p className="account-service-empty">Aún no hay conductores asignados</p>
          ) : (
            <ul className="account-service-assignments">
              {service.assignments.map((assignment) => (
                <li key={`${assignment.driverId}-${assignment.vehicleId}`}>
                  <strong>{assignment.driverFirstName || NO_VALUE_LABEL}</strong>
                  <span>{assignment.vehicleLabel || NO_VALUE_LABEL}</span>
                  <span className="account-service-plate">{assignment.plate || NO_VALUE_LABEL}</span>
                </li>
              ))}
            </ul>
          )
        )}
      </section>

      <section aria-labelledby="account-service-documents-title" className="account-service-section">
        <h2 id="account-service-documents-title">Documentos</h2>
        {documents}
      </section>

      {settlement && (
        <section aria-labelledby="account-service-settlement-title" className="account-service-section">
          <h2 id="account-service-settlement-title">Rendición del pago</h2>
          {settlement}
        </section>
      )}

      {cancellation}

      {actions && (
        <section aria-labelledby="account-service-actions-title" className="account-service-section">
          <h2 id="account-service-actions-title">Acciones</h2>
          {actions}
        </section>
      )}

      {sharedTrip && (
        <section aria-labelledby="account-service-shared-trip-title" className="account-service-section">
          <h2 id="account-service-shared-trip-title">Viaje compartido</h2>
          {sharedTrip}
        </section>
      )}

      {locationSharing && (
        <section aria-labelledby="account-service-location-title" className="account-service-section">
          <h2 id="account-service-location-title">Ubicación en vivo</h2>
          {locationSharing}
        </section>
      )}

      {deliveryPhoto && (
        <section aria-labelledby="account-service-photo-title" className="account-service-section">
          <h2 id="account-service-photo-title">Foto de entrega</h2>
          {deliveryPhoto}
        </section>
      )}

      {customerResolution && (
        <section aria-labelledby="account-service-resolution-title" className="account-service-section">
          <h2 id="account-service-resolution-title">Conformidad y reclamo</h2>
          {customerResolution}
        </section>
      )}

      {serviceRating && (
        <section aria-labelledby="account-service-rating-title" className="account-service-section">
          <h2 id="account-service-rating-title">Valora este servicio</h2>
          {serviceRating}
        </section>
      )}

      {service.viewerRole === "provider" && (service.status === "completed" || service.status === "disputed") && (
        <>
          <section aria-labelledby="account-service-customer-conformity-title" className="account-service-section">
            <h2 id="account-service-customer-conformity-title">Conformidad del cliente</h2>
            <p className="account-service-empty">
              {service.claimOpen
                ? "Reclamo abierto. El pago queda retenido mientras se revisa."
                : service.customerConsentAt
                  ? `Conformidad registrada el ${formatServiceDateTime(service.customerConsentAt)}.`
                  : "El cliente aún no registra su conformidad."}
            </p>
          </section>
          <section aria-labelledby="account-service-customer-rating-title" className="account-service-section">
            <h2 id="account-service-customer-rating-title">Valoración del cliente</h2>
            {service.rating ? (
              <div className="customer-service-rating">
                <StarDisplay value={service.rating.rating} />
                {service.rating.comment && <p>{service.rating.comment}</p>}
              </div>
            ) : (
              <p className="account-service-empty">Sin valoración</p>
            )}
          </section>
        </>
      )}

      {service.chatId && (
        <Link className="button button-secondary account-service-chat" href={`/mensajes/${encodeURIComponent(service.chatId)}`}>
          Abrir conversación
        </Link>
      )}
    </article>
  );
}
