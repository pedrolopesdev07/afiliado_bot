"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { SheinLinkImport } from "@/components/shein-link-import";
import {
  returnedSheinLinks,
  withSheinOriginalPrice,
  type SheinProduct as Product,
  type SheinCapture as Capture,
} from "@/lib/shein-links";
import { brasiliaInput } from "@/components/publication-controls";
const departments = [
  "Roupas femininas",
  "Conjuntos femininos",
  "Moda praia",
  "Sapatos",
  "Infantil",
  "Roupas masculinas",
  "Casa e decoração",
  "Tamanhos grandes",
  "Joias e acessórios",
  "Pijamas e roupas íntimas",
  "Beleza e saúde",
  "Bolsas e malas",
  "Esportivo",
  "Bebê e maternidade",
  "Celulares e acessórios",
  "Eletrônicos",
  "Jogos e brinquedos",
  "Ferramentas e utilidades",
  "Escritório e escola",
  "Pets",
  "Acessórios automotivos",
];

export default function SheinPage() {
  const [capture, setCapture] = useState<Capture | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [minimumDiscount, setMinimumDiscount] = useState(0);
  const [minimumSales, setMinimumSales] = useState(0);
  const [maximumPrice, setMaximumPrice] = useState("");
  const [nationalOnly, setNationalOnly] = useState(false);
  const [promotionsOnly, setPromotionsOnly] = useState(false);
  const [sort, setSort] = useState("discount");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [returnBatch, setReturnBatch] = useState<Capture | null>(null);
  const [affiliateText, setAffiliateText] = useState("");
  const [confirmedOrder, setConfirmedOrder] = useState(false);
  const [generatedAt, setGeneratedAt] = useState("");
  const filtered = useMemo(() => {
    const items = (capture?.items || []).filter(
      (item) =>
        item.title
          .toLocaleLowerCase("pt-BR")
          .includes(search.toLocaleLowerCase("pt-BR")) &&
        (!category || item.category_name === category) &&
        (item.discount_percentage || 0) >= minimumDiscount &&
        (!minimumSales ||
          (item.sales_count !== null && item.sales_count >= minimumSales)) &&
        (!maximumPrice ||
          (item.price !== null &&
            Number(item.price) <= Number(maximumPrice))) &&
        (!nationalOnly || item.national_shipping) &&
        (!promotionsOnly || item.is_promotion || item.discount_percentage > 0),
    );
    return items.sort((left, right) =>
      sort === "price"
        ? Number(left.price || Infinity) - Number(right.price || Infinity)
        : sort === "sales"
          ? (right.sales_count || 0) - (left.sales_count || 0)
          : (right.discount_percentage || 0) - (left.discount_percentage || 0),
    );
  }, [
    capture,
    search,
    category,
    minimumDiscount,
    minimumSales,
    maximumPrice,
    nationalOnly,
    promotionsOnly,
    sort,
  ]);
  function edit(url: string, values: Partial<Product>) {
    setCapture(
      (previous) =>
        previous && {
          ...previous,
          items: previous.items.map((item) =>
            item.product_url === url
              ? withSheinOriginalPrice({
                  ...item,
                  ...values,
                  ...(Object.hasOwn(values, "original_price")
                    ? { original_price_estimated: false }
                    : {}),
                })
              : item,
          ),
        },
    );
  }
  async function load(file: File | undefined) {
    if (!file) return;
    try {
      if (file.size > 2_000_000)
        throw new Error("A captura deve ter até 2 MB.");
      const value = JSON.parse(await file.text());
      if (
        !value ||
        typeof value.source_url !== "string" ||
        !Array.isArray(value.items) ||
        !value.items.length ||
        value.items.length > 100
      )
        throw new Error(
          "Use a captura SHEIN exportada pela extensão, com até 100 produtos.",
        );
      const items: Product[] = value.items.map((item: Product) => {
        if (
          !item ||
          typeof item.product_url !== "string" ||
          !/^https:\/\/br\.shein\.com\/[^?#]*-p-\d+\.html$/.test(
            item.product_url,
          ) ||
          typeof item.title !== "string"
        )
          throw new Error("A captura contém um produto inválido.");
        return {
          ...item,
          image_url: typeof item.image_url === "string" ? item.image_url : "",
          category_name:
            typeof item.category_name === "string" ? item.category_name : "",
          price: item.price == null ? null : String(item.price),
          original_price:
            item.original_price == null ? null : String(item.original_price),
          discount_percentage: Number(item.discount_percentage || 0),
          sales_count:
            item.sales_count == null ? null : Number(item.sales_count),
          national_shipping: item.national_shipping === true,
          is_promotion: item.is_promotion === true,
          currency: item.currency || "BRL",
        };
      });
      if (
        new Set(
          items.map((item) => item.product_url.match(/-p-(\d+)\.html$/)?.[1]),
        ).size !== items.length
      )
        throw new Error("A captura contém produtos repetidos.");
      setCapture({
        source_url: value.source_url,
        items: items.map(withSheinOriginalPrice),
      });
      setSelected(new Set(items.map((item) => item.product_url)));
      setCategory("");
      setMessage(
        `${items.length} produtos carregados. Confira os dados e os preços antes de importar.`,
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Falha ao ler a captura.",
      );
    }
  }
  async function importProducts(batch = capture, products?: Product[]) {
    if (!batch) return;
    const items =
      products || filtered.filter((item) => selected.has(item.product_url));
    if (!items.length) return;
    if (
      items.some(
        (item) =>
          !item.price ||
          !Number.isFinite(Number(item.price)) ||
          Number(item.price) <= 0,
      )
    ) {
      setMessage(
        "Complete o preço dos produtos selecionados antes de importar.",
      );
      return;
    }
    setBusy(true);
    try {
      const result = await api<{
        imported: number;
        skipped: number;
        updated?: number;
      }>("/shein/captures", {
        method: "POST",
        body: JSON.stringify({ ...batch, items }),
      });
      setSelected(
        (previous) =>
          new Set(
            [...previous].filter(
              (url) => !items.some((item) => item.product_url === url),
            ),
          ),
      );
      setMessage(
        `${result.imported} produtos enviados para revisão. ${result.updated || 0} links atualizados. ${result.skipped} já cadastrados. Confira os anúncios na Automação.`,
      );
      setReturnBatch(null);
      setAffiliateText("");
      setConfirmedOrder(false);
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Falha ao importar produtos.",
      );
    } finally {
      setBusy(false);
    }
  }
  async function prepareReturn() {
    if (!capture) return;
    const items = filtered
      .filter((item) => selected.has(item.product_url))
      .map((item) => ({ ...item }));
    if (!items.length) return;
    setReturnBatch({ source_url: capture.source_url, items });
    setAffiliateText("");
    setConfirmedOrder(false);
    setGeneratedAt("");
    try {
      await navigator.clipboard.writeText(
        items.map((item) => item.product_url).join("\n"),
      );
      setMessage(
        `${items.length} links copiados. Gere os links afiliados e cole o retorno no lote abaixo.`,
      );
    } catch {
      setMessage(
        "Lote preparado. Copie os links originais no campo do lote abaixo.",
      );
    }
  }
  async function importReturn() {
    if (!returnBatch) return;
    try {
      let items = returnedSheinLinks(
        returnBatch.items,
        affiliateText,
        confirmedOrder,
      );
      if (generatedAt) {
        const date = new Date(`${generatedAt}-03:00`);
        if (!Number.isFinite(date.getTime()) || date > new Date())
          throw new Error(
            "Informe uma data de geração válida, sem data futura.",
          );
        items = items.map((item) => ({
          ...item,
          affiliate_generated_at: date.toISOString(),
        }));
      }
      await importProducts(returnBatch, items);
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Confira os links de retorno.",
      );
    }
  }
  return (
    <div className="shein-page space-y-6">
      <header>
        <p className="eyebrow">SHEIN</p>
        <h1 className="mt-2 text-3xl font-bold">Minerador SHEIN</h1>
        <p className="muted mt-3">
          Cole links ou importe a captura da extensão para filtrar e revisar os
          produtos da SHEIN.
        </p>
      </header>
      <div className="flex flex-wrap gap-3">
        <a
          className="btn-secondary"
          href="https://br.shein.com/"
          target="_blank"
          rel="noreferrer"
        >
          Abrir SHEIN
        </a>
        <a
          className="btn-secondary"
          href="/extensions/ofertabot-mercado-livre.zip"
          download
        >
          Baixar extensão para computador
        </a>
        <a
          className="btn-secondary"
          href="/extensions/ofertabot-android-edge.zip"
          download
        >
          Baixar para Edge Android
        </a>
        <Link className="btn-secondary" href="/automation">
          Revisar e publicar na Automação
        </Link>
      </div>
      <SheinLinkImport
        disabled={busy || Boolean(returnBatch)}
        onLoad={(value) => {
          setCapture({
            ...value,
            items: value.items.map(withSheinOriginalPrice),
          });
          setSelected(new Set(value.items.map((item) => item.product_url)));
          setCategory("");
        }}
      />
      <section className="card space-y-4">
        <label className="block">
          Importar captura SHEIN (.json)
          <input
            className="mt-2 block w-full"
            type="file"
            accept=".json,application/json"
            disabled={busy || Boolean(returnBatch)}
            onChange={(event) => void load(event.target.files?.[0])}
          />
        </label>
        <p className="muted text-sm">
          Na extensão, selecione SHEIN → Capturar página atual → Baixar captura
          SHEIN. Role a página e capture novamente para incluir os produtos
          carregados. Cada arquivo aceita até 100 produtos selecionados.
        </p>
        <p className="muted text-sm">
          O preço exibido e os selos de desconto são registrados no momento da
          captura. Confira cupons, variações, frete e condições na página do
          produto.
        </p>
        <p role="status" aria-live="polite">
          {message}
        </p>
      </section>
      {capture && (
        <>
          <section className="card grid gap-4 md:grid-cols-3">
            <label>
              Buscar produto
              <input
                className="input mt-2 w-full"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>
            <label>
              Categoria
              <select
                className="input mt-2 w-full"
                value={category}
                onChange={(event) => setCategory(event.target.value)}
              >
                <option value="">Todas</option>
                {[
                  ...new Set(
                    capture.items
                      .map((item) => item.category_name)
                      .filter(Boolean),
                  ),
                ].map((name) => (
                  <option key={name}>{name}</option>
                ))}
              </select>
            </label>
            <label>
              Desconto mínimo (%)
              <input
                className="input mt-2 w-full"
                type="number"
                min="0"
                max="100"
                value={minimumDiscount}
                onChange={(event) =>
                  setMinimumDiscount(Number(event.target.value))
                }
              />
            </label>
            <label>
              Vendas mínimas do produto
              <input
                className="input mt-2 w-full"
                type="number"
                min="0"
                value={minimumSales}
                onChange={(event) =>
                  setMinimumSales(Number(event.target.value))
                }
              />
            </label>
            <label>
              Preço máximo (R$)
              <input
                className="input mt-2 w-full"
                type="number"
                min="0"
                step="0.01"
                value={maximumPrice}
                onChange={(event) => setMaximumPrice(event.target.value)}
              />
            </label>
            <label>
              Ordenar
              <select
                className="input mt-2 w-full"
                value={sort}
                onChange={(event) => setSort(event.target.value)}
              >
                <option value="discount">Maior desconto</option>
                <option value="price">Menor preço</option>
                <option value="sales">Mais vendidos</option>
              </select>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={nationalOnly}
                onChange={(event) => setNationalOnly(event.target.checked)}
              />
              Somente envio nacional
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={promotionsOnly}
                onChange={(event) => setPromotionsOnly(event.target.checked)}
              />
              Somente promoções
            </label>
          </section>
          <div className="flex flex-wrap items-center gap-3">
            <span>
              {filtered.length} produtos encontrados ·{" "}
              {filtered.filter((item) => selected.has(item.product_url)).length}{" "}
              selecionados
            </span>
            <button
              className="btn-secondary"
              disabled={busy}
              onClick={() =>
                setSelected(new Set(filtered.map((item) => item.product_url)))
              }
            >
              Selecionar resultados
            </button>
            <button
              className="btn-secondary"
              disabled={busy}
              onClick={() => setSelected(new Set())}
            >
              Limpar seleção
            </button>
            <button
              className="btn"
              disabled={
                busy ||
                Boolean(returnBatch) ||
                !filtered.some((item) => selected.has(item.product_url))
              }
              onClick={() => void importProducts()}
            >
              {busy ? "Importando…" : "Enviar selecionados para revisão"}
            </button>
            <button
              className="btn-secondary"
              disabled={
                busy ||
                Boolean(returnBatch) ||
                !filtered.some((item) => selected.has(item.product_url))
              }
              onClick={() => void prepareReturn()}
            >
              Copiar links e preparar retorno
            </button>
          </div>
          {returnBatch && (
            <section
              className="card space-y-4"
              aria-label="Retorno de links afiliados SHEIN"
            >
              <h2 className="text-lg font-bold">
                Retornar links afiliados do lote
              </h2>
              <p className="muted text-sm">
                Este lote contém {returnBatch.items.length} produtos na ordem em
                que os links foram copiados. Cole um link afiliado por linha,
                mantendo a mesma ordem.
              </p>
              <details>
                <summary className="cursor-pointer">
                  Ver links originais e ordem do lote
                </summary>
                <textarea
                  readOnly
                  rows={5}
                  className="mt-2"
                  value={returnBatch.items
                    .map((item) => item.product_url)
                    .join("\n")}
                />
              </details>
              <label className="block">
                Links afiliados de retorno
                <textarea
                  rows={6}
                  className="mt-2"
                  value={affiliateText}
                  disabled={busy}
                  onChange={(event) => {
                    setAffiliateText(event.target.value);
                    setConfirmedOrder(false);
                  }}
                />
              </label>
              <label className="block max-w-md">
                Data de geração dos links (opcional, horário de Brasília)
                <input
                  className="mt-2"
                  type="datetime-local"
                  value={generatedAt}
                  disabled={busy}
                  max={brasiliaInput(new Date().toISOString())}
                  onChange={(event) => setGeneratedAt(event.target.value)}
                />
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  disabled={busy}
                  checked={confirmedOrder}
                  onChange={(event) => setConfirmedOrder(event.target.checked)}
                />
                Confirmo que os links estão na mesma ordem dos produtos do lote
              </label>
              <div className="flex flex-wrap gap-3">
                <button
                  className="btn"
                  disabled={busy || !affiliateText.trim() || !confirmedOrder}
                  onClick={() => void importReturn()}
                >
                  Gerar anúncios com os links de retorno
                </button>
                <button
                  className="btn-secondary"
                  disabled={busy}
                  onClick={() => {
                    setReturnBatch(null);
                    setAffiliateText("");
                    setConfirmedOrder(false);
                  }}
                >
                  Cancelar retorno
                </button>
              </div>
            </section>
          )}
          {filtered.map((item) => (
            <article className="card space-y-4" key={item.product_url}>
              <div className="shein-product-header">
                <input
                  aria-label={`Selecionar ${item.title}`}
                  type="checkbox"
                  disabled={busy || Boolean(returnBatch)}
                  checked={selected.has(item.product_url)}
                  onChange={(event) =>
                    setSelected((previous) => {
                      const next = new Set(previous);
                      if (event.target.checked) next.add(item.product_url);
                      else next.delete(item.product_url);
                      return next;
                    })
                  }
                />
                <div className="shein-product-image">
                  {item.image_url && (
                    <img
                      src={item.image_url}
                      alt=""
                      className="h-24 w-24 rounded-lg object-contain"
                      referrerPolicy="no-referrer"
                    />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <label>
                    Título
                    <input
                      className="input mt-2 w-full"
                      maxLength={500}
                      disabled={busy || Boolean(returnBatch)}
                      value={item.title}
                      onChange={(event) =>
                        edit(item.product_url, { title: event.target.value })
                      }
                    />
                  </label>
                  <a
                    className="mt-2 inline-block text-violet-400"
                    href={item.product_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Conferir produto na SHEIN
                  </a>
                </div>
              </div>
              <div className="grid min-w-0 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <label>
                  Preço atual (R$)
                  <input
                    className="input mt-2 w-full"
                    type="number"
                    min="0.01"
                    step="0.01"
                    disabled={busy || Boolean(returnBatch)}
                    value={item.price || ""}
                    onChange={(event) =>
                      edit(item.product_url, {
                        price: event.target.value || null,
                      })
                    }
                  />
                </label>
                <label>
                  Preço original (R$)
                  {item.original_price_estimated && (
                    <span className="muted"> · estimado pelo desconto</span>
                  )}
                  <input
                    className="input mt-2 w-full"
                    type="number"
                    min="0.01"
                    step="0.01"
                    disabled={busy || Boolean(returnBatch)}
                    value={item.original_price || ""}
                    onChange={(event) =>
                      edit(item.product_url, {
                        original_price: event.target.value || null,
                      })
                    }
                  />
                </label>
                <label>
                  Desconto (%)
                  <input
                    className="input mt-2 w-full"
                    type="number"
                    min="0"
                    max="100"
                    disabled={busy || Boolean(returnBatch)}
                    value={item.discount_percentage}
                    onChange={(event) =>
                      edit(item.product_url, {
                        discount_percentage: Number(event.target.value),
                      })
                    }
                  />
                </label>
                <label>
                  Categoria
                  <input
                    className="input mt-2 w-full"
                    list="shein-departments"
                    disabled={busy || Boolean(returnBatch)}
                    maxLength={150}
                    value={item.category_name}
                    onChange={(event) =>
                      edit(item.product_url, {
                        category_name: event.target.value,
                      })
                    }
                  />
                </label>
              </div>
              <p className="muted text-sm">
                {item.sales_count === null
                  ? "Vendas indisponíveis"
                  : `${item.sales_count.toLocaleString("pt-BR")}+ vendidos`}
                {item.national_shipping ? " · Envio nacional" : ""}
              </p>
              {item.share_text && (
                <div className="space-y-3">
                  <label className="block">
                    Link afiliado retornado pelo Ganhe
                    <input
                      className="mt-2"
                      readOnly
                      value={item.affiliate_url || ""}
                    />
                  </label>
                  <details>
                    <summary className="cursor-pointer">
                      Ver mensagem gerada pela SHEIN
                    </summary>
                    <p className="mt-3 whitespace-pre-wrap break-words text-sm">
                      {item.share_text}
                    </p>
                  </details>
                </div>
              )}
            </article>
          ))}
          {!filtered.length && (
            <p className="muted">Nenhum produto corresponde aos filtros.</p>
          )}
        </>
      )}
      <datalist id="shein-departments">
        {departments.map((name) => (
          <option key={name} value={name} />
        ))}
      </datalist>
    </div>
  );
}
