"use client";
import {useState} from "react";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {QrCode, RefreshCw} from "lucide-react";
import {api} from "@/lib/api";
export type Account = {id: string; nickname: string; phone_number: string | null; status: string; enabled: boolean; daily_limit: number; hourly_limit: number; min_interval_seconds: number; start_hour: number; end_hour: number; restricted_until: string | null; delay_reason: string | null; stats: {attempts_24h: number; sent_7d: number; failed_7d: number; days_registered: number; load_percent: number; capacity_24h: number; events: {kind: string; detail: string; at: string}[]}};
const labels: Record<string, string> = {connected: "Conectado", disconnected: "Desconectado", connecting: "Conectando", qr: "Aguardando leitura do QR", logged_out: "Sessão encerrada", pending: "Aguardando", processing: "Envio em conferência", sent: "Enviado", failed: "Falhou", cancelled: "Cancelado", retried: "Nova tentativa criada"};
export default function AccountCard({account, refresh}: {account: Account; refresh: () => void}) {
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

