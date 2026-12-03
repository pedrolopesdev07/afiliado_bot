"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import Link from "next/link";
import {usePathname} from "next/navigation";
import {useEffect, useState} from "react";
import {Bot, FileClock, LayoutDashboard, Moon, RadioTower, Send, Sparkles, Sun, Tags, Zap} from "lucide-react";

import {OfferNavigation, isOfferPath} from "@/components/offer-navigation";

const links = [
  {href: "/dashboard", label: "Visão geral", icon: LayoutDashboard},
  {href: "/offers/new", label: "Criar mensagem", icon: Sparkles},
  {href: "/offers", label: "Gerenciar Ofertas", icon: Tags},
  {href: "/automation", label: "Automação", icon: Zap},
  {href: "/whatsapp", label: "WhatsApp", icon: Send},
  {href: "/bots", label: "Meus bots", icon: Bot},
  {href: "/telegram", label: "Canais", icon: RadioTower},
  {href: "/infrastructure", label: "Infraestrutura", icon: RadioTower},
  {href: "/logs", label: "Logs", icon: FileClock},
];

type Theme = "light" | "dark";

export function Shell({children}: {children: React.ReactNode}) {
  const path = usePathname();
  const [theme, setTheme] = useState<Theme>("light");

  useEffect(() => {
    setTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light");
  }, []);

  const session = useQuery({
    queryKey: ["owner-session"],
    queryFn: () => api("/auth/me"),
    enabled: path !== "/login",
    retry: false,
  });
  const [logoutError, setLogoutError] = useState("");
  async function logout() {
    try {
      await api("/auth/logout", { method: "POST" });
      window.location.replace("/login");
    } catch {
      setLogoutError("Falha ao encerrar a sessão. Tente novamente.");
    }
  }
  if (path === "/login") return <main className="grid min-h-screen place-content-center px-4">{children}</main>;
  if (!session.isSuccess) return <main className="p-8">{session.isError ? <button onClick={() => session.refetch()}>Tentar conectar novamente</button> : "Verificando acesso…"}</main>;

  function toggleTheme() {
    const next = theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    localStorage.setItem("ofertabot-theme", next);
    setTheme(next);
  }

  return <div className="min-h-screen md:flex">
    <aside className="app-sidebar border-b p-4 md:sticky md:top-0 md:min-h-screen md:w-64 md:self-start md:border-b-0 md:border-r">
      <div className="mb-4 flex items-center justify-between gap-2 md:mb-8">
        <Link href="/dashboard" className="flex min-w-0 items-center gap-3 px-2 py-3">
          <span className="brand-mark grid h-10 w-10 shrink-0 place-items-center rounded-[13px] bg-violet-600 text-white shadow-[0_8px_24px_rgba(0,113,227,.25)]">
            <Send size={19}/>
          </span>
          <div className="min-w-0">
            <p className="font-bold tracking-tight">Oferta<span className="text-violet-400">Bot</span></p>
            <p className="truncate text-[10px] uppercase tracking-[.18em] text-violet-300/70">Telegram Studio</p>
          </div>
        </Link>
        <button
          type="button"
          onClick={toggleTheme}
          className="btn-secondary grid h-10 w-10 shrink-0 place-items-center p-0"
          title={theme === "light" ? "Ativar modo escuro" : "Ativar modo claro"}
          aria-label={theme === "light" ? "Ativar modo escuro" : "Ativar modo claro"}
        >
          {theme === "light" ? <Moon size={17}/> : <Sun size={17}/>}
        </button>
      </div>
      <nav className="flex gap-2 overflow-x-auto md:grid md:overflow-visible">
        {links.map(({href, label, icon: Icon}) => <Link
          className={`flex shrink-0 items-center gap-3 rounded-xl border px-3 py-3 text-sm font-medium transition ${(href === "/offers" ? isOfferPath(path) : path === href) ? "border-violet-400/20 bg-violet-500/15 text-violet-400" : "border-transparent text-zinc-400 hover:bg-violet-500/5 hover:text-violet-400"}`}
          aria-current={(href === "/offers" ? isOfferPath(path) : path === href) ? "page" : undefined}
          href={href}
          key={href}
        ><Icon size={17}/>{label}</Link>)}
      </nav>
      <div className="mt-6 rounded-xl border border-violet-400/10 bg-violet-500/5 p-3 text-xs text-violet-300">
        <button type="button" onClick={logout}>Sair da conta</button>
        {logoutError && <p role="alert">{logoutError}</p>}
      </div>
    </aside>
    <main className="mx-auto min-w-0 w-full max-w-7xl flex-1 p-5 md:p-10 xl:p-14"><OfferNavigation/>{children}</main>
  </div>;
}
