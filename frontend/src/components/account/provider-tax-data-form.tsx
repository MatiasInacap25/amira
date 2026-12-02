"use client";

import { SignedDocument } from "@/components/shared/signed-document";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { RegionCommuneSelect } from "@/components/marketplace/region-commune-select";
import { currentAccessToken } from "@/lib/provider-request-access";
import {
  removeTaxEvidence, requestActivityCertificateUrl, requestTaxData, requestTaxEvidenceUrl, saveTaxData,
  taxDataErrorMessage, uploadActivityCertificate, uploadTaxEvidence,
  type ProviderTaxData, type ProviderTaxDataInput,
} from "@/lib/provider-tax-data-api";
import { createClient } from "@/lib/supabase/client";
import { PROVIDER_PROFILE_QUERY_KEY } from "./provider-profile-form";

type OwnerProps = { ownerId: string; isCompany: boolean };
const taxQueryKey = (ownerId: string) => ["provider-tax-data", ownerId] as const;
const headingId = "provider-tax-data-heading";
const certificateHelpId = "provider-tax-certificate-help";
const attachmentTypes = "application/pdf,image/jpeg,image/png,image/webp";
const evidenceHelpId = "provider-tax-evidence-help";
const boletaHelpId = "provider-tax-boleta-help";
const activityCode = "492300";
const activityDescription = "Transporte de carga por carretera";

export function ProviderTaxDataForm({ ownerId, isCompany }: OwnerProps) {
  const [activeOwnerId, setActiveOwnerId] = useState<string | null>(null);
  useEffect(() => {
    const { data } = createClient().auth.onAuthStateChange((_event, session) => {
      setActiveOwnerId(session?.user.id ?? null);
    });
    return () => data.subscription.unsubscribe();
  }, []);

  // The page's account result can briefly outlive its session; never show its private draft to the next account.
  if (activeOwnerId !== ownerId) return null;
  return <OwnerTaxDataForm key={ownerId} ownerId={ownerId} isCompany={isCompany} />;
}

function OwnerTaxDataForm({ ownerId, isCompany }: OwnerProps) {
  const tax = useQuery({
    queryKey: taxQueryKey(ownerId),
    queryFn: async ({ signal }) => requestTaxData(await currentAccessToken(ownerId), signal),
    gcTime: 0,
    retry: false,
  });
  const data = tax.data;

  return (
    <section className="provider-profile-form provider-tax-data" aria-labelledby={headingId}>
      <header className="provider-tax-header">
        <div>
          <h2 id={headingId}>Datos tributarios</h2>
          <p>Completa estos datos para que podamos revisarlos antes de publicar tu perfil.</p>
        </div>
        {data?.status && (
          <p className="provider-tax-chip" data-status={data.status} role="status">
            {data.status === "pending" ? "Pendiente de revisión" : data.status === "verified" ? "Verificado"
              : data.rejection_reason ? `Rechazado: ${data.rejection_reason}` : "Rechazado"}
          </p>
        )}
      </header>
      {tax.isPending && <p role="status">Cargando tus datos tributarios…</p>}
      {tax.isError && (
        <div>
          <p className="marketplace-field-error" role="alert">{taxDataErrorMessage(tax.error)}</p>
          <button className="button button-secondary" type="button" onClick={() => void tax.refetch()}>Reintentar</button>
        </div>
      )}
      {data && <TaxFields data={data} isCompany={isCompany} ownerId={ownerId} />}
    </section>
  );
}

function TaxFields({ data, isCompany, ownerId }: OwnerProps & { data: ProviderTaxData }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState({
    legal_name: data.legal_name ?? "",
    activity_code: data.activity_code ?? activityCode,
    activity_description: data.activity_description ?? activityDescription,
    tax_address: data.tax_address ?? "",
    activity_start_date: data.activity_start_date ?? "",
  });
  const [location, setLocation] = useState({ regionCode: "", communeCode: data.tax_commune_code ?? "" });
  const [declared, setDeclared] = useState(data.declares_active_activities);
  const [boletaDeclared, setBoletaDeclared] = useState(data.boleta_enabled_declared);
  const certificateInput = useRef<HTMLInputElement>(null);
  const [certificateFile, setCertificateFile] = useState<File | null>(null);
  const [showCertificateRequired, setShowCertificateRequired] = useState(false);
  const certificateLink = useMutation({
    mutationFn: async () => requestActivityCertificateUrl(await currentAccessToken(ownerId)),
    gcTime: 0,
  });
  const changeCertificate = useMutation({
    mutationFn: async (file: File) => uploadActivityCertificate(await currentAccessToken(ownerId), file),
    gcTime: 0,
    onSuccess: (saved) => {
      certificateLink.reset();
      setCertificateFile(null);
      setShowCertificateRequired(false);
      if (certificateInput.current) certificateInput.current.value = "";
      cacheSavedTaxData(saved);
    },
  });
  const certificateError = changeCertificate.error ?? certificateLink.error;
  const evidenceInput = useRef<HTMLInputElement>(null);
  const [evidenceFile, setEvidenceFile] = useState<File | null>(null);
  const evidenceLink = useMutation({
    mutationFn: async () => requestTaxEvidenceUrl(await currentAccessToken(ownerId)),
    gcTime: 0,
  });
  const changeEvidence = useMutation({
    mutationFn: async (file: File | null) => {
      const token = await currentAccessToken(ownerId);
      return file ? uploadTaxEvidence(token, file) : removeTaxEvidence(token);
    },
    gcTime: 0,
    onSuccess: (saved) => {
      evidenceLink.reset();
      setEvidenceFile(null);
      if (evidenceInput.current) evidenceInput.current.value = "";
      cacheSavedTaxData(saved);
    },
  });
  const mutation = useMutation({
    mutationFn: async (input: ProviderTaxDataInput) => saveTaxData(await currentAccessToken(ownerId), input),
    gcTime: 0,
  });

  const busy = mutation.isPending || changeEvidence.isPending || evidenceLink.isPending
    || changeCertificate.isPending || certificateLink.isPending;
  const canAttach = data.boleta_enabled_declared && Boolean(data.status);
  const evidenceError = changeEvidence.error ?? evidenceLink.error;

  function cacheSavedTaxData(saved: ProviderTaxData) {
    queryClient.setQueryData(taxQueryKey(ownerId), saved);
    void queryClient.invalidateQueries({ queryKey: PROVIDER_PROFILE_QUERY_KEY, exact: true });
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!declared || !boletaDeclared || !location.communeCode || busy) return;
    if (!data.has_activity_certificate) {
      setShowCertificateRequired(true);
      certificateInput.current?.focus();
      return;
    }
    const { legal_name, ...fields } = draft;
    mutation.mutate({
      ...fields,
      ...(isCompany ? { legal_name } : {}),
      tax_commune_code: location.communeCode,
      declares_active_activities: true,
      boleta_enabled_declared: true,
    }, {
      onSuccess: (saved) => {
        cacheSavedTaxData(saved);
        setDraft({
          legal_name: saved.legal_name ?? "",
          activity_code: saved.activity_code ?? "",
          activity_description: saved.activity_description ?? "",
          tax_address: saved.tax_address ?? "",
          activity_start_date: saved.activity_start_date ?? "",
        });
      },
    });
  }

  const input = (key: keyof typeof draft, label: string, attributes: {
    type?: "text" | "date"; maxLength?: number; pattern?: string; inputMode?: "numeric";
  } = {}) => (
    <label className="marketplace-field">
      <span>{label}</span>
      <input required type="text" {...attributes} value={draft[key]} onChange={(event) => {
        const value = event.target.value;
        setDraft((current) => ({ ...current, [key]: value }));
      }} />
    </label>
  );

  return (
    <form className="provider-profile-fields" onSubmit={submit}>
      <fieldset className="provider-tax-fields" disabled={busy} aria-label="Información tributaria">
        {isCompany ? input("legal_name", "Razón social", { maxLength: 160 }) : (
          <label className="marketplace-field">
            <span>Nombre completo</span>
            <input type="text" value={data.legal_name ?? ""} readOnly />
          </label>
        )}
        <label className="marketplace-field">
          <span>{isCompany ? "RUT empresa" : "RUT"}</span>
          <input type="text" value={data.tax_id ?? ""} readOnly />
        </label>
        {input("activity_code", "Código de giro", { pattern: "[0-9]{6}", maxLength: 6, inputMode: "numeric" })}
        {input("activity_description", "Descripción del giro", { maxLength: 200 })}
        {input("tax_address", "Dirección tributaria", { maxLength: 200 })}
        {input("activity_start_date", "Fecha de inicio de actividades", { type: "date" })}
        <RegionCommuneSelect
          idPrefix="provider-tax"
          value={location}
          onChange={setLocation}
          regionLabel="Región tributaria"
          communeLabel="Comuna tributaria"
          deriveRegionFromCommune
          required
        />
        <label className="provider-profile-checkbox provider-tax-declaration">
          <input type="checkbox" checked={declared} onChange={(event) => setDeclared(event.target.checked)} required />
          <span>Declaro tener inicio de actividades vigente en el SII</span>
        </label>
        <div className="provider-tax-declaration">
          <label className="provider-profile-checkbox">
            <input
              type="checkbox"
              checked={boletaDeclared}
              onChange={(event) => setBoletaDeclared(event.target.checked)}
              aria-describedby={boletaHelpId}
              required
            />
            <span>Estoy habilitado para emitir boleta electrónica en el SII</span>
          </label>
          <p id={boletaHelpId} className="provider-tax-declaration-help">
            Las boletas a tus clientes se emiten a tu nombre. Puedes usar el sistema gratuito del SII o un software autorizado.
          </p>
        </div>
        <div className="provider-tax-declaration">
          <label className="marketplace-field">
            <span>Certificado de inicio de actividades</span>
            <input
              ref={certificateInput}
              type="file"
              accept={attachmentTypes}
              aria-describedby={certificateHelpId}
              aria-required={!data.has_activity_certificate}
              aria-invalid={showCertificateRequired}
              onChange={(event) => setCertificateFile(event.target.files?.[0] ?? null)}
            />
          </label>
          <p id={certificateHelpId}>Descárgalo desde el sitio del SII (Situación tributaria de terceros o Carpeta tributaria).</p>
          <div className="provider-profile-actions">
            <button className="button button-secondary" type="button" disabled={!certificateFile}
              onClick={() => certificateFile && changeCertificate.mutate(certificateFile)}>
              {data.has_activity_certificate ? "Reemplazar certificado" : "Subir certificado"}
            </button>
            {data.has_activity_certificate && (
              <button className="button button-secondary" type="button" disabled={certificateLink.isPending} onClick={() => certificateLink.mutate()}>
                Ver certificado
              </button>
            )}
          </div>
          {data.has_activity_certificate && certificateLink.data && <SignedDocument
            title="Vista previa del certificado de inicio de actividades" url={certificateLink.data.url}
            kind={certificateLink.data.kind} expiresIn={certificateLink.data.expires_in} empty="Sin certificado disponible." />}
          {showCertificateRequired && (
            <p className="marketplace-field-error" role="alert">Debes subir el certificado de inicio de actividades.</p>
          )}
          {certificateError && <p className="marketplace-field-error" role="alert">{taxDataErrorMessage(certificateError)}</p>}
        </div>
        <div className="provider-tax-declaration">
          <label className="marketplace-field">
            <span>Comprobante (opcional)</span>
            <input
              ref={evidenceInput}
              type="file"
              accept={attachmentTypes}
              aria-describedby={evidenceHelpId}
              disabled={!canAttach}
              onChange={(event) => setEvidenceFile(event.target.files?.[0] ?? null)}
            />
          </label>
          <p id={evidenceHelpId}>Por ejemplo, una captura del sistema de boleta electrónica del SII.</p>
          {!canAttach && <p>Guarda la declaración antes de adjuntar un comprobante.</p>}
          <div className="provider-profile-actions">
            <button className="button button-secondary" type="button" disabled={!evidenceFile || !canAttach}
              onClick={() => evidenceFile && changeEvidence.mutate(evidenceFile)}>
              {data.has_evidence ? "Reemplazar comprobante" : "Subir comprobante"}
            </button>
            {data.has_evidence && <>
              <button className="button button-secondary" type="button" disabled={evidenceLink.isPending} onClick={() => evidenceLink.mutate()}>
                Ver comprobante
              </button>
              <button className="button button-secondary" type="button" onClick={() => changeEvidence.mutate(null)}>
                Quitar
              </button>
            </>}
          </div>
          {data.has_evidence && evidenceLink.data && <SignedDocument
            title="Vista previa del comprobante de boleta electrónica" url={evidenceLink.data.url}
            kind={evidenceLink.data.kind} expiresIn={evidenceLink.data.expires_in} empty="Sin comprobante disponible." />}
          {evidenceError && <p className="marketplace-field-error" role="alert">{taxDataErrorMessage(evidenceError)}</p>}
        </div>
      </fieldset>
      <div className="provider-profile-actions">
        <button className="button button-primary" type="submit" disabled={busy || !location.communeCode}>
          {mutation.isPending ? "Guardando…" : "Guardar datos tributarios"}
        </button>
      </div>
      {mutation.isError && <p className="marketplace-field-error" role="alert">{taxDataErrorMessage(mutation.error)}</p>}
    </form>
  );
}
