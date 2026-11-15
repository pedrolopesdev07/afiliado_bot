"use client";
import {useState} from "react";
import {useMutation, useQuery} from "@tanstack/react-query";
import {QrCode, RefreshCw} from "lucide-react";
import {api} from "@/lib/api";
export type Account = {id: string; nickname: string; phone_number: string | null; status: string; enabled: boolean; delay_reason: string | null; stats: {attempts_24h: number; sent_7d: number; failed_7d: number; days_registered: number; events: {kind: string; detail: string; at: string}[]}};
const labels: Record<string, string> = {connected: "Conectado", disconnected: "Desconectado", connecting: "Conectando", qr: "Aguardando leitura do QR", logged_out: "Sessão encerrada", pending: "Aguardando", processing: "Envio em conferência", sent: "Enviado", failed: "Falhou", cancelled: "Cancelado", retried: "Nova tentativa criada"};
export default function AccountCard({account, refresh}: {account: Account; refresh: () => void}) {
  const [pairing, setPairing] = useState(false);
  const connection = useQuery({queryKey: ["wa-connection", account.id], queryFn: () => api<{status: string; qr: string | null}>(`/whatsapp/accounts/${account.id}/connection`), refetchInterval: pairing ? 3000 : 30000});
  const connect = useMutation({mutationFn: () => api(`/whatsapp/accounts/${account.id}/connect`, {method: "POST"}), onSuccess: () => {setPairing(true); connection.refetch(); refresh();}});
  const disconnect = useMutation({mutationFn: () => api(`/whatsapp/accounts/${account.id}/disconnect`, {method: "POST"}), onSuccess: () => {setPairing(false); connection.refetch(); refresh();}});
  const groups = useMutation({mutationFn: () => api<{count: number}>(`/whatsapp/accounts/${account.id}/groups`, {method: "POST"}), onSuccess: refresh});
  const liveStatus = connection.data?.status || account.status;
  const error = connect.error || disconnect.error || groups.error || connection.error;
  return <article className="card space-y-4">
    <div className="flex justify-between gap-3"><div><h2 className="font-bold text-lg">{account.nickname}</h2><p className="muted text-sm">{account.phone_number ? `•••• ${account.phone_number.slice(-4)}` : "Número ainda não vinculado"}</p></div><span className="text-sm">{labels[liveStatus] || liveStatus}</span></div>
    <div className="grid grid-cols-2 gap-3 text-sm"><p><b>{account.stats.attempts_24h}</b> tentativas / 24h</p><p><b>{account.stats.sent_7d}</b> enviados / 7 dias</p><p><b>{account.stats.failed_7d}</b> falhas / 7 dias</p></div>
    <p className="muted text-xs">Os envios seguem o ritmo e os horários definidos em Automação → Publicação.</p>
    <p className="text-sm">{account.delay_reason || "Disponível conforme as regras de envio"}</p>
    <div className="flex flex-wrap gap-2"><button className="btn-secondary" disabled={connect.isPending} onClick={() => connect.mutate()}><QrCode size={16}/>Conectar</button><button className="btn-secondary" disabled={groups.isPending || liveStatus !== "connected"} onClick={() => groups.mutate()}><RefreshCw size={16}/>Sincronizar grupos</button><button disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>Desconectar</button></div>
    {pairing && connection.data?.qr?.startsWith("data:image/png;base64,") && <div className="space-y-2"><img className="w-64 max-w-full rounded-xl" src={connection.data.qr} alt="QR code para conectar o WhatsApp"/><p className="text-sm muted">No celular: WhatsApp → Aparelhos conectados → Conectar aparelho.</p></div>}
    {groups.data && <p className="status-ok text-sm">{groups.data.count} grupos sincronizados.</p>}
    {error && <p role="alert" className="text-rose-500 text-sm">{error.message}</p>}
    <details><summary className="text-sm cursor-pointer">Histórico de conexão</summary><ul className="mt-3 space-y-2 text-xs">{account.stats.events.map((event, i) => <li key={i}>{new Date(event.at).toLocaleString("pt-BR")} · {event.detail}</li>)}{!account.stats.events.length && <li className="muted">Nenhum evento registrado.</li>}</ul></details>
  </article>;
}

