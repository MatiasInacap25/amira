"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { currentAccessToken } from "@/lib/provider-request-access";
import {
  PAYOUT_ACCOUNT_TYPES,
  payoutAccountErrors,
  payoutAccountTypeLabel,
  payoutStatusChip,
  type PayoutAccount,
  type ProviderPayoutAccount,
} from "@/lib/provider-payout-account";
import { payoutAccountErrorMessage, requestPayoutAccount, savePayoutAccount } from "@/lib/provider-payout-account-api";
import { createClient } from "@/lib/supabase/client";
import { maskRutInput, normalizeRut } from "@/lib/validation/rut";
import { maskRut } from "@/lib/privacy/mask";

type OwnerProps = { ownerId: string };
const payoutQueryKey = (ownerId: string) => ["provider-payout-account", ownerId] as const;
const headingId = "provider-payout-account-heading";

export function ProviderPayoutAccountForm({ ownerId }: OwnerProps) {
  const [activeOwnerId, setActiveOwnerId] = useState<string | null>(null);
  useEffect(() => {
    const { data } = createClient().auth.onAuthStateChange((_event, session) => {
      setActiveOwnerId(session?.user.id ?? null);
    });
    return () => data.subscription.unsubscribe();
  }, []);

  // The page's account result can briefly outlive its session; never show bank data to the next account.
  if (activeOwnerId !== ownerId) return null;
  return <OwnerPayoutAccountForm key={ownerId} ownerId={ownerId} />;
}

function OwnerPayoutAccountForm({ ownerId }: OwnerProps) {
  const payout = useQuery({
    queryKey: payoutQueryKey(ownerId),
    queryFn: async ({ signal }) => requestPayoutAccount(await currentAccessToken(ownerId), signal),
    gcTime: 0,
    retry: false,
  });
  const data = payout.data;
  const chip = data?.account ? payoutStatusChip(data.account.status) : null;

  return (
    <section className="provider-profile-form provider-tax-data" aria-labelledby={headingId}>
      <header className="provider-tax-header">
        <div>
          <h2 id={headingId}>Datos para recibir pagos</h2>
          <p>Registra la cuenta bancaria donde recibirás tus pagos. En esta demo los pagos son simulados: no se realiza ninguna transferencia real.</p>
        </div>
        {chip && (
          <p className="provider-tax-chip" data-status={chip.tone} role="status">{chip.label}</p>
        )}
      </header>
      {payout.isPending && <p role="status">Cargando tus datos de pago…</p>}
      {payout.isError && (
        <div>
          <p className="marketplace-field-error" role="alert">{payoutAccountErrorMessage(payout.error)}</p>
          <button className="button button-secondary" type="button" onClick={() => void payout.refetch()}>Reintentar</button>
        </div>
      )}
      {data && (
        <>
          <AccountSummary data={data} />
          <PayoutFields data={data} ownerId={ownerId} />
        </>
      )}
    </section>
  );
}

function AccountLine({ account, title }: { account: PayoutAccount; title: string }) {
  return (
    <div>
      <strong>{title}</strong>
      <p>
        {account.bank} · {payoutAccountTypeLabel(account.account_type)} · {account.account_number_masked} · RUT {maskRut(account.holder_rut)}
      </p>
    </div>
  );
}

function AccountSummary({ data }: { data: ProviderPayoutAccount }) {
  if (!data.account) return <p>Agrega una cuenta para recibir tus pagos.</p>;
  return (
    <div className="provider-payout-summary">
      <AccountLine account={data.account} title="Cuenta registrada" />
      {data.active_account && (
        <>
          <AccountLine account={data.active_account} title="Cuenta que recibe tus pagos" />
          <p>Tu cambio de cuenta será revisado antes de usarse; mientras tanto seguimos usando la cuenta activa.</p>
        </>
      )}
    </div>
  );
}

function PayoutFields({ data, ownerId }: OwnerProps & { data: ProviderPayoutAccount }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState({ bank: "", accountType: "", accountNumber: "", holderRut: data.profile_rut ?? "" });
  const [errors, setErrors] = useState<ReturnType<typeof payoutAccountErrors>>({});
  const mutation = useMutation({
    mutationFn: async (input: Parameters<typeof savePayoutAccount>[1]) => savePayoutAccount(await currentAccessToken(ownerId), input),
    gcTime: 0,
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mutation.isPending) return;
    const holderRut = normalizeRut(draft.holderRut);
    const found = payoutAccountErrors({
      bank: draft.bank, banks: data.banks, accountType: draft.accountType, accountNumber: draft.accountNumber,
      holderRutValid: holderRut !== null,
    });
    setErrors(found);
    if (Object.keys(found).length > 0 || holderRut === null) return;
    mutation.mutate({ bank: draft.bank, account_type: draft.accountType, account_number: draft.accountNumber, holder_rut: holderRut }, {
      onSuccess: (saved) => {
        queryClient.setQueryData(payoutQueryKey(ownerId), saved);
        // The full number never stays in the browser after saving.
        setDraft((current) => ({ ...current, accountNumber: "" }));
      },
    });
  }

  const firstError = Object.values(errors)[0];

  return (
    <form className="provider-profile-fields" onSubmit={submit} noValidate>
      <fieldset className="provider-tax-fields" disabled={mutation.isPending} aria-label="Cuenta bancaria">
        <label className="marketplace-field">
          <span>Banco</span>
          <select value={draft.bank} onChange={(event) => setDraft({ ...draft, bank: event.target.value })}>
            <option value="">Selecciona un banco</option>
            {data.banks.map((bank) => <option key={bank} value={bank}>{bank}</option>)}
          </select>
        </label>
        <label className="marketplace-field">
          <span>Tipo de cuenta</span>
          <select value={draft.accountType} onChange={(event) => setDraft({ ...draft, accountType: event.target.value })}>
            <option value="">Selecciona un tipo</option>
            {PAYOUT_ACCOUNT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}
          </select>
        </label>
        <label className="marketplace-field">
          <span>Número de cuenta</span>
          <input
            type="text" inputMode="numeric" autoComplete="off" maxLength={20} value={draft.accountNumber}
            onChange={(event) => setDraft({ ...draft, accountNumber: event.target.value.replace(/\s/g, "") })}
          />
        </label>
        <label className="marketplace-field">
          <span>RUT del titular</span>
          <input
            type="text" autoComplete="off" value={draft.holderRut}
            onChange={(event) => setDraft({ ...draft, holderRut: maskRutInput(event.target.value) })}
          />
          <small>La cuenta debe pertenecer al RUT del perfil.</small>
        </label>
      </fieldset>
      <div className="provider-profile-actions">
        <button className="button button-primary" type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "Guardando…" : "Guardar cuenta"}
        </button>
      </div>
      {firstError && <p className="marketplace-field-error" role="alert">{firstError}</p>}
      {!firstError && mutation.isError && <p className="marketplace-field-error" role="alert">{payoutAccountErrorMessage(mutation.error)}</p>}
    </form>
  );
}
