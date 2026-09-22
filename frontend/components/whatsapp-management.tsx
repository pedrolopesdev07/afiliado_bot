"use client";
import {useState} from "react";
import Link from "next/link";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {api} from "@/lib/api";
import AccountCard, {type Account} from "@/components/whatsapp-account-card";

type Destination = {id: string; account_id: string; group_id: string; name: string; selected: boolean};
export default function WhatsAppManagement({mode}: {mode: "accounts" | "groups"}) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [accountId, setAccountId] = useState("");
  const accounts = useQuery({queryKey: ["wa-accounts"], queryFn: () => api<Account[]>("/whatsapp/accounts"), refetchInterval: 15000});
  const destinations = useQuery({queryKey: ["wa-destinations"], queryFn: () => api<Destination[]>("/whatsapp/destinations"), enabled: mode === "groups"});
  const refresh = () => {for (const key of ["wa-accounts", "wa-destinations", "automation-publishers", "automation-destinations"]) qc.invalidateQueries({queryKey: [key]});};
  const create = useMutation({mutationFn: () => api("/whatsapp/accounts", {method: "POST", body: JSON.stringify({nickname: name.trim()})}), onSuccess: () => {setName(""); refresh();}});
  const sync = useMutation({mutationFn: (id: string) => api<{count: number}>(`/whatsapp/accounts/${id}/groups`, {method: "POST"}), onSuccess: refresh});
  const selection = useMutation({mutationFn: ({id, selected}: {id: string; selected: boolean}) => api(`/whatsapp/destinations/${id}`, {method: "PATCH", body: JSON.stringify({selected})}), onSuccess: refresh});
  const error = accounts.error || destinations.error || create.error || sync.error || selection.error;
  const groups = (destinations.data ?? []).filter(d => !accountId || d.account_id === accountId);
  return <section className="mt-8 space-y-4">
    <h2 className="text-xl font-bold">{mode === "accounts" ? "Bots do WhatsApp" : "Grupos do WhatsApp"}</h2>
    {accounts.isPending && <p role="status">Carregando números...</p>}
    {error && <p role="alert" className="status-warn">{error.message}</p>}
    {mode === "accounts" ? <>
      <p className="muted text-sm">Cadastre um número e conecte pelo QR code para usá-lo como bot de ofertas.</p>
      <form className="card flex flex-wrap gap-3" onSubmit={e => {e.preventDefault(); create.mutate();}}>
        <label className="flex-1"><span className="label">Nome do número</span><input value={name} onChange={e => setName(e.target.value)} required maxLength={100} placeholder="Principal, Atendimento..."/></label>
        <button className="btn self-end" disabled={create.isPending || !name.trim() || !accounts.data || accounts.data.length >= 4}>{create.isPending ? "Adicionando..." : "Adicionar número como bot"}</button>
      </form>
      {accounts.data && accounts.data.length >= 4 && <p className="muted text-sm">Limite de quatro números cadastrados atingido.</p>}
      <div className="grid gap-4 xl:grid-cols-2">{accounts.data?.map(account => <AccountCard key={account.id} account={account} refresh={refresh}/>)}</div>
    </> : <>
      <p className="muted text-sm">Sincronize os grupos dos números conectados e selecione quais receberão ofertas. A sincronização lista os grupos dos quais o número participa, incluindo os que administra.</p>
      <div className="card space-y-3">
        {!accounts.isPending && !accounts.data?.length && <p>Nenhum número cadastrado. <Link className="underline" href="/bots">Adicionar em Meus bots</Link></p>}
        {accounts.data?.map(account => <div key={account.id} className="flex flex-wrap items-center justify-between gap-3"><span>{account.nickname} · {account.phone_number || "Número não conectado"}</span><button className="btn-secondary" disabled={sync.isPending || account.status !== "connected"} onClick={() => sync.mutate(account.id)}>{sync.isPending && sync.variables === account.id ? "Sincronizando..." : "Sincronizar grupos"}</button></div>)}
        {sync.isSuccess && <p role="status" className="status-ok">{sync.data.count} grupos sincronizados.</p>}
      </div>
      <label className="block max-w-sm"><span className="label">Filtrar por número</span><select value={accountId} onChange={e => setAccountId(e.target.value)}><option value="">Todos os números</option>{accounts.data?.map(a => <option key={a.id} value={a.id}>{a.nickname}</option>)}</select></label>
      {destinations.isPending && <p role="status">Carregando grupos...</p>}
      {!destinations.isPending && !destinations.error && !groups.length && <p className="card muted">Nenhum grupo sincronizado neste filtro.</p>}
      <div className="grid gap-3 lg:grid-cols-2">{groups.map(d => <article key={d.id} className="card space-y-2"><h3 className="font-bold">{d.name}</h3><p className="muted text-sm">{accounts.data?.find(a => a.id === d.account_id)?.nickname} · {d.group_id}</p><label className="flex items-center gap-2"><input type="checkbox" className="!w-auto" checked={d.selected} disabled={selection.isPending} onChange={e => selection.mutate({id: d.id, selected: e.target.checked})}/>Selecionado para receber ofertas</label></article>)}</div>
    </>}
  </section>;
}
