"use client";
import {useMutation, useQuery} from "@tanstack/react-query";
import {api} from "@/lib/api";
type Tasks = {automation: number; whatsapp: number; removed: number; total: number; scan_limit: number};
export default function TaskMaintenance() {
  const status = useQuery({queryKey: ["periodic-tasks"], queryFn: () => api<Tasks>("/maintenance/periodic-tasks"), retry: false, refetchInterval: 30000});
  const clean = useMutation({mutationFn: () => api<Tasks>("/maintenance/periodic-tasks/compact", {method: "POST"}), onSuccess: () => status.refetch()});
  return <details className="card mb-6"><summary className="cursor-pointer font-bold">Manutenção da fila de tarefas</summary><div className="mt-4 space-y-3">
    <p className="muted text-sm">Remove verificações automáticas repetidas que aguardam processamento e mantém uma de cada tipo. Ofertas, agendamentos, histórico e tarefas em execução são preservados. A limpeza vale para toda a instalação.</p>
    {status.data && <p>Automação: {status.data.automation} · WhatsApp: {status.data.whatsapp} · Total na fila: {status.data.total}</p>}
    {status.data && status.data.total > status.data.scan_limit && <p>Contagem por tipo limitada às primeiras {status.data.scan_limit} tarefas. Pode ser necessário repetir a limpeza.</p>}
    <button className="btn-secondary" disabled={!status.data || clean.isPending || (status.data.automation < 2 && status.data.whatsapp < 2)} onClick={() => {if (window.confirm("Limpar verificações repetidas de toda a instalação? As ofertas agendadas e o histórico serão preservados.")) clean.mutate();}}>{clean.isPending ? "Limpando..." : "Limpar verificações acumuladas"}</button>
    {clean.isSuccess && <p role="status" className="status-ok">{clean.data.removed} verificações removidas.</p>}
    {(status.error || clean.error) && <p role="alert">{(status.error || clean.error)?.message}</p>}
  </div></details>;
}
