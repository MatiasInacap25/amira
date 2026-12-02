"use client";

import { SignedDocument } from "@/components/shared/signed-document";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  COVERAGE_TYPES,
  dateOnly,
  coverageTypeLabel,
  expiryWarning,
  hasPdfHeader,
  policyChip,
  policyFormErrors,
  type InsurancePolicy,
} from "@/lib/provider-compliance";
import {
  complianceErrorMessage,
  createInsurancePolicy,
  requestInsurancePolicies,
  requestPolicyPdfUrl,
} from "@/lib/provider-compliance-api";
import { currentAccessToken } from "@/lib/provider-request-access";
import { createClient } from "@/lib/supabase/client";
import { PROVIDER_PROFILE_QUERY_KEY } from "./provider-profile-form";

type OwnerProps = { ownerId: string };
const headingId = "provider-insurance-heading";
const PDF_MAX_BYTES = 5 * 1024 * 1024;
const policiesKey = (ownerId: string) => ["provider-insurance-policies", ownerId] as const;
const clp = new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP", maximumFractionDigits: 0 });

export function ProviderInsuranceSection({ ownerId }: OwnerProps) {
  const [activeOwnerId, setActiveOwnerId] = useState<string | null>(null);
  useEffect(() => {
    const { data } = createClient().auth.onAuthStateChange((_event, session) => {
      setActiveOwnerId(session?.user.id ?? null);
    });
    return () => data.subscription.unsubscribe();
  }, []);

  // The page's account result can briefly outlive its session; never show another account's policies.
  if (activeOwnerId !== ownerId) return null;
  return <OwnerInsuranceSection key={ownerId} ownerId={ownerId} />;
}

function OwnerInsuranceSection({ ownerId }: OwnerProps) {
  const policies = useQuery({
    queryKey: policiesKey(ownerId),
    queryFn: async ({ signal }) => requestInsurancePolicies(await currentAccessToken(ownerId), signal),
    gcTime: 0,
    retry: false,
  });
  const data = policies.data;
  const warning = expiryWarning(data?.expires_in_days ?? null);

  return (
    <section className="provider-profile-form provider-tax-data" aria-labelledby={headingId}>
      <header className="provider-tax-header">
        <div>
          <h2 id={headingId}>Póliza de seguro</h2>
          <p>Para publicar tu perfil necesitas una póliza aprobada por Amira y vigente. Sube el PDF y el equipo la revisará.</p>
        </div>
      </header>
      {warning && <p className="provider-insurance-warning" role="status">{warning}</p>}
      {policies.isPending && <p role="status">Cargando tus pólizas…</p>}
      {policies.isError && (
        <div>
          <p className="marketplace-field-error" role="alert">{complianceErrorMessage(policies.error)}</p>
          <button className="button button-secondary" type="button" onClick={() => void policies.refetch()}>Reintentar</button>
        </div>
      )}
      {data && (data.policies.length === 0
        ? <p>Aún no has subido ninguna póliza.</p>
        : <div className="provider-insurance-list">
          {data.policies.map((policy) => <PolicyCard key={policy.id} policy={policy} ownerId={ownerId} />)}
        </div>)}
      {data && <PolicyForm ownerId={ownerId} />}
    </section>
  );
}

function PolicyCard({ policy, ownerId }: { policy: InsurancePolicy; ownerId: string }) {
  const chip = policyChip(policy);
  const pdf = useMutation({
    mutationFn: async () => requestPolicyPdfUrl(await currentAccessToken(ownerId), policy.id),
    gcTime: 0,
  });
  return (
    <article className="provider-insurance-policy" aria-label={`Póliza ${policy.policy_number}`}>
      <div>
        <strong>{policy.insurer}</strong>
        <p>
          N° {policy.policy_number} · {coverageTypeLabel(policy.coverage_type)} · {clp.format(policy.insured_amount)} · Vigente del{" "}
          {dateOnly(policy.valid_from)} al {dateOnly(policy.valid_to)}
        </p>
      </div>
      <p className="provider-tax-chip" data-status={chip.tone}>{chip.label}</p>
      <div>
        <button className="button button-secondary" type="button" disabled={pdf.isPending} onClick={() => pdf.mutate()}>
          {pdf.data ? "Recargar PDF" : "Ver PDF"}
        </button>
        {pdf.isError && <p className="marketplace-field-error" role="alert">{complianceErrorMessage(pdf.error)}</p>}
      </div>
      {pdf.data && <div className="w-full">
        <SignedDocument title="Póliza PDF" url={pdf.data.url} kind="pdf" expiresIn={pdf.data.expires_in} empty="Sin PDF disponible." />
      </div>}
    </article>
  );
}

const EMPTY_DRAFT = { insurer: "", policyNumber: "", coverageType: "", insuredAmount: "", validFrom: "", validTo: "" };

function PolicyForm({ ownerId }: OwnerProps) {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [draft, setDraft] = useState(EMPTY_DRAFT);
  const [pdf, setPdf] = useState<File | null>(null);
  const [fileError, setFileError] = useState("");
  const [errors, setErrors] = useState<ReturnType<typeof policyFormErrors>>({});
  const mutation = useMutation({
    mutationFn: async (input: Parameters<typeof createInsurancePolicy>[1]) => createInsurancePolicy(await currentAccessToken(ownerId), input),
    gcTime: 0,
    onSuccess: () => {
      setDraft(EMPTY_DRAFT);
      setPdf(null);
      if (fileInput.current) fileInput.current.value = "";
      void queryClient.invalidateQueries({ queryKey: policiesKey(ownerId), exact: true });
      void queryClient.invalidateQueries({ queryKey: PROVIDER_PROFILE_QUERY_KEY, exact: true });
    },
  });

  async function chooseFile(file: File | undefined) {
    setPdf(null);
    setFileError("");
    if (!file) return;
    if (file.size > PDF_MAX_BYTES) return setFileError("El PDF de la póliza no puede superar los 5 MB.");
    const head = new Uint8Array(await file.slice(0, 5).arrayBuffer());
    if (!hasPdfHeader(head)) return setFileError("La póliza debe ser un archivo PDF.");
    setPdf(file);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mutation.isPending) return;
    const found = policyFormErrors({ ...draft, pdfName: pdf?.name ?? "" });
    setErrors(found);
    if (Object.keys(found).length > 0 || !pdf) return;
    mutation.mutate({
      insurer: draft.insurer.trim(), policy_number: draft.policyNumber.trim(), coverage_type: draft.coverageType,
      insured_amount: draft.insuredAmount, valid_from: draft.validFrom, valid_to: draft.validTo, pdf,
    });
  }

  const firstError = fileError || Object.values(errors)[0];

  return (
    <form className="provider-profile-fields" onSubmit={submit} noValidate aria-label="Nueva póliza">
      <fieldset className="provider-tax-fields" disabled={mutation.isPending} aria-label="Datos de la póliza">
        <label className="marketplace-field">
          <span>Aseguradora</span>
          <input type="text" maxLength={120} autoComplete="off" value={draft.insurer} onChange={(event) => setDraft({ ...draft, insurer: event.target.value })} />
        </label>
        <label className="marketplace-field">
          <span>Número de póliza</span>
          <input type="text" maxLength={60} autoComplete="off" value={draft.policyNumber} onChange={(event) => setDraft({ ...draft, policyNumber: event.target.value })} />
        </label>
        <label className="marketplace-field">
          <span>Tipo de cobertura</span>
          <select value={draft.coverageType} onChange={(event) => setDraft({ ...draft, coverageType: event.target.value })}>
            <option value="">Selecciona un tipo</option>
            {COVERAGE_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}
          </select>
        </label>
        <label className="marketplace-field">
          <span>Monto asegurado (CLP)</span>
          <input
            type="text" inputMode="numeric" autoComplete="off" value={draft.insuredAmount}
            onChange={(event) => setDraft({ ...draft, insuredAmount: event.target.value.replace(/\s/g, "") })}
          />
        </label>
        <label className="marketplace-field">
          <span>Vigencia desde</span>
          <input type="date" value={draft.validFrom} onChange={(event) => setDraft({ ...draft, validFrom: event.target.value })} />
        </label>
        <label className="marketplace-field">
          <span>Vigencia hasta</span>
          <input type="date" value={draft.validTo} onChange={(event) => setDraft({ ...draft, validTo: event.target.value })} />
        </label>
        <label className="marketplace-field provider-tax-declaration">
          <span>PDF de la póliza</span>
          <input ref={fileInput} type="file" accept="application/pdf,.pdf" onChange={(event) => void chooseFile(event.target.files?.[0])} />
          <small>Archivo PDF de hasta 5 MB. Solo lo ve el equipo de Amira.</small>
        </label>
      </fieldset>
      <div className="provider-profile-actions">
        <button className="button button-primary" type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "Enviando…" : "Enviar póliza"}
        </button>
      </div>
      {firstError && <p className="marketplace-field-error" role="alert">{firstError}</p>}
      {!firstError && mutation.isError && <p className="marketplace-field-error" role="alert">{complianceErrorMessage(mutation.error)}</p>}
      {mutation.isSuccess && <p role="status">Enviamos tu póliza a revisión.</p>}
    </form>
  );
}
