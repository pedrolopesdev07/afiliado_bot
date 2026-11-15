"use client";

import Link from "next/link";
import { OfferRouting } from "@/components/offer-routing";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, ExternalLink, Link2, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import {
  DestinationOption,
} from "@/components/destination-picker";
import { PurpleSelect } from "@/components/purple-select";

type Settings = {
  enabled: boolean;
  minimum_interval_minutes: number;
  maximum_interval_minutes: number;
  hourly_limit: number;
  run_all_day: boolean;
  allowed_start_minute: number;
  allowed_end_minute: number;
};
type Queue = {
  id: string;
  destination_id: string;
  status: string;
  error: string | null;
  available_at: string;
};
type Item = {
  id: string;
  url: string;
  error: string | null;
  offer_id: string | null;
  title: string | null;
  image_url: string | null;
  price: string | null;
  message: string;
  queue: Queue[];
};
type Batch = { id: string; name: string; settings: Settings; items: Item[] };
const statusNames: Record<string, string> = {
  pending: "Na fila",
  processing: "Enviando",
  completed: "Concluído",
  failed: "Falhou",
  cancelled: "Cancelado",
};
export default function AffiliateLinks() {
  const qc = useQueryClient();
  const [batchId, setBatchId] = useState("");
  const [name, setName] = useState("");
  const [links, setLinks] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [progress, setProgress] = useState("");
  const [notice, setNotice] = useState("");
  const [copied, setCopied] = useState("");
  const requestId = useRef("");
  const initialized = useRef("");
  const list = useQuery({
    queryKey: ["link-batches"],
    queryFn: () => api<{ id: string; name: string }[]>("/link-imports"),
  });
  const batch = useQuery({
    queryKey: ["link-batch", batchId],
    queryFn: () => api<Batch>(`/link-imports/${batchId}`),
    enabled: !!batchId,
    refetchInterval: 5000,
  });
  const dests = useQuery({
    queryKey: ["destinations"],
    queryFn: () => api<DestinationOption[]>("/telegram-destinations"),
  });
  useEffect(() => {
    const requested = new URLSearchParams(window.location.search).get(
      "batch_id",
    );
    if (requested && /^[0-9a-f-]{36}$/i.test(requested)) setBatchId(requested);
  }, []);
  useEffect(() => {
    if (batch.data && initialized.current !== batch.data.id) {
      initialized.current = batch.data.id;
      setSelected([]);
      setDrafts({});
    }
  }, [batch.data]);
  function update(value: Batch) {
    qc.setQueryData(["link-batch", value.id], value);
    setBatchId(value.id);
    window.history.replaceState(null, "", `?batch_id=${value.id}`);
    qc.invalidateQueries({ queryKey: ["link-batches"] });
  }
  async function importRemaining(value: Batch) {
    const pending = value.items.filter((item) => !item.offer_id);
    for (let i = 0; i < pending.length; i++) {
      setProgress(`Gerando mensagem ${i + 1} de ${pending.length}…`);
      const result = await api<Batch>(
        `/link-imports/${value.id}/items/${pending[i].id}/import`,
        { method: "POST" },
      );
      update(result);
    }
    setProgress("");
  }
  const create = useMutation({
    mutationFn: async () => {
      requestId.current ||= crypto.randomUUID();
      const value = await api<Batch>("/link-imports", {
        method: "POST",
        body: JSON.stringify({
          id: requestId.current,
          name: name.trim() || `Links ${new Date().toLocaleString("pt-BR")}`,
          text: links,
        }),
      });
      update(value);
      requestId.current = "";
      setLinks("");
      setName("");
      setNotice("");
      await importRemaining(value);
    },
    onSettled: () => setProgress(""),
  });
  const retry = useMutation({
    mutationFn: () => importRemaining(batch.data!),
    onSettled: () => setProgress(""),
  });
  const save = useMutation({
    mutationFn: (item: Item) =>
      api<Batch>(`/link-imports/${batchId}/items/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ text: drafts[item.id] ?? item.message }),
      }),
    onSuccess: (value, item) => {
      update(value);
      setDrafts((current) => {
        const next = { ...current };
        delete next[item.id];
        return next;
      });
    },
  });
  const cancel = useMutation({
    mutationFn: (id: string) =>
      api<Batch>(`/link-imports/${batchId}/items/${id}/cancel`, {
        method: "POST",
      }),
    onSuccess: update,
  });
  const busy =
    create.isPending ||
    retry.isPending ||
    save.isPending ||


    cancel.isPending;
  const items = batch.data?.items ?? [];
  const ready = items.filter((item) => item.offer_id);
  const queued = items
    .flatMap((item) => item.queue)
    .filter((row) => row.status === "pending").length;
  const errors = [
    list.error,
    batch.error,
    dests.error,
    create.error,
    retry.error,
    save.error,


    cancel.error,
  ].filter(Boolean);
  const unsaved = Object.keys(drafts).length > 0;


  return (
    <>
      <div className="mb-7 flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="eyebrow">Mercado Livre · Links de afiliado</p>
          <h1 className="mt-2 text-3xl font-black">
            Links viram mensagens. Você escolhe quando publicar.
          </h1>
          <p className="muted mt-3 max-w-3xl">
            Cole os links já gerados no Mercado Livre, revise as mensagens e
            organize o envio para seus canais.
          </p>
        </div>
        <Link className="btn-secondary w-full sm:w-auto sm:shrink-0" href="/mercado-livre/capturas">
          <ExternalLink size={17} /> Abrir extensão e capturas
        </Link>
      </div>
      <section className="card mb-6">
        <h2 className="mb-4 flex items-center gap-2 text-lg font-bold">
          <Link2 size={20} /> Novo lote de links
        </h2>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            create.mutate();
          }}
        >
          <label>
            <span className="label">Nome do lote</span>
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={150}
              placeholder="Ex.: Ofertas de hoje"
              disabled={busy}
            />
          </label>
          <label>
            <span className="label">
              Links de afiliado — um por linha, até 50
            </span>
            <textarea
              rows={6}
              required
              value={links}
              disabled={busy}
              maxLength={103000}
              onChange={(event) => {
                setLinks(event.target.value);
                requestId.current = "";
              }}
              placeholder={"https://meli.la/…\nhttps://mercadolivre.com/sec/…"}
            />
          </label>
          <p className="muted text-xs">
            O link colado será mantido na mensagem. Links repetidos no lote são
            ignorados. Se uma página não fornecer os dados, os outros links
            continuam sendo processados.
          </p>
          <button
            className="btn justify-self-start"
            disabled={busy || unsaved || !links.trim()}
          >
            <Sparkles size={17} />
            {create.isPending
              ? "Gerando mensagens…"
              : "Gerar mensagens do lote"}
          </button>
        </form>
      </section>
      <section className="card mb-6">
        <label>
          <span className="label">Continuar um lote salvo</span>
          <PurpleSelect
            ariaLabel="Lote salvo"
            disabled={busy || unsaved}
            value={batchId}
            onChange={(value) => {
              if (!busy && !unsaved) {
                setBatchId(value);
                setNotice("");
              }
            }}
            options={[
              { value: "", label: "Selecione um lote" },
              ...(list.data ?? []).map((row) => ({
                value: row.id,
                label: row.name,
              })),
            ]}
          />
        </label>
        {progress && (
          <p className="status-ok mt-3" role="status">
            {progress} Você pode retomar os links restantes se interromper o
            processo.
          </p>
        )}
      </section>
      {errors.map((error, i) => (
        <p
          key={i}
          role="alert"
          className="mb-3 rounded-xl border border-rose-400/30 p-3 text-rose-500"
        >
          {error?.message}
        </p>
      ))}
      {notice && (
        <p role="status" className="status-ok mb-4">
          {notice}
        </p>
      )}
      {batch.data && (
        <>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-2xl font-bold">{batch.data.name}</h2>
              <p className="muted mt-1">
                {ready.length}/{items.length} mensagens geradas · {queued}{" "}
                envios pendentes ·{" "}
                {batch.data.settings.enabled
                  ? "Automático ativo"
                  : "Automático pausado"}
              </p>
            </div>
            {items.some((item) => !item.offer_id) && (
              <button
                className="btn-secondary"
                disabled={busy}
                onClick={() => retry.mutate()}
              >
                Retomar / tentar links pendentes
              </button>
            )}
          </div>
          <section className="card mb-6 grid gap-5">
            <div className="flex flex-wrap gap-3">
              <button
                className="btn-secondary"
                disabled={busy || !ready.length}
                onClick={() =>
                  setSelected(
                    selected.length === ready.length
                      ? []
                      : ready.map((item) => item.id),
                  )
                }
              >
                {selected.length === ready.length && ready.length
                  ? "Limpar seleção"
                  : "Selecionar todas as mensagens"}
              </button>
            </div><OfferRouting
              key={batchId}
              offerIds={items.filter(item => selected.includes(item.id) && item.offer_id).map(item => item.offer_id!)}
              offerNames={Object.fromEntries(
                items
                  .filter(item => selected.includes(item.id) && item.offer_id)
                  .map(item => [item.offer_id!, item.title || item.url]),
              )}
              disabled={busy || unsaved}
            />
            {unsaved && (
              <p className="status-warn text-sm">
                Salve ou descarte suas edições antes de publicar ou trocar de
                lote.
              </p>
            )}
          </section>
<div className="card mb-6"><Link href="/automation" className="btn-secondary">Gerenciar fila e horários na Automação</Link></div>
          <div className="grid gap-5">
            {items.map((item) => {
              const text = drafts[item.id] ?? item.message;
              const locked =
                item.queue.some((row) =>
                  ["completed", "processing"].includes(row.status),
                ) ||
                (batch.data!.settings.enabled &&
                  item.queue.some((row) => row.status === "pending"));
              return (
                <article
                  key={item.id}
                  className="card grid gap-5 lg:grid-cols-[220px_1fr]"
                >
                  <div>
                    {item.image_url && (
                      <img
                        className="mb-3 aspect-square w-full rounded-xl bg-white object-contain"
                        src={item.image_url}
                        alt={item.title ?? "Produto"}
                      />
                    )}
                    <h3 className="font-bold">
                      {item.title ?? "Link aguardando importação"}
                    </h3>
                    {item.price && (
                      <p className="mt-2 text-xl font-black">
                        {Number(item.price).toLocaleString("pt-BR", {
                          style: "currency",
                          currency: "BRL",
                        })}
                      </p>
                    )}
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noreferrer"
                      className="mt-3 block break-all text-xs text-violet-400"
                    >
                      {item.url}
                    </a>
                  </div>
                  <div className="grid content-start gap-3">
                    {item.error && (
                      <p role="alert" className="text-sm text-rose-500">
                        {item.error} Você pode tentar novamente ou usar a
                        captura pela extensão.
                      </p>
                    )}
                    {item.offer_id && (
                      <>
                        <label className="flex items-center gap-2 font-semibold">
                          <input
                            type="checkbox"
                            className="!w-auto"
                            checked={selected.includes(item.id)}
                            disabled={busy}
                            onChange={(event) =>
                              setSelected((current) =>
                                event.target.checked
                                  ? [...current, item.id]
                                  : current.filter((id) => id !== item.id),
                              )
                            }
                          />
                          Selecionar para envio
                        </label>
                        <label>
                          <span className="label">
                            Mensagem pronta · {text.length}/1024
                          </span>
                          <textarea
                            rows={10}
                            maxLength={1024}
                            value={text}
                            disabled={locked || busy}
                            onChange={(event) =>
                              setDrafts((current) => ({
                                ...current,
                                [item.id]: event.target.value,
                              }))
                            }
                          />
                        </label>
                        <div className="flex flex-wrap gap-2">
                          <button
                            className="btn-secondary"
                            disabled={
                              busy ||
                              locked ||
                              drafts[item.id] === undefined ||
                              !text.trim()
                            }
                            onClick={() => save.mutate(item)}
                          >
                            Salvar edição
                          </button>
                          {drafts[item.id] !== undefined && (
                            <button
                              className="btn-secondary"
                              disabled={busy}
                              onClick={() =>
                                setDrafts((current) => {
                                  const next = { ...current };
                                  delete next[item.id];
                                  return next;
                                })
                              }
                            >
                              Descartar edição
                            </button>
                          )}
                          <button
                            className="btn-secondary"
                            onClick={async () => {
                              try {
                                await navigator.clipboard.writeText(text);
                                setCopied(item.id);
                              } catch {
                                setNotice(
                                  "Não foi possível copiar. Selecione o texto da mensagem e copie manualmente.",
                                );
                              }
                            }}
                          >
                            {copied === item.id ? (
                              <Check size={16} />
                            ) : (
                              <Copy size={16} />
                            )}
                            Copiar
                          </button>
                          {item.queue.some((row) =>
                            ["pending", "failed"].includes(row.status),
                          ) && (
                            <button
                              className="btn-danger"
                              disabled={busy}
                              onClick={() => cancel.mutate(item.id)}
                            >
                              Retirar da fila
                            </button>
                          )}
                        </div>
                      </>
                    )}
                    {item.queue.map((row) => (
                      <p key={row.id} className="muted text-sm">
                        {dests.data?.find(
                          (dest) => dest.id === row.destination_id,
                        )?.name ?? "Destino"}
                        : <b>{statusNames[row.status] ?? row.status}</b>
                        {row.error && ` · ${row.error}`}
                      </p>
                    ))}
                  </div>
                </article>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}
