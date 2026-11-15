"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { brasiliaInput } from "@/components/publication-controls";

export function ShopeeLinkImport() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [generated, setGenerated] = useState("");
  const [progress, setProgress] = useState(0);
  const [notice, setNotice] = useState("");
  const links = [...new Set(text.split(/\r?\n/).map(line => line.trim()).filter(Boolean))];
  const generate = useMutation({
    mutationFn: async () => {
      const date = new Date(`${generated}-03:00`);
      if (!generated || !Number.isFinite(date.getTime()) || date > new Date())
        throw new Error("Informe a data real de geração dos links, sem data futura.");
      if (!links.length || links.length > 50) throw new Error("Cole de 1 a 50 links, um por linha.");
      for (const link of links) {
        let url: URL;
        try { url = new URL(link); } catch { throw new Error(`Link inválido: ${link}`); }
        if (url.protocol !== "https:" || !["shopee.com.br", "www.shopee.com.br", "s.shopee.com.br", "shope.ee"].includes(url.hostname))
          throw new Error("Use apenas links HTTPS da Shopee, um por linha.");
      }
      setProgress(0);
      setNotice("");
      const results: { url: string; title?: string; error?: string }[] = [];
      for (const url of links) {
        try {
          const item = await api<{ title: string }>("/marketplaces/shopee/import-link", {
            method: "POST", body: JSON.stringify({ url, generated_at: date.toISOString() }),
          });
          results.push({ url, title: item.title });
        } catch (error) {
          results.push({ url, error: error instanceof Error ? error.message : "Falha ao gerar anúncio." });
        }
        setProgress(results.length);
      }
      return results;
    },
    onSettled: () => { qc.invalidateQueries({ queryKey: ["candidates"] }); },
  });
  return <section className="card mb-6 space-y-4" aria-label="Gerar anúncios Shopee por links em lote">
    <div><h2 className="text-lg font-bold">Colar links de lote e gerar anúncios</h2>
      <p className="muted mt-2 text-sm">Cole os links dos produtos ou os links afiliados da Shopee, um por linha. Buscamos os dados e geramos os anúncios para você editar, remover ou aprovar na Automação.</p>
    </div>
    <label className="block"><span className="label">Links da Shopee (até 50 por lote)</span>
      <textarea rows={6} value={text} disabled={generate.isPending} placeholder={"https://s.shopee.com.br/...\nhttps://shopee.com.br/product/..."}
        onChange={event => { setText(event.target.value); generate.reset(); setNotice(""); }} />
    </label>
    <label className="block max-w-md"><span className="label">Quando os links foram gerados (horário de Brasília)</span>
      <input type="datetime-local" value={generated} max={brasiliaInput(new Date().toISOString())} disabled={generate.isPending}
        onChange={event => { setGenerated(event.target.value); generate.reset(); }} />
      <span className="muted text-xs">Para links afiliados, informe a data real de geração. Para links de produto, informe quando os copiou. Confira o link afiliado antes de aprovar o anúncio.</span>
    </label>
    <div className="flex flex-wrap gap-3">
      <button type="button" className="btn" disabled={!links.length || !generated || generate.isPending} onClick={() => generate.mutate()}>
        <Sparkles size={16} />{generate.isPending ? `Gerando anúncios ${progress}/${links.length}...` : `Gerar ${links.length} anúncio(s) para revisão`}
      </button>
      <button type="button" className="btn-secondary" disabled={!links.length || generate.isPending} onClick={async () => {
        try { await navigator.clipboard.writeText(links.join("\n")); setNotice("Links do lote copiados."); }
        catch { setNotice("Selecione e copie os links diretamente no campo acima."); }
      }}><Copy size={16} />Copiar links do lote</button>
    </div>
    {notice && <p role="status" className="muted text-sm">{notice}</p>}
    {generate.error && <p role="alert" className="status-warn">{generate.error.message}</p>}
    {generate.data && <div className="space-y-3">
      <p role="status" className="status-ok">{generate.data.filter(item => !item.error).length} anúncio(s) gerado(s) para revisão. Nenhuma mensagem foi enviada.</p>
      {generate.data.some(item => item.error) && <div className="status-warn space-y-2 text-sm">
        <p>Os links abaixo precisam de correção. Os demais foram mantidos na revisão.</p>
        {generate.data.filter(item => item.error).map(item => <p key={item.url} className="break-words">{item.url}: {item.error}</p>)}
      </div>}
      <Link href="/automation" className="btn-secondary">Abrir anúncios na Automação</Link>
    </div>}
  </section>;
}
