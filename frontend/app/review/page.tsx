"use client";

import {useState} from "react";
import {useMutation,useQuery,useQueryClient} from "@tanstack/react-query";
import {Check,Play,Plus,RefreshCw,Send,Trash2,X} from "lucide-react";
import {api} from "@/lib/api";

type Candidate={id:string;title:string;marketplace:string;image_url:string;product_url:string;affiliate_url:string|null;current_price:string;original_price:string|null;discount_percentage:number|null;offer_score:number;status:string;message_text:string|null;score_details:Record<string,unknown>;category_name:string|null;direct_commission_rate:string|null;indirect_commission_rate:string|null;coupon_commission_rate:string|null;estimated_direct_commission:string|null;estimated_indirect_commission:string|null;estimated_coupon_commission:string|null};

function CandidateCard({candidate,onChanged,selected,onSelected}:{candidate:Candidate;onChanged:()=>void;selected:boolean;onSelected:(checked:boolean)=>void}){
 const [message,setMessage]=useState(candidate.message_text||"");
 const [affiliate,setAffiliate]=useState(candidate.affiliate_url||"");
 const approve=useMutation({mutationFn:()=>api(`/candidates/${candidate.id}/approve`,{method:"POST",body:JSON.stringify({affiliate_url:affiliate||null,message_text:message})}),onSuccess:onChanged});
 const reject=useMutation({mutationFn:()=>api(`/candidates/${candidate.id}/reject`,{method:"POST",body:JSON.stringify({reason:"Descartado no painel"})}),onSuccess:onChanged});
 return <article className={`card relative grid gap-5 lg:grid-cols-[140px_1fr] ${selected?"ring-2 ring-violet-500":""}`}>
  <label className="absolute right-4 top-4 z-10 flex cursor-pointer items-center gap-2 rounded-lg bg-[#160d25] px-3 py-2 text-xs font-bold"><input className="h-4 w-4" type="checkbox" checked={selected} onChange={e=>onSelected(e.target.checked)}/>Selecionar</label>
  <img src={candidate.image_url} alt={candidate.title} className="h-36 w-36 rounded-xl object-contain bg-white/5"/>
  <div><div className="flex flex-wrap gap-2"><span className="eyebrow">{candidate.marketplace}</span><span className="text-xs text-violet-300">score {candidate.offer_score}</span>{candidate.discount_percentage!=null&&<span className="status-ok text-xs">{candidate.discount_percentage}% OFF</span>}</div><h2 className="font-bold mt-2">{candidate.title}</h2><p className="text-2xl font-black mt-2">R$ {Number(candidate.current_price).toLocaleString("pt-BR",{minimumFractionDigits:2})}</p>
   {candidate.category_name&&<div className="mt-4 rounded-xl border border-violet-400/15 bg-violet-500/5 p-4"><p className="text-sm font-bold">{candidate.category_name}</p><p className="muted text-xs mt-1">Estimativa calculada sobre o preço atual; o pagamento depende de uma transação válida.</p><div className="mt-3 grid grid-cols-3 gap-2 text-center"><div><p className="text-xs muted">Direta · {candidate.direct_commission_rate}%</p><b>R$ {Number(candidate.estimated_direct_commission).toLocaleString("pt-BR",{minimumFractionDigits:2})}</b></div><div><p className="text-xs muted">Indireta · {candidate.indirect_commission_rate}%</p><b>R$ {Number(candidate.estimated_indirect_commission).toLocaleString("pt-BR",{minimumFractionDigits:2})}</b></div><div><p className="text-xs muted">Cupom · {candidate.coupon_commission_rate}%</p><b>R$ {Number(candidate.estimated_coupon_commission).toLocaleString("pt-BR",{minimumFractionDigits:2})}</b></div></div></div>}
   {candidate.status==="pending_review"&&<div className="grid gap-3 mt-4"><label><span className="label">Link afiliado</span><input type="url" value={affiliate} onChange={e=>setAffiliate(e.target.value)} placeholder="Cole o link gerado pelo programa de afiliados"/></label><label><span className="label">Mensagem</span><textarea rows={7} maxLength={1024} value={message} onChange={e=>setMessage(e.target.value)}/></label><div className="flex gap-2"><button className="btn" disabled={approve.isPending||!message} onClick={()=>approve.mutate()}><Check size={17}/>Aprovar</button><button className="btn-danger" disabled={reject.isPending} onClick={()=>reject.mutate()}><X size={17}/>Descartar</button></div>{!affiliate&&<p className="status-warn text-xs">Sem link afiliado a oferta pode ser revisada, mas não entra na publicação automática.</p>}{(approve.error||reject.error)&&<p className="text-rose-400 text-sm">{(approve.error||reject.error)?.message}</p>}</div>}
   {candidate.status!=="pending_review"&&<p className="muted text-xs mt-3">Status: {candidate.status}</p>}
  </div>
 </article>
}

export default function Review(){
 const [limit,setLimit]=useState(20);
 const [selected,setSelected]=useState<Set<string>>(new Set());
 const qc=useQueryClient();const q=useQuery({queryKey:["candidates"],queryFn:()=>api<Candidate[]>("/candidates")});
 const create=useMutation({mutationFn:(x:unknown)=>api("/candidates",{method:"POST",body:JSON.stringify(x)}),onSuccess:()=>qc.invalidateQueries({queryKey:["candidates"]})});
 const mine=useMutation({
  mutationFn:(requestedLimit:number)=>api<{rules_run:number;found:number;accepted:number;sent:number;failures:unknown[];created_default:boolean;requested_limit:number}>("/mining-rules/run-enabled",{method:"POST",body:JSON.stringify({limit:requestedLimit,force_review:true})}),
  onSuccess:()=>{qc.invalidateQueries({queryKey:["candidates"]});qc.invalidateQueries({queryKey:["rules"]})},
 });
 const clear=useMutation({
  mutationFn:()=>api<{removed:number}>("/candidates/pending",{method:"DELETE"}),
  onSuccess:()=>qc.invalidateQueries({queryKey:["candidates"]}),
 });
 const bulk=useMutation({
  mutationFn:(candidateIds:string[])=>api<{approved:number;sent:number}>("/candidates/approve-bulk",{method:"POST",body:JSON.stringify({candidate_ids:candidateIds})}),
  onSuccess:()=>{setSelected(new Set());qc.invalidateQueries({queryKey:["candidates"]})},
 });
 const pendingCandidates=q.data?.filter(candidate=>candidate.status==="pending_review")??[];
 const selectedIds=pendingCandidates.filter(candidate=>selected.has(candidate.id)).map(candidate=>candidate.id);
 return <>
  <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
   <div><p className="eyebrow">Curadoria</p><h1 className="mt-2 text-3xl font-black">Fila de revisão</h1><p className="muted mt-2">Revise dados, mensagem e link afiliado antes de publicar.</p></div>
   <div className="flex flex-wrap items-end gap-3">
    <label className="w-40"><span className="label">Quantidade</span><input type="number" min={1} max={50} value={limit} onChange={e=>setLimit(Math.min(50,Math.max(1,Number(e.target.value)||1)))}/></label>
    <button className="btn-secondary" disabled={q.isFetching} onClick={()=>q.refetch()}><RefreshCw size={18} className={q.isFetching?"animate-spin":""}/>{q.isFetching?"Atualizando...":"Atualizar ofertas"}</button>
    <button className="btn-danger" disabled={clear.isPending||!pendingCandidates.length} onClick={()=>confirm(`Remover as ${pendingCandidates.length} ofertas da fila de revisão?`)&&clear.mutate()}><Trash2 size={18}/>{clear.isPending?"Limpando...":"Limpar fila"}</button>
    <button className="btn" disabled={mine.isPending} onClick={()=>mine.mutate(limit)}><Play size={18}/>{mine.isPending?"Minerando ofertas...":"Iniciar mineração"}</button>
   </div>
  </div>
  {mine.data&&<div className="status-ok mb-6 rounded-xl p-4 text-sm">{mine.data.created_default&&"Fonte padrão “Melhores ofertas Shopee” criada. "}Mineração concluída: {mine.data.rules_run} fonte(s), {mine.data.found} encontrada(s), {mine.data.accepted} aceita(s) e {mine.data.sent} enviada(s) ao grupo.</div>}
  {mine.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{mine.error.message}</div>}
  {q.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">Não foi possível carregar a fila: {q.error.message} <button className="ml-2 underline" onClick={()=>q.refetch()}>Tentar novamente</button></div>}
  {clear.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{clear.error.message}</div>}
  {bulk.data&&<div className="status-ok mb-6 rounded-xl p-4 text-sm">Envio em grupo concluído: {bulk.data.approved} aprovada(s) e {bulk.data.sent} enviada(s).</div>}
  {bulk.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{bulk.error.message}</div>}
  <details className="card mb-6"><summary className="cursor-pointer font-bold flex gap-2"><Plus size={18}/>Adicionar oferta manual</summary><form className="grid md:grid-cols-2 gap-4 mt-5" onSubmit={e=>{e.preventDefault();const form=e.currentTarget,f=new FormData(form);create.mutate({marketplace:"manual",external_id:crypto.randomUUID(),title:f.get("title"),product_url:f.get("product_url"),affiliate_url:f.get("affiliate_url")||null,image_url:f.get("image_url"),current_price:Number(f.get("current_price")),original_price:f.get("original_price")?Number(f.get("original_price")):null},{onSuccess:()=>form.reset()})}}><input name="title" placeholder="Nome do produto" required/><input name="current_price" type="number" step="0.01" placeholder="Preço atual" required/><input name="original_price" type="number" step="0.01" placeholder="Preço anterior"/><input name="image_url" type="url" placeholder="URL da imagem" required/><input name="product_url" type="url" placeholder="Link do produto" required/><input name="affiliate_url" type="url" placeholder="Link afiliado"/><button className="btn md:col-span-2">Enviar para revisão</button></form></details>
  {!!pendingCandidates.length&&<div className="card mb-4 flex flex-wrap items-center justify-between gap-3"><div><b>{selectedIds.length} oferta(s) selecionada(s)</b><p className="muted mt-1 text-xs">Selecione uma ou mais ofertas para aprovar e enviar ao grupo.</p></div><div className="flex flex-wrap gap-2"><button className="btn-secondary" onClick={()=>setSelected(selectedIds.length===pendingCandidates.length?new Set():new Set(pendingCandidates.map(candidate=>candidate.id)))}>{selectedIds.length===pendingCandidates.length?"Desmarcar todas":"Selecionar todas"}</button><button className="btn" disabled={!selectedIds.length||bulk.isPending} onClick={()=>confirm(`Aprovar e enviar ${selectedIds.length} oferta(s) ao grupo?`)&&bulk.mutate(selectedIds)}><Send size={17}/>{bulk.isPending?"Enviando...":"Enviar selecionadas"}</button></div></div>}
  <section className="grid gap-4">{pendingCandidates.map(c=><CandidateCard key={c.id} candidate={c} selected={selected.has(c.id)} onSelected={checked=>setSelected(current=>{const next=new Set(current);checked?next.add(c.id):next.delete(c.id);return next})} onChanged={()=>{setSelected(current=>{const next=new Set(current);next.delete(c.id);return next});qc.invalidateQueries({queryKey:["candidates"]})}}/>)}{!q.isLoading&&!q.error&&!pendingCandidates.length&&<div className="card muted text-center py-12">A fila está vazia. Inicie a mineração ou adicione uma oferta manual.</div>}</section>
 </>
}
