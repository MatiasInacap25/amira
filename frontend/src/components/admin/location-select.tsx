"use client";

import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { getLocations } from "@/lib/marketplace-api";

export function locationName(commune: unknown, region: unknown) {
  return [commune, region].filter((name): name is string => typeof name === "string" && Boolean(name)).join(", ") || "—";
}

export function LocationSelect({ name, label, initialValue, kind, emptyLabel, initialLabel }: {
  name: string;
  label: string;
  initialValue: string;
  kind: "region" | "commune";
  emptyLabel: string;
  initialLabel?: string;
}) {
  const statusId = useId();
  const [value, setValue] = useState(initialValue);
  const catalog = useQuery({
    queryKey: ["locations"],
    queryFn: ({ signal }) => getLocations(signal),
    retry: false,
    staleTime: 60 * 60 * 1000,
  });
  const regions = catalog.data?.regions ?? [];
  const options = kind === "region" ? regions : regions.flatMap((region) =>
    region.communes.map((commune) => ({ code: commune.code, name: locationName(commune.name, region.name) })));
  const needsFallback = initialValue !== "" && !options.some(({ code }) => code === initialValue);
  const failed = catalog.isError && !catalog.data;
  const loading = catalog.isFetching && !catalog.data;

  return <div className="grid content-start gap-1">
    <label className="grid gap-1">{label}
      <select className="admin-input" name={name} value={value}
        aria-describedby={loading || failed ? statusId : undefined} onChange={(event) => setValue(event.target.value)}>
        <option value="">{emptyLabel}</option>
        {needsFallback && <option value={initialValue}>{initialLabel ?? "Ubicación actual"}</option>}
        {options.map(({ code, name }) => <option key={code} value={code}>{name}</option>)}
      </select>
    </label>
    {loading && <small id={statusId} role="status">Cargando ubicaciones…</small>}
    {failed && !loading && <>
      <small id={statusId} role="status">No se pudieron cargar las ubicaciones.</small>
      <button type="button" className="admin-button justify-self-start text-xs"
        aria-label="Reintentar carga de ubicaciones" onClick={() => { void catalog.refetch(); }}>Reintentar</button>
    </>}
  </div>;
}
