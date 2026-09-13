"use client";

import Link from "next/link";
import {useEffect, useState} from "react";
import {useQuery} from "@tanstack/react-query";
import {FileUp} from "lucide-react";
import {api} from "@/lib/api";

type Selection = {id: string; name: string; status: string};
type Detail = {batches: {id: string; status: string}[]};

export function AliExpressCsvImport() {
  const [selectionId, setSelectionId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selections = useQuery({queryKey: ["dashboard-ali-selections"], queryFn: () => api<Selection[]>("/aliexpress/selections")});
  const detail = useQuery({queryKey: ["dashboard-ali-selection", selectionId], enabled: !!selectionId, queryFn: () => api<Detail>(`/aliexpress/selections/${selectionId}`)});
  const pending = selections.data?.filter(row => row.status !== "completed") ?? [];
  const batch = detail.data?.batches.find(row => row.status !== "completed");

  useEffect(() => { if (!selectionId && pending[0]) setSelectionId(pending[0].id); }, [pending, selectionId]);

  async function submit() {
    if (!file || !batch) return;
    setBusy(true); setError("");
    try {
      const text = await file.text();
      await api(`/aliexpress/batches/${batch.id}/links`, {method: "POST", body: JSON.stringify({text, confirmed_order: false, overwrite_candidate_ids: []})});
      window.location.assign(`/aliexpress?selection_id=${selectionId}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Não foi possível importar o CSV.");
      setBusy(false);
    }
  }

  return <section className="card mt-5 border-[#ff474c]/30">
    <div className="flex flex-wrap items-start justify-between gap-4"><div><p className="eyebrow">AliExpress</p><h2 className="mt-2 text-xl font-black">Importar CSV de links afiliados</h2><p className="muted mt-2 text-sm">Importe o arquivo devolvido pelo portal. Os anúncios usam os produtos já capturados pela extensão.</p></div><span className="grid h-11 w-11 place-items-center rounded-xl bg-[#ff474c]/10 text-[#ff6a6e]"><FileUp size={21}/></span></div>
    {pending.length ? <div className="mt-4 grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto]"><label><span className="label">Lote da extensão</span><select value={selectionId} onChange={event => {setSelectionId(event.target.value); setFile(null); setError("");}}>{pending.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label><label><span className="label">Arquivo CSV</span><input type="file" accept=".csv,text/csv,application/csv,application/vnd.ms-excel" disabled={busy} onChange={event => {const next = event.target.files?.[0] ?? null; setError(""); setFile(next && /\.csv$/i.test(next.name) ? next : null); if (next && !/\.csv$/i.test(next.name)) setError("Selecione somente um arquivo CSV."); event.target.value = "";}}/></label></div> : <p className="muted mt-4 text-sm">Nenhum lote AliExpress aguardando links. Capture e revise os produtos primeiro.</p>}
    {error && <p role="alert" className="status-warn mt-3 text-sm">{error}</p>}
    <button className="btn mt-4" disabled={!file || !batch || busy} onClick={submit}>{busy ? "Importando..." : "Importar CSV e gerar anúncios"}</button><Link href="/aliexpress/capturas" className="ml-3 text-sm text-violet-400">Abrir capturas</Link>
  </section>;
}
