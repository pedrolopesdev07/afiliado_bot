"use client";
import {useEffect, useState} from "react";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {api} from "@/lib/api";
type Queue = {name: string; value: string | number; mined_at: string; potential_return: string | number | null; id: string; offer_id: string; sent_at: string | null; text: string; account: string; destination: string; status: string; error: string | null; can_resolve: boolean; scheduled_for: string};
const labels: Record<string, string> = {pending: "Aguardando", processing: "Envio em conferência", sent: "Enviado", failed: "Falhou", cancelled: "Cancelado", retried: "Nova tentativa criada"};
const money = new Intl.NumberFormat("pt-BR", {style: "currency", currency: "BRL"});
const dateTime = (value: string | null) => value ? new Date(value).toLocaleString("pt-BR", {timeZone: "America/Sao_Paulo", dateStyle: "short", timeStyle: "short"}) : "—";
export default function WhatsAppOfferLogs() {
  const [page, setPage] = useState(1);
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [account, setAccount] = useState("");
  const [destination, setDestination] = useState("");
  const queue = useQuery({queryKey: ["wa-queue"], queryFn: () => api<Queue[]>("/whatsapp/queue"), refetchInterval: 15000});
  const action = useMutation({mutationFn: ({id, action}: {id: string; action: string}) => api(`/whatsapp/queue/${id}/action`, {method: "POST", body: JSON.stringify({action})}), onSuccess: () => {
    for (const key of ["wa-queue", "wa-accounts", "publication-queue", "summary", "logs"]) qc.invalidateQueries({queryKey: [key]});
  }});
  const filtered = (queue.data ?? []).filter(q => (!status || q.status === status) && (!account || q.account === account) && (!destination || q.destination === destination) && `${q.name} ${q.text} ${q.id} ${q.offer_id}`.toLocaleLowerCase("pt-BR").includes(search.trim().toLocaleLowerCase("pt-BR")));
  const totalPages = Math.max(1, Math.ceil(filtered.length / 10));
  const currentPage = Math.min(page, totalPages);
  useEffect(() => setPage(1), [search, status, account, destination]);
  return <div className="space-y-4">
    <div className="card grid gap-4 md:grid-cols-2 xl:grid-cols-4">
      <label><span className="label">Buscar oferta do WhatsApp</span><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Texto ou ID da oferta/publicação"/></label>
      <label><span className="label">Status do WhatsApp</span><select value={status} onChange={e => setStatus(e.target.value)}><option value="">Todos os status</option>{Object.entries(labels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <label><span className="label">Número do WhatsApp</span><select value={account} onChange={e => {setAccount(e.target.value); setDestination("");}}><option value="">Todos os números</option>{Array.from(new Set(queue.data?.map(q => q.account))).map(value => <option key={value} value={value}>{value}</option>)}</select></label>
      <label><span className="label">Grupo do WhatsApp</span><select value={destination} onChange={e => setDestination(e.target.value)}><option value="">Todos os grupos</option>{Array.from(new Set(queue.data?.filter(q => !account || q.account === account).map(q => q.destination))).map(value => <option key={value} value={value}>{value}</option>)}</select></label>
      <button className="btn-secondary" onClick={() => {setSearch(""); setStatus(""); setAccount(""); setDestination("");}}>Limpar filtros do WhatsApp</button>
      <button className="btn-secondary" disabled={queue.isFetching} onClick={() => queue.refetch()}>{queue.isFetching ? "Atualizando..." : "Atualizar WhatsApp"}</button>
    </div>
    {queue.isPending && <p role="status">Carregando publicações do WhatsApp...</p>}
    {(queue.error || action.error) && <p role="alert" className="status-warn">{(queue.error || action.error)?.message}</p>}
<section className="space-y-3">
      <h2 className="text-xl font-bold">WhatsApp: fila e histórico de ofertas</h2>
      <p className="muted text-sm">Últimas 100 publicações. Atualização a cada 15 segundos. Datas em Brasília.</p>
      {!queue.isPending && !queue.error && !filtered.length && <p className="card muted">Nenhuma publicação encontrada.</p>}
      {!!filtered.length && <>
        <p className="muted text-sm">{filtered.length} publicações encontradas · Página {currentPage} de {totalPages}</p>
        <div className="logs-table overflow-hidden rounded-[1.15rem] border">
          <div className="overflow-x-auto"><table className="w-full min-w-[1200px] text-left text-sm">
            <thead className="logs-table-head border-b text-xs uppercase tracking-wider"><tr>
              {["Oferta", "ID", "Valor", "Status", "Data da mineração", "Data da postagem", "Possível retorno", "Detalhes"].map(label => <th key={label} className="p-4">{label}</th>)}
            </tr></thead>
            <tbody className="logs-table-body divide-y">{filtered.slice((currentPage - 1) * 10, currentPage * 10).map(q => <tr key={q.id} className="logs-table-row transition-colors">
              <td className="max-w-[280px] p-4"><span className="line-clamp-2 font-semibold" title={q.name}>{q.name}</span><p className="muted mt-1 text-xs">{q.destination} · {q.account}</p></td>
              <td className="p-4 font-mono text-xs text-zinc-400" title={q.offer_id}>{q.offer_id.slice(0, 8)}…</td>
              <td className="p-4 whitespace-nowrap">{q.value == null ? "—" : money.format(Number(q.value))}</td>
              <td className="p-4"><span className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-bold ${q.status === "sent" ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-300" : q.status === "failed" ? "border-rose-400/20 bg-rose-400/10 text-rose-400" : "border-zinc-400/20 bg-zinc-400/10 text-zinc-300"}`}>{labels[q.status] || q.status}</span></td>
              <td className="logs-table-date p-4 whitespace-nowrap">{dateTime(q.mined_at)}</td>
              <td className="logs-table-date p-4 whitespace-nowrap">{dateTime(q.sent_at)}</td>
              <td className="p-4 whitespace-nowrap text-right font-bold text-emerald-300">{q.potential_return == null ? "—" : money.format(Number(q.potential_return))}</td>
              <td className="p-4"><details><summary className="cursor-pointer whitespace-nowrap">Ver detalhes</summary><div className="mt-3 min-w-64 space-y-3">
                <p className="muted text-xs break-all">Publicação: {q.id}</p><p className="muted text-xs">Agendada: {dateTime(q.scheduled_for)}</p>
                <p className="whitespace-pre-wrap break-words">{q.text}</p>{q.error && <p className="status-warn">{q.error}</p>}<div className="flex flex-wrap gap-2">{q.status === "pending" && <button className="btn" title="Envia agora, ignorando agendamento, pausa, horários e limites de ritmo." disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "send"})}>{action.isPending && action.variables?.id === q.id && action.variables?.action === "send" ? "Enviando..." : "Postar agora"}</button>}{q.status === "pending" && <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "cancel"})}>Cancelar</button>}{q.status === "failed" && <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "retry"})}>Criar nova tentativa</button>}{q.can_resolve && <><button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "confirmed_sent"})}>Conferi: chegou ao grupo</button><button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "confirmed_absent"})}>Conferi: não chegou</button></>}</div>
              </div></details></td>
            </tr>)}</tbody>
          </table></div>
          {totalPages > 1 && <nav className="logs-pagination flex items-center justify-center gap-3 border-t p-4" aria-label="Paginação do WhatsApp">
            <button className="btn-secondary" disabled={currentPage === 1} onClick={() => setPage(currentPage - 1)}>Anterior</button>
            <span className="text-sm">{currentPage} de {totalPages}</span>
            <button className="btn-secondary" disabled={currentPage === totalPages} onClick={() => setPage(currentPage + 1)}>Próxima</button>
          </nav>}
        </div>
      </>}
    </section>
  </div>;
}
