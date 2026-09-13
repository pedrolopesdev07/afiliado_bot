"use client";

import Link from "next/link";
import {usePathname} from "next/navigation";
import {ArrowLeft, ClipboardCheck, Send, Sparkles, Zap} from "lucide-react";

export function isOfferPath(path: string) {
  return path === "/aliexpress" || path.startsWith("/aliexpress/") || path === "/offers" || path === "/shopee" || path.startsWith("/shopee/") || path === "/mercado-livre" || path.startsWith("/mercado-livre/");
}

export function OfferNavigation() {
  const path = usePathname();
  if (!isOfferPath(path) || path === "/offers") return null;
  const aliExpress = path.startsWith("/aliexpress");
  const mercadoLivre = path.startsWith("/mercado-livre");
  const tabs = aliExpress ? [{href: "/aliexpress", label: "Links em lote", icon: Send}, {href: "/aliexpress/capturas", label: "Capturas", icon: Sparkles}] : mercadoLivre ? [
    {href: "/mercado-livre", label: "Minerador Mercado Livre", icon: Sparkles},
    {href: "/mercado-livre/links", label: "Links em lote", icon: Send},
  ] : [
    {href: "/shopee", label: "Minerador Shopee", icon: Sparkles},
    {href: "/shopee/configuracao", label: "Mineração recorrente", icon: Zap},
  ];

  return <div className="mb-8 space-y-4">
    <Link href="/offers" className="inline-flex items-center gap-2 text-sm text-violet-400 hover:underline"><ArrowLeft size={16}/>Gerenciar Ofertas · Trocar serviço</Link>
    <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-[var(--line)] bg-[var(--surface)] p-4">
      {!aliExpress && <img src={mercadoLivre ? "/marketplaces/mercado-livre.png" : "/marketplaces/shopee.svg"} alt="" className={mercadoLivre ? "h-12 w-20 shrink-0 rounded-xl object-cover" : "h-12 w-12 shrink-0 rounded-xl object-contain"}/>}
      <span className="font-bold">{aliExpress ? "AliExpress" : mercadoLivre ? "Mercado Livre" : "Shopee"}</span>
      <nav aria-label="Ferramentas do serviço" className="flex w-full flex-wrap gap-2 lg:ml-auto lg:w-auto">
        {tabs.map(({href, label, icon: Icon}) => {
          const active = path === href || (href === "/mercado-livre" && path.startsWith("/mercado-livre/capturas"));
          return <Link key={href} href={href} aria-current={active ? "page" : undefined} className={active ? "btn" : "btn-secondary"}><Icon size={16}/>{label}</Link>;
        })}
      </nav>
    </div>
  </div>;
}
