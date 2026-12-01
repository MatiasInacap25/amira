"use client";

import { useEffect, useState } from "react";
import { signedTaxEvidenceHref } from "@/lib/tax-evidence-link";

export function SignedDocument({ title, url, kind, expiresIn, empty }: {
  title: string; url: unknown; kind: unknown; expiresIn: unknown; empty: string;
}) {
  const href = signedTaxEvidenceHref(url);
  return <section className="min-w-0 space-y-2" aria-label={title}>
    <h3 className="font-semibold">{title}</h3>
    {href && (kind === "pdf" || kind === "image")
      ? <DocumentPreview key={href} title={title} href={href} kind={kind}
        expiresIn={typeof expiresIn === "number" && Number.isFinite(expiresIn) && expiresIn > 0 ? expiresIn : null} />
      : <p>{empty}</p>}
  </section>;
}

function DocumentPreview({ title, href, kind, expiresIn }: {
  title: string; href: string; kind: "pdf" | "image"; expiresIn: number | null;
}) {
  const [expired, setExpired] = useState(false);
  const [imageFailed, setImageFailed] = useState(false);

  useEffect(() => {
    if (expiresIn === null) return;
    const timer = window.setTimeout(() => setExpired(true), expiresIn * 1000);
    return () => window.clearTimeout(timer);
  }, [expiresIn]);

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
