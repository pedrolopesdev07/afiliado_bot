"use client";

import Link from "next/link";
import {useEffect, useRef, useState} from "react";
import {useQuery, useQueryClient} from "@tanstack/react-query";
import {api} from "@/lib/api";
import {BatchPanel, type Selection} from "@/components/affiliate-batch-panel";

export default function AliExpressPage() {
  const qc = useQueryClient();
  const [selectionId, setSelectionId] = useState("");
  const [captureId, setCaptureId] = useState("");
  const [importName, setImportName] = useState("");
  const [sameOrder, setSameOrder] = useState(false);
  const [csvText, setCsvText] = useState("");
  const [csvName, setCsvName] = useState("");
  const [importError, setImportError] = useState("");
  const [importing, setImporting] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("selection_id");
    if (id && /^[0-9a-f-]{36}$/i.test(id)) setSelectionId(id);
  }, []);
  const list = useQuery({queryKey: ["ali-selections"], queryFn: () => api<Pick<Selection, "id" | "name" | "status">[]>("/aliexpress/selections")});
  const captures = useQuery({queryKey: ["ali-captures"], queryFn: () => api<{id: string; name: string; count: number; selection_id: string | null}[]>("/aliexpress/captures")});
  const selection = useQuery({queryKey: ["ali-selection", selectionId], enabled: !!selectionId, queryFn: () => api<Selection>(`/aliexpress/selections/${selectionId}`)});
  const error = list.error || selection.error;
  async function loadCsv(file: File) {
    if (!/\.csv$/i.test(file.name)) { setImportError("Selecione somente um arquivo CSV."); return; }
    if (file.size > 1_000_000) { setImportError("O arquivo CSV deve ter no máximo 1 MB."); return; }
    try {
      const text = await file.text();
      if (!text.trim()) throw new Error("O arquivo CSV está vazio.");
      setCsvText(text); setCsvName(file.name); setImportError("");
    } catch (reason) { setImportError(reason instanceof Error ? reason.message : "Não foi possível ler o CSV."); }
  }
  async function createBatchFromCsv() {
    if (!captureId) { setImportError("Selecione a captura da extensão antes de importar o CSV."); return; }
    if (!importName.trim()) { setImportError("Informe um nome para o lote antes de importar o CSV."); return; }
    if (!csvText) { setImportError("Selecione o arquivo CSV retornado pelo AliExpress."); return; }
    setImporting(true); setImportError("");
    try {
      const value = await api<Selection>(`/aliexpress/captures/${captureId}/import-csv`, {method: "POST", body: JSON.stringify({name: importName.trim(), text: csvText, confirmed_order: sameOrder, overwrite_candidate_ids: []})});
      setSelectionId(value.id);
      qc.setQueryData(["ali-selection", value.id], value);
      qc.invalidateQueries({queryKey: ["ali-selections"]});
    } catch (reason) { setImportError(reason instanceof Error ? reason.message : "Não foi possível importar o CSV."); }
    finally { setImporting(false); }
  }
  return <>
    <p className="eyebrow">AliExpress</p>
    <h1 className="mt-2 text-3xl font-bold">Links de afiliados em lote</h1>
    <p className="muted my-4">Capture anúncios, exporte até 150 links por CSV e importe os links de rastreamento gerados no portal AliExpress.</p>
    <div className="action-links mb-6">
      <Link className="btn" href="/aliexpress/capturas">Abrir extensão e capturas</Link>
      <a className="btn-secondary" href="https://portals.aliexpress.com/" target="_blank" rel="noreferrer">Abrir gerador no portal AliExpress</a>
      <input ref={fileInput} className="sr-only" type="file" accept=".csv,text/csv,application/csv,application/vnd.ms-excel" onChange={event => {const file = event.target.files?.[0]; if (file) loadCsv(file); event.target.value = "";}}/>
      <button className="btn-secondary" disabled={importing} onClick={() => fileInput.current?.click()}>Selecionar CSV</button>
    </div>
    <div className="mt-4 grid gap-3 sm:grid-cols-2"><label><span className="label">Captura revisada da extensão</span><select value={captureId} onChange={event => {setCaptureId(event.target.value); const row = captures.data?.find(item => item.id === event.target.value); setImportName(row?.name ?? "");}}><option value="">Selecione a captura</option>{captures.data?.filter(row => !row.selection_id).map(row => <option key={row.id} value={row.id}>{row.name} · {row.count} produtos</option>)}</select></label><label><span className="label">Nome do lote</span><input value={importName} maxLength={150} placeholder="Ofertas AliExpress de hoje" onChange={event => setImportName(event.target.value)}/></label></div>
    <label className="mt-3 flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1 h-4 w-4" checked={sameOrder} onChange={event => setSameOrder(event.target.checked)}/><span>Se o CSV tiver apenas links de afiliado, confirmo que eles mantêm a mesma ordem dos links enviados ao AliExpress.</span></label>
    {captures.data && !captures.data.some(row => !row.selection_id) && <p className="muted mt-3 text-sm">Salve e revise uma captura antes de importar o CSV de afiliados.</p>}
    {csvName && <p className="status-ok mt-3 text-sm">CSV carregado: {csvName}. Agora defina o lote e confirme a criação.</p>}
    <button className="btn mt-4" disabled={importing || !csvText} onClick={createBatchFromCsv}>{importing ? "Criando anúncios..." : "Criar lote e gerar anúncios para revisão"}</button>
    <label><span className="label">Lotes preparados</span><select value={selectionId} onChange={e => setSelectionId(e.target.value)}>
      <option value="">Selecione um lote</option>
      {list.data?.map(row => <option key={row.id} value={row.id}>{row.name} · {row.status === "completed" ? "Concluído" : "Aguardando links"}</option>)}
    </select></label>
    {list.isLoading || selection.isFetching ? <p className="muted mt-4">Carregando lotes...</p> : null}
    {error && <p role="alert" className="status-warn mt-4">{error.message}</p>}
    {importError && <p role="alert" className="status-warn mt-4">{importError}</p>}
    {list.data?.length === 0 && <p className="muted mt-4">Abra uma captura, salve e confira os produtos para preparar seu primeiro lote.</p>}
    {selection.data?.batches.map(batch => <BatchPanel key={batch.id} marketplace="aliexpress" batch={batch}
      items={selection.data.items.filter(item => item.batch_id === batch.id)}
      onChanged={value => {qc.setQueryData(["ali-selection", value.id], value); qc.invalidateQueries({queryKey: ["ali-selections"]});}}/>)}
  </>;
}
