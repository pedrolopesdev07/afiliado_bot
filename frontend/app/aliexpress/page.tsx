"use client";

import { useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Download,
  ExternalLink,
  FileUp,
  History,
  ImageIcon,
  Link2,
  Package,
  Send,
  X,
} from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import { type Selection } from "@/components/affiliate-batch-panel";
import { CsvExport } from "@/components/aliexpress-csv-export";
import { OfferRouting } from "@/components/offer-routing";
import {
  productIssues,
  readyProducts,
  type AliProduct,
} from "@/lib/aliexpress-workflow";

type Capture = {
  id: string;
  name: string;
  version: number;
  items: AliProduct[];
  selection_id: string | null;
};
type Summary = {
  id: string;
  name: string;
  count: number;
  selection_id: string | null;
};
type Preview = { version: number; items: AliProduct[] };
type ImportResult =
  | Selection
  | {
      status: "pending_review" | "no_valid_links";
      capture_id: string;
      missing_prices: number;
    };
const steps = [
  "Importar",
  "Revisar produtos",
  "Links afiliados",
  "Conferir vínculos",
  "Publicar",
];
const money = (value: string | null) =>
  value
    ? Number(value).toLocaleString("pt-BR", {
        style: "currency",
        currency: "BRL",
      })
    : "Preço pendente";

async function readCsv(file: File) {
  if (!/\.csv$/i.test(file.name)) throw new Error("Selecione um arquivo CSV.");
  if (file.size > 1_000_000) throw new Error("O CSV deve ter no máximo 1 MB.");
  const text = await file.text();
  if (!text.trim()) throw new Error("O CSV está vazio.");
  return text;
}

function ProductImage({ item }: { item: AliProduct }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [item.image_url]);
  return (
    <div className="ali-product-image">
      {item.image_url && !failed ? (
        <img
          src={item.image_url}
          alt={item.title}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
        />
      ) : (
        <span>
          <ImageIcon size={24} />
          <small>{failed ? "Imagem indisponível" : "Sem imagem"}</small>
        </span>
      )}
    </div>
  );
}

export default function AliExpressPage() {
  const qc = useQueryClient();
  const [step, setStep] = useState(0);
  const [capture, setCapture] = useState<Capture | null>(null);
  const [selectionId, setSelectionId] = useState("");
  const [name, setName] = useState("");
  const [filename, setFilename] = useState("");
  const [affiliateText, setAffiliateText] = useState("");
  const [affiliateName, setAffiliateName] = useState("");
  const [sameOrder, setSameOrder] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [conflicts, setConflicts] = useState<string[]>([]);
  const [overwrite, setOverwrite] = useState(false);
  const lock = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const captures = useQuery({
    queryKey: ["ali-captures"],
    queryFn: () => api<Summary[]>("/aliexpress/captures"),
  });
  const selections = useQuery({
    queryKey: ["ali-selections"],
    queryFn: () =>
      api<Pick<Selection, "id" | "name" | "status">[]>(
        "/aliexpress/selections",
      ),
  });
  const selection = useQuery({
    queryKey: ["ali-selection", selectionId],
    enabled: !!selectionId,
    queryFn: () => api<Selection>(`/aliexpress/selections/${selectionId}`),
  });
  function refresh() {
    void qc.invalidateQueries({ queryKey: ["ali-captures"] });
    void qc.invalidateQueries({ queryKey: ["ali-selections"] });
  }
  function go(next: number) {
    setStep(next);
    setError("");
    setNotice("");
    setConfirmed(false);
  }
  useEffect(() => {
    heading.current?.focus();
  }, [step]);
  async function action(fn: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (reason) {
      setError(
        reason instanceof Error
          ? reason.message
          : "Não foi possível concluir a operação.",
      );
      if (reason instanceof ApiError) {
        const detail = reason.details as
          { code?: string; candidate_ids?: string[] } | undefined;
        if (detail?.code === "AFFILIATE_LINK_CONFLICT") {
          setConflicts(detail.candidate_ids || []);
          setOverwrite(false);
        }
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function clearLinks() {
    setAffiliateText("");
    setAffiliateName("");
    setSameOrder(false);
    setPreview(null);
    setConfirmed(false);
    setConflicts([]);
    setOverwrite(false);
  }
  function reset() {
    setCapture(null);
    setSelectionId("");
    setName("");
    setFilename("");
    setDirty(false);
    clearLinks();
    go(0);
    window.history.replaceState(null, "", "/aliexpress");
  }
  async function openSaved(id: string, kind: "capture" | "selection") {
    if (
      dirty &&
      !window.confirm(
        "Descartar as alterações não salvas e abrir outra importação?",
      )
    )
      return;
    await action(async () => {
      if (kind === "selection") {
        reset();
        setSelectionId(id);
        go(4);
        window.history.replaceState(null, "", `/aliexpress?selection_id=${id}`);
      } else {
        const value = await api<Capture>(`/aliexpress/captures/${id}`);
        reset();
        setCapture(value);
        setName(value.name);
        setFilename("Importação salva");
        go(1);
        window.history.replaceState(null, "", `/aliexpress?capture_id=${id}`);
      }
    });
  }
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const saved = params.get("selection_id") || params.get("capture_id");
    if (saved && /^[0-9a-f-]{36}$/i.test(saved))
      void openSaved(
        saved,
        params.has("selection_id") ? "selection" : "capture",
      );
    // Restore once; subsequent transitions are explicit user actions.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  async function importProducts(file: File) {
    await action(async () => {
      const text = await readCsv(file);
      const value = await api<Capture>("/aliexpress/csv-captures", {
        method: "POST",
        body: JSON.stringify({
          capture_key: crypto.randomUUID(),
          name: name.trim() || file.name.replace(/\.csv$/i, "").slice(0, 150),
          text,
        }),
      });
      setCapture(value);
      setName(value.name);
      setFilename(file.name);
      setSelectionId("");
      setDirty(false);
      clearLinks();
      go(1);
      refresh();
      window.history.replaceState(
        null,
        "",
        `/aliexpress?capture_id=${value.id}`,
      );
    });
  }
  function edit(index: number, patch: Partial<AliProduct>) {
    if (!capture) return;
    setCapture({
      ...capture,
      items: capture.items.map((item, i) =>
        i === index ? { ...item, ...patch } : item,
      ),
    });
    setDirty(true);
    setPreview(null);
    setConfirmed(false);
  }
  async function saveReview() {
    if (!capture) return;
    await action(async () => {
      const value = await api<Capture>(`/aliexpress/captures/${capture.id}`, {
        method: "PUT",
        body: JSON.stringify({
          name: name.trim(),
          version: capture.version,
          items: capture.items,
        }),
      });
      setCapture(value);
      setDirty(false);
      clearLinks();
      go(2);
      refresh();
    });
  }
  async function matchLinks() {
    if (!capture) return;
    await action(async () => {
      const value = await api<Preview>(
        `/aliexpress/captures/${capture.id}/preview-csv`,
        {
          method: "POST",
          body: JSON.stringify({
            text: affiliateText,
            version: capture.version,
            confirmed_order: sameOrder,
          }),
        },
      );
      setPreview(value);
      setConflicts([]);
      setOverwrite(false);
      go(3);
    });
  }
  async function generate() {
    if (!capture || !preview || !confirmed) return;
    await action(async () => {
      const value = await api<ImportResult>(
        `/aliexpress/captures/${capture.id}/import-csv`,
        {
          method: "POST",
          body: JSON.stringify({
            name: name.trim(),
            text: affiliateText,
            version: preview.version,
            confirmed_order: sameOrder,
            overwrite_candidate_ids: overwrite ? conflicts : [],
          }),
        },
      );
      if ("capture_id" in value) {
        const saved = await api<Capture>(
          `/aliexpress/captures/${value.capture_id}`,
        );
        setCapture(saved);
        setPreview(null);
        go(1);
        setNotice(
          "Há dados pendentes. Revise os produtos antes de gerar os anúncios.",
        );
      } else {
        setSelectionId(value.id);
        qc.setQueryData(["ali-selection", value.id], value);
        setCapture(null);
        setDirty(false);
        go(4);
        window.history.replaceState(
          null,
          "",
          `/aliexpress?selection_id=${value.id}`,
        );
      }
      refresh();
    });
  }
  const active = capture?.items.filter((item) => !item.excluded) || [];
  const incomplete = active.filter((item) => productIssues(item).length);
  const ready = readyProducts(preview?.items || []);
  const failed =
    preview?.items.filter((item) => !item.excluded && item.affiliate_error) ||
    [];
  const offers = selection.data?.items.filter((item) => item.offer_id) || [];
  const queryError = captures.error || selections.error || selection.error;

  return (
    <main className="ali-workflow">
      <header className="ali-header">
        <div>
          <p className="eyebrow">Da captura à publicação</p>
          <h1 className="mt-2 text-3xl font-bold tracking-tight">
            Suas ofertas do AliExpress
          </h1>
          <p className="muted mt-3">
            Os produtos vêm da extensão. Os links de afiliado vêm do portal.
            Você confere cada etapa.
          </p>
        </div>
        <a
          href="/extensions/ofertabot-mercado-livre.zip?v=1.4.1"
          download
          className="btn-secondary"
        >
          <Download size={16} />
          Baixar extensão
        </a>
      </header>
      <ol className="ali-steps" aria-label="Etapas da importação">
        {steps.map((label, index) => (
          <li
            key={label}
            className={step === index ? "current" : step > index ? "done" : ""}
            aria-current={step === index ? "step" : undefined}
          >
            <span>{step > index ? <Check size={16} /> : index + 1}</span>
            <strong>{label}</strong>
          </li>
        ))}
      </ol>
      {(error || queryError) && (
        <p className="ali-alert" role="alert">
          {error || queryError?.message}
        </p>
      )}
      {notice && (
        <p className="status-ok my-4" role="status">
          {notice}
        </p>
      )}
      {busy && (
        <p role="status" className="muted mb-4">
          Processando…
        </p>
      )}

      <section className="ali-stage" aria-busy={busy}>
        <div className="ali-stage-heading">
          <span className="ali-step-label">ETAPA {step + 1} DE 5</span>
          <h2
            ref={heading}
            tabIndex={-1}
            className="text-2xl font-bold tracking-tight"
          >
            {
              [
                "Importe os produtos capturados",
                "Confira os produtos",
                "Adicione os links de afiliado",
                "Confira o destino de cada anúncio",
                "Anúncios prontos para publicar",
              ][step]
            }
          </h2>
        </div>
        <fieldset disabled={busy} className="min-w-0">
          {step === 0 && (
            <>
              <p className="muted mb-6">
                Na extensão, selecione AliExpress, capture as ofertas e clique
                em <strong>Baixar CSV de produtos</strong>. Envie esse arquivo
                aqui.
              </p>
              <label className="mb-5 block max-w-xl">
                <span className="label">Nome desta importação</span>
                <input
                  value={name}
                  maxLength={150}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Ex.: Achados para casa · 15 de setembro"
                />
              </label>
              <label className="ali-upload">
                <FileUp size={32} />
                <strong>Escolher CSV de produtos</strong>
                <span>
                  Nome, imagem, preço e link original · até 150 produtos ·
                  máximo 1 MB
                </span>
                <input
                  aria-label="CSV de produtos da extensão"
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void importProducts(file);
                    e.target.value = "";
                  }}
                />
              </label>
              <p className="muted mt-4 text-sm">
                O arquivo de links do portal será preparado na próxima etapa.
                Arquivos antigos que contêm só links não trazem os dados dos
                produtos.
              </p>
            </>
          )}
          {step === 1 && capture && (
            <>
              <div className="ali-review-summary">
                <div>
                  <strong>{active.length} produtos selecionados</strong>
                  <p className="muted text-sm">{filename}</p>
                </div>
                <span
                  className={incomplete.length ? "status-warn" : "status-ok"}
                >
                  {incomplete.length
                    ? `${incomplete.length} com dados para completar`
                    : "Dados preenchidos"}
                </span>
              </div>
              <label className="mb-5 block">
                <span className="label">Nome desta importação</span>
                <input
                  value={name}
                  maxLength={150}
                  onChange={(e) => {
                    setName(e.target.value);
                    setDirty(true);
                  }}
                />
              </label>
              <p className="muted mb-5 text-sm">
                Confira os valores e condições. Complete os campos ausentes ou
                remova o produto desta importação.
              </p>
              <div className="ali-products">
                {capture.items.map((item, index) =>
                  item.excluded ? (
                    <div key={item.product_url} className="ali-excluded">
                      <span>{item.title} · removido</span>
                      <button
                        type="button"
                        onClick={() => edit(index, { excluded: false })}
                      >
                        Desfazer
                      </button>
                    </div>
                  ) : (
                    <article className="ali-product" key={item.product_url}>
                      <ProductImage item={item} />
                      <div className="min-w-0">
                        <label>
                          <span className="label">
                            {index + 1}. Nome do produto
                          </span>
                          <input
                            value={item.title}
                            maxLength={500}
                            onChange={(e) =>
                              edit(index, { title: e.target.value })
                            }
                          />
                        </label>
                        <a
                          className="ali-text-link"
                          href={item.product_url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          Ver no AliExpress <ExternalLink size={13} />
                        </a>
                        <details
                          className="mt-2 text-sm"
                          open={!item.image_url || undefined}
                        >
                          <summary className="muted cursor-pointer">
                            {item.image_url
                              ? "Alterar imagem"
                              : "Adicionar imagem"}
                          </summary>
                          <label className="mt-2 block">
                            <span className="label">URL da imagem</span>
                            <input
                              type="url"
                              value={item.image_url}
                              maxLength={2048}
                              placeholder="https://ae01.alicdn.com/..."
                              onChange={(e) =>
                                edit(index, { image_url: e.target.value })
                              }
                            />
                          </label>
                        </details>
                        {!!productIssues(item).length && (
                          <p className="status-warn mt-2 text-xs">
                            Complete: {productIssues(item).join(", ")}.
                          </p>
                        )}
                      </div>
                      <label>
                        <span className="label">Preço (R$)</span>
                        <input
                          type="number"
                          min="0.01"
                          max="9999999999.99"
                          step="0.01"
                          value={item.price || ""}
                          placeholder="0,00"
                          onChange={(e) =>
                            edit(index, { price: e.target.value || null })
                          }
                        />
                      </label>
                      <button
                        className="ali-remove"
                        type="button"
                        aria-label={`Remover ${item.title}`}
                        title="Remover produto"
                        onClick={() => edit(index, { excluded: true })}
                      >
                        <X size={18} />
                      </button>
                    </article>
                  ),
                )}
              </div>
              <div className="ali-actions">
                <span className="muted text-sm">
                  Os dados serão salvos ao continuar.
                </span>
                <button
                  className="btn"
                  disabled={
                    !active.length || !!incomplete.length || !name.trim()
                  }
                  onClick={() => void saveReview()}
                >
                  Confirmar produtos e continuar <ArrowRight size={16} />
                </button>
              </div>
            </>
          )}
          {step === 2 && capture && (
            <>
              <p className="muted mb-5">
                Os dados de {active.length} produtos estão salvos. Agora gere os
                links de afiliado no portal AliExpress.
              </p>
              <div className="ali-portal">
                <div className="flex items-center gap-3">
                  <Download size={22} />
                  <div>
                    <h3 className="font-semibold">
                      1. Baixe o arquivo para o portal
                    </h3>
                    <p className="muted text-sm">
                      Este CSV contém apenas os links dos produtos revisados.
                    </p>
                  </div>
                </div>
                <CsvExport
                  urls={active.map((item) => item.product_url)}
                  name={`aliexpress-links-${capture.id}`}
                />
                <a
                  className="ali-text-link"
                  href="https://portals.aliexpress.com/"
                  target="_blank"
                  rel="noreferrer"
                >
                  2. Abrir portal AliExpress e gerar links em Batch{" "}
                  <ExternalLink size={14} />
                </a>
              </div>
              <h3 className="mb-3 mt-6 font-semibold">
                3. Importe o CSV devolvido pelo AliExpress
              </h3>
              <label className="ali-upload compact">
                <FileUp size={24} />
                <strong>
                  {affiliateName || "Escolher CSV de links afiliados"}
                </strong>
                <span>
                  Original URL · Tracking ID · Tracking URL · Error Notes
                </span>
                <input
                  aria-label="CSV devolvido pelo AliExpress"
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file)
                      void action(async () => {
                        clearLinks();
                        setAffiliateText(await readCsv(file));
                        setAffiliateName(file.name);
                      });
                    e.target.value = "";
                  }}
                />
              </label>
              <details className="mt-4">
                <summary className="ali-text-link cursor-pointer">
                  Ou colar o conteúdo do CSV
                </summary>
                <label className="mt-3 block">
                  <span className="label">Conteúdo do retorno</span>
                  <textarea
                    rows={6}
                    maxLength={1_000_000}
                    value={affiliateText}
                    placeholder={
                      "Original URL,Tracking ID,Tracking URL,Error Notes"
                    }
                    onChange={(e) => {
                      clearLinks();
                      setAffiliateText(e.target.value);
                    }}
                  />
                </label>
              </details>
              <details className="mt-4 text-sm">
                <summary className="muted cursor-pointer">
                  Meu arquivo tem somente links de afiliado
                </summary>
                <label className="ali-check mt-3">
                  <input
                    type="checkbox"
                    checked={sameOrder}
                    onChange={(e) => {
                      setSameOrder(e.target.checked);
                      setPreview(null);
                    }}
                  />
                  <span>
                    Conferi que o arquivo contém todos os produtos da captura
                    original, inclusive os removidos, na mesma ordem. Nenhum
                    produto falhou no portal.
                  </span>
                </label>
              </details>
              <p className="muted mt-4 text-sm">
                Com “Original URL”, a associação é feita pelo produto, mesmo se
                as linhas estiverem em outra ordem.
              </p>
              <div className="ali-actions">
                <button className="btn-secondary" onClick={() => go(1)}>
                  <ArrowLeft size={16} />
                  Revisar produtos
                </button>
                <button
                  className="btn"
                  disabled={!affiliateText.trim()}
                  onClick={() => void matchLinks()}
                >
                  Associar e conferir links <ArrowRight size={16} />
                </button>
              </div>
            </>
          )}
          {step === 3 && preview && (
            <>
              <div className="ali-review-summary">
                <strong>{ready.length} anúncios prontos para gerar</strong>
                <span className={failed.length ? "status-warn" : "status-ok"}>
                  {failed.length
                    ? `${failed.length} produtos sem link válido`
                    : "Links associados"}
                </span>
              </div>
              <p className="muted mb-5 text-sm">
                Confira o produto e seu link de afiliado. Esse será o destino do
                anúncio. Produtos com erro não serão incluídos.
              </p>
              <div className="ali-products">
                {preview.items
                  .filter((item) => !item.excluded)
                  .map((item) => (
                    <article className="ali-match" key={item.product_url}>
                      <ProductImage item={item} />
                      <div className="min-w-0">
                        <h3 className="font-semibold">{item.title}</h3>
                        <p className="mt-1 font-bold">{money(item.price)}</p>
                        {item.affiliate_error ? (
                          <p className="status-warn mt-2 text-sm">
                            {item.affiliate_error}
                          </p>
                        ) : (
                          <a
                            className="ali-text-link break-all"
                            href={item.affiliate_url || undefined}
                            target="_blank"
                            rel="noreferrer"
                          >
                            <Link2 size={14} />
                            {item.affiliate_url}
                          </a>
                        )}
                      </div>
                      {!item.affiliate_error && (
                        <CheckCircle2 size={20} className="status-ok" />
                      )}
                    </article>
                  ))}
              </div>
              {!!conflicts.length && (
                <label className="ali-check ali-alert">
                  <input
                    type="checkbox"
                    checked={overwrite}
                    onChange={(e) => setOverwrite(e.target.checked)}
                  />
                  <span>
                    {conflicts.length} produtos já têm outros links afiliados.
                    Confirmo substituí-los nos novos anúncios. As ofertas
                    anteriores serão preservadas.
                  </span>
                </label>
              )}
              <label className="ali-check mt-6">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(e) => setConfirmed(e.target.checked)}
                />
                <span>
                  Conferi os produtos, os preços e os links de destino.{" "}
                  {failed.length > 0 &&
                    `Os ${failed.length} produtos com erro ficarão de fora.`}
                </span>
              </label>
              <div className="ali-actions">
                <button className="btn-secondary" onClick={() => go(2)}>
                  <ArrowLeft size={16} />
                  Trocar arquivo de afiliados
                </button>
                <button
                  className="btn"
                  disabled={
                    !confirmed ||
                    !ready.length ||
                    (!!conflicts.length && !overwrite)
                  }
                  onClick={() => void generate()}
                >
                  Gerar {ready.length} anúncios <Check size={16} />
                </button>
              </div>
            </>
          )}
          {step === 4 && (
            <>
              {selection.isFetching && (
                <p className="muted">Carregando anúncios…</p>
              )}
              {selection.data && (
                <>
                  <div className="ali-success">
                    <CheckCircle2 size={30} />
                    <div>
                      <strong>{offers.length} anúncios gerados</strong>
                      <p className="muted text-sm">
                        {selection.data.name} · escolha como publicar abaixo.
                      </p>
                    </div>
                  </div>
                  {!!offers.length && (
                    <OfferRouting
                      key={selection.data.id}
                      offerIds={offers.map((item) => item.offer_id!)}
                      offerNames={Object.fromEntries(
                        offers.map((item) => [
                          item.offer_id!,
                          item.snapshot.title,
                        ]),
                      )}
                      publicationOnly
                    />
                  )}
                  {!offers.length && (
                    <p className="ali-alert">
                      Esta importação antiga ainda não tem anúncios. Inicie uma
                      importação com o CSV completo da extensão.
                    </p>
                  )}
                  <details className="mt-6">
                    <summary className="cursor-pointer font-semibold">
                      Ver os {offers.length} anúncios gerados
                    </summary>
                    <div className="mt-4 grid gap-3">
                      {offers.map((item) => (
                        <details key={item.id} className="ali-message">
                          <summary className="cursor-pointer font-semibold">
                            {item.snapshot.title} · {money(item.snapshot.price)}
                          </summary>
                          <pre className="mt-3 whitespace-pre-wrap font-sans text-sm">
                            {item.message}
                          </pre>
                          <a
                            href={item.affiliate_url || undefined}
                            target="_blank"
                            rel="noreferrer"
                            className="ali-text-link"
                          >
                            Abrir destino do anúncio <ExternalLink size={14} />
                          </a>
                        </details>
                      ))}
                    </div>
                  </details>
                  {!!selection.data.import_errors?.length && (
                    <details className="mt-5">
                      <summary className="status-warn cursor-pointer">
                        {selection.data.import_errors.length} produtos não
                        geraram anúncios
                      </summary>
                      {selection.data.import_errors.map((item) => (
                        <p
                          className="muted mt-2 text-sm"
                          key={item.product_url}
                        >
                          {item.title}: {item.error}
                        </p>
                      ))}
                    </details>
                  )}
                </>
              )}
            </>
          )}
        </fieldset>
      </section>

      <div className="ali-bottom">
        <details className="min-w-0 flex-1">
          <summary className="ali-text-link cursor-pointer">
            <History size={16} />
            Continuar uma importação salva
          </summary>
          <div className="ali-history">
            {captures.data
              ?.filter((row) => !row.selection_id)
              .map((row) => (
                <button
                  key={row.id}
                  disabled={busy}
                  onClick={() => void openSaved(row.id, "capture")}
                >
                  <Package size={17} />
                  <span>
                    {row.name}
                    <small>{row.count} produtos · em revisão</small>
                  </span>
                  <ArrowRight size={16} />
                </button>
              ))}
            {selections.data
              ?.filter((row) => row.status === "completed")
              .map((row) => (
                <button
                  key={row.id}
                  disabled={busy}
                  onClick={() => void openSaved(row.id, "selection")}
                >
                  <Send size={17} />
                  <span>
                    {row.name}
                    <small>Anúncios gerados</small>
                  </span>
                  <ArrowRight size={16} />
                </button>
              ))}
            {!captures.data?.length && !selections.data?.length && (
              <p className="muted text-sm">Nenhuma importação salva.</p>
            )}
          </div>
        </details>
        {step > 0 && (
          <button
            className="ali-text-link"
            disabled={busy}
            onClick={() => {
              if (!dirty || window.confirm("Descartar alterações não salvas?"))
                reset();
            }}
          >
            Iniciar outra importação
          </button>
        )}
      </div>
    </main>
  );
}
