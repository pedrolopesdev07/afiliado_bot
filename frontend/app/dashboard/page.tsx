"use client";

import {useQuery} from "@tanstack/react-query";
import {ArrowRight,Bot,FileClock,CalendarDays,RadioTower,Send,Sparkles,WalletCards} from "lucide-react";
import Link from "next/link";
import {useState} from "react";
import {api} from "@/lib/api";
import {PurpleSelect} from "@/components/purple-select";
import {AliExpressCsvImport} from "@/components/aliexpress-csv-import";

type Summary={expired_offers:number;period_days:number;bots:number;destinations:number;offers:number;publications:number;potential_commission:number|string;unestimated_offers:number};
const periods=[{days:1,label:"1 dia"},{days:7,label:"7 dias"},{days:15,label:"15 dias"},{days:30,label:"1 mês"},{days:365,label:"1 ano"}];
const money=new Intl.NumberFormat("pt-BR",{style:"currency",currency:"BRL"});

export default function Dashboard(){
 const [days,setDays]=useState(7);
 const q=useQuery({queryKey:["summary",days],queryFn:()=>api<Summary>(`/dashboard/summary?days=${days}`),refetchInterval:10000});
 const cards=[
  {value:q.data?.expired_offers,label:"Ofertas expiradas",icon:FileClock,href:"/automation?tab=queue&status=affiliate_expired"},
  {value:q.data?.bots,label:"Bots conectados",icon:Bot,href:"/bots"},
  {value:q.data?.destinations,label:"Canais",icon:RadioTower,href:"/telegram"},
  {value:q.data?.offers,label:"Ofertas publicadas",icon:Sparkles,href:"/automation?tab=queue&status=completed"},
  {value:q.data?.publications,label:"Publicações enviadas",icon:Send,href:"/automation?tab=queue&status=completed"},
 ];
 return <>
  <div className="mb-8 flex flex-wrap items-end justify-between gap-5"><div><p className="eyebrow">Central de operação</p><h1 className="mt-2 text-3xl md:text-4xl font-black">Visão geral das ofertas</h1><p className="muted mt-3">Acompanhe suas publicações e a comissão potencial do período.</p></div><label className="min-w-40"><span className="label flex items-center gap-2"><CalendarDays size={15}/>Período</span><PurpleSelect ariaLabel="Selecionar período" value={String(days)} onChange={value=>setDays(Number(value))} options={periods.map(period=>({value:String(period.days),label:period.label}))}/></label></div>
  {q.isError?<div className="card text-rose-400">Não foi possível carregar o dashboard. Verifique sua sessão e tente novamente.</div>:<>
   <section className="card mb-5 overflow-hidden border-emerald-400/20 bg-gradient-to-br from-emerald-500/10 to-violet-500/5"><div className="flex flex-wrap items-start justify-between gap-5"><div><span className="grid h-11 w-11 place-items-center rounded-xl bg-emerald-400/10 text-emerald-300"><WalletCards size={21}/></span><p className="muted mt-5 text-sm">Possível valor a receber</p><p className="mt-1 text-4xl font-black text-emerald-300">{q.data?money.format(Number(q.data.potential_commission)):"—"}</p><p className="muted mt-2 text-xs">Estimativa direta das ofertas enviadas por Telegram e WhatsApp no período.</p>{!!q.data?.unestimated_offers && <p role="status" className="mt-2 text-xs text-amber-300">{q.data.unestimated_offers} oferta(s) sem estimativa de comissão não entram no total.</p>}</div><span className="rounded-full border border-emerald-400/20 bg-emerald-400/10 px-3 py-1 text-xs text-emerald-300">Últimos {periods.find(x=>x.days===days)?.label}</span></div></section>
   <div className="grid sm:grid-cols-2 xl:grid-cols-5 gap-4">{cards.map(({value,label,icon:Icon,href})=><Link href={href} className="card hover:border-violet-400 focus-visible:ring-2" key={label}><div className="flex items-center justify-between"><span className="grid h-10 w-10 place-items-center rounded-xl bg-violet-500/10 text-violet-300"><Icon size={19}/></span><span className="h-2 w-2 rounded-full bg-violet-400 shadow-[0_0_12px_#c084fc]"/></div><p className="mt-5 text-3xl font-black">{value??"—"}</p><p className="muted mt-1 text-sm">{label}</p>{label === "Ofertas expiradas" && <p className="muted text-xs mt-2">Ofertas distintas na fila atual</p>}</Link>)}</div>
   <div className="mt-7 grid gap-5 lg:grid-cols-[1.3fr_.7fr]"><Link href="/offers/new" className="card group flex items-center justify-between gap-5 border-violet-400/25"><div><p className="eyebrow">Ação principal</p><h2 className="mt-2 text-2xl font-black">Criar mensagem por link</h2><p className="muted mt-2">Mercado Livre ou Shopee, em poucos segundos.</p></div><span className="grid h-12 w-12 shrink-0 place-items-center rounded-full bg-violet-600 shadow-[0_0_28px_rgba(168,85,247,.45)] transition group-hover:translate-x-1"><ArrowRight/></span></Link><div className="card"><p className="eyebrow">Primeiros passos</p><ol className="mt-4 grid gap-3 text-sm"><li className="flex gap-3"><b className="text-violet-400">01</b> Conecte seu bot</li><li className="flex gap-3"><b className="text-violet-400">02</b> Cadastre o canal</li><li className="flex gap-3"><b className="text-violet-400">03</b> Cole o link e publique</li></ol></div></div>
   <AliExpressCsvImport/>
  </>}
 </>
}
