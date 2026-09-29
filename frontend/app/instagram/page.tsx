"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Instagram } from "lucide-react";
import { api } from "@/lib/api";
import { brasiliaInput } from "@/components/publication-controls";

type Account = { id: string; username: string; status: string; token_expires_at: string; last_webhook_at: string | null; error: string | null };
type Media = { id: string; caption?: string; permalink?: string; media_type: string };
type Offer = { id: string; affiliate_url: string | null; product: { title: string } };
type Rule = { id: string; account_id: string; name: string; media_id: string; media_label: string; keywords: string[]; match_mode: "word" | "exact"; message_template: string; offer_id: string | null; link_url: string | null; marketplace: string; affiliate_generated_at: string | null; active: boolean };
type Reply = { id: string; rule_id: string; comment_id: string; comment_text: string; message_text: string | null; status: string; error: string | null; created_at: string; sent_at: string | null };
type Config = { configured: boolean; callback_url: string; webhook_url: string; deauthorize_url: string; data_deletion_url: string };
const empty = { account_id: "", name: "", media_id: "", media_label: "", keywords: "QUERO", match_mode: "word" as "word" | "exact", message_template: "Aqui está o produto que você pediu 👇\n{link}", offer_id: "", link_url: "", marketplace: "manual", generated: "", active: false };
const statusLabels: Record<string, string> = { pending: "Na fila", processing: "Enviando", sent: "Envio confirmado pela Meta", failed: "Falhou", unknown: "Envio não confirmado — confira no Instagram", cancelled: "Cancelado", connected: "Conectado", disconnected: "Desconectado", expired: "Conexão expirada" };

export default function InstagramPage() {
  const qc = useQueryClient();
  const [draft, setDraft] = useState(empty);
  const [editing, setEditing] = useState<string | null>(null);
  const [after, setAfter] = useState<string | null>(null);
  const [before, setBefore] = useState<string | null>(null);
  const [testComment, setTestComment] = useState("QUERO");
  const [connection, setConnection] = useState("");
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setConnection(params.get("connection") || "");
    if (params.has("connection")) window.history.replaceState({}, "", "/instagram");
  }, []);
  const config = useQuery({ queryKey: ["ig-config"], queryFn: () => api<Config>("/instagram/configuration") });
  const accounts = useQuery({ queryKey: ["ig-accounts"], queryFn: () => api<Account[]>("/instagram/accounts"), refetchInterval: 30000 });
  const rules = useQuery({ queryKey: ["ig-rules"], queryFn: () => api<Rule[]>("/instagram/rules") });
  const offers = useQuery({ queryKey: ["offers"], queryFn: () => api<Offer[]>("/offers") });
  const media = useQuery({ queryKey: ["ig-media", draft.account_id, after], enabled: !!draft.account_id,
    queryFn: () => api<{ items: Media[]; after: string | null }>(`/instagram/accounts/${draft.account_id}/media${after ? `?after=${encodeURIComponent(after)}` : ""}`) });
  const history = useQuery({ queryKey: ["ig-replies", before], queryFn: () => api<Reply[]>(`/instagram/replies${before ? `?before=${encodeURIComponent(before)}` : ""}`), refetchInterval: 15000 });
  function refresh() { for (const key of ["ig-accounts", "ig-rules", "ig-replies"]) qc.invalidateQueries({ queryKey: [key] }); }
  const connect = useMutation({ mutationFn: () => api<{ url: string }>("/instagram/connect", { method: "POST" }), onSuccess: data => { window.location.href = data.url; } });
  const disconnect = useMutation({ mutationFn: (id: string) => api(`/instagram/accounts/${id}`, { method: "DELETE" }), onSuccess: () => { refresh(); setDraft(empty); } });
  const payload = () => ({ account_id: draft.account_id, name: draft.name, media_id: draft.media_id,
    keywords: draft.keywords.split(",").map(k => k.trim()).filter(Boolean), match_mode: draft.match_mode,
    message_template: draft.message_template, offer_id: draft.offer_id || null,
    link_url: draft.offer_id ? null : draft.link_url || null, marketplace: draft.marketplace,
    affiliate_generated_at: draft.generated ? new Date(`${draft.generated}-03:00`).toISOString() : null, active: draft.active });
  const save = useMutation({ mutationFn: () => api(`/instagram/rules${editing ? `/${editing}` : ""}`, { method: editing ? "PUT" : "POST", body: JSON.stringify(payload()) }),
    onSuccess: () => { refresh(); setEditing(null); setDraft(empty); setAfter(null); preview.reset(); } });
  const toggle = useMutation({ mutationFn: (rule: Rule) => api(`/instagram/rules/${rule.id}`, { method: "PATCH", body: JSON.stringify({ active: !rule.active }) }), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (id: string) => api(`/instagram/rules/${id}`, { method: "DELETE" }), onSuccess: refresh });
  const preview = useMutation({ mutationFn: () => api<{ matches: boolean; message: string }>("/instagram/preview", { method: "POST", body: JSON.stringify({ rule: payload(), comment: testComment }) }) });
  function edit(rule: Rule) {
    setEditing(rule.id); setAfter(null); save.reset(); preview.reset();
    setDraft({ ...rule, keywords: rule.keywords.join(", "), offer_id: rule.offer_id || "", link_url: rule.link_url || "", generated: brasiliaInput(rule.affiliate_generated_at) });
    document.getElementById("instagram-rule-form")?.scrollIntoView({ behavior: "smooth" });
  }
  const error = config.error || accounts.error || rules.error || history.error || offers.error || connect.error || disconnect.error || toggle.error || remove.error;
  return <div className="space-y-6">
    <header><p className="eyebrow">Comentários → mensagem privada</p><h1 className="mt-2 flex items-center gap-3 text-3xl font-bold"><Instagram />Instagram</h1><p className="muted mt-2">Envie o link do produto por DM quando alguém comentar a palavra escolhida no seu post ou Reel.</p></header>
    {error && <p role="alert" className="status-warn">{error.message}</p>}
    {connection && <p role="status" className={connection === "connected" ? "status-ok" : "status-warn"}>{connection === "connected" ? "Instagram conectado e inscrição nos comentários confirmada." : connection === "cancelled" ? "Você cancelou a conexão." : "Não foi possível concluir a conexão. Confira as permissões, o acesso avançado a comentários e as URLs cadastradas na Meta; depois tente novamente."}</p>}
    <section className="card space-y-4">
      <h2 className="text-xl font-bold">Conectar Instagram</h2>
      <p className="muted text-sm">Use uma conta profissional pública. A conexão usa o login oficial do Instagram; não solicitamos sua senha no OfertaBot.</p>
      {!config.data?.configured && <p className="status-warn text-sm">Configuração pendente: cadastre o Instagram App ID, App Secret, token de verificação e a URL HTTPS pública no backend para habilitar a conexão.</p>}
      <button className="btn" disabled={!config.data?.configured || connect.isPending} onClick={() => connect.mutate()}>{connect.isPending ? "Abrindo Instagram..." : "Conectar / reconectar Instagram"}</button>
      <details className="rounded-xl border border-[var(--line)] p-3"><summary className="cursor-pointer font-semibold">Configuração no painel da Meta</summary>
        <div className="mt-3 space-y-2 break-all text-sm">
          <p>Solicite <code>instagram_business_basic</code> e <code>instagram_business_manage_comments</code>. Para comentários, configure o aplicativo em Live e o acesso avançado exigido pela Meta.</p>
          <p>Ative o campo <code>comments</code> nos webhooks. A inscrição da conta é feita ao conectar.</p>
          <p>Retorno do login: <code>{config.data?.callback_url || "Defina INSTAGRAM_PUBLIC_URL"}</code></p>
          <p>Webhook: <code>{config.data?.webhook_url || "Defina INSTAGRAM_PUBLIC_URL"}</code></p>
          <p>Desautorização: <code>{config.data?.deauthorize_url || "Defina INSTAGRAM_PUBLIC_URL"}</code></p>
          <p>Exclusão de dados: <code>{config.data?.data_deletion_url || "Defina INSTAGRAM_PUBLIC_URL"}</code></p>
          <p>O token de verificação deve corresponder a INSTAGRAM_WEBHOOK_VERIFY_TOKEN. Use a aplicação e a API com HTTPS público para o login; localhost não recebe notificações da Meta.</p>
        </div>
      </details>
      {accounts.data?.map(account => <div key={account.id} className="rounded-xl border border-[var(--line)] p-4 space-y-2">
        <p className="font-bold">@{account.username} · {statusLabels[account.status] || account.status}</p>
        <p className="muted text-sm">Conexão válida até {new Date(account.token_expires_at).toLocaleString("pt-BR")} · Último webhook: {account.last_webhook_at ? new Date(account.last_webhook_at).toLocaleString("pt-BR") : "Ainda não recebido"}</p>
        {account.error && <p role="alert" className="status-warn">{account.error}</p>}
        {account.status !== "disconnected" && <button className="btn-secondary" disabled={disconnect.isPending} onClick={() => disconnect.mutate(account.id)}>Desconectar e pausar regras</button>}
      </div>)}
    </section>
    <form id="instagram-rule-form" className="card space-y-4" onChange={() => preview.reset()} onSubmit={e => { e.preventDefault(); save.mutate(); }}>
      <h2 className="text-xl font-bold">{editing ? "Editar automação" : "Nova automação"}</h2>
      <div className="grid gap-4 md:grid-cols-2">
        <label><span className="label">Nome da regra</span><input required minLength={2} maxLength={150} value={draft.name} placeholder="Link do fone no Reel" onChange={e => setDraft({ ...draft, name: e.target.value })} /></label>
        <label><span className="label">Conta</span><select required value={draft.account_id} onChange={e => { setAfter(null); setDraft({ ...draft, account_id: e.target.value, media_id: "", media_label: "" }); }}><option value="">Selecione a conta</option>{accounts.data?.filter(a => a.status === "connected").map(a => <option key={a.id} value={a.id}>@{a.username}</option>)}</select></label>
      </div>
      <label className="block"><span className="label">Post ou Reel</span><select required disabled={!draft.account_id || media.isFetching} value={draft.media_id} onChange={e => setDraft({ ...draft, media_id: e.target.value })}><option value="">{media.isFetching ? "Carregando publicações..." : "Selecione uma publicação"}</option>{draft.media_id && !media.data?.items.some(m => m.id === draft.media_id) && <option value={draft.media_id}>{draft.media_label || draft.media_id}</option>}{media.data?.items.map(m => <option key={m.id} value={m.id}>{m.media_type} · {(m.caption || m.id).slice(0, 120)}</option>)}</select></label>
      {media.error && <p role="alert">{media.error.message}</p>}
      <div className="flex gap-3">{after && <button type="button" className="btn-secondary" onClick={() => setAfter(null)}>Mais recentes</button>}{media.data?.after && <button type="button" className="btn-secondary" onClick={() => setAfter(media.data!.after)}>Publicações mais antigas</button>}</div>
      <div className="grid gap-4 md:grid-cols-2">
        <label><span className="label">Palavras ou frases (separadas por vírgula)</span><input required value={draft.keywords} onChange={e => setDraft({ ...draft, keywords: e.target.value })} placeholder="QUERO, MANDA O LINK" /></label>
        <label><span className="label">Quando responder</span><select value={draft.match_mode} onChange={e => setDraft({ ...draft, match_mode: e.target.value as "word" | "exact" })}><option value="word">Comentário contém a palavra/frase inteira</option><option value="exact">Comentário é exatamente a palavra/frase</option></select><span className="muted text-xs">Ignora maiúsculas e acentos. “QUERO” não corresponde a “REQUERO”.</span></label>
      </div>
      <label className="block"><span className="label">Produto / oferta salva</span><select value={draft.offer_id} onChange={e => setDraft({ ...draft, offer_id: e.target.value })}><option value="">Informar um link de produto manualmente</option>{offers.data?.filter(o => o.affiliate_url).map(o => <option key={o.id} value={o.id}>{o.product.title}</option>)}</select></label>
      {!draft.offer_id && <div className="grid gap-4 md:grid-cols-2">
        <label><span className="label">Link do produto</span><input type="url" required maxLength={2048} placeholder="https://..." value={draft.link_url} onChange={e => setDraft({ ...draft, link_url: e.target.value })} /></label>
        <label><span className="label">Marketplace</span><select value={draft.marketplace} onChange={e => setDraft({ ...draft, marketplace: e.target.value })}><option value="manual">Outro / link sem prazo configurado</option><option value="shopee">Shopee — 7 dias</option><option value="mercado_livre">Mercado Livre — 24 horas</option><option value="aliexpress">AliExpress</option></select></label>
        {["shopee", "mercado_livre"].includes(draft.marketplace) && <label><span className="label">Geração do link (Brasília)</span><input type="datetime-local" required value={draft.generated} max={brasiliaInput(new Date().toISOString())} onChange={e => setDraft({ ...draft, generated: e.target.value })} /></label>}
      </div>}
      <label className="block"><span className="label">Mensagem privada</span><textarea required rows={4} maxLength={1000} value={draft.message_template} onChange={e => setDraft({ ...draft, message_template: e.target.value })} /><span className="muted text-xs">Inclua {"{link}"}; ele será substituído pelo link do produto. Até 1.000 caracteres com o link completo.</span></label>
      <div className="rounded-xl border border-[var(--line)] p-4 space-y-3"><label><span className="label">Simular comentário (não envia DM)</span><input value={testComment} onChange={e => { setTestComment(e.target.value); preview.reset(); }} /></label><button type="button" className="btn-secondary" disabled={!draft.account_id || !draft.media_id || preview.isPending} onClick={() => preview.mutate()}>Conferir palavra e mensagem</button>{preview.error && <p role="alert">{preview.error.message}</p>}{preview.data && <div role="status"><p className="font-semibold">{preview.data.matches ? "Este comentário ativa a regra." : "Este comentário não ativa a regra."}</p><p className="mt-2 whitespace-pre-wrap break-words">{preview.data.message}</p></div>}</div>
      <label className="flex gap-2 items-center"><input className="!w-auto" type="checkbox" checked={draft.active} onChange={e => setDraft({ ...draft, active: e.target.checked })} />Ativar para novos comentários ao salvar</label>
      <p className="muted text-sm">Uma resposta privada por comentário. O link vai na primeira mensagem; não há sequência automática. Comentários de Lives e anúncios não fazem parte deste fluxo.</p>
      {save.error && <p role="alert" className="status-warn">{save.error.message}</p>}{save.isSuccess && <p role="status" className="status-ok">Regra salva.</p>}
      <div className="flex gap-3"><button className="btn" disabled={!draft.account_id || !draft.media_id || save.isPending}>{save.isPending ? "Salvando..." : "Salvar automação"}</button>{editing && <button type="button" className="btn-secondary" onClick={() => { setEditing(null); setDraft(empty); preview.reset(); }}>Cancelar edição</button>}</div>
    </form>
    <section className="space-y-3"><h2 className="text-xl font-bold">Suas automações</h2>{!rules.data?.length && <p className="muted">Nenhuma regra criada.</p>}{rules.data?.map(rule => <article key={rule.id} className="card space-y-3"><p className="font-bold">{rule.name} · {rule.active ? "Ativa" : "Pausada"}</p><p className="muted text-sm">{rule.media_label.slice(0, 160)}</p><p className="text-sm">Palavras: {rule.keywords.join(", ")}</p><p className="whitespace-pre-wrap break-words text-sm">{rule.message_template}</p><div className="flex flex-wrap gap-3"><button className="btn-secondary" onClick={() => edit(rule)}>Editar</button><button className="btn-secondary" disabled={toggle.isPending} onClick={() => toggle.mutate(rule)}>{rule.active ? "Pausar" : "Ativar"}</button><button className="btn-secondary" disabled={remove.isPending} onClick={() => remove.mutate(rule.id)}>Remover</button></div></article>)}</section>
    <section className="space-y-3"><h2 className="text-xl font-bold">Histórico de respostas</h2><p className="muted text-sm">A confirmação da Meta indica envio aceito, não leitura. Respostas sem confirmação não são repetidas automaticamente. Quem não segue sua conta pode receber em Solicitações.</p>{!history.data?.length && <p className="muted">Nenhuma resposta registrada.</p>}{history.data?.map(reply => <article key={reply.id} className="card space-y-2"><p className="font-semibold">{statusLabels[reply.status] || reply.status}</p><p className="muted text-xs">{new Date(reply.created_at).toLocaleString("pt-BR")} · Comentário {reply.comment_id}</p><p className="break-words text-sm">Comentário: {reply.comment_text}</p>{reply.message_text && <p className="whitespace-pre-wrap break-words text-sm">DM: {reply.message_text}</p>}{reply.error && <p className="status-warn text-sm">{reply.error}</p>}</article>)}<div className="flex gap-3">{before && <button className="btn-secondary" onClick={() => setBefore(null)}>Mais recentes</button>}{history.data?.length === 100 && <button className="btn-secondary" onClick={() => setBefore(history.data![99].created_at)}>Respostas anteriores</button>}</div></section>
  </div>;
}
