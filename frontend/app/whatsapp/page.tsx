"use client";
import AccountCard, {type Account} from "@/components/whatsapp-account-card";
import Link from "next/link";
import {useState} from "react";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {MessageCircle} from "lucide-react";
import {api} from "@/lib/api";

type Destination = {selected: boolean; id: string; group_id: string; account_id: string; name: string};
type Offer = {id: string; generated_text: string; edited_text: string | null; product: {title: string}};
type Plan = {group_id: string; destination?: string; account?: string; blocked: string | null; delay_reason?: string | null; capacity_24h?: number};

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
  function refresh() {for (const key of ["wa-accounts", "wa-destinations", "wa-queue"]) qc.invalidateQueries({queryKey: [key]});}
  const create = useMutation({mutationFn: () => api("/whatsapp/accounts", {method: "POST", body: JSON.stringify({nickname: name})}), onSuccess: () => {setName(""); refresh();}});
  const payload = () => ({offer_id: offerId, group_ids: groups, text, request_key: requestKey, scheduled_for: schedule ? new Date(schedule + "-03:00").toISOString() : null});
  const preview = useMutation({mutationFn: (key: string) => api<{plan: Plan[]}>("/whatsapp/preview", {method: "POST", body: JSON.stringify({...payload(), request_key: key})})});
  const enqueue = useMutation({mutationFn: () => api("/whatsapp/enqueue", {method: "POST", body: JSON.stringify(payload())}), onSuccess: () => {preview.reset(); setGroups([]); setConfirmed(false); refresh();}});
  const selection = useMutation({mutationFn: ({id, selected}: {id: string; selected: boolean}) => api(`/whatsapp/destinations/${id}`, {method: "PATCH", body: JSON.stringify({selected})}), onSuccess: () => {refresh(); qc.invalidateQueries({queryKey: ["automation-destinations"]});}});
  const uniqueGroups = Array.from(new Map((destinations.data || []).map(d => [d.group_id, d])).values());
  function invalidatePlan() {preview.reset(); enqueue.reset(); setConfirmed(false);}
  const error = accounts.error || destinations.error || offers.error || create.error || preview.error || enqueue.error;
  return <div className="space-y-7">
    <header><p className="eyebrow">Publicação multicanal</p><h1 className="mt-2 text-3xl font-bold flex items-center gap-3"><MessageCircle/>WhatsApp</h1><p className="muted mt-3">Conecte até quatro números, acompanhe a operação e distribua ofertas nos seus grupos.</p></header>
    {error && <p role="alert" className="text-rose-500">{error.message}</p>}
    <form className="card flex flex-wrap gap-3" onSubmit={e => {e.preventDefault(); create.mutate();}}><label className="flex-1"><span className="label">Nome do número</span><input value={name} onChange={e => setName(e.target.value)} maxLength={100} required placeholder="Principal, Atendimento..."/></label><button className="btn self-end" disabled={create.isPending || (accounts.data?.length || 0) >= 4}>Adicionar número</button></form>
    <div className="grid gap-4 xl:grid-cols-2">{accounts.data?.map(a => <AccountCard key={a.id} account={a} refresh={refresh}/>)}</div>
    <section className="card space-y-4"><h2 className="text-xl font-bold">Grupos selecionados para automação</h2><p className="muted text-sm">Somente os grupos marcados aqui aparecem em “Para onde enviar”. Sincronizar não seleciona grupos automaticamente.</p>{destinations.data?.map(d => <label key={d.id} className="flex items-center gap-2"><input type="checkbox" className="!w-auto" checked={d.selected} disabled={selection.isPending} onChange={e => selection.mutate({id: d.id, selected: e.target.checked})}/>{d.name} · {accounts.data?.find(a => a.id === d.account_id)?.phone_number || accounts.data?.find(a => a.id === d.account_id)?.nickname}</label>)}{selection.error && <p role="alert">{selection.error.message}</p>}</section>
    <section className="card space-y-4"><h2 className="text-xl font-bold">Preparar publicação</h2><p className="muted text-sm">Envie para grupos que aceitaram receber suas ofertas. A fila respeita limites e horários de cada número.</p>
      <label><span className="label">Oferta</span><select value={offerId} onChange={e => {setOfferId(e.target.value); const offer = offers.data?.find(o => o.id === e.target.value); setText(offer?.edited_text || offer?.generated_text || ""); invalidatePlan();}}><option value="">Selecione uma oferta salva</option>{offers.data?.map(o => <option key={o.id} value={o.id}>{o.product.title}</option>)}</select></label>
      {offerId && <><label><span className="label">Mensagem (legenda da foto, quando disponível)</span><textarea rows={7} value={text} maxLength={1024} onChange={e => {setText(e.target.value); invalidatePlan();}}/></label></>}
      <fieldset><legend className="label">Grupos</legend><div className="grid gap-2 sm:grid-cols-2">{uniqueGroups.map(d => <label key={d.group_id} className="flex gap-2 items-center text-sm"><input className="!w-auto" type="checkbox" checked={groups.includes(d.group_id)} onChange={e => {setGroups(e.target.checked ? [...groups, d.group_id] : groups.filter(g => g !== d.group_id)); invalidatePlan();}}/>{d.name}</label>)}</div>{!uniqueGroups.length && <p className="muted text-sm">Conecte um número e sincronize seus grupos.</p>}</fieldset>
      <label><span className="label">Agendar para (Brasília, opcional)</span><input type="datetime-local" value={schedule} onChange={e => {setSchedule(e.target.value); invalidatePlan();}}/></label>
      <button className="btn-secondary" disabled={!offerId || !groups.length || text.trim().length < 20 || preview.isPending} onClick={() => {const key = crypto.randomUUID(); setRequestKey(key); preview.mutate(key);}}>Conferir distribuição</button>
      {preview.data && <div className="space-y-3 border-t border-[var(--line)] pt-4">{preview.data.plan.map(p => <p key={p.group_id} className="text-sm">{p.destination || "Grupo"} → {p.blocked || `${p.account} · ${p.delay_reason || "respeitará a fila"} · capacidade restante estimada: ${p.capacity_24h}`}</p>)}<label className="flex gap-2 items-center text-sm"><input type="checkbox" className="!w-auto" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>Revisei a mensagem e os grupos que receberão a oferta.</label><button className="btn" disabled={!confirmed || enqueue.isPending || preview.data.plan.some(p => !!p.blocked)} onClick={() => enqueue.mutate()}>Confirmar e adicionar à fila</button></div>}
      {enqueue.isSuccess && <p className="status-ok">Publicações adicionadas à fila.</p>}
    </section>
    <Link className="btn-secondary" href="/logs?source=whatsapp">Ver fila e histórico de ofertas nos Logs</Link>
  </div>;
}
