"use client";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Clock3,
  Save,
  Sparkles,
  Zap,
} from "lucide-react";
import { PurpleSelect } from "@/components/purple-select";
import { DestinationPicker } from "@/components/destination-picker";
import { api } from "@/lib/api";

type Settings = {
  operation_mode: string;
  run_all_day: boolean;
  enabled: boolean;
  minimum_interval_minutes: number;
  maximum_interval_minutes: number;
  hourly_limit: number;
  allowed_start_minute: number;
  allowed_end_minute: number;
  minimum_offer_score: number;
  copy_style: string;
  repeat_block_days: number;
};
type AutomationStatus = {
  last_scan_at: string | null;
  next_scan_at: string | null;
  last_send_at: string | null;
  next_send_earliest_at: string | null;
  next_send_latest_at: string | null;
  worker_online: boolean;
  scheduler_online: boolean;
  rejection_reasons: Record<string, number>;
  errors: {
    id: string;
    message: string;
    details: Record<string, unknown>;
    created_at: string;
  }[];
};
type Rule = {
  id: string;
  name: string;
  marketplace: string;
  enabled: boolean;
  categories: string[];
  required_keywords: string[];
  blocked_keywords: string[];
  filters: Record<string, unknown>;
  minimum_discount: number;
  minimum_rating: number | null;
  minimum_sales: number;
  minimum_price: number | null;
  maximum_price: number | null;
  run_every_minutes: number;
  bot_id: string | null;
  destination_id: string | null;
  destination_ids: string[];
};
type Destination = {
  id: string;
  bot_id: string;
  name: string;
  bot_can_post: boolean;
};
type Category = { external_id: string | null; name: string };
const hhmm = (minutes: number) =>
  `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
const minuteOfDay = (value: string) => {
  const [h, m] = value.split(":").map(Number);
  return h * 60 + m;
};
const parseNumber = (value: FormDataEntryValue | null) => {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const parsed = Number(
    raw
      .replace(/[^\d,.-]/g, "")
      .replace(/\./g, "")
      .replace(",", "."),
  );
  return Number.isFinite(parsed) ? parsed : null;
};
const formatMoney = (value: number | null) =>
  value == null
    ? ""
    : new Intl.NumberFormat("pt-BR", {
        style: "currency",
        currency: "BRL",
      }).format(value);
function MoneyInput({ name, value }: { name: string; value: number | null }) {
  return (
    <input
      name={name}
      inputMode="decimal"
      defaultValue={formatMoney(value)}
      placeholder="R$ 0,00"
      onFocus={(e) =>
        (e.currentTarget.value = e.currentTarget.value.replace(/[^\d,]/g, ""))
      }
      onBlur={(e) =>
        (e.currentTarget.value = formatMoney(
          parseNumber(e.currentTarget.value),
        ))
      }
    />
  );
}

export default function Automation() {
  const qc = useQueryClient(),
    [categoryMode, setCategoryMode] = useState<string | null>(null);
  const [selectedDestinations, setSelectedDestinations] = useState<
    string[] | null
  >(null);
  const [deliveryMode, setDeliveryMode] = useState<string | null>(null);
  const settings = useQuery({
    queryKey: ["automation"],
    queryFn: () => api<Settings>("/automation/settings"),
  });
  const rules = useQuery({
    queryKey: ["rules"],
    queryFn: () => api<Rule[]>("/mining-rules"),
  });
  const destinations = useQuery({
    queryKey: ["destinations"],
    queryFn: () => api<Destination[]>("/telegram-destinations"),
  });
  const categories = useQuery({
    queryKey: ["categories", "shopee"],
    queryFn: () =>
      api<Category[]>("/marketplace-categories?marketplace=shopee"),
  });
  const runtime = useQuery({
    queryKey: ["automation-status"],
    queryFn: () => api<AutomationStatus>("/automation/status"),
    refetchInterval: 10000,
  });
  const save = useMutation({
    mutationFn: async ({
      continuous,
      rule,
      id,
    }: {
      continuous: unknown;
      rule: unknown;
      id: string;
    }) => {
      await api(`/mining-rules/${id}`, {
        method: "PUT",
        body: JSON.stringify(rule),
      });
      return api("/automation/settings/continuous", {
        method: "PUT",
        body: JSON.stringify(continuous),
      });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["automation"] });
      qc.invalidateQueries({ queryKey: ["rules"] });
      qc.invalidateQueries({ queryKey: ["automation-status"] });
    },
  });
  const data = settings.data,
    rule = rules.data?.[0];
  useEffect(() => {
    if (rule && selectedDestinations === null) {
      setSelectedDestinations(
        rule.destination_ids?.length
          ? rule.destination_ids
          : rule.destination_id
            ? [rule.destination_id]
            : [],
      );
    }
  }, [rule, selectedDestinations]);
  if (!data || !rule) return <p className="muted">Carregando automação...</p>;
  const mode = categoryMode ?? String(rule.filters.category_mode ?? "random");
  const routing =
    deliveryMode ?? String(rule.filters.delivery_mode ?? "review");
  return (
    <>
      <div className="mb-8">
        <p className="eyebrow">Central de controle</p>
        <h1 className="mt-2 flex items-center gap-3 text-3xl font-black">
          <Zap className="text-violet-400" />
          Mineração recorrente Shopee
        </h1>
        <p className="muted mt-2">
          Configure a busca de ofertas e escolha o destino dos resultados.
        </p>
      </div>
      <RuntimePanel status={runtime.data} />
      <form
        className="card grid gap-7"
        onSubmit={(e) => {
          e.preventDefault();
          const v = new FormData(e.currentTarget),
            chosenDestinations = selectedDestinations ?? [],
            destination = destinations.data?.find(
              (x) => x.id === chosenDestinations[0],
            ),
            selected = categories.data?.find(
              (x) => (x.external_id ?? x.name) === v.get("category"),
            ),
            minPrice = parseNumber(v.get("minimum_price")),
            maxPrice = parseNumber(v.get("maximum_price"));
          save.mutate({
            id: rule.id,
            continuous: {
              enabled: data.enabled,
              operation_mode: data.operation_mode,
              minimum_interval_minutes: data.minimum_interval_minutes,
              maximum_interval_minutes: data.maximum_interval_minutes,
              hourly_limit: data.hourly_limit,
              run_all_day: data.run_all_day,
              allowed_start_minute: data.allowed_start_minute,
              allowed_end_minute: data.allowed_end_minute,
              ai_enabled: false,
              minimum_offer_score: Number(v.get("minimum_offer_score")),
              copy_style: v.get("copy_style"),
              repeat_block_days: Number(v.get("repeat_block_days")),
            },
            rule: {
              ...rule,
              name: "Automação inteligente",
              marketplace: "shopee",
              enabled: true,
              categories:
                mode === "specific" && selected
                  ? [selected.external_id ?? selected.name]
                  : [],
              required_keywords: [],
              blocked_keywords: [],
              minimum_price: minPrice,
              maximum_price: maxPrice,
              minimum_discount: Number(v.get("minimum_discount")),
              minimum_sales: Number(v.get("minimum_sales")),
              minimum_rating: Number(v.get("minimum_rating")),
              run_every_minutes: Number(v.get("scan_interval")),
              bot_id: destination?.bot_id ?? null,
              destination_id: destination?.id ?? null,
              destination_ids: chosenDestinations,
              filters: {
                mining_enabled: v.get("enabled") === "on",
                delivery_mode: routing,
                category_mode: mode,
                category_name: mode === "specific" ? selected?.name : null,
                product_cat_id:
                  mode === "specific" ? selected?.external_id : null,
                minimum_price: minPrice,
                maximum_price: maxPrice,
                minimum_discount: Number(v.get("minimum_discount")),
                minimum_sales: Number(v.get("minimum_sales")),
                minimum_rating: Number(v.get("minimum_rating")),
                minimum_commission_rate: Number(
                  v.get("minimum_commission_rate"),
                ),
                minimum_commission_value: parseNumber(
                  v.get("minimum_commission_value"),
                ),
                prefer_key_sellers: true,
                sort_by: "relevance",
              },
            },
          });
        }}
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex gap-3">
            <Sparkles className="text-emerald-400" />
            <div>
              <h2 className="font-bold">Automação inteligente</h2>
              <p className="muted mt-1 text-xs">
                Por padrão prioriza iPhones, consoles, TVs, air fryers e itens
                fitness com boas vendas, avaliações e retorno.
              </p>
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              className="h-5 w-5"
              name="enabled"
              type="checkbox"
              defaultChecked={Boolean(
                rule.filters.mining_enabled ?? data.enabled,
              )}
            />
            Ativa
          </label>
        </div>
        <label>
          <span className="label">Destino das ofertas mineradas</span>
          <select
            value={routing}
            onChange={(e) => setDeliveryMode(e.target.value)}
          >
            <option value="review">
              Enviar para fila de revisão na Automação
            </option>
            <option value="direct">Postar diretamente nos grupos</option>
          </select>
        </label>
        <section>
          <h3 className="mb-3 font-bold">Seleção das ofertas</h3>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            <label>
              <span className="label">Categorias</span>
              <PurpleSelect
                ariaLabel="Categorias"
                name="category_mode"
                value={mode}
                onChange={setCategoryMode}
                options={[
                  {
                    value: "random",
                    label: "Categorias relevantes aleatórias",
                  },
                  { value: "specific", label: "Categoria específica" },
                ]}
              />
            </label>
            {mode === "specific" && (
              <label>
                <span className="label">Categoria específica</span>
                <PurpleSelect
                  ariaLabel="Categoria específica"
                  name="category"
                  defaultValue={rule.categories[0] ?? ""}
                  options={(categories.data ?? []).map((x) => ({
                    value: x.external_id ?? x.name,
                    label: x.name,
                  }))}
                />
              </label>
            )}
            <label>
              <span className="label">Preço mínimo</span>
              <MoneyInput name="minimum_price" value={rule.minimum_price} />
            </label>
            <label>
              <span className="label">Preço máximo</span>
              <MoneyInput name="maximum_price" value={rule.maximum_price} />
            </label>
            <Percent
              name="minimum_discount"
              label="Desconto mínimo"
              value={rule.minimum_discount ?? 10}
            />
            <label>
              <span className="label">Compras mínimas</span>
              <input
                name="minimum_sales"
                type="number"
                min="0"
                defaultValue={rule.minimum_sales ?? 100}
              />
            </label>
            <label>
              <span className="label">Avaliação mínima</span>
              <input
                name="minimum_rating"
                type="number"
                min="0"
                max="5"
                step="0.1"
                defaultValue={rule.minimum_rating ?? 4.5}
              />
            </label>
            <Percent
              name="minimum_commission_rate"
              label="Comissão mínima"
              value={Number(rule.filters.minimum_commission_rate ?? 0)}
            />
            <label>
              <span className="label">Retorno mínimo</span>
              <MoneyInput
                name="minimum_commission_value"
                value={Number(rule.filters.minimum_commission_value ?? 10)}
              />
            </label>
            <label>
              <span className="label">Score mínimo de relevância</span>
              <input
                name="minimum_offer_score"
                type="number"
                min="0"
                max="100"
                defaultValue={data.minimum_offer_score ?? 70}
              />
            </label>
          </div>
        </section>
        <section>
          <h3 className="mb-3 font-bold">Frequência de busca e grupos</h3>
          <p className="muted mb-4 text-sm">
            Os horários de publicação são gerenciados na tela Automação.
          </p>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            <Timed
              name="scan_interval"
              label="Buscar novas ofertas a cada"
              value={rule.run_every_minutes ?? 30}
            />
            <label>
              <span className="label">Não repetir no mesmo grupo por</span>
              <input
                name="repeat_block_days"
                type="number"
                min="0"
                max="365"
                defaultValue={data.repeat_block_days ?? 30}
              />
              <span className="muted mt-1 block text-xs">
                dias · use 0 para permitir repetição
              </span>
            </label>
            <div className="md:col-span-2">
              <DestinationPicker
                destinations={destinations.data ?? []}
                selected={selectedDestinations ?? []}
                onChange={setSelectedDestinations}
              />
            </div>
            <label>
              <span className="label">Estilo da mensagem</span>
              <PurpleSelect
                ariaLabel="Estilo"
                name="copy_style"
                defaultValue={data.copy_style}
                options={[
                  { value: "casual", label: "Casual" },
                  { value: "serious", label: "Sério" },
                  { value: "funny", label: "Divertido" },
                  { value: "minimalist", label: "Minimalista" },
                ]}
              />
            </label>
          </div>
        </section>
        {save.error && (
          <p className="text-sm text-rose-400">{save.error.message}</p>
        )}
        {save.isSuccess && (
          <p className="status-ok text-sm">
            Configuração salva. Acompanhe a revisão e a fila na Automação e os
            envios nos logs.
          </p>
        )}
        <button
          className="btn"
          disabled={
            save.isPending ||
            (routing === "direct" && !selectedDestinations?.length)
          }
        >
          <Save size={17} />
          {save.isPending ? "Salvando..." : "Salvar mineração"}
        </button>
      </form>
    </>
  );
}
function RuntimePanel({ status }: { status: AutomationStatus | undefined }) {
  const date = (value: string | null) =>
    value ? new Date(value).toLocaleString("pt-BR") : "Ainda não registrado";
  const reasons = Object.entries(status?.rejection_reasons ?? {});
  return (
    <section className="card mb-6 grid gap-5">
      <div className="flex items-center gap-2 font-bold">
        <Activity size={18} className="text-emerald-400" />
        Saúde e atividade da automação
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Metric
          label="Última mineração"
          value={date(status?.last_scan_at ?? null)}
        />
        <Metric
          label="Próxima mineração"
          value={date(status?.next_scan_at ?? null)}
        />
        <Metric
          label="Último envio"
          value={date(status?.last_send_at ?? null)}
        />
        <Metric
          label="Próximo envio estimado"
          value={
            status?.next_send_earliest_at
              ? `${date(status.next_send_earliest_at)} até ${date(status.next_send_latest_at)}`
              : "Aguardando primeiro envio"
          }
        />
      </div>
      <div className="flex flex-wrap gap-3">
        <Health label="Worker" online={!!status?.worker_online} />
        <Health label="Scheduler" online={!!status?.scheduler_online} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-bold">
            <Clock3 size={15} />
            Motivos da última rejeição
          </h3>
          {reasons.length ? (
            <div className="flex flex-wrap gap-2">
              {reasons.map(([reason, count]) => (
                <span
                  key={reason}
                  className="rounded-full border border-violet-400/20 bg-violet-400/10 px-3 py-1 text-xs"
                >
                  {reason}: {count}
                </span>
              ))}
            </div>
          ) : (
            <p className="muted text-xs">
              Nenhuma rejeição registrada na última mineração.
            </p>
          )}
        </div>
        <div>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-bold">
            <AlertTriangle size={15} />
            Erros recentes
          </h3>
          {status?.errors.length ? (
            <div className="grid gap-1">
              {status.errors.slice(0, 3).map((error) => (
                <p className="text-xs text-rose-300" key={error.id}>
                  {date(error.created_at)} · {error.message}
                  {error.details.error
                    ? `: ${String(error.details.error)}`
                    : ""}
                </p>
              ))}
            </div>
          ) : (
            <p className="muted text-xs">
              Nenhum erro recente do Telegram ou marketplace.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-violet-400/15 bg-violet-500/5 p-3">
      <span className="muted text-xs">{label}</span>
      <p className="mt-1 text-sm font-semibold">{value}</p>
    </div>
  );
}
function Health({ label, online }: { label: string; online: boolean }) {
  return (
    <span
      className={`rounded-full border px-3 py-1 text-xs font-bold ${online ? "border-emerald-400/25 bg-emerald-400/10 text-emerald-300" : "border-rose-400/25 bg-rose-400/10 text-rose-300"}`}
    >
      {label}: {online ? "online" : "sem sinal"}
    </span>
  );
}

function Percent({
  name,
  label,
  value,
}: {
  name: string;
  label: string;
  value: number;
}) {
  return (
    <label>
      <span className="label">{label}</span>
      <div className="relative">
        <input
          className="pr-10"
          name={name}
          type="number"
          min="0"
          max="100"
          step="0.1"
          defaultValue={value}
        />
        <span className="pointer-events-none absolute right-4 top-3.5 text-zinc-400">
          %
        </span>
      </div>
    </label>
  );
}
function Timed({
  name,
  label,
  value,
}: {
  name: string;
  label: string;
  value: number;
}) {
  return (
    <label>
      <span className="label">{label}</span>
      <input
        name={name}
        type="number"
        min="1"
        max="10080"
        defaultValue={value}
      />
      <span className="muted mt-1 block text-xs">minutos</span>
    </label>
  );
}
