"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export default function HistoryCleanup() {
  const preview = useQuery({
    queryKey: ["history-cleanup"],
    queryFn: () => api<{ eligible: number }>("/maintenance/history"),
  });
  const cleanup = useMutation({
    mutationFn: () => api<{ removed: number }>("/maintenance/history/compact", { method: "POST" }),
    onSuccess: () => preview.refetch(),
  });
  return <section className="card mb-6 grid gap-3">
    <h2 className="text-xl font-bold">Limpar histórico do banco</h2>
    <p>Remove eventos informativos e registros de buscas concluídas há mais de 30 dias. Ofertas, envios e falhas são preservados.</p>
    <p aria-live="polite">{preview.data && `${preview.data.eligible} registros disponíveis.`} {cleanup.data && `${cleanup.data.removed} removidos nesta limpeza.`}</p>
    {(preview.error || cleanup.error) && <p role="alert">{(preview.error || cleanup.error)?.message}</p>}
    <button type="button" className="btn justify-self-start" disabled={!preview.data?.eligible || cleanup.isPending}
      onClick={() => { if (window.confirm("Excluir permanentemente até 1.000 registros antigos de cada categoria?")) cleanup.mutate(); }}>
      {cleanup.isPending ? "Limpando…" : "Limpar registros antigos"}
    </button>
  </section>;
}
