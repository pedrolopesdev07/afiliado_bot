"use client";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import { DestinationPicker } from "@/components/destination-picker";

export function OfferRouting({
  offerIds,
  offerNames = {},
  disabled = false,
  publicationOnly = false,
}: {
  offerIds: string[];
  offerNames?: Record<string, string>;
  disabled?: boolean;
  publicationOnly?: boolean;
}) {
  const [mode, setMode] = useState(publicationOnly ? "queue" : "review");
  const [destinations, setDestinations] = useState<string[]>([]);
  const [completed, setCompleted] = useState<string[]>([]);
  const [approved, setApproved] = useState<string[]>([]);
  const [failures, setFailures] = useState<{ id: string; message: string }[]>([]);
  const qc = useQueryClient();
  const groups = useQuery({
    queryKey: ["destinations"],
    queryFn: () =>
      api<{ id: string; name: string; bot_can_post: boolean }[]>(
        "/telegram-destinations",
      ),
  });
  const pending = offerIds.filter(
    (id) => !completed.includes(id) && !approved.includes(id),
  );
  const completedForSelection = completed.filter((id) => offerIds.includes(id));
  const approvedForSelection = approved.filter((id) => offerIds.includes(id));
  const failuresForSelection = failures.filter(({ id }) => offerIds.includes(id));
  const route = useMutation({
    mutationFn: async () => {
      const completedIds: string[] = [];
      const approvedIds: string[] = [];
      const failedOffers: { id: string; message: string }[] = [];
      for (const id of pending) {
        try {
          const candidate = await api<{ id: string }>(
            `/automation/offers/${id}/review`,
            { method: "POST" },
          );
          if (mode === "direct" || mode === "queue")
            await api(`/candidates/${candidate.id}/approve`, {
              method: "POST",
              body: JSON.stringify({
                destination_ids: destinations,
                send_now: mode === "direct",
              }),
            });
          completedIds.push(id);
        } catch (error) {
          if (
            error instanceof ApiError &&
            error.status === 409 &&
            error.message === "Este produto já foi aprovado para publicação."
          ) {
            approvedIds.push(id);
          } else {
            failedOffers.push({
              id,
              message:
                error instanceof Error
                  ? error.message
                  : "Não foi possível encaminhar esta oferta.",
            });
          }
        }
      }
      return { completedIds, approvedIds, failedOffers };
    },
    onSuccess: ({ completedIds, approvedIds, failedOffers }) => {
      setCompleted((ids) => [...new Set([...ids, ...completedIds])]);
      setApproved((ids) => [...new Set([...ids, ...approvedIds])]);
      setFailures(failedOffers);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ["candidates"] });
      qc.invalidateQueries({ queryKey: ["publication-queue"] });
    },
  });
  return (
    <section className="rounded-xl border border-[var(--line)] p-4 space-y-4">
      <label className="block">
        <span className="label">Destino das ofertas</span>
        <select
          disabled={route.isPending}
          value={mode}
          onChange={(e) => {
            setMode(e.target.value);
            route.reset();
          }}
        >
          {!publicationOnly && <option value="review">Enviar para fila de revisão</option>}
          <option value="queue">Adicionar à fila de automação</option>
          <option value="direct">Postar diretamente nos grupos</option>
        </select>
      </label>
      {mode !== "review" && (
        <DestinationPicker
          destinations={groups.data ?? []}
          selected={destinations}
          onChange={setDestinations}
        />
      )}
      <p className="muted text-sm">
        {mode === "review"
          ? "Confira e edite as ofertas na tela Automação antes de montar a fila de publicação."
          : mode === "queue"
            ? "Os anúncios entram na fila compartilhada com as outras lojas e seguem os horários e limites da automação."
            : "As ofertas selecionadas serão aprovadas e enviadas agora para os grupos escolhidos."}
      </p>
      <div className="flex flex-wrap gap-3">
        <button
          type="button"
          className="btn"
          disabled={
            disabled ||
            route.isPending ||
            !pending.length ||
            (mode !== "review" && !destinations.length)
          }
          onClick={() => route.mutate()}
        >
          {route.isPending
            ? "Processando..."
            : mode === "review"
              ? `Enviar ${pending.length} para revisão`
              : mode === "queue"
                ? `Adicionar ${pending.length} à fila`
                : `Enviar ${pending.length} agora`}
        </button>
        <Link href="/automation" className="btn-secondary">
          Abrir Automação
        </Link>
      </div>
      {(route.error || groups.error) && (
        <p className="status-warn" role="alert">
          {route.error?.message || groups.error?.message}
        </p>
      )}
      {!!approvedForSelection.length && (
        <p className="status-warn text-sm" role="status">
          Já aprovada(s) para publicação:{" "}
          {approvedForSelection.map((id) => offerNames[id] || id).join(", ")}. Não foram
          reenviadas para revisão.
        </p>
      )}
      {!!failuresForSelection.length && (
        <div className="status-warn text-sm" role="alert">
          <p>Não foi possível encaminhar estas ofertas:</p>
          <ul className="list-disc pl-5">
            {failuresForSelection.map(({ id, message }) => (
              <li key={id}>
                {offerNames[id] || id}: {message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {!!completedForSelection.length && (
        <p className="status-ok text-sm" role="status">
          {completedForSelection.length} oferta(s) encaminhada(s). Confira o resultado e
          possíveis falhas na Automação.
        </p>
      )}
    </section>
  );
}
