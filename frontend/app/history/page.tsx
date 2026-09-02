"use client";
import {useQuery} from "@tanstack/react-query";import {api} from "@/lib/api";
type Pub={id:string;status:string;text:string;error_message:string|null;created_at:string};
export default function History(){const q=useQuery({queryKey:["publications"],queryFn:()=>api<Pub[]>("/publications")});return <><h1 className="text-3xl font-bold mb-6">Histórico</h1><div className="grid gap-3">{q.data?.length?q.data.map(p=><div className="card" key={p.id}><div className="flex justify-between"><b>{p.status}</b><time>{new Date(p.created_at).toLocaleString("pt-BR")}</time></div><p className="whitespace-pre-wrap text-sm mt-3 line-clamp-3">{p.text}</p>{p.error_message&&<p className="text-red-600 mt-2">{p.error_message}</p>}</div>):<div className="card text-gray-500">Nenhuma publicação enviada.</div>}</div></>}

