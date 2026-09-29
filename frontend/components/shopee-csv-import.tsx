"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { api } from "@/lib/api";
import { brasiliaInput } from "@/components/publication-controls";

type ImportResult = {
  total: number;
  imported: number;
  duplicates: number;
  invalid: number;
  errors: { line: number; message: string }[];
  estimated_prices: { title: string; price: string }[];
  enriched: number;
  with_image: number;
  enrichment_warnings: { title: string; message: string }[];
};

export function ShopeeCsvImport() {
  const [file, setFile] = useState<File | null>(null);
  const [generated, setGenerated] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();
  const complete = useMutation({
    mutationFn: () => api<{ checked: number; updated: number; with_image: number; unavailable: number }>(
      "/marketplaces/shopee/complete-pending", { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["candidates"] }),
  });
  const upload = useMutation({
    mutationFn: async () => {
      if (!file || !/\.csv$/i.test(file.name)) throw new Error("Selecione o arquivo CSV da Shopee.");
      if (file.size === 0 || file.size > 5 * 1024 * 1024) throw new Error("Selecione um CSV não vazio de até 5 MB.");
      const date = new Date(`${generated}-03:00`);
      if (!generated || !Number.isFinite(date.getTime()) || date.getTime() > Date.now()) {
        throw new Error("Informe a data e hora em que os links foram gerados (Brasília), sem data futura.");
      }
      return api<ImportResult>(`/marketplaces/shopee/import-csv?generated_at=${encodeURIComponent(date.toISOString())}`, {
        method: "POST",
        headers: { "Content-Type": "text/csv" },
        body: file,
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["candidates"] });
      setFile(null);
      if (input.current) input.current.value = "";
    },
  });

  return (
    <section className="card mb-6 space-y-4">
      <div>
        <h2 className="text-lg font-bold">Importar links em massa da Shopee</h2>
        <p className="muted mt-2 text-sm">
          Envie o CSV BatchProductLinks, que também abre no Excel. Os produtos e anúncios serão gerados na fila de revisão para você editar, remover ou aprovar para a automação.
        </p>
        <p className="muted mt-2 text-sm">
          Buscamos fotos, preço atual, avaliação, vendas e categoria na API Shopee. Se algum produto não retornar, os dados do CSV serão mantidos para revisão. Seus links afiliados serão preservados.
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <label>
          <span className="label">Arquivo CSV da Shopee (até 5 MB e 1.000 produtos)</span>
          <input ref={input} type="file" accept=".csv,text/csv" disabled={upload.isPending}
            onChange={e => { setFile(e.target.files?.[0] ?? null); upload.reset(); }} />
        </label>
        <label>
          <span className="label">Quando os links foram gerados (horário de Brasília)</span>
          <input type="datetime-local" value={generated} required disabled={upload.isPending}
            max={brasiliaInput(new Date().toISOString())}
            onChange={e => { setGenerated(e.target.value); upload.reset(); }} />
          <span className="muted text-xs">A validade de 7 dias conta a partir dessa data, não da importação.</span>
        </label>
      </div>
      <button className="btn" disabled={!file || !generated || upload.isPending || complete.isPending} onClick={() => upload.mutate()}>
        <Upload size={18} /> {upload.isPending ? "Buscando fotos e gerando anúncios..." : "Importar para revisão"}
      </button>
      <div className="space-y-2">
        <button className="btn-secondary" disabled={upload.isPending || complete.isPending} onClick={() => complete.mutate()}>
          {complete.isPending ? "Consultando a Shopee..." : "Completar fotos e dados dos CSVs já importados"}
        </button>
        <p className="muted text-xs">Completa campos vazios dos produtos em revisão. Preserva suas fotos, preços, mensagens e links já editados.</p>
        {complete.error && <p role="alert" className="text-sm text-rose-300">{complete.error.message}</p>}
        {complete.data && <p role="status" className="text-sm">{complete.data.checked} consultado(s), {complete.data.updated} atualizado(s), {complete.data.with_image} foto(s) adicionada(s). {complete.data.unavailable > 0 && `${complete.data.unavailable} produto(s) indisponível(is) na API; tente novamente mais tarde.`}</p>}
      </div>
      {upload.error && <p role="alert" className="text-sm text-rose-300">{upload.error.message}</p>}
      {upload.data && (
        <div role="status" className="space-y-3 text-sm">
          <p>{upload.data.total} produto(s) no arquivo: {upload.data.imported} importado(s), {upload.data.duplicates} duplicado(s) ignorado(s) e {upload.data.invalid} inválido(s).</p>
          <p>{upload.data.enriched} produto(s) complementado(s) pela API, {upload.data.with_image} com foto.</p>
          {upload.data.enrichment_warnings.length > 0 && <details className="status-warn rounded-xl p-3">
            <summary className="cursor-pointer">{upload.data.enrichment_warnings.length} produto(s) mantido(s) com os dados do CSV</summary>
            <ul className="mt-2 max-h-60 space-y-1 overflow-auto">{upload.data.enrichment_warnings.map((warning, index) => <li key={index}>{warning.title}: {warning.message}</li>)}</ul>
          </details>}
          <Link href="/automation" className="btn-secondary">Abrir fila de revisão</Link>
          {upload.data.estimated_prices.length > 0 && (
            <div className="status-warn rounded-xl p-3">
              <p>Confira estes preços antes de aprovar: a Shopee os exportou abreviados (por exemplo, 1,6mil). Os anúncios indicam que o valor é aproximado.</p>
              <ul className="mt-2 space-y-1">{upload.data.estimated_prices.map((item, index) => (
                <li key={index}>{item.title}: {Number(item.price).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })}</li>
              ))}</ul>
            </div>
          )}
          {upload.data.errors.length > 0 && (
            <details>
              <summary className="cursor-pointer">Ver linhas que precisam de correção</summary>
              <ul className="mt-2 max-h-60 space-y-1 overflow-auto">
                {upload.data.errors.map(error => <li key={error.line}>Linha {error.line}: {error.message}</li>)}
              </ul>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
