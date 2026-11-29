"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";

export const UUID = /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i;

export function CopyIdentifier({ label, value }: { label: string; value: string }) {
  const [copied, setCopied] = useState(false);
  return <button className="admin-copy" type="button" aria-label={`Copiar ${label}: ${value}`}
    onBlur={() => setCopied(false)}
    onClick={() => { void navigator.clipboard?.writeText(value).then(() => setCopied(true), () => setCopied(false)); }}>
    {copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />}
  </button>;
}
