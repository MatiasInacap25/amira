"use client";

import { useEffect, useState } from "react";
import { signedTaxEvidenceHref } from "@/lib/tax-evidence-link";

export function SignedDocument({ title, url, kind, expiresIn, expiresAt, empty }: {
  title: string; url: unknown; kind: unknown; expiresIn?: unknown; expiresAt?: string; empty: string;
}) {
  const href = signedTaxEvidenceHref(url);
  const ttl = typeof expiresIn === "number" && Number.isFinite(expiresIn) && expiresIn > 0 ? expiresIn * 1000 : null;
  return <section className="min-w-0 space-y-2" aria-label={title}>
    <h3 className="font-semibold">{title}</h3>
    {href && (kind === "pdf" || kind === "image")
      ? <DocumentPreview key={`${href}:${expiresAt ?? ttl}`} title={title} href={href} kind={kind}
        expiresAt={expiresAt} ttl={ttl} />
      : <p>{empty}</p>}
  </section>;
}

function DocumentPreview({ title, href, kind, expiresAt, ttl }: {
  title: string; href: string; kind: "pdf" | "image"; expiresAt?: string; ttl: number | null;
}) {
  const [deadline] = useState(() => expiresAt ? Date.parse(expiresAt) : ttl === null ? Infinity : Date.now() + ttl);
  const [expired, setExpired] = useState(() => deadline <= Date.now());
  const [imageFailed, setImageFailed] = useState(false);

  useEffect(() => {
    if (!Number.isFinite(deadline)) return;
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, deadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [deadline]);

  if (expired) return <p role="status">El enlace expiró. Vuelve a cargar la página.</p>;
  return <>
    {kind === "pdf"
      ? <iframe src={href} title={title} className="h-80 w-full rounded border" referrerPolicy="no-referrer" />
      : imageFailed
        ? <p role="status">No pudimos mostrar la imagen.</p>
        // eslint-disable-next-line @next/next/no-img-element -- Do not proxy or cache a private signed URL.
        : <img src={href} alt={title} className="max-h-80 max-w-full rounded border object-contain"
          referrerPolicy="no-referrer" onError={() => setImageFailed(true)} />}
    <a className="underline" href={href} target="_blank" rel="noopener noreferrer">Abrir en otra pestaña</a>
  </>;
}
