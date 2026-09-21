"use client";
import Link from "next/link";
import {useState} from "react";
import {useMutation, useQuery, useQueryClient} from "@tanstack/react-query";
import {BrainCircuit, Send, Globe, BarChart3} from "lucide-react";
import {api} from "@/lib/api";
import {AssistantMarkdown} from "@/components/assistant-markdown";

type Source = {title: string; url: string};
type Answer = {answer: string; sources: Source[]; searched: boolean; search_requested: boolean; search_widget?: string; research_answer?: string};
type Message = {id: string; role: string; content: string; sources: Source[]};
function Sources({sources}: {sources: Source[]}) {
  return <div className="flex flex-wrap gap-3 text-xs">{sources.filter(s => s.url.startsWith("https://")).map((s, i) => <a key={i} href={s.url} target="_blank" rel="noopener noreferrer" className="text-violet-500 underline">[{i + 1}] {s.title}</a>)}</div>;
}
export default function Intelligence() {
  const qc = useQueryClient();
  const [question, setQuestion] = useState("");
  const [search, setSearch] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const status = useQuery({queryKey: ["intelligence-status"], queryFn: () => api<{configured: boolean; model: string}>("/intelligence/status")});
  const history = useQuery({queryKey: ["assistant-history"], queryFn: () => api<Message[]>("/chat/history")});
  const ask = useMutation({mutationFn: () => api<Answer>("/chat/ask", {method: "POST", body: JSON.stringify({question, search_web: search})}),
    onSuccess: () => {setQuestion(""); qc.invalidateQueries({queryKey: ["assistant-history"]});}});
  const analyze = useMutation({mutationFn: () => api<Answer>("/intelligence/analyze-performance", {method: "POST"})});
  const clear = useMutation({mutationFn: () => api("/chat/history", {method: "DELETE"}), onSuccess: () => {setConfirmClear(false); ask.reset(); qc.invalidateQueries({queryKey: ["assistant-history"]});}});
  const prompts = ["O que está impedindo minha fila de avançar?", "Que estratégia devo testar esta semana com os dados disponíveis?", "Como está a carga e o histórico dos meus números WhatsApp?", "Quais novidades dos marketplaces merecem atenção?"];
  return <div className="space-y-6">
    <header><p className="eyebrow">Inteligência operacional</p><h1 className="mt-2 text-3xl font-bold flex items-center gap-3"><BrainCircuit/>Seu assistente</h1><p className="muted mt-3">Estratégia, fila e mensagens com o contexto da sua operação.</p></header>
    <div className="grid gap-3 sm:grid-cols-3"><Link href="/automation" className="card">Acompanhar fila Telegram →</Link><Link href="/whatsapp" className="card">Números e fila WhatsApp →</Link><button className="card text-left flex items-center gap-2" disabled={analyze.isPending || !status.data?.configured} onClick={() => analyze.mutate()}><BarChart3 size={18}/>{analyze.isPending ? "Analisando..." : "Analisar operação dos últimos 30 dias"}</button></div>
    {analyze.data && <section className="card space-y-3"><h2 className="font-bold">Análise operacional</h2><AssistantMarkdown>{analyze.data.answer}</AssistantMarkdown></section>}
    {(status.error || history.error || analyze.error || clear.error) && <p role="alert" className="text-rose-500">{(status.error || history.error || analyze.error || clear.error)?.message}</p>}
    {status.data && !status.data.configured && <p className="card status-warn">Configure a chave Gemini no backend para ativar o assistente.</p>}
    <section className="card space-y-5">
      <div className="flex flex-wrap justify-between items-center gap-2"><p className="text-sm muted">{status.data?.model || "Gemini"} · Histórico salvo na sua conta</p><button type="button" className="btn-secondary" disabled={ask.isPending || clear.isPending} onClick={() => confirmClear ? clear.mutate() : setConfirmClear(true)}>{confirmClear ? "Confirmar exclusão do histórico" : "Limpar conversa"}</button>{confirmClear && <button onClick={() => setConfirmClear(false)}>Cancelar</button>}</div>
      <div className="max-h-[60vh] overflow-y-auto space-y-4" aria-live="polite">
        {history.isPending && <p className="muted">Carregando conversa...</p>}
        {!history.data?.length && <div className="grid gap-2 sm:grid-cols-2">{prompts.map((p, i) => <button key={p} className="btn-secondary !justify-start text-left" onClick={() => {setQuestion(p); setSearch(i === 3);}}>{p}</button>)}</div>}
        {history.data?.map(m => <article key={m.id} className={`rounded-xl p-4 space-y-3 ${m.role === "user" ? "bg-violet-500/10 ml-6" : "border border-[var(--line)] mr-3"}`}><p className="text-xs font-bold text-violet-500">{m.role === "user" ? "Você" : "Assistente"}</p>{m.role === "assistant" ? <AssistantMarkdown>{m.content}</AssistantMarkdown> : <p className="whitespace-pre-wrap break-words leading-relaxed">{m.content}</p>}<Sources sources={m.sources}/></article>)}
        {ask.isPending && <p role="status" className="muted">{search ? "Pesquisando fontes e analisando sua operação..." : "Consultando os dados da sua operação..."}</p>}
      </div>
      {ask.data?.search_requested && <div className="space-y-3"><p className="muted text-xs">{ask.data.searched ? "Pesquisa realizada nesta pergunta. Fontes abaixo e na resposta." : "A pesquisa não retornou fontes verificáveis; não considere a resposta como notícia confirmada."}</p><Sources sources={ask.data.sources}/>{ask.data.research_answer && <details><summary>Ver pesquisa original e referências</summary><AssistantMarkdown className="text-sm mt-3">{ask.data.research_answer}</AssistantMarkdown></details>}{ask.data.search_widget && <iframe title="Sugestões de pesquisa Google" sandbox="allow-popups allow-popups-to-escape-sandbox" srcDoc={ask.data.search_widget} className="w-full h-40 border-0"/>}</div>}
      <form onSubmit={e => {e.preventDefault(); ask.mutate();}} className="space-y-3">
        <label><span className="label">O que você quer analisar?</span><textarea rows={3} maxLength={4000} minLength={2} required value={question} onChange={e => setQuestion(e.target.value)} disabled={ask.isPending} placeholder="Pergunte sobre estratégia, fila, mensagens ou operação..."/></label>
        <div className="flex flex-wrap justify-between gap-3"><label className="flex items-center gap-2 text-sm"><input type="checkbox" className="!w-auto" checked={search} onChange={e => setSearch(e.target.checked)}/><Globe size={16}/>Pesquisar atualidades com fontes</label><button className="btn" disabled={ask.isPending || !status.data?.configured || question.trim().length < 2}><Send size={16}/>Perguntar</button></div>
        {ask.error && <p role="alert" className="text-rose-500">{ask.error.message}</p>}
        <p className="muted text-xs">O Gemini recebe sua pergunta e dados operacionais da conta. Sugestões não alteram a fila nem publicam mensagens. Pesquisa pode consumir cota adicional.</p>
      </form>
    </section>
  </div>;
}
