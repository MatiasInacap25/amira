"use client";

import { SignedDocument } from "@/components/shared/signed-document";
import { useState } from "react";
import type { DeliveryPhotoLink } from "@/lib/marketplace-api";
import { formatServiceDateTime, serviceActionErrorMessage } from "@/lib/service-status";

type Props = {
  onLoad: () => Promise<DeliveryPhotoLink>;
};

/**
 * Loads the delivery photo on demand. The signed URL expires quickly, so it is requested per view and never stored.
 */
export function DeliveryPhoto({ onLoad }: Props) {
  const [link, setLink] = useState<DeliveryPhotoLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      setLink(await onLoad());
    } catch (cause) {
      setLink(null);
      setError(serviceActionErrorMessage(cause, "delivery-photo"));
    } finally {
      setBusy(false);
    }
  }

  if (!link) {
    return (
      <div className="account-service-photo">
        <button className="button button-secondary" disabled={busy} onClick={() => void load()} type="button">
          {busy ? "Cargando foto…" : "Ver foto de entrega"}
        </button>
        {error && <p className="account-service-form-error" role="alert">{error}</p>}
      </div>
    );
  }

  return (
    <div className="account-service-photo">
      <SignedDocument title="Foto de entrega del servicio" url={link.url} kind="image"
        expiresAt={link.expiresAt} empty="Sin foto disponible." />
      <p className="account-service-hint">
        Enlace válido hasta {formatServiceDateTime(link.expiresAt)}.{" "}
        <button className="account-service-inline-action" disabled={busy} onClick={() => void load()} type="button">Recargar</button>
      </p>
    </div>
  );
}
