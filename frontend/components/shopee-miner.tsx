"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Filter, Play } from "lucide-react";
import { api } from "@/lib/api";
import { PurpleSelect } from "@/components/purple-select";
import { DestinationPicker } from "@/components/destination-picker";
import { ShopeeCsvImport } from "@/components/shopee-csv-import";
import { ShopeeLinkImport } from "@/components/shopee-link-import";

type MarketplaceCategory = {
  id: string;
  marketplace: string;
  external_id: string | null;
  slug: string;
  name: string;
  sort_order: number;
};
type MiningResponse = {
  rules_run: number;
  found: number;
  accepted: number;
  sent: number;
  failures: unknown[];
  created_default: boolean;
  requested_limit: number;
  search_mode: string;
  candidate_ids: string[];
  warnings?: string[];
  products?: { id: string; title: string; product_url: string }[];
};
type Destination = { id: string; name: string; bot_can_post: boolean };

export default function ShopeeMiner() {
  const [selectedLinks, setSelectedLinks] = useState<string[]>([]);
  const [copyMessage, setCopyMessage] = useState("");
  const [deliveryMode, setDeliveryMode] = useState<"review" | "direct">(
    "review",
  );
  const [limit, setLimit] = useState(100);
  const [searchMode, setSearchMode] = useState<"automatic" | "filtered">(
    "automatic",
  );
  const [filters, setFilters] = useState({
    marketplace: "shopee",
    product_type: "",
    category: "",
    store: "",
    minimum_price: "",
    maximum_price: "",
    minimum_discount: "",
    minimum_sales: "",
    minimum_rating: "",
    minimum_commission_rate: "",
    minimum_commission_value: "",
    discount_mode: "all",
    sort_by: "relevance",
    only_main_product: false,
    prefer_key_sellers: true,
  });
  const [selectedDestinations, setSelectedDestinations] = useState<string[]>(
    [],
  );
  const qc = useQueryClient();
  const destinations = useQuery({
    queryKey: ["destinations"],
    queryFn: () => api<Destination[]>("/telegram-destinations"),
  });
  const categories = useQuery({
    queryKey: ["marketplace-categories", "shopee"],
    queryFn: () =>
      api<MarketplaceCategory[]>("/marketplace-categories?marketplace=shopee"),
  });
  const mine = useMutation({
    mutationFn: ({ query }: { query?: string }) => {
      const phoneSearch = /(iphone|celular|smartphone)/i.test(query ?? "");
      const selectedFilters = query
        ? {
            ...filters,
            marketplace: "shopee",
            product_type: query,
            category: phoneSearch
              ? "Celulares e Dispositivos"
              : filters.category,
            sort_by: "relevance",
          }
        : filters;
      const mode = query ? "filtered" : searchMode;
      return api<MiningResponse>("/mining-rules/run-enabled", {
        method: "POST",
        body: JSON.stringify({
          limit,
          force_review: true,
          delivery_mode: deliveryMode,
          destination_ids: selectedDestinations,
          search_mode: mode,
          ...(mode === "filtered"
            ? Object.fromEntries(
                Object.entries(selectedFilters).map(([key, value]) => [
                  key,
                  value === ""
                    ? null
                    : [
                          "minimum_price",
                          "maximum_price",
                          "minimum_discount",
                          "minimum_sales",
                          "minimum_rating",
                          "minimum_commission_rate",
                          "minimum_commission_value",
                        ].includes(key)
                      ? Number(value)
                      : value,
                ]),
              )
            : {}),
        }),
      });
    },
    onSuccess: (result) => {
      setSelectedLinks((result.products ?? []).map(product => product.id));
      setCopyMessage("");
      qc.invalidateQueries({ queryKey: ["candidates"] });
      qc.invalidateQueries({ queryKey: ["publication-queue"] });
    },
  });
  const products = (mine.data?.products ?? []).filter(product => /^https?:\/\//.test(product.product_url));
  const links = [...new Set(products.filter(product => selectedLinks.includes(product.id)).map(product => product.product_url))].join("\n");
  return (
    <>
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Curadoria</p>
          <h1 className="mt-2 text-3xl font-black">Minerador Shopee</h1>
          <p className="muted mt-2">
            Busque ofertas e escolha entre revisar na Automação ou postar
            diretamente nos grupos.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="w-40">
            <span className="label">Quantidade</span>
            <input
              type="number"
              min={1}
              max={200}
              value={limit}
              onChange={(e) =>
                setLimit(
                  Math.min(200, Math.max(1, Number(e.target.value) || 1)),
                )
              }
            />
          </label>

          <button
            className="btn"
            disabled={
              mine.isPending ||
              (deliveryMode === "direct" && !selectedDestinations.length)
            }
            onClick={() => mine.mutate({})}
          >
            <Play size={18} />
            {mine.isPending ? "Minerando ofertas..." : "Iniciar mineração"}
          </button>
        </div>
      </div>
      <section className="card space-y-3">
        <h2 className="font-bold">Extensão para copiar links da Shopee</h2>
        <p className="muted text-sm">Capture até 50 links por página. Copie tudo ou use lotes de 5, confirmando cada colagem dentro da extensão.</p>
        <a className="btn-secondary" href="/extensions/ofertabot-mercado-livre.zip?v=1.4.1" download>Baixar extensão v1.4.1 para Chrome / Edge</a>
        <p className="muted text-xs">Extraia o ZIP, abra chrome://extensions ou edge://extensions, ative o modo do desenvolvedor e carregue a pasta extraída. Para atualizar, substitua os arquivos da pasta instalada e clique em Recarregar.</p>
      </section>
      <ShopeeLinkImport />
      <ShopeeCsvImport />
      <section className="card mb-6 space-y-4">
        <label>
          <span className="label">Destino das ofertas mineradas</span>
          <select
            value={deliveryMode}
            onChange={(e) =>
              setDeliveryMode(e.target.value as "review" | "direct")
            }
          >
            <option value="review">Enviar para fila de revisão</option>
            <option value="direct">Postar diretamente nos grupos</option>
          </select>
        </label>
        {deliveryMode === "direct" && (
          <DestinationPicker
            destinations={destinations.data ?? []}
            selected={selectedDestinations}
            onChange={setSelectedDestinations}
          />
        )}
        <a href="/shopee/configuracao" className="text-violet-400 underline">
          Configurar mineração recorrente
        </a>
      </section>
      <section className="card relative z-20 mb-6 overflow-visible">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Filter size={18} className="text-violet-300" />
            <div>
              <b>Modo de busca</b>
              <p className="muted text-xs">
                Use suas fontes automáticas ou refine esta mineração.
              </p>
            </div>
          </div>
          <div className="flex rounded-xl border border-violet-400/20 p-1">
            <button
              className={
                searchMode === "automatic"
                  ? "btn px-4 py-2"
                  : "px-4 py-2 text-sm"
              }
              onClick={() => setSearchMode("automatic")}
            >
              Automática
            </button>
            <button
              className={
                searchMode === "filtered"
                  ? "btn px-4 py-2"
                  : "px-4 py-2 text-sm"
              }
              onClick={() => setSearchMode("filtered")}
            >
              Com filtros
            </button>
          </div>
        </div>
        {searchMode === "filtered" && (
          <div className="mt-5 grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <label>
              <span className="label">Marketplace</span>
              <PurpleSelect
                ariaLabel="Selecionar marketplace"
                value={filters.marketplace}
                onChange={(marketplace) =>
                  setFilters({ ...filters, marketplace, category: "" })
                }
                options={[{ value: "shopee", label: "Shopee" }]}
              />
            </label>
            <label>
              <span className="label">Tipo de produto</span>
              <input
                value={filters.product_type}
                onChange={(e) =>
                  setFilters({ ...filters, product_type: e.target.value })
                }
                placeholder="Ex.: smartphone, beleza"
              />
            </label>
            <label>
              <span className="label">Categoria</span>
              <PurpleSelect
                ariaLabel="Selecionar categoria"
                value={filters.category}
                onChange={(category) => setFilters({ ...filters, category })}
                disabled={categories.isLoading}
                options={[
                  {
                    value: "",
                    label: categories.isLoading
                      ? "Carregando categorias..."
                      : "Todas as categorias",
                  },
                  ...(categories.data ?? []).map((category) => ({
                    value: category.name,
                    label: category.name,
                  })),
                ]}
              />
            </label>
            <label>
              <span className="label">Melhor loja</span>
              <input
                value={filters.store}
                onChange={(e) =>
                  setFilters({ ...filters, store: e.target.value })
                }
                placeholder="Nome ou ID da loja"
              />
            </label>
            <label>
              <span className="label">Preço mínimo</span>
              <input
                type="number"
                min="0"
                step="0.01"
                value={filters.minimum_price}
                onChange={(e) =>
                  setFilters({ ...filters, minimum_price: e.target.value })
                }
                placeholder="R$ 0,00"
              />
            </label>
            <label>
              <span className="label">Preço máximo</span>
              <input
                type="number"
                min="0"
                step="0.01"
                value={filters.maximum_price}
                onChange={(e) =>
                  setFilters({ ...filters, maximum_price: e.target.value })
                }
                placeholder="Sem limite"
              />
            </label>
            <label>
              <span className="label">Desconto mínimo (%)</span>
              <input
                type="number"
                min="0"
                max="100"
                value={filters.minimum_discount}
                onChange={(e) =>
                  setFilters({ ...filters, minimum_discount: e.target.value })
                }
              />
            </label>
            <label>
              <span className="label">Mínimo de compras</span>
              <input
                type="number"
                min="0"
                value={filters.minimum_sales}
                onChange={(e) =>
                  setFilters({ ...filters, minimum_sales: e.target.value })
                }
              />
            </label>
            <label>
              <span className="label">Avaliação mínima</span>
              <input
                type="number"
                min="0"
                max="5"
                step="0.1"
                value={filters.minimum_rating}
                onChange={(e) =>
                  setFilters({ ...filters, minimum_rating: e.target.value })
                }
                placeholder="Ex.: 4.5"
              />
            </label>
            <label>
              <span className="label">Comissão mínima (%)</span>
              <input
                type="number"
                min="0"
                max="100"
                step="0.1"
                value={filters.minimum_commission_rate}
                onChange={(e) =>
                  setFilters({
                    ...filters,
                    minimum_commission_rate: e.target.value,
                  })
                }
              />
            </label>
            <label>
              <span className="label">Retorno mínimo (R$)</span>
              <input
                type="number"
                min="0"
                step="0.01"
                value={filters.minimum_commission_value}
                onChange={(e) =>
                  setFilters({
                    ...filters,
                    minimum_commission_value: e.target.value,
                  })
                }
              />
            </label>
            <label>
              <span className="label">Desconto</span>
              <PurpleSelect
                ariaLabel="Filtrar produtos por desconto"
                value={filters.discount_mode}
                onChange={(discount_mode) =>
                  setFilters({ ...filters, discount_mode })
                }
                options={[
                  { value: "all", label: "Com ou sem desconto" },
                  { value: "with_discount", label: "Somente com desconto" },
                  { value: "without_discount", label: "Somente sem desconto" },
                ]}
              />
            </label>
            <label>
              <span className="label">Ordenar por</span>
              <PurpleSelect
                ariaLabel="Ordenar produtos da Shopee"
                value={filters.sort_by}
                onChange={(sort_by) => setFilters({ ...filters, sort_by })}
                options={[
                  { value: "relevance", label: "Mais relevantes" },
                  { value: "popular", label: "Mais populares" },
                  { value: "recent", label: "Mais recentes" },
                  { value: "featured", label: "Em destaque" },
                  { value: "commission", label: "Melhor retorno" },
                  { value: "rating", label: "Melhor avaliação" },
                  { value: "discount", label: "Maior desconto" },
                  { value: "price_asc", label: "Menor preço" },
                ]}
              />
            </label>
            <label className="flex items-center gap-3 rounded-xl border border-violet-400/15 p-3">
              <input
                className="h-4 w-4"
                type="checkbox"
                checked={filters.only_main_product}
                onChange={(e) =>
                  setFilters({
                    ...filters,
                    only_main_product: e.target.checked,
                  })
                }
              />
              <span>
                <b className="text-sm">Somente produto principal</b>
                <span className="muted block text-xs">
                  Oculta acessórios nesta busca
                </span>
              </span>
            </label>
            <label className="flex items-center gap-3 rounded-xl border border-violet-400/15 p-3">
              <input
                className="h-4 w-4"
                type="checkbox"
                checked={filters.prefer_key_sellers}
                onChange={(e) =>
                  setFilters({
                    ...filters,
                    prefer_key_sellers: e.target.checked,
                  })
                }
              />
              <span>
                <b className="text-sm">Preferir lojas qualificadas</b>
                <span className="muted block text-xs">
                  Prioriza vendedores-chave
                </span>
              </span>
            </label>
          </div>
        )}
      </section>
      {mine.data && (
        <div className="mb-6 space-y-2">
          {products.length > 0 && <section className="card space-y-4" aria-label="Copiar links dos produtos Shopee">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="font-bold">Links dos produtos minerados</h2>
                <p className="muted mt-1 text-sm">Copie os links dos produtos aceitos, um por linha, para usar no gerador de afiliados da Shopee.</p>
              </div>
              <button type="button" className="btn-secondary" disabled={!links || mine.isPending}
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(links);
                    setCopyMessage("Links copiados na ordem da mineração.");
                  } catch {
                    setCopyMessage("Não foi possível copiar automaticamente. Selecione e copie os links no campo abaixo.");
                  }
                }}><Copy size={16} />Copiar links ({links ? links.split("\n").length : 0})</button>
            </div>
            <button type="button" className="btn-secondary" disabled={mine.isPending}
              onClick={() => { setSelectedLinks(products.every(product => selectedLinks.includes(product.id)) ? [] : products.map(product => product.id)); setCopyMessage(""); }}>
              {products.every(product => selectedLinks.includes(product.id)) ? "Desmarcar todos" : "Selecionar todos"}
            </button>
            <div className="max-h-64 space-y-2 overflow-y-auto">
              {products.map(product => <label key={product.id} className="flex items-start gap-3 rounded-xl border border-[var(--line)] p-3 text-sm">
                <input type="checkbox" className="mt-1 h-4 w-4" disabled={mine.isPending} checked={selectedLinks.includes(product.id)}
                  onChange={event => { setSelectedLinks(ids => event.target.checked ? [...ids, product.id] : ids.filter(id => id !== product.id)); setCopyMessage(""); }} />
                <span className="min-w-0 break-words">{product.title}</span>
              </label>)}
            </div>
            <label className="block"><span className="label">Links selecionados</span>
              <textarea readOnly rows={4} value={links} onFocus={event => event.currentTarget.select()} />
            </label>
            {copyMessage && <p role="status" className="muted text-sm">{copyMessage}</p>}
          </section>}
          <div className="status-ok rounded-xl p-4 text-sm">
            {mine.data.created_default && "Fonte padrão criada. "}Mineração
            concluída: {mine.data.rules_run} fonte(s), {mine.data.found}{" "}
            encontrada(s), {mine.data.accepted} aceita(s) e {mine.data.sent}{" "}
            enviada(s) ao grupo.
          </div>
          {mine.data.warnings?.map((warning) => (
            <p
              key={warning}
              role="status"
              className="status-warn rounded-xl p-4 text-sm"
            >
              {warning}
            </p>
          ))}
        </div>
      )}
      {mine.error && (
        <div className="mb-6 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-300">
          {mine.error.message}
        </div>
      )}
      <a href="/automation" className="btn-secondary">
        Abrir fila de revisão na Automação
      </a>
    </>
  );
}
