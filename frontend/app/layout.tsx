import "./globals.css";
import {headers} from "next/headers";
import {Providers} from "@/components/providers";
import {Shell} from "@/components/shell";

export const metadata = {title: "OfertaBot", description: "Painel privado de ofertas"};
const themeScript = `(()=>{try{const t=localStorage.getItem("ofertabot-theme");document.documentElement.dataset.theme=t==="dark"?"dark":"light"}catch{}})()`;

export default async function Layout({children}: {children: React.ReactNode}) {
  const nonce = (await headers()).get("x-nonce") || undefined;
  return <html lang="pt-BR" suppressHydrationWarning>
    <head><script nonce={nonce} dangerouslySetInnerHTML={{__html: themeScript}}/></head>
    <body><Providers><Shell>{children}</Shell></Providers></body>
  </html>;
}
