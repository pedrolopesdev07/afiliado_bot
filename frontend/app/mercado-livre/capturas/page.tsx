"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Copy, Download, ExternalLink, Trash2 } from "lucide-react";
import { z } from "zod";
import { api, ApiError } from "@/lib/api";

const pendingKey = "ofertabot-ml-pending-capture";
const productSchema = z
  .object({
    title: z.string().min(1).max(500),
    product_url: z.string().url().max(2048),
    image_url: z.string().max(2048).default(""),
    price: z
      .union([z.string().max(30), z.number().finite(), z.null()])
      .default(null),
  })
  .strict();
const transferSchema = z
  .object({
    capture_key: z.string().uuid(),
    name: z.string().min(1).max(150),
    source_url: z.string().url().max(2048),
    items: z.array(productSchema).min(1).max(30),
  })
  .strict();
type Product = {
  title: string;
  product_url: string;
  image_url: string;
  price: string | null;
};
type Capture = {
  id?: string;
  capture_key?: string;
  name: string;
  source_url: string;
  items: Product[];
  version: number;
  selection_id: string | null;
};
type Summary = {
  id: string;
  name: string;
  count: number;
  selection_id: string | null;
};

// The fragment is untrusted clipboard-like input. Validate before rendering links;
// saving requires a click in the authenticated app and backend validation as well.
function safeProductUrl(value: string) {
  try {
    const url = new URL(value);
    return (
      url.protocol === "https:" &&
      !url.username &&
      !url.password &&
      (url.hostname === "mercadolivre.com.br" ||
        url.hostname.endsWith(".mercadolivre.com.br"))
    );
  } catch {
    return false;
  }
}

export default function CapturesPage() {
  const qc = useQueryClient();
  const [capture, setCapture] = useState<Capture | null>(null);
  const [captureId, setCaptureId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [dirty, setDirty] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const list = useQuery({
    queryKey: ["ml-captures"],
    queryFn: () => api<Summary[]>("/mercado-livre/captures"),
  });
  const saved = useQuery({
    queryKey: ["ml-capture", captureId],
    enabled: !!captureId,
    queryFn: () => api<Capture>(`/mercado-livre/captures/${captureId}`),
  });
  useEffect(() => {
    try {
      const hash = window.location.hash.slice(1);
      const requestedId = new URLSearchParams(window.location.search).get("id");
      const raw = hash
        ? decodeURIComponent(hash)
        : requestedId
          ? null
          : sessionStorage.getItem(pendingKey);
      if (hash) window.history.replaceState(null, "", window.location.pathname);
      if (raw) {
        if (raw.length > 200_000)
          throw new Error("Captura muito grande. Selecione até 30 produtos.");
        const data = transferSchema.parse(JSON.parse(raw));
        if (
          !safeProductUrl(data.source_url) ||
          data.items.some((row) => !safeProductUrl(row.product_url))
        )
          throw new Error(
            "A captura contém links que não são do Mercado Livre.",
          );
        sessionStorage.setItem(pendingKey, JSON.stringify(data));
        setCapture({
          ...data,
          version: 1,
          selection_id: null,
          items: data.items.map((row) => ({
            ...row,
            price: row.price == null ? null : String(row.price),
          })),
        });
      } else if (
        requestedId &&
        z.string().uuid().safeParse(requestedId).success
      )
        setCaptureId(requestedId);
    } catch {
      setError(
        "Não foi possível ler a captura. Volte à extensão e abra o lote novamente.",
      );
    }
  }, []);
  useEffect(() => {
    if (saved.data && !dirty) {
      setCapture(saved.data);
      setDirty(false);
      setReviewed(false);
    }
  }, [saved.data, dirty]);
  function change(next: Capture) {
    setCapture(next);
    setDirty(true);
    setReviewed(false);
    setNotice("");
    if (!next.id)
      sessionStorage.setItem(
        pendingKey,
        JSON.stringify({
          capture_key: next.capture_key,
          name: next.name,
          source_url: next.source_url,
          items: next.items,
        }),
      );
  }
  const save = useMutation({
    mutationFn: async () => {
      if (!capture) throw new Error("Abra uma captura.");
      return api<Capture>(
        capture.id
          ? `/mercado-livre/captures/${capture.id}`
          : "/mercado-livre/captures",
        {
          method: capture.id ? "PUT" : "POST",
          body: JSON.stringify(
            capture.id
              ? {
                  name: capture.name,
                  items: capture.items,
                  version: capture.version,
                }
              : {
                  capture_key: capture.capture_key,
                  name: capture.name,
                  source_url: capture.source_url,
                  items: capture.items,
                },
          ),
        },
      );
    },
    onSuccess: (value) => {
      qc.setQueryData(["ml-capture", value.id], value);
      setCaptureId(value.id || "");
      setCapture(value);
      setDirty(false);
      setNotice("Lote salvo na sua conta.");
      sessionStorage.removeItem(pendingKey);
      window.history.replaceState(
        null,
        "",
        `/mercado-livre/capturas?id=${value.id}`,
      );
      qc.invalidateQueries({ queryKey: ["ml-captures"] });
    },
  });
  const prepare = useMutation({
    mutationFn: () =>
      api<{ selection_id: string }>(
        `/mercado-livre/captures/${capture?.id}/prepare`,
        {
          method: "POST",
          body: JSON.stringify({ version: capture?.version }),
        },
      ),
    onSuccess: (value) => {
      window.location.assign(
        `/mercado-livre?selection_id=${value.selection_id}`,
      );
    },
  });
  const clear = useMutation({
    mutationFn: async () => {
      if (capture?.id) await api(`/mercado-livre/captures/${capture.id}`, {
        method: "DELETE",
        body: JSON.stringify({version: capture.version}),
      });
    },
    onSuccess: () => {
      setCapture(null);
      setCaptureId("");
      setDirty(false);
      setReviewed(false);
      setError("");
      save.reset();
      prepare.reset();
      sessionStorage.removeItem(pendingKey);
      window.history.replaceState(null, "", "/mercado-livre/capturas");
      qc.removeQueries({queryKey: ["ml-capture", captureId]});
      qc.invalidateQueries({queryKey: ["ml-captures"]});
      setNotice("Lote limpo. Você já pode abrir uma nova captura.");
    },
  });
  const busy = save.isPending || prepare.isPending || clear.isPending;
  const locked = !!capture?.selection_id;
  const failed = clear.error || save.error || prepare.error || saved.error || list.error;
  const complete = capture?.items.every(
    (row) => row.title.trim() && Number(row.price) > 0,
  );
  return (
    <>
      <p className="eyebrow">Captura pelo navegador</p>
      <h1 className="mt-2 text-3xl font-bold">Lotes da extensão</h1>
      <p className="muted mt-3 mb-5">
        Salve os links da página aberta, confira os dados e prepare as ofertas.
        A conexão com a API do Mercado Livre não é necessária.
      </p>
      <div className="action-links mb-6">
        <a href="https://www.mercadolivre.com.br/" target="_blank" rel="noopener noreferrer" className="btn">
          <ExternalLink size={17} /> Abrir Mercado Livre
        </a>
        <Link href="/mercado-livre" className="btn-secondary">
          <ArrowLeft size={17} /> Voltar ao minerador
        </Link>
        <a
          href="/extensions/ofertabot-mercado-livre.zip?v=1.4.1"
          download
          className="btn-secondary"
        >
          <Download size={17} /> Baixar extensão para Chrome / Edge
        </a>
      </div>
      <details className="card mb-5 text-sm">
        <summary className="cursor-pointer font-semibold">
          Como instalar e capturar
        </summary>
        <ol className="mt-3 list-inside list-decimal space-y-2">
          <li>Baixe e extraia o ZIP da extensão.</li>
          <li>
            Abra chrome://extensions ou edge://extensions, ative o modo do
            desenvolvedor e escolha Carregar sem compactação. Selecione a pasta
            extraída que contém manifest.json.
          </li>
          <li>
            Na extensão, informe o endereço inicial deste sistema (o endereço do
            painel, não o da API).
          </li>
          <li>
            Abra uma busca no Mercado Livre, role para carregar os produtos e
            clique em Capturar página atual.
          </li>
          <li>
            Selecione até 30 produtos e clique em Abrir lote no sistema. Aqui,
            clique em Salvar lote.
          </li>
        </ol>
      </details>
      {error && (
        <p role="alert" className="status-warn mb-4">
          {error}
        </p>
      )}
      {failed && (
        <div role="alert" className="status-warn mb-4">
          {failed.message}
          {failed instanceof ApiError && failed.status === 401 && (
            <p>
              Abra o{" "}
              <Link className="underline" href="/login" target="_blank">
                login em outra aba
              </Link>
              , entre e tente novamente nesta página.
            </p>
          )}
        </div>
      )}
      {notice && (
        <p role="status" className="status-ok mb-4">
          {notice}
        </p>
      )}
      {capture && (
        <section className="card mb-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-bold">
              {capture.items.length} produtos ·{" "}
              {capture.id ? "Salvo" : "Ainda não salvo"}
            </h2>
            <div className="flex flex-wrap gap-2">
            <button
              className="btn-danger inline-flex items-center gap-2"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Limpar este lote e removê-lo das capturas salvas? Ofertas e envios já preparados serão preservados. Esta ação não pode ser desfeita.")) clear.mutate();
              }}
            ><Trash2 size={16}/>{clear.isPending ? "Limpando..." : "Limpar lote"}</button>
            <button
              className="btn-secondary"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(
                    capture.items.map((row) => row.product_url).join("\n"),
                  );
                  setNotice("Links copiados na ordem do lote.");
                } catch {
                  setError(
                    "Não foi possível copiar. Selecione e copie os links no campo abaixo.",
                  );
                }
              }}
            >
              <Copy size={16} />
              Copiar links
            </button>
            </div>
          </div>
          <label className="mt-4 block">
            <span className="label">Nome do lote</span>
            <input
              value={capture.name}
              maxLength={150}
              disabled={locked || busy}
              onChange={(e) => change({ ...capture, name: e.target.value })}
            />
          </label>
          <details className="my-4 text-sm">
            <summary className="cursor-pointer">
              Links para o gerador de afiliados
            </summary>
            <textarea
              readOnly
              rows={5}
              className="mt-2"
              value={capture.items.map((row) => row.product_url).join("\n")}
              onFocus={(e) => e.target.select()}
            />
          </details>
          <p className="muted my-3 text-sm">
            Preços copiados da página podem depender de Pix, cupons ou outras
            condições. Ajuste para o valor que deseja divulgar. Preços riscados
            e percentuais de desconto não são importados automaticamente.
          </p>
          <div className="grid gap-3">
            {capture.items.map((row, index) => (
              <article
                key={`${index}-${row.product_url}`}
                className="grid gap-3 rounded-xl border border-violet-400/20 p-3 sm:grid-cols-[1fr_150px_auto]"
              >
                <label>
                  <span className="label">{index + 1}. Produto</span>
                  <input
                    disabled={locked || busy}
                    value={row.title}
                    maxLength={500}
                    onChange={(e) =>
                      change({
                        ...capture,
                        items: capture.items.map((item, i) =>
                          i === index
                            ? { ...item, title: e.target.value }
                            : item,
                        ),
                      })
                    }
                  />
                </label>
                <label>
                  <span className="label">Preço (R$)</span>
                  <input
                    type="number"
                    min="0.01"
                    max="9999999999.99"
                    step="0.01"
                    disabled={locked || busy}
                    value={row.price || ""}
                    placeholder="Completar"
                    onChange={(e) =>
                      change({
                        ...capture,
                        items: capture.items.map((item, i) =>
                          i === index
                            ? { ...item, price: e.target.value || null }
                            : item,
                        ),
                      })
                    }
                  />
                </label>
                <div className="flex items-end gap-2">
                  <a
                    className="btn-secondary"
                    href={row.product_url}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={`Abrir ${row.title}`}
                  >
                    <ExternalLink size={16} />
                  </a>
                  {!locked && (
                    <button
                      className="btn-secondary"
                      aria-label={`Remover ${row.title}`}
                      disabled={busy || capture.items.length <= 1}
                      onClick={() =>
                        change({
                          ...capture,
                          items: capture.items.filter((_, i) => i !== index),
                        })
                      }
                    >
                      <Trash2 size={16} />
                    </button>
                  )}
                </div>
              </article>
            ))}
          </div>
          {!locked ? (
            <>
              <button
                className="btn mt-4"
                disabled={
                  busy || !capture.name.trim() || (!!capture.id && !dirty)
                }
                onClick={() => save.mutate()}
              >
                {save.isPending
                  ? "Salvando..."
                  : capture.id
                    ? "Salvar alterações"
                    : "Salvar lote"}
              </button>
              <label className="mt-5 flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="h-4 w-4"
                  checked={reviewed}
                  disabled={busy}
                  onChange={(e) => setReviewed(e.target.checked)}
                />
                Conferi os títulos, preços e condições dos produtos.
              </label>
              <button
                className="btn-secondary mt-3"
                disabled={
                  busy || !capture.id || dirty || !reviewed || !complete
                }
                onClick={() => prepare.mutate()}
              >
                {prepare.isPending
                  ? "Preparando..."
                  : "Continuar para os links de afiliados"}
              </button>
              <p className="muted mt-2 text-xs">
                Você pode salvar apenas os links e completar os preços depois.
                Ao continuar, a composição é congelada e o sistema abre o lote
                para receber os links afiliados e gerar as mensagens.
              </p>
            </>
          ) : (
            <Link
              className="btn mt-4"
              href={`/mercado-livre?selection_id=${capture.selection_id}`}
            >
              Abrir lote e mensagens
            </Link>
          )}
        </section>
      )}
      <section className="card">
        <h2 className="text-lg font-bold">Capturas salvas</h2>
        <div className="mt-3 grid gap-2">
          {list.data?.map((row) => (
            <a
              className="capture-link flex-wrap sm:flex-nowrap"
              key={row.id}
              href={`/mercado-livre/capturas?id=${row.id}`}
            >
              <span className="min-w-0 break-words font-semibold">
                {row.name} · {row.count} produtos
              </span>
              <span className="capture-link-status">
                {row.selection_id ? "Preparado" : "Para revisar"}
              </span>
            </a>
          ))}
        </div>
        {list.isLoading && <p className="muted mt-3">Carregando capturas...</p>}
        {list.data?.length === 0 && (
          <p className="muted mt-3">
            Seus lotes aparecerão aqui depois de salvar a primeira captura.
          </p>
        )}
      </section>
    </>
  );
}
