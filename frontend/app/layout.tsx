import "./globals.css"; import {Providers} from "@/components/providers"; import {Shell} from "@/components/shell";
export const metadata={title:"OfertaBot",description:"Painel de ofertas para Telegram"};
const themeScript=`(()=>{try{const t=localStorage.getItem("ofertabot-theme");document.documentElement.dataset.theme=t==="dark"?"dark":"light"}catch{}})()`;
export default function Layout({children}:{children:React.ReactNode}){return <html lang="pt-BR" suppressHydrationWarning><head><script dangerouslySetInnerHTML={{__html:themeScript}}/></head><body><Providers><Shell>{children}</Shell></Providers></body></html>}
