import Link from "next/link";
import {ArrowRight, ClipboardCheck, Send, Sparkles, Zap} from "lucide-react";

const services = [
  {name: "SHEIN", href: "/shein", image: "", color: "#181818", description: "Capture produtos e promoções por categoria e revise seus links antes de publicar.", tools: [{label: "Minerador por captura", icon: Sparkles}, {label: "Revisão e links afiliados", icon: Send}]},
  {name: "AliExpress", href: "/aliexpress", image: "", color: "#ff474c", description: "Capture anúncios e converta até 150 links por CSV no portal de afiliados.", tools: [{label: "Capturas da extensão", icon: Sparkles}, {label: "An?ncios e fila de automa??o", icon: Send}]},
  {name: "Mercado Livre", href: "/mercado-livre", image: "/marketplaces/mercado-livre.png", color: "#ffe600", description: "Encontre produtos e organize seus links para publicar ofertas.", tools: [{label: "Minerador Mercado Livre", icon: Sparkles}, {label: "Links em lote", icon: Send}]},
  {name: "Shopee", href: "/shopee", image: "/marketplaces/shopee.svg", color: "#ee4d2d", description: "Busque ofertas e escolha entre enviar para revisão ou publicar nos grupos.", tools: [{label: "Minerador Shopee", icon: Sparkles}, {label: "Mineração recorrente", icon: Zap}]},
];

export default function OffersPage() {
  return <div className="space-y-8">
    <header>
      <p className="eyebrow">Seus marketplaces</p>
      <h1 className="mt-2 text-3xl font-bold">Gerenciar Ofertas</h1>
      <p className="muted mt-3">Escolha o serviço para acessar suas ferramentas de ofertas.</p>
    </header>
    <div className="grid gap-6 md:grid-cols-2">
      {services.map(service => <Link key={service.name} href={service.href} className="group relative flex flex-col overflow-hidden rounded-3xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow)] transition hover:-translate-y-1 hover:border-violet-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-violet-400">
        <div className="flex h-44 items-center justify-center" style={{background: service.color}}>
          {service.image ? <img src={service.image} alt={`Ilustração ${service.name}`} width={service.name === "Mercado Livre" ? 450 : 112} height={service.name === "Mercado Livre" ? 444 : 112} className={service.name === "Mercado Livre" ? "h-full w-full object-cover" : "h-28 w-28 object-contain"}/> : <span className="text-4xl font-bold text-white">{service.name}</span>}
        </div>
        <div className="flex flex-1 flex-col p-6 md:p-8">
          <h2 className="text-2xl font-bold">{service.name}</h2>
          <p className="muted mt-3 leading-relaxed">{service.description}</p>
          <ul className="my-6 space-y-3 text-sm">
            {service.tools.map(({label, icon: Icon}) => <li key={label} className="flex items-center gap-3"><Icon size={18} className="text-violet-400"/>{label}</li>)}
          </ul>
          <span className="mt-auto flex items-center justify-between border-t border-[var(--line)] pt-5 font-semibold text-violet-400">Acessar {service.name}<ArrowRight size={20} className="transition group-hover:translate-x-1"/></span>
        </div>
      </Link>)}
    </div>
  </div>;
}
