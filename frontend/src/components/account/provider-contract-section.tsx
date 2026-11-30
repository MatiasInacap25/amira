"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { contractAcceptedLabel } from "@/lib/provider-compliance";
import { acceptContract, complianceErrorMessage, requestContract } from "@/lib/provider-compliance-api";
import { currentAccessToken } from "@/lib/provider-request-access";
import { createClient } from "@/lib/supabase/client";
import { PROVIDER_PROFILE_QUERY_KEY } from "./provider-profile-form";

type OwnerProps = { ownerId: string };
const headingId = "provider-contract-heading";

export function ProviderContractSection({ ownerId }: OwnerProps) {
  const [activeOwnerId, setActiveOwnerId] = useState<string | null>(null);
  useEffect(() => {
    const { data } = createClient().auth.onAuthStateChange((_event, session) => {
      setActiveOwnerId(session?.user.id ?? null);
    });
    return () => data.subscription.unsubscribe();
  }, []);

  // The page's account result can briefly outlive its session; never show another account's acceptance.
  if (activeOwnerId !== ownerId) return null;
  return <OwnerContractSection key={ownerId} ownerId={ownerId} />;
}

function OwnerContractSection({ ownerId }: OwnerProps) {
  const queryClient = useQueryClient();
  const [read, setRead] = useState(false);
  const contractKey = ["provider-contract", ownerId] as const;
  const contract = useQuery({
    queryKey: contractKey,
    queryFn: async ({ signal }) => requestContract(await currentAccessToken(ownerId), signal),
    gcTime: 0,
    retry: false,
  });
  const mutation = useMutation({
    mutationFn: async (version: string) => acceptContract(await currentAccessToken(ownerId), version),
    gcTime: 0,
    onSuccess: (saved) => {
      queryClient.setQueryData(contractKey, saved);
      void queryClient.invalidateQueries({ queryKey: PROVIDER_PROFILE_QUERY_KEY, exact: true });
    },
    // A stale version means the contract changed: reload it so the owner reads the new text.
    onError: () => void contract.refetch(),
  });
  const data = contract.data;

  return (
    <section className="provider-profile-form provider-tax-data" aria-labelledby={headingId}>
      <header className="provider-tax-header">
        <div>
          <h2 id={headingId}>Contrato</h2>
          <p>Para publicar tu perfil debes aceptar el contrato de mandato vigente. Si Amira publica una nueva versión, tendrás que aceptarla otra vez.</p>
        </div>
        {data?.accepted && data.accepted_at && (
          <p className="provider-tax-chip" data-status="verified" role="status">{contractAcceptedLabel(data.accepted_at)}</p>
        )}
      </header>
      {contract.isPending && <p role="status">Cargando el contrato…</p>}
      {contract.isError && (
        <div>
          <p className="marketplace-field-error" role="alert">{complianceErrorMessage(contract.error)}</p>
          <button className="button button-secondary" type="button" onClick={() => void contract.refetch()}>Reintentar</button>
        </div>
      )}
      {data && (
        <>
          <h3>{data.title}</h3>
          <p className="auth-help">Versión {data.version}</p>
          <p className="provider-contract-notice" role="note">{data.notice}</p>
          <div className="provider-contract-text" role="region" aria-label="Texto del contrato" tabIndex={0}>
            {data.body.split(/\n\s*\n/).map((paragraph, index) => <p key={index}>{paragraph}</p>)}
          </div>
          {!data.accepted && (
            <form
              className="provider-profile-fields"
              onSubmit={(event) => {
                event.preventDefault();
                if (read && !mutation.isPending) mutation.mutate(data.version);
              }}
            >
              <label className="marketplace-field provider-contract-check">
                <input type="checkbox" checked={read} onChange={(event) => setRead(event.target.checked)} />
                <span>He leído y acepto el contrato</span>
              </label>
              <div className="provider-profile-actions">
                <button className="button button-primary" type="submit" disabled={!read || mutation.isPending}>
                  {mutation.isPending ? "Aceptando…" : "Aceptar contrato"}
                </button>
              </div>
              {mutation.isError && <p className="marketplace-field-error" role="alert">{complianceErrorMessage(mutation.error)}</p>}
            </form>
          )}
        </>
      )}
    </section>
  );
}
