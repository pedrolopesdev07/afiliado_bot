"use client";
import {useState} from "react";
import Link from "next/link";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {MessageCircle, QrCode, RefreshCw} from "lucide-react";
import {api} from "@/lib/api";
import {LLMSuggestions} from "@/components/llm-suggestions";

type Account = {id: string; nickname: string; phone_number: string | null; status: string; enabled: boolean; daily_limit: number; hourly_limit: number; min_interval_seconds: number; start_hour: number; end_hour: number; restricted_until: string | null; delay_reason: string | null; stats: {attempts_24h: number; sent_7d: number; failed_7d: number; days_registered: number; load_percent: number; capacity_24h: number; events: {kind: string; detail: string; at: string}[]}};
type Destination = {id: string; group_id: string; account_id: string; name: string};
type Offer = {id: string; generated_text: string; edited_text: string | null; product: {title: string}};
type Queue = {id: string; text: string; account: string; destination: string; status: string; error: string | null; can_resolve: boolean; scheduled_for: string};
type Plan = {group_id: string; destination?: string; account?: string; blocked: string | null; delay_reason?: string | null; capacity_24h?: number};
const labels: Record<string, string> = {connected: "Conectado", disconnected: "Desconectado", connecting: "Conectando", qr: "Aguardando leitura do QR", logged_out: "Sessão encerrada", pending: "Aguardando", processing: "Envio em conferência", sent: "Enviado", failed: "Falhou", cancelled: "Cancelado", retried: "Nova tentativa criada"};

function AccountCard({account, refresh}: {account: Account; refresh: () => void}) {
  const [pairing, setPairing] = useState(false);
  const [editing, setEditing] = useState(false);
  const connection = useQuery({queryKey: ["wa-connection", account.id], queryFn: () => api<{status: string; qr: string | null}>(`/whatsapp/accounts/${account.id}/connection`), refetchInterval: pairing ? 3000 : 30000});
  const connect = useMutation({mutationFn: () => api(`/whatsapp/accounts/${account.id}/connect`, {method: "POST"}), onSuccess: () => {setPairing(true); connection.refetch(); refresh();}});
  const disconnect = useMutation({mutationFn: () => api(`/whatsapp/accounts/${account.id}/disconnect`, {method: "POST"}), onSuccess: () => {setPairing(false); connection.refetch(); refresh();}});
  const groups = useMutation({mutationFn: () => api<{count: number}>(`/whatsapp/accounts/${account.id}/groups`, {method: "POST"}), onSuccess: refresh});
  const save = useMutation({mutationFn: (data: unknown) => api(`/whatsapp/accounts/${account.id}`, {method: "PATCH", body: JSON.stringify(data)}), onSuccess: () => {setEditing(false); refresh();}});
  const liveStatus = connection.data?.status || account.status;
  const error = connect.error || disconnect.error || groups.error || save.error || connection.error;
  return <article className="card space-y-4">
    <div className="flex justify-between gap-3"><div><h2 className="font-bold text-lg">{account.nickname}</h2><p className="muted text-sm">{account.phone_number ? `•••• ${account.phone_number.slice(-4)}` : "Número ainda não vinculado"}</p></div><span className="text-sm">{labels[liveStatus] || liveStatus}</span></div>
    <div className="grid grid-cols-2 gap-3 text-sm"><p><b>{account.stats.attempts_24h}</b> tentativas / 24h</p><p><b>{account.stats.load_percent}%</b> dos limites</p><p><b>{account.stats.sent_7d}</b> enviados / 7 dias</p><p><b>{account.stats.failed_7d}</b> falhas / 7 dias</p></div>
    <p className="muted text-xs">Cadastrado há {account.stats.days_registered} dias. Carga mede uso dos limites configurados; não prevê banimento ou vida útil.</p>
    <p className="text-sm">{account.delay_reason || "Disponível conforme as regras de envio"}</p>
    <div className="flex flex-wrap gap-2"><button className="btn-secondary" disabled={connect.isPending} onClick={() => connect.mutate()}><QrCode size={16}/>Conectar</button><button className="btn-secondary" disabled={groups.isPending || liveStatus !== "connected"} onClick={() => groups.mutate()}><RefreshCw size={16}/>Sincronizar grupos</button><button className="btn-secondary" onClick={() => setEditing(!editing)}>Configurar</button><button disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>Desconectar</button></div>
    {pairing && connection.data?.qr?.startsWith("data:image/png;base64,") && <div className="space-y-2"><img className="w-64 max-w-full rounded-xl" src={connection.data.qr} alt="QR code para conectar o WhatsApp"/><p className="text-sm muted">No celular: WhatsApp → Aparelhos conectados → Conectar aparelho.</p></div>}
    {groups.data && <p className="status-ok text-sm">{groups.data.count} grupos sincronizados.</p>}
    {error && <p role="alert" className="text-rose-500 text-sm">{error.message}</p>}
    {editing && <form className="grid gap-3 border-t border-[var(--line)] pt-4" onSubmit={e => {e.preventDefault(); const f = new FormData(e.currentTarget); save.mutate({enabled: f.get("enabled") === "on", daily_limit: Number(f.get("daily_limit")), hourly_limit: Number(f.get("hourly_limit")), min_interval_seconds: Number(f.get("min_interval_seconds")), start_hour: Number(f.get("start_hour")), end_hour: Number(f.get("end_hour")), restricted_until: f.get("restricted_until") ? new Date(String(f.get("restricted_until")) + "-03:00").toISOString() : null});}}>
      <label className="flex gap-2 items-center"><input type="checkbox" name="enabled" className="!w-auto" defaultChecked={account.enabled}/>Habilitar envios automáticos</label>
      <div className="grid grid-cols-2 gap-3">{[{name: "daily_limit", label: "Limite / 24h", max: 1000}, {name: "hourly_limit", label: "Limite / hora", max: 100}, {name: "min_interval_seconds", label: "Intervalo (segundos)", max: 86400}, {name: "start_hour", label: "Hora inicial (Brasília)", max: 23}, {name: "end_hour", label: "Hora final (Brasília)", max: 23}].map(f => <label key={f.name}><span className="label">{f.label}</span><input type="number" name={f.name} min={f.name.includes("hour") && f.name !== "hourly_limit" ? 0 : f.name === "min_interval_seconds" ? 30 : 1} max={f.max} required defaultValue={account[f.name as keyof Account] as number}/></label>)}</div>
      <p className="muted text-xs">Horários iguais permitem o dia inteiro. Os limites são preferências operacionais, não garantias de segurança.</p>
      <label><span className="label">Restrição informada até (Brasília, opcional)</span><input type="datetime-local" name="restricted_until" defaultValue={account.restricted_until ? new Date(new Date(account.restricted_until).getTime() - 3 * 3600000).toISOString().slice(0, 16) : ""}/></label>
      <button className="btn" disabled={save.isPending}>Salvar configuração</button>
    </form>}
    <details><summary className="text-sm cursor-pointer">Histórico de conexão e restrições</summary><ul className="mt-3 space-y-2 text-xs">{account.stats.events.map((event, i) => <li key={i}>{new Date(event.at).toLocaleString("pt-BR")} · {event.detail}</li>)}{!account.stats.events.length && <li className="muted">Nenhum evento registrado.</li>}</ul></details>
  </article>;
}

export default function WhatsAppPage() {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [offerId, setOfferId] = useState("");
  const [text, setText] = useState("");
  const [groups, setGroups] = useState<string[]>([]);
  const [schedule, setSchedule] = useState("");
  const [requestKey, setRequestKey] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const accounts = useQuery({queryKey: ["wa-accounts"], queryFn: () => api<Account[]>("/whatsapp/accounts"), refetchInterval: 15000});
  const destinations = useQuery({queryKey: ["wa-destinations"], queryFn: () => api<Destination[]>("/whatsapp/destinations")});
  const offers = useQuery({queryKey: ["offers"], queryFn: () => api<Offer[]>("/offers")});
  const queue = useQuery({queryKey: ["wa-queue"], queryFn: () => api<Queue[]>("/whatsapp/queue"), refetchInterval: 15000});
  function refresh() {for (const key of ["wa-accounts", "wa-destinations", "wa-queue"]) qc.invalidateQueries({queryKey: [key]});}
  const create = useMutation({mutationFn: () => api("/whatsapp/accounts", {method: "POST", body: JSON.stringify({nickname: name})}), onSuccess: () => {setName(""); refresh();}});
  const payload = () => ({offer_id: offerId, group_ids: groups, text, request_key: requestKey, scheduled_for: schedule ? new Date(schedule + "-03:00").toISOString() : null});
  const preview = useMutation({mutationFn: (key: string) => api<{plan: Plan[]}>("/whatsapp/preview", {method: "POST", body: JSON.stringify({...payload(), request_key: key})})});
  const enqueue = useMutation({mutationFn: () => api("/whatsapp/enqueue", {method: "POST", body: JSON.stringify(payload())}), onSuccess: () => {preview.reset(); setGroups([]); setConfirmed(false); refresh();}});
  const action = useMutation({mutationFn: ({id, action}: {id: string; action: string}) => api(`/whatsapp/queue/${id}/action`, {method: "POST", body: JSON.stringify({action})}), onSuccess: refresh});
  const uniqueGroups = Array.from(new Map((destinations.data || []).map(d => [d.group_id, d])).values());
  function invalidatePlan() {preview.reset(); enqueue.reset(); setConfirmed(false);}
  const error = accounts.error || destinations.error || offers.error || queue.error || create.error || preview.error || enqueue.error || action.error;
  return <div className="space-y-7">
    <header><p className="eyebrow">Publicação multicanal</p><h1 className="mt-2 text-3xl font-bold flex items-center gap-3"><MessageCircle/>WhatsApp</h1><p className="muted mt-3">Conecte até quatro números, acompanhe a operação e distribua ofertas nos seus grupos.</p><Link href="/intelligence" className="inline-block mt-3 text-violet-500">Pedir uma análise ao assistente →</Link></header>
    {error && <p role="alert" className="text-rose-500">{error.message}</p>}
    <form className="card flex flex-wrap gap-3" onSubmit={e => {e.preventDefault(); create.mutate();}}><label className="flex-1"><span className="label">Nome do número</span><input value={name} onChange={e => setName(e.target.value)} maxLength={100} required placeholder="Principal, Atendimento..."/></label><button className="btn self-end" disabled={create.isPending || (accounts.data?.length || 0) >= 4}>Adicionar número</button></form>
    <div className="grid gap-4 xl:grid-cols-2">{accounts.data?.map(a => <AccountCard key={a.id} account={a} refresh={refresh}/>)}</div>
    <section className="card space-y-4"><h2 className="text-xl font-bold">Preparar publicação</h2><p className="muted text-sm">Envie para grupos que aceitaram receber suas ofertas. A fila respeita limites e horários de cada número.</p>
      <label><span className="label">Oferta</span><select value={offerId} onChange={e => {setOfferId(e.target.value); const offer = offers.data?.find(o => o.id === e.target.value); setText(offer?.edited_text || offer?.generated_text || ""); invalidatePlan();}}><option value="">Selecione uma oferta salva</option>{offers.data?.map(o => <option key={o.id} value={o.id}>{o.product.title}</option>)}</select></label>
      {offerId && <><label><span className="label">Mensagem (envio de texto com link)</span><textarea rows={7} value={text} maxLength={1024} onChange={e => {setText(e.target.value); invalidatePlan();}}/></label><LLMSuggestions key={offerId} identity={offerId} platform="whatsapp" onApply={value => {setText(value); invalidatePlan();}}/></>}
      <fieldset><legend className="label">Grupos</legend><div className="grid gap-2 sm:grid-cols-2">{uniqueGroups.map(d => <label key={d.group_id} className="flex gap-2 items-center text-sm"><input className="!w-auto" type="checkbox" checked={groups.includes(d.group_id)} onChange={e => {setGroups(e.target.checked ? [...groups, d.group_id] : groups.filter(g => g !== d.group_id)); invalidatePlan();}}/>{d.name}</label>)}</div>{!uniqueGroups.length && <p className="muted text-sm">Conecte um número e sincronize seus grupos.</p>}</fieldset>
      <label><span className="label">Agendar para (Brasília, opcional)</span><input type="datetime-local" value={schedule} onChange={e => {setSchedule(e.target.value); invalidatePlan();}}/></label>
      <button className="btn-secondary" disabled={!offerId || !groups.length || text.trim().length < 20 || preview.isPending} onClick={() => {const key = crypto.randomUUID(); setRequestKey(key); preview.mutate(key);}}>Conferir distribuição</button>
      {preview.data && <div className="space-y-3 border-t border-[var(--line)] pt-4">{preview.data.plan.map(p => <p key={p.group_id} className="text-sm">{p.destination || "Grupo"} → {p.blocked || `${p.account} · ${p.delay_reason || "respeitará a fila"} · capacidade restante estimada: ${p.capacity_24h}`}</p>)}<label className="flex gap-2 items-center text-sm"><input type="checkbox" className="!w-auto" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>Revisei a mensagem e os grupos que receberão a oferta.</label><button className="btn" disabled={!confirmed || enqueue.isPending || preview.data.plan.some(p => !!p.blocked)} onClick={() => enqueue.mutate()}>Confirmar e adicionar à fila</button></div>}
      {enqueue.isSuccess && <p className="status-ok">Publicações adicionadas à fila.</p>}
    </section>
    <section className="space-y-3"><h2 className="text-xl font-bold">Fila e histórico</h2><p className="muted text-sm">Últimas 100 publicações. Atualização a cada 15 segundos.</p>{!queue.data?.length && <p className="card muted">Nenhuma publicação ainda.</p>}{queue.data?.map(q => <article key={q.id} className="card space-y-3"><div className="flex flex-wrap justify-between gap-2"><b>{q.destination} · {q.account}</b><span>{labels[q.status] || q.status}</span></div><p className="whitespace-pre-wrap break-words text-sm">{q.text}</p><p className="muted text-xs">Agendada: {new Date(q.scheduled_for).toLocaleString("pt-BR", {timeZone: "America/Sao_Paulo"})} (Brasília)</p>{q.error && <p className="status-warn text-sm">{q.error}</p>}<div className="flex flex-wrap gap-2">{q.status === "pending" && <button className="btn" title="Envia agora, ignorando agendamento, pausa, hor?rios e limites de ritmo." disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "send"})}>{action.isPending && action.variables?.id === q.id && action.variables?.action === "send" ? "Enviando..." : "Postar agora"}</button>}{q.status === "pending" && <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "cancel"})}>Cancelar</button>}{q.status === "failed" && <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "retry"})}>Criar nova tentativa</button>}{q.can_resolve && <><button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "confirmed_sent"})}>Conferi: chegou ao grupo</button><button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate({id: q.id, action: "confirmed_absent"})}>Conferi: não chegou</button></>}</div></article>)}</section>
  </div>;
}
