import "./globals.css"; import {Providers} from "@/components/providers"; import {Shell} from "@/components/shell";
export const metadata={title:"OfertaBot",description:"Painel de ofertas para Telegram"};
export default function Layout({children}:{children:React.ReactNode}){return <html lang="pt-BR"><body><Providers><Shell>{children}</Shell></Providers></body></html>}

