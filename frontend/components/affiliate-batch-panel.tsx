"use client";
import {useState} from "react";
import {useMutation, useQuery} from "@tanstack/react-query";
import {Check, Copy} from "lucide-react";
import {api, ApiError} from "@/lib/api";
import {OfferRouting} from "@/components/offer-routing";
import {CsvExport} from "@/components/aliexpress-csv-export";
type Snapshot = {
  affiliate_error?: string | null;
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
export type Selection = {
  import_errors?: {product_url: string; title: string; error: string}[];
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
      <div className="mt-4"><OfferRouting offerIds={item.offer_id ? [item.offer_id] : []} offerNames={item.offer_id ? {[item.offer_id]: item.snapshot.title} : {}} disabled={message !== savedMessage || action.isPending}/></div>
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

export function BatchPanel({
  batch,
  items,
  onChanged,
  marketplace = "mercado-livre",
}: {
  marketplace?: "mercado-livre" | "aliexpress";
  batch: Batch;
  items: Item[];
  onChanged: (value: Selection) => void;
}) {
  const [links, setLinks] = useState("");
  const [confirmedOrder, setConfirmedOrder] = useState(false);
  const [fileError, setFileError] = useState("");
  const ali = marketplace === "aliexpress";
  const [copied, setCopied] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [conflicts, setConflicts] = useState<string[]>([]);
  const copy = useMutation({
    mutationFn: async () => {
      await navigator.clipboard.writeText(batch.urls);
      setCopied(true);
      await api(`/${marketplace}/batches/${batch.id}/copied`, {
        method: "POST",
      });
    },
  });
  const process = useMutation({
    mutationFn: () =>
      api<Selection>(`/${marketplace}/batches/${batch.id}/links`, {
        method: "POST",
        body: JSON.stringify({
          text: links,
          ...(ali ? {confirmed_order: confirmedOrder} : {}),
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
            ? `${items.filter(item => item.offer_id).length}/${items.length} ofertas geradas`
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
            {ali ? "Exporte o CSV, envie em Gerar Links (Batch) no portal AliExpress e importe o retorno com a URL original e o link de rastreamento. A associação é feita pelo produto, mesmo se as linhas mudarem de ordem." : "Cole essas URLs no gerador oficial do Mercado Livre. Retorne os links gerados na mesma ordem, com um link por linha. A quantidade correta não detecta uma ordem trocada."}
          </p>
          {ali && <>
            <CsvExport urls={batch.urls.split("\n")} name={`aliexpress-lote-${batch.number}`} />
            <a className="btn-secondary mt-3" href="https://portals.aliexpress.com/" target="_blank" rel="noreferrer">Abrir portal de afiliados</a>
            <label className="mt-4 block"><span className="label">Importar CSV de retorno</span>
              <input type="file" accept=".csv,text/csv" disabled={process.isPending} onChange={async e => {
                const file = e.target.files?.[0];
                if (!file) return;
                setFileError(""); setLinks(""); setConfirmedOrder(false); setConflicts([]); setConfirmed(false); process.reset();
                try {
                  if (file.size > 1_000_000) throw new Error("O CSV deve ter no máximo 1 MB.");
                  setLinks(await file.text());
                } catch (error) { setFileError(error instanceof Error ? error.message : "Não foi possível ler o arquivo."); }
                e.target.value = "";
              }}/>
            </label>
            {fileError && <p role="alert" className="status-warn">{fileError}</p>}
          </>}
          <label className="mt-4 block">
            <span className="label">{ali ? "Conteúdo do CSV: URL original e link de rastreamento" : "Cole aqui os links afiliados"}</span>
            <textarea
              rows={6}
              value={links}
              onChange={(e) => {
                setLinks(e.target.value);
                setConfirmedOrder(false);
                setConflicts([]);
                setConfirmed(false);
                process.reset();
              }}
              placeholder={ali ? "Product ID,Promotion Link" : "https://meli.la/..."}
            />
          </label>
          <p className="muted mt-2 text-sm">
            {ali ? "O arquivo ser? validado antes de criar as ofertas." : `${received} de ${items.length} linhas recebidas`}
          </p>
          {ali && <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4" checked={confirmedOrder} onChange={e => setConfirmedOrder(e.target.checked)}/>
            Meu retorno contém somente links de rastreamento: conferi que estão na mesma ordem do lote e que nenhum produto falhou no portal.
          </label>}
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
              (!ali && received !== items.length) || !links.trim() ||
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
            {items.filter(item => item.offer_id).length} ofertas prontas. Nenhuma publicação foi disparada ao processar este
            lote.
          </p>
          <OfferRouting
            offerIds={items.flatMap(item => item.offer_id ? [item.offer_id] : [])}
            offerNames={Object.fromEntries(
              items.filter(item => item.offer_id).map(item => [item.offer_id!, item.snapshot.title]),
            )}
          />
          {items.map((item) => item.offer_id ? (
            <ReadyOffer key={item.id} item={item} />
          ) : (
            <div key={item.id} className="status-warn rounded-xl border p-3 text-sm">
              <a href={item.snapshot.product_url} target="_blank" rel="noreferrer" className="underline">{item.sequence}. {item.snapshot.title}</a>
              <p>{item.snapshot.affiliate_error || "Nenhum link afiliado válido recebido."}</p>
              <p>Bloqueado: não segue para revisão ou fila de publicação.</p>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
