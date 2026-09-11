"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Copy,
  ExternalLink,
  Trash2,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { PurpleSelect } from "@/components/purple-select";
import { OfferRouting } from "@/components/offer-routing";

type Snapshot = {
  title: string;
  external_id: string;
  product_url: string;
  image_url: string;
  price: string;
  original_price: string | null;
  discount_percentage: number | null;
  collected_at: string | null;
};
type Item = {
  id: string;
  candidate_id: string;
  sequence: number;
  snapshot: Snapshot;
  batch_id: string | null;
  affiliate_url: string | null;
  offer_id: string | null;
  message: string | null;
};
type Batch = { id: string; number: number; status: string; urls: string };
type Selection = {
  id: string;
  name: string;
  status: string;
  version: number;
  max_links_per_batch: number;
  max_selection_items: number;
  items: Item[];
  batches: Batch[];
};
type SelectionSummary = Pick<Selection, "id" | "name" | "status">;
type Destination = {
  id: string;
  bot_id: string;
  name: string;
  bot_can_post: boolean;
};
const money = (value: string) =>
  Number(value).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const stateName: Record<string, string> = {
  draft: "Em seleção",
  batched: "Aguardando links",
  completed: "Concluído",
  ready_to_copy: "Pronto para copiar",
  waiting_affiliate_links: "Aguardando links afiliados",
};

function ErrorMessage({ error }: { error: Error | null }) {
  return error ? (
    <p
      role="alert"
      className="my-3 rounded-xl border border-rose-400/30 p-3 text-sm text-rose-400"
    >
      {error.message}
    </p>
  ) : null;
}

function ReadyOffer({ item }: { item: Item }) {
  const [message, setMessage] = useState(item.message ?? "");
  const [savedMessage, setSavedMessage] = useState(item.message ?? "");
  const [destination, setDestination] = useState("");
  const [copied, setCopied] = useState(false);
  const destinations = useQuery({
    queryKey: ["destinations"],
    queryFn: () => api<Destination[]>("/telegram-destinations"),
  });
  const action = useMutation({
    mutationFn: async (mode: "save" | "copy" | "send") => {
      if (mode === "copy") {
        await navigator.clipboard.writeText(message);
        setCopied(true);
        return null;
      }
      await api(`/offers/${item.offer_id}`, {
        method: "PATCH",
        body: JSON.stringify({ edited_text: message }),
      });
      if (mode === "send") {
        const target = destinations.data?.find((row) => row.id === destination);
        if (!target) throw new Error("Selecione um canal válido.");
        const result = await api<{
          status: string;
          error_message: string | null;
        }>("/publications/send", {
          method: "POST",
          body: JSON.stringify({
            offer_id: item.offer_id,
            bot_id: target.bot_id,
            destination_id: target.id,
          }),
        });
        if (result.status !== "sent")
          throw new Error(result.error_message ?? "Não foi possível publicar.");
        return "Publicado no Telegram.";
      }
      setSavedMessage(message);
      return "Mensagem salva.";
    },
  });
  return (
    <details className="rounded-xl border border-violet-400/20 p-4">
      <summary className="cursor-pointer font-semibold">
        {item.sequence}. {item.snapshot.title}
      </summary>
      <label className="mt-3 block">
        <span className="label">Mensagem pronta</span>
        <textarea
          rows={9}
          value={message}
          maxLength={1024}
          onChange={(e) => {
            setMessage(e.target.value);
            setCopied(false);
          }}
        />
      </label>
      <div className="mt-3 flex flex-wrap gap-2">
        <button
          className="btn-secondary"
          disabled={action.isPending}
          onClick={() => action.mutate("copy")}
        >
          {copied ? <Check size={16} /> : <Copy size={16} />}Copiar mensagem
        </button>
        <button
          className="btn-secondary"
          disabled={!message.trim() || action.isPending}
          onClick={() => action.mutate("save")}
        >
          Salvar edição
        </button>
      </div>
      <div className="mt-4"><OfferRouting offerIds={item.offer_id ? [item.offer_id] : []} disabled={message !== savedMessage || action.isPending}/></div>
      <ErrorMessage error={action.error} />
      <ErrorMessage error={destinations.error} />
      {action.data && (
        <p className="status-ok mt-2 text-sm" role="status">
          {action.data}
        </p>
      )}
    </details>
  );
}

function BatchPanel({
  batch,
  items,
  onChanged,
}: {
  batch: Batch;
  items: Item[];
  onChanged: (value: Selection) => void;
}) {
  const [links, setLinks] = useState("");
  const [copied, setCopied] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [conflicts, setConflicts] = useState<string[]>([]);
  const copy = useMutation({
    mutationFn: async () => {
      await navigator.clipboard.writeText(batch.urls);
      setCopied(true);
      await api(`/mercado-livre/batches/${batch.id}/copied`, {
        method: "POST",
      });
    },
  });
  const process = useMutation({
    mutationFn: () =>
      api<Selection>(`/mercado-livre/batches/${batch.id}/links`, {
        method: "POST",
        body: JSON.stringify({
          text: links,
          overwrite_candidate_ids: confirmed ? conflicts : [],
        }),
      }),
    onSuccess: onChanged,
    onError: (error) => {
      if (error instanceof ApiError) {
        const detail = error.details as
          { code?: string; candidate_ids?: string[] } | undefined;
        if (detail?.code === "AFFILIATE_LINK_CONFLICT") {
          setConflicts(detail.candidate_ids ?? []);
          setConfirmed(false);
        }
      }
    },
  });
  const completed = batch.status === "completed";
  const received = links.trim() ? links.trim().split(/\r?\n/).length : 0;
  return (
    <section className="card mt-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-lg font-bold">
          Lote {batch.number} · {items.length} produtos
        </h3>
        <span className={completed ? "status-ok text-sm" : "muted text-sm"}>
          {completed
            ? `${items.length}/${items.length} links associados`
            : copied
              ? "Aguardando links afiliados"
              : stateName[batch.status]}
        </span>
      </div>
      <label className="mt-4 block">
        <span className="label">URLs originais na ordem do lote</span>
        <textarea
          readOnly
          rows={Math.min(6, items.length + 1)}
          value={batch.urls}
          className="text-sm"
          onFocus={(e) => e.target.select()}
        />
      </label>
      <button
        className="btn-secondary mt-3"
        disabled={copy.isPending}
        onClick={() => copy.mutate()}
      >
        {copied ? <Check size={16} /> : <Copy size={16} />}Copiar URLs
      </button>
      <ErrorMessage error={copy.error} />
      {!completed ? (
        <>
          <p className="muted mt-4 text-sm">
            Cole essas URLs no gerador oficial do Mercado Livre. Retorne os
            links gerados na mesma ordem, com um link por linha. A quantidade
            correta não detecta uma ordem trocada.
          </p>
          <label className="mt-4 block">
            <span className="label">Cole aqui os links afiliados</span>
            <textarea
              rows={6}
              value={links}
              onChange={(e) => {
                setLinks(e.target.value);
                setConflicts([]);
                setConfirmed(false);
                process.reset();
              }}
              placeholder="https://meli.la/..."
            />
          </label>
          <p className="muted mt-2 text-sm">
            {received} de {items.length} linhas recebidas
          </p>
          {!!conflicts.length && (
            <div className="mt-3 rounded-xl border border-amber-500/40 p-3">
              <p className="text-sm">Já existe outro link afiliado para:</p>
              <ul className="my-2 list-inside list-disc text-sm">
                {items
                  .filter((item) => conflicts.includes(item.candidate_id))
                  .map((item) => (
                    <li key={item.id}>{item.snapshot.title}</li>
                  ))}
              </ul>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                Confirmo substituir os links desses produtos. As ofertas
                anteriores serão preservadas.
              </label>
            </div>
          )}
          <button
            className="btn mt-4"
            disabled={
              process.isPending ||
              received !== items.length ||
              (!!conflicts.length && !confirmed)
            }
            onClick={() => process.mutate()}
          >
            {process.isPending
              ? "Processando lote..."
              : "Processar links e preparar ofertas"}
          </button>
          <ErrorMessage error={process.error} />
        </>
      ) : (
        <div className="mt-5 grid gap-3">
          <p className="status-ok text-sm">
            Ofertas prontas. Nenhuma publicação foi disparada ao processar este
            lote.
          </p>
          <OfferRouting offerIds={items.flatMap(item => item.offer_id ? [item.offer_id] : [])}/>
          {items.map((item) => (
            <ReadyOffer key={item.id} item={item} />
          ))}
        </div>
      )}
    </section>
  );
}

export default function MercadoLivrePage() {
  const qc = useQueryClient();
  const [selectionId, setSelectionId] = useState("");
  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get(
      "selection_id",
    );
    if (requested && /^[0-9a-f-]{36}$/i.test(requested))
      setSelectionId(requested);
  }, []);
  const list = useQuery({
    queryKey: ["ml-selections"],
    queryFn: () => api<SelectionSummary[]>("/mercado-livre/selections"),
  });
  useEffect(() => {
    if (!selectionId && list.data?.length) setSelectionId(list.data[0].id);
  }, [list.data, selectionId]);
  const selection = useQuery({
    queryKey: ["ml-selection", selectionId],
    queryFn: () => api<Selection>(`/mercado-livre/selections/${selectionId}`),
    enabled: !!selectionId,
  });
  const update = (value: Selection) => {
    qc.setQueryData(["ml-selection", value.id], value);
    setSelectionId(value.id);
    qc.invalidateQueries({ queryKey: ["ml-selections"] });
  };
  const save = useMutation({
    mutationFn: (ids: string[]) =>
      api<Selection>(`/mercado-livre/selections/${selectionId}/items`, {
        method: "PUT",
        body: JSON.stringify({
          version: selection.data?.version,
          candidate_ids: ids,
        }),
      }),
    onSuccess: update,
    onError: () =>
      qc.invalidateQueries({ queryKey: ["ml-selection", selectionId] }),
  });
  const freeze = useMutation({
    mutationFn: () =>
      api<Selection>(`/mercado-livre/selections/${selectionId}/batches`, {
        method: "POST",
        body: JSON.stringify({ version: selection.data?.version }),
      }),
    onSuccess: update,
  });
  const selected = selection.data?.items ?? [];
  const editable = selection.data?.status === "draft";
  const busy = save.isPending || freeze.isPending || selection.isFetching;
  const reorder = (index: number, direction: number) => {
    const ids = selected.map((item) => item.candidate_id);
    [ids[index], ids[index + direction]] = [ids[index + direction], ids[index]];
    save.mutate(ids);
  };
  return (
    <>
      <div className="mb-6">
        <p className="eyebrow">Curadoria de ofertas</p>
        <h1 className="mt-2 text-3xl font-bold">Minerador Mercado Livre</h1>
        <p className="muted mt-3">
          Capture produtos pela extensão, organize sua seleção e prepare ofertas com os links
          gerados manualmente no Mercado Livre.
        </p>
      </div>
      <section className="card mb-5 flex flex-wrap items-center justify-between gap-3">
        <div className="w-full rounded-xl border border-violet-400/20 p-4">
          <h2 className="font-bold">Capture produtos com a extensão</h2>
          <p className="muted my-2 text-sm">
            Salve até 30 produtos da página aberta no Mercado Livre e revise os
            dados aqui, sem depender da API.
          </p>
          <div className="action-links mt-4">
            <Link href="/mercado-livre/capturas" className="btn-secondary">
              <ExternalLink size={17} /> Lotes da extensão
            </Link>
            <Link href="/mercado-livre/links" className="btn">
              <Copy size={17} /> Criar mensagens com meus links
            </Link>
          </div>
        </div>
      </section>
      <section className="card mb-5">
        <h2 className="mb-4 text-lg font-bold">
          Seleções dos lotes capturados
        </h2>
        <div className="grid gap-3 md:grid-cols-2">
          <PurpleSelect
            ariaLabel="Seleção salva"
            value={selectionId}
            onChange={(value) => {
              setSelectionId(value);
              save.reset();
              freeze.reset();
            }}
            options={[
              { value: "", label: "Seleções salvas" },
              ...(list.data ?? []).map((row) => ({
                value: row.id,
                label: `${row.name} · ${stateName[row.status]}`,
              })),
            ]}
          />

        </div>
        <ErrorMessage error={list.error} />
        <ErrorMessage error={selection.error} />
      </section>
      {selection.data && (
        <section className="card mt-5">
          <h2 className="text-lg font-bold">
            Ordem da seleção · {selected.length} produtos
          </h2>
          <p className="muted my-3 text-sm">
            {editable
              ? `A ordem abaixo será usada nos lotes de até ${selection.data.max_links_per_batch} URLs. Alterações são salvas automaticamente.`
              : "A composição e a ordem foram congeladas ao gerar os lotes."}
          </p>
          <ol className="grid gap-2">
            {selected.map((item, index) => (
              <li
                key={item.id}
                className="flex items-center gap-2 rounded-xl border border-violet-400/15 p-3"
              >
                <span className="font-bold text-violet-400">{index + 1}.</span>
                <span className="min-w-0 flex-1 break-words text-sm">
                  {item.snapshot.title}
                </span>
                {editable && (
                  <div className="flex shrink-0 gap-1">
                    <button
                      className="btn-secondary p-2"
                      aria-label={`Subir ${item.snapshot.title}`}
                      disabled={busy || index === 0}
                      onClick={() => reorder(index, -1)}
                    >
                      <ArrowUp size={16} />
                    </button>
                    <button
                      className="btn-secondary p-2"
                      aria-label={`Descer ${item.snapshot.title}`}
                      disabled={busy || index === selected.length - 1}
                      onClick={() => reorder(index, 1)}
                    >
                      <ArrowDown size={16} />
                    </button>
                    <button
                      className="btn-danger p-2"
                      aria-label={`Remover ${item.snapshot.title}`}
                      disabled={busy}
                      onClick={() =>
                        save.mutate(
                          selected
                            .filter((row) => row.id !== item.id)
                            .map((row) => row.candidate_id),
                        )
                      }
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ol>
          <ErrorMessage error={save.error} />
          {editable && (
            <button
              className="btn mt-4"
              disabled={busy || !selected.length}
              onClick={() => freeze.mutate()}
            >
              {freeze.isPending ? "Gerando..." : "Gerar lotes"}
            </button>
          )}
          <ErrorMessage error={freeze.error} />
        </section>
      )}
      {selection.data?.batches.map((batch) => (
        <BatchPanel
          key={batch.id}
          batch={batch}
          items={selected.filter((item) => item.batch_id === batch.id)}
          onChanged={update}
        />
      ))}
    </>
  );
}
