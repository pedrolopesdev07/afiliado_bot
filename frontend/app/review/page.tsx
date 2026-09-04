"use client";

import {useEffect,useMemo,useState} from "react";
import {useMutation,useQuery,useQueryClient} from "@tanstack/react-query";
import {Check,ChevronLeft,ChevronRight,Filter,Play,Plus,RefreshCw,Search,Send,SlidersHorizontal,Trash2,X} from "lucide-react";
import {api} from "@/lib/api";
import {PurpleSelect} from "@/components/purple-select";

type Candidate={id:string;title:string;marketplace:string;image_url:string;product_url:string;affiliate_url:string|null;current_price:string;original_price:string|null;discount_percentage:number|null;offer_score:number;status:string;message_text:string|null;score_details:Record<string,unknown>;category_name:string|null;direct_commission_rate:string|null;indirect_commission_rate:string|null;coupon_commission_rate:string|null;estimated_direct_commission:string|null;estimated_indirect_commission:string|null;estimated_coupon_commission:string|null};
type MarketplaceCategory={id:string;marketplace:string;external_id:string|null;slug:string;name:string;sort_order:number};
type ResultSort="relevance"|"newest"|"value_desc"|"value_asc"|"return_desc"|"return_asc";
type MiningResponse={rules_run:number;found:number;accepted:number;sent:number;failures:unknown[];created_default:boolean;requested_limit:number;search_mode:string;candidate_ids:string[]};
const PAGE_SIZE=10;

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
 const [limit,setLimit]=useState(100);
 const [searchMode,setSearchMode]=useState<"automatic"|"filtered">("automatic");
 const [filters,setFilters]=useState({marketplace:"shopee",product_type:"",category:"",store:"",minimum_price:"",maximum_price:"",minimum_discount:"",minimum_sales:"",minimum_rating:"",minimum_commission_rate:"",minimum_commission_value:"",sort_by:"relevance",only_main_product:false,prefer_key_sellers:true});
 const [resultSearch,setResultSearch]=useState("");
 const [resultSort,setResultSort]=useState<ResultSort>("relevance");
 const [resultScope,setResultScope]=useState<"latest"|"all">("all");
 const [latestCandidateIds,setLatestCandidateIds]=useState<Set<string>>(new Set());
 const [page,setPage]=useState(1);
 const [selected,setSelected]=useState<Set<string>>(new Set());
 const qc=useQueryClient();const q=useQuery({queryKey:["candidates"],queryFn:()=>api<Candidate[]>("/candidates")});
 const categories=useQuery({queryKey:["marketplace-categories",filters.marketplace],queryFn:()=>api<MarketplaceCategory[]>(`/marketplace-categories?marketplace=${filters.marketplace}`)});
 const create=useMutation({mutationFn:(x:unknown)=>api("/candidates",{method:"POST",body:JSON.stringify(x)}),onSuccess:()=>qc.invalidateQueries({queryKey:["candidates"]})});
 const mine=useMutation({
  mutationFn:({query}:{query?:string})=>{const phoneSearch=/(iphone|celular|smartphone)/i.test(query??"");const selectedFilters=query?{...filters,marketplace:"shopee",product_type:query,category:phoneSearch?"Celulares e Dispositivos":filters.category,sort_by:"relevance"}:filters;const mode=query?"filtered":searchMode;return api<MiningResponse>("/mining-rules/run-enabled",{method:"POST",body:JSON.stringify({limit,force_review:true,search_mode:mode,...(mode==="filtered"?Object.fromEntries(Object.entries(selectedFilters).map(([key,value])=>[key,value===""?null:["minimum_price","maximum_price","minimum_discount","minimum_sales","minimum_rating","minimum_commission_rate","minimum_commission_value"].includes(key)?Number(value):value])):{})})})},
  onSuccess:data=>{setLatestCandidateIds(new Set(data.candidate_ids));setResultScope("latest");setResultSort("relevance");setPage(1);qc.invalidateQueries({queryKey:["candidates"]});qc.invalidateQueries({queryKey:["rules"]})},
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
 const filteredCandidates=useMemo(()=>{
  const scoped=resultScope==="latest"?pendingCandidates.filter(candidate=>latestCandidateIds.has(candidate.id)):pendingCandidates;
  return scoped.sort((first,second)=>{
   if(resultSort==="relevance")return second.offer_score-first.offer_score;
   if(resultSort==="newest")return 0;
   const firstValue=resultSort.startsWith("return")?Number(first.estimated_direct_commission??0):Number(first.current_price);
   const secondValue=resultSort.startsWith("return")?Number(second.estimated_direct_commission??0):Number(second.current_price);
   return resultSort.endsWith("desc")?secondValue-firstValue:firstValue-secondValue;
  });
 },[latestCandidateIds,pendingCandidates,resultScope,resultSort]);
 const totalPages=Math.max(1,Math.ceil(filteredCandidates.length/PAGE_SIZE));
 const paginatedCandidates=filteredCandidates.slice((page-1)*PAGE_SIZE,page*PAGE_SIZE);
 const pageNumbers=Array.from({length:totalPages},(_,index)=>index+1).filter(number=>number===1||number===totalPages||Math.abs(number-page)<=1);
 useEffect(()=>setPage(1),[resultScope,resultSort]);
 useEffect(()=>setPage(current=>Math.min(current,totalPages)),[totalPages]);
 const selectedIds=pendingCandidates.filter(candidate=>selected.has(candidate.id)).map(candidate=>candidate.id);
 return <>
  <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
   <div><p className="eyebrow">Curadoria</p><h1 className="mt-2 text-3xl font-black">Fila de revisão</h1><p className="muted mt-2">Revise dados, mensagem e link afiliado antes de publicar.</p></div>
   <div className="flex flex-wrap items-end gap-3">
    <label className="w-40"><span className="label">Quantidade</span><input type="number" min={1} max={200} value={limit} onChange={e=>setLimit(Math.min(200,Math.max(1,Number(e.target.value)||1)))}/></label>
    <button className="btn-secondary" disabled={q.isFetching} onClick={()=>q.refetch()}><RefreshCw size={18} className={q.isFetching?"animate-spin":""}/>{q.isFetching?"Atualizando...":"Atualizar ofertas"}</button>
    <button className="btn-danger" disabled={clear.isPending||!pendingCandidates.length} onClick={()=>confirm(`Remover as ${pendingCandidates.length} ofertas da fila de revisão?`)&&clear.mutate()}><Trash2 size={18}/>{clear.isPending?"Limpando...":"Limpar fila"}</button>
    <button className="btn" disabled={mine.isPending} onClick={()=>mine.mutate({})}><Play size={18}/>{mine.isPending?"Minerando ofertas...":"Iniciar mineração"}</button>
   </div>
  </div>
  <section className="card relative z-20 mb-6 overflow-visible">
   <div className="flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-2"><Filter size={18} className="text-violet-300"/><div><b>Modo de busca</b><p className="muted text-xs">Use suas fontes automáticas ou refine esta mineração.</p></div></div><div className="flex rounded-xl border border-violet-400/20 p-1"><button className={searchMode==="automatic"?"btn px-4 py-2":"px-4 py-2 text-sm"} onClick={()=>setSearchMode("automatic")}>Automática</button><button className={searchMode==="filtered"?"btn px-4 py-2":"px-4 py-2 text-sm"} onClick={()=>setSearchMode("filtered")}>Com filtros</button></div></div>
   {searchMode==="filtered"&&<div className="mt-5 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
    <label><span className="label">Marketplace</span><PurpleSelect ariaLabel="Selecionar marketplace" value={filters.marketplace} onChange={marketplace=>setFilters({...filters,marketplace,category:""})} options={[{value:"shopee",label:"Shopee"},{value:"mercado_livre",label:"Mercado Livre"}]}/></label>
    <label><span className="label">Tipo de produto</span><input value={filters.product_type} onChange={e=>setFilters({...filters,product_type:e.target.value})} placeholder="Ex.: smartphone, beleza"/></label>
    <label><span className="label">Categoria</span><PurpleSelect ariaLabel="Selecionar categoria" value={filters.category} onChange={category=>setFilters({...filters,category})} disabled={categories.isLoading} options={[{value:"",label:categories.isLoading?"Carregando categorias...":"Todas as categorias"},...(categories.data??[]).map(category=>({value:category.name,label:category.name}))]}/></label>
    <label><span className="label">Melhor loja</span><input value={filters.store} onChange={e=>setFilters({...filters,store:e.target.value})} placeholder="Nome ou ID da loja"/></label>
    <label><span className="label">Preço mínimo</span><input type="number" min="0" step="0.01" value={filters.minimum_price} onChange={e=>setFilters({...filters,minimum_price:e.target.value})} placeholder="R$ 0,00"/></label>
    <label><span className="label">Preço máximo</span><input type="number" min="0" step="0.01" value={filters.maximum_price} onChange={e=>setFilters({...filters,maximum_price:e.target.value})} placeholder="Sem limite"/></label>
    <label><span className="label">Desconto mínimo (%)</span><input type="number" min="0" max="100" value={filters.minimum_discount} onChange={e=>setFilters({...filters,minimum_discount:e.target.value})}/></label>
    <label><span className="label">Mínimo de compras</span><input type="number" min="0" value={filters.minimum_sales} onChange={e=>setFilters({...filters,minimum_sales:e.target.value})}/></label>
    <label><span className="label">Avaliação mínima</span><input type="number" min="0" max="5" step="0.1" value={filters.minimum_rating} onChange={e=>setFilters({...filters,minimum_rating:e.target.value})} placeholder="Ex.: 4.5"/></label>
    <label><span className="label">Comissão mínima (%)</span><input type="number" min="0" max="100" step="0.1" value={filters.minimum_commission_rate} onChange={e=>setFilters({...filters,minimum_commission_rate:e.target.value})}/></label>
    <label><span className="label">Retorno mínimo (R$)</span><input type="number" min="0" step="0.01" value={filters.minimum_commission_value} onChange={e=>setFilters({...filters,minimum_commission_value:e.target.value})}/></label>
    <label><span className="label">Ordenar por</span><select value={filters.sort_by} onChange={e=>setFilters({...filters,sort_by:e.target.value})}><option value="relevance">Relevância</option><option value="sales">Mais comprados</option><option value="commission">Melhor retorno</option><option value="rating">Melhor avaliação</option><option value="discount">Maior desconto</option><option value="price_asc">Menor preço</option></select></label>
    <label className="flex items-center gap-3 rounded-xl border border-violet-400/15 p-3"><input className="h-4 w-4" type="checkbox" checked={filters.only_main_product} onChange={e=>setFilters({...filters,only_main_product:e.target.checked})}/><span><b className="text-sm">Somente produto principal</b><span className="muted block text-xs">Oculta acessórios nesta busca</span></span></label>
    <label className="flex items-center gap-3 rounded-xl border border-violet-400/15 p-3"><input className="h-4 w-4" type="checkbox" checked={filters.prefer_key_sellers} onChange={e=>setFilters({...filters,prefer_key_sellers:e.target.checked})}/><span><b className="text-sm">Preferir lojas qualificadas</b><span className="muted block text-xs">Prioriza vendedores-chave</span></span></label>
   </div>}
  </section>
  {mine.data&&<div className="status-ok mb-6 rounded-xl p-4 text-sm">{mine.data.created_default&&"Fonte padrão criada. "}Mineração concluída: {mine.data.rules_run} fonte(s), {mine.data.found} encontrada(s), {mine.data.accepted} aceita(s) e {mine.data.sent} enviada(s) ao grupo.</div>}
  {mine.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{mine.error.message}</div>}
  {q.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">Não foi possível carregar a fila: {q.error.message} <button className="ml-2 underline" onClick={()=>q.refetch()}>Tentar novamente</button></div>}
  {clear.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{clear.error.message}</div>}
  {bulk.data&&<div className="status-ok mb-6 rounded-xl p-4 text-sm">Envio em grupo concluído: {bulk.data.approved} aprovada(s) e {bulk.data.sent} enviada(s).</div>}
  {bulk.error&&<div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">{bulk.error.message}</div>}
  <details className="card mb-6"><summary className="cursor-pointer font-bold flex gap-2"><Plus size={18}/>Adicionar oferta manual</summary><form className="grid md:grid-cols-2 gap-4 mt-5" onSubmit={e=>{e.preventDefault();const form=e.currentTarget,f=new FormData(form);create.mutate({marketplace:"manual",external_id:crypto.randomUUID(),title:f.get("title"),product_url:f.get("product_url"),affiliate_url:f.get("affiliate_url")||null,image_url:f.get("image_url"),current_price:Number(f.get("current_price")),original_price:f.get("original_price")?Number(f.get("original_price")):null},{onSuccess:()=>form.reset()})}}><input name="title" placeholder="Nome do produto" required/><input name="current_price" type="number" step="0.01" placeholder="Preço atual" required/><input name="original_price" type="number" step="0.01" placeholder="Preço anterior"/><input name="image_url" type="url" placeholder="URL da imagem" required/><input name="product_url" type="url" placeholder="Link do produto" required/><input name="affiliate_url" type="url" placeholder="Link afiliado"/><button className="btn md:col-span-2">Enviar para revisão</button></form></details>
  <section className="card relative z-10 mb-4 overflow-visible"><div className="mb-4 flex flex-wrap items-center justify-between gap-3"><div className="flex items-center gap-2 font-bold"><SlidersHorizontal size={18}/>Buscar e organizar resultados</div><button className="btn-secondary px-3 py-2 text-xs" type="button" onClick={()=>{setResultSearch("");setResultSort("relevance");setResultScope("all")}}><X size={14}/>Limpar</button></div><form className="grid gap-4 md:grid-cols-[1fr_auto]" onSubmit={e=>{e.preventDefault();if(resultSearch.trim())mine.mutate({query:resultSearch.trim()})}}><label><span className="label">Pesquisar novo produto na Shopee</span><span className="relative block"><Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500" size={17}/><input className="pl-10" value={resultSearch} onChange={e=>setResultSearch(e.target.value)} placeholder="Ex.: iPhone 17"/></span></label><button className="btn self-end" disabled={mine.isPending||!resultSearch.trim()}>{mine.isPending?"Buscando...":"Buscar na Shopee"}</button></form>{!!pendingCandidates.length&&<div className="mt-4 grid gap-4 md:grid-cols-2"><label><span className="label">Exibir ofertas</span><PurpleSelect ariaLabel="Escolher lote de resultados" value={resultScope} onChange={value=>setResultScope(value as "latest"|"all")} options={[...(latestCandidateIds.size?[{value:"latest",label:`Busca atual (${latestCandidateIds.size})`}]:[]),{value:"all",label:`Resultados anteriores (${pendingCandidates.length})`}]}/></label><label><span className="label">Ordenar resultados</span><PurpleSelect ariaLabel="Ordenar resultados da mineração" value={resultSort} onChange={value=>setResultSort(value as ResultSort)} options={[{value:"relevance",label:"Mais relevantes"},{value:"newest",label:"Mais recentes"},{value:"value_desc",label:"Maior valor"},{value:"value_asc",label:"Menor valor"},{value:"return_desc",label:"Maior retorno em R$"},{value:"return_asc",label:"Menor retorno em R$"}]}/></label></div>}</section>
  {!!pendingCandidates.length&&<div className="card mb-4 flex flex-wrap items-center justify-between gap-3"><div><b>{selectedIds.length} oferta(s) selecionada(s)</b><p className="muted mt-1 text-xs">{filteredCandidates.length} resultado(s) · Página {page} de {totalPages}</p></div><div className="flex flex-wrap gap-2"><button className="btn-secondary" onClick={()=>{const pageIds=paginatedCandidates.map(candidate=>candidate.id);const allSelected=pageIds.every(id=>selected.has(id));setSelected(current=>{const next=new Set(current);pageIds.forEach(id=>allSelected?next.delete(id):next.add(id));return next})}}>{paginatedCandidates.every(candidate=>selected.has(candidate.id))?"Desmarcar página":"Selecionar página"}</button><button className="btn" disabled={!selectedIds.length||bulk.isPending} onClick={()=>confirm(`Aprovar e enviar ${selectedIds.length} oferta(s) ao grupo?`)&&bulk.mutate(selectedIds)}><Send size={17}/>{bulk.isPending?"Enviando...":"Enviar selecionadas"}</button></div></div>}
  <section className="grid gap-4">{paginatedCandidates.map(c=><CandidateCard key={c.id} candidate={c} selected={selected.has(c.id)} onSelected={checked=>setSelected(current=>{const next=new Set(current);checked?next.add(c.id):next.delete(c.id);return next})} onChanged={()=>{setSelected(current=>{const next=new Set(current);next.delete(c.id);return next});qc.invalidateQueries({queryKey:["candidates"]})}}/>)}{!q.isLoading&&!q.error&&!pendingCandidates.length&&<div className="card muted text-center py-12">A fila está vazia. Inicie a mineração ou adicione uma oferta manual.</div>}{!q.isLoading&&!!pendingCandidates.length&&!filteredCandidates.length&&<div className="card muted text-center py-12">Nenhuma oferta encontrada com esse nome.</div>}</section>
  {totalPages>1&&<nav className="mt-5 flex flex-wrap items-center justify-center gap-2" aria-label="Paginação das ofertas mineradas"><button className="btn-secondary p-2.5" type="button" disabled={page===1} onClick={()=>setPage(current=>current-1)} aria-label="Página anterior"><ChevronLeft size={17}/></button>{pageNumbers.map((number,index)=><span className="contents" key={number}>{index>0&&number-pageNumbers[index-1]>1&&<span className="px-1 text-zinc-500">…</span>}<button className={number===page?"btn h-10 min-w-10 p-2":"btn-secondary h-10 min-w-10 p-2"} type="button" onClick={()=>setPage(number)} aria-current={number===page?"page":undefined}>{number}</button></span>)}<button className="btn-secondary p-2.5" type="button" disabled={page===totalPages} onClick={()=>setPage(current=>current+1)} aria-label="Próxima página"><ChevronRight size={17}/></button></nav>}
 </>
}
