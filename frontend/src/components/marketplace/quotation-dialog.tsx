"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ChatRequestError, type ChatHeader, type ChatRequestDetails } from "@/lib/chats";
import {
  formatClp,
  QUOTATION_DEFAULT_VALIDITY_HOURS,
  QUOTATION_MAX_VALIDITY_HOURS,
  QUOTATION_MIN_VALIDITY_HOURS,
  validateQuotationDraft,
} from "@/lib/chat-quotations";
import { createQuotation } from "@/lib/marketplace-api";
import { currentAccessToken } from "@/lib/provider-request-access";
import { splitIva } from "@/lib/tax";

type Props = {
  chatId: string;
  onClose: () => void;
  onCreated: () => void;
  chat: ChatHeader;
  requestDetails?: ChatRequestDetails | null;
};

const DESCRIPTION_MAX_LENGTH = 1000;

function requestDescription(request: ChatRequestDetails, chat: ChatHeader) {
  const origin = [request.origin, chat.originCommuneName].filter(Boolean).join(", ");
  const destination = [request.destination, chat.destinationCommuneName].filter(Boolean).join(", ");
  const vehicle = [request.towedVehicleMake, request.towedVehicleModel].filter(Boolean).join(" ");
  const plate = request.towedVehiclePlate;
  const details = [
    origin && `Origen: ${origin}`,
    destination && `Destino: ${destination}`,
    request.estimatedWeight != null && `Peso estimado: ${Number(request.estimatedWeight)} kg`,
    request.packageCount != null && `Bultos: ${request.packageCount}`,
    request.estimatedVolume != null && `Volumen estimado: ${Number(request.estimatedVolume)} m³`,
    (vehicle || plate) && `Vehículo remolcado: ${[vehicle, plate && `Patente: ${plate}`].filter(Boolean).join(" · ")}`,
  ].filter(Boolean).join("\n");
  const description = request.description?.trim() ?? "";
  const limit = Math.max(0, DESCRIPTION_MAX_LENGTH - details.length - (details ? 1 : 0));
  return [description.slice(0, limit).trimEnd(), details].filter(Boolean).join("\n").slice(0, DESCRIPTION_MAX_LENGTH);
}

// datetime-local expects local "YYYY-MM-DDTHH:mm" values; the browser compares them as local time.
function localDateTimeValue(now = new Date()) {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

function sendErrorMessage(cause: unknown): string {
  if (cause instanceof ChatRequestError) {
    if (cause.status === 403) return "Solo el prestador de esta conversación puede enviar cotizaciones.";
    if (cause.status === 404) return "Esta conversación ya no está disponible.";
    if (cause.status === 422) return "Revisa los datos de la cotización.";
  }
  return "No pudimos enviar la cotización. Revisa tu conexión e inténtalo nuevamente.";
}

// Snapshot the request on opening so a chat refresh does not reset the provider’s edits.
export function QuotationDialog({ chatId, onClose, onCreated, chat, requestDetails }: Props) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [initial] = useState(() => {
    const now = new Date();
    const requested = requestDetails?.requestedAt ? new Date(requestDetails.requestedAt) : null;
    const serviceAt = requested && requested > now ? localDateTimeValue(requested) : "";
    return {
      minServiceAt: localDateTimeValue(now),
      serviceAt,
      description: requestDetails ? requestDescription(requestDetails, chat) : "",
    };
  });
  const [amountInput, setAmountInput] = useState("");
  // Live preview of the IVA split; shown only while the typed total is a positive whole number of pesos.
  const amountValue = Number(amountInput);
  const preview = amountInput.trim() !== "" && Number.isInteger(amountValue) && amountValue > 0 ? splitIva(amountValue) : null;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const serviceAtLocal = String(form.get("serviceAt") ?? "");
    const draft = {
      amount: Number(form.get("amount")),
      serviceAt: serviceAtLocal,
      description: String(form.get("description") ?? "").trim(),
      validityHours: Number(form.get("validityHours")),
    };
    const validation = validateQuotationDraft(draft);
    if (validation) {
      setError(validation);
      return;
    }
    if (new Date(serviceAtLocal).getTime() < Date.now()) {
      setError("La fecha del servicio no puede estar en el pasado.");
      return;
    }

    setBusy(true);
    setError("");
    try {
      await createQuotation(await currentAccessToken(), chatId, {
        amount: draft.amount,
        serviceAt: new Date(serviceAtLocal).toISOString(),
        description: draft.description,
        validityHours: draft.validityHours,
      });
      onCreated();
      dialogRef.current?.close();
    } catch (cause) {
      setError(sendErrorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      aria-labelledby="quotation-dialog-title"
      className="quote-dialog"
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClose={onClose}
      ref={dialogRef}
    >
      <div className="quote-dialog-header">
        <div>
          <p className="eyebrow">COTIZACIÓN</p>
          <h2 id="quotation-dialog-title">Envía tu cotización</h2>
        </div>
        <button aria-label="Cerrar cotización" className="quote-dialog-close" onClick={() => dialogRef.current?.close()} type="button">×</button>
      </div>
      <form className="quote-request-form" noValidate onSubmit={submit}>
        <div className="marketplace-field quotation-service-type">
          <span>Tipo de servicio</span>
          <p>{chat.serviceName}</p>
        </div>
        <label className="marketplace-field" htmlFor="quotation-amount">
          <span>Monto total (IVA incluido)</span>
          <input
            id="quotation-amount"
            inputMode="numeric"
            min={1}
            name="amount"
            onChange={(event) => setAmountInput(event.target.value)}
            placeholder="Ej: 125000"
            step={1}
            type="number"
            value={amountInput}
          />
        </label>
        {preview && (
          <p aria-live="polite" className="quotation-field-hint">Neto {formatClp(preview.net)} · IVA {formatClp(preview.iva)}</p>
        )}
        <label className="marketplace-field" htmlFor="quotation-service-at">
          <span>Fecha del servicio</span>
          <input defaultValue={initial.serviceAt} id="quotation-service-at" min={initial.minServiceAt} name="serviceAt" type="datetime-local" />
        </label>
        <label className="marketplace-field" htmlFor="quotation-description">
          <span>Descripción</span>
          <textarea defaultValue={initial.description} id="quotation-description" maxLength={DESCRIPTION_MAX_LENGTH} name="description" placeholder="Qué incluye el servicio y el vehículo." rows={4} />
        </label>
        <label className="marketplace-field" htmlFor="quotation-validity">
          <span>Vigencia (horas)</span>
          <input
            defaultValue={QUOTATION_DEFAULT_VALIDITY_HOURS}
            id="quotation-validity"
            inputMode="numeric"
            max={QUOTATION_MAX_VALIDITY_HOURS}
            min={QUOTATION_MIN_VALIDITY_HOURS}
            name="validityHours"
            step={1}
            type="number"
          />
          <small className="quotation-field-hint">Entre {QUOTATION_MIN_VALIDITY_HOURS} y {QUOTATION_MAX_VALIDITY_HOURS} horas. El cliente puede pagarla hasta que venza.</small>
        </label>
        {error && <p className="quote-dialog-error" role="alert">{error}</p>}
        <div className="quote-dialog-actions">
          <button className="button button-secondary" onClick={() => dialogRef.current?.close()} type="button">Cancelar</button>
          <button className="button button-primary" disabled={busy} type="submit">{busy ? "Enviando…" : "Enviar cotización"}</button>
        </div>
      </form>
    </dialog>
  );
}
