"use client";

import {useState} from "react";
import {useMutation} from "@tanstack/react-query";
import {api} from "@/lib/api";
import {brasiliaInput} from "@/components/publication-controls";

export type AffiliateLifetime = {
  offer_id: string;
  affiliate_url: string | null;
  affiliate_generated_at: string | null;
  affiliate_expires_at: string | null;
  affiliate_date_estimated: boolean;
  affiliate_expired: boolean;
  message_text: string;
  status: string;
};

export function AffiliateLinkControl({item, refresh}: {item: AffiliateLifetime; refresh: () => void}) {
  const [url, setUrl] = useState(item.affiliate_url ?? "");
  const [generated, setGenerated] = useState(brasiliaInput(item.affiliate_generated_at));
  const [message, setMessage] = useState(item.message_text);
  const save = useMutation({mutationFn: () => api(`/automation/offers/${item.offer_id}/affiliate-link`, {
    method: "PATCH", body: JSON.stringify({affiliate_url: url,
      affiliate_generated_at: new Date(`${generated}-03:00`).toISOString(), message_text: message}),
  }), onSuccess: refresh});
  const date = (value: string) => new Date(value).toLocaleString("pt-BR", {timeZone: "America/Sao_Paulo"});
  if (!item.affiliate_expires_at) return null;
  return <section className={`rounded-xl border p-3 space-y-2 ${item.affiliate_expired ? "border-red-400/50 bg-red-500/5" : "border-[var(--line)]"}`}>
    <p className="font-semibold text-sm">{item.affiliate_expired ? "Link afiliado expirado" : "Validade do link afiliado"}</p>
    <p className="text-sm">{item.affiliate_expired ? "Venceu em" : "Vence em"} {date(item.affiliate_expires_at)} (Brasília)</p>
    {item.affiliate_date_estimated && <p className="muted text-xs">Data estimada a partir do cadastro do link. Informe a geração real para corrigir o prazo.</p>}
    {!["processing", "completed", "sent"].includes(item.status) && <details>
      <summary className="cursor-pointer text-sm font-semibold">Atualizar link e data de geração</summary>
      <div className="mt-3 space-y-3">
        <label className="block"><span className="label">Link afiliado</span><input type="url" value={url} onChange={e => {
          const next = e.target.value;
          if (url) setMessage(message.split(url).join(next));
          setUrl(next);
        }}/></label>
        <label className="block"><span className="label">Gerado em (Brasília)</span><input type="datetime-local" value={generated} max={brasiliaInput(new Date().toISOString())} onChange={e => setGenerated(e.target.value)}/></label>
        <button type="button" className="btn-secondary text-xs" onClick={() => setGenerated(brasiliaInput(new Date().toISOString()))}>Acabei de gerar este link</button>
        <label className="block"><span className="label">Mensagem com o link atualizado</span><textarea rows={5} maxLength={1024} value={message} onChange={e => setMessage(e.target.value)}/></label>
        <p className="muted text-xs">Atualiza os envios pendentes desta oferta. A pausa e o agendamento continuam valendo; itens com falha precisam de nova tentativa.</p>
        <button type="button" className="btn" disabled={save.isPending || !generated || !/^https?:\/\//.test(url) || !message.includes(url) || message.length < 20} onClick={() => save.mutate()}>{save.isPending ? "Salvando..." : "Salvar link e validade"}</button>
        {save.error && <p role="alert" className="text-red-500">{save.error.message}</p>}
        {save.isSuccess && <p role="status">Link atualizado.</p>}
      </div>
    </details>}
  </section>;
}
