export type QueueOrder =
  | "fifo"
  | "random"
  | "price_asc"
  | "price_desc"
  | "masculine"
  | "feminine";

export const queueOrderOptions: { value: QueueOrder; label: string }[] = [
  { value: "fifo", label: "Ordem de chegada" },
  { value: "random", label: "Ordem aleatória" },
  { value: "price_asc", label: "Mais baratos primeiro" },
  { value: "price_desc", label: "Mais caros primeiro" },
  { value: "masculine", label: "Priorizar itens masculinos" },
  { value: "feminine", label: "Priorizar itens femininos" },
];

export type QueueOrderItem = {
  id: string;
  title: string;
  category?: string | null;
  current_price?: string | number | null;
  marketplace: string;
  priority: number;
  status: string;
  scheduled_for?: string | null;
  available_at?: string | null;
  created_at?: string | null;
};

const genderTerms = {
  masculine: /\b(?:masculin[oa]s?|homens?|men|man)\b/,
  feminine: /\b(?:feminin[oa]s?|mulheres?|women|woman|ladies)\b/,
};

function randomKey(identity: string) {
  let value = 2166136261;
  for (let index = 0; index < identity.length; index += 1) {
    value = Math.imul(value ^ identity.charCodeAt(index), 16777619) >>> 0;
  }
  return value;
}

function orderKey(item: QueueOrderItem, order: QueueOrder, seed: string) {
  if (order === "random") return randomKey(seed ? `${seed}:${item.id}` : item.id);
  if (order === "price_asc" || order === "price_desc") {
    const price = item.current_price == null ? Number.NaN : Number(item.current_price);
    if (!Number.isFinite(price)) return Number.MAX_VALUE;
    return order === "price_asc" ? price : -price;
  }
  if (order === "masculine" || order === "feminine") {
    const text = `${item.title} ${item.category ?? ""}`
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLocaleLowerCase();
    return genderTerms[order].test(text) ? 0 : 1;
  }
  return 0;
}

function timestamp(value?: string | null) {
  const parsed = value ? Date.parse(value) : 0;
  return Number.isFinite(parsed) ? parsed : 0;
}

export function sortQueueItems<T extends QueueOrderItem>(
  items: T[],
  order: QueueOrder,
  preferredMarketplace = "none",
  seed = "",
) {
  const now = Date.now();
  return [...items].sort((left, right) => {
    const leftSchedule = timestamp(left.scheduled_for);
    const rightSchedule = timestamp(right.scheduled_for);
    const leftIsScheduled = left.status === "pending" && leftSchedule > now;
    const rightIsScheduled = right.status === "pending" && rightSchedule > now;
    if (leftIsScheduled && rightIsScheduled && leftSchedule !== rightSchedule) {
      return leftSchedule - rightSchedule;
    }

    if (left.priority !== right.priority) return right.priority - left.priority;
    const leftPreferred = left.marketplace === preferredMarketplace ? 1 : 0;
    const rightPreferred = right.marketplace === preferredMarketplace ? 1 : 0;
    if (leftPreferred !== rightPreferred) return rightPreferred - leftPreferred;

    const orderDifference = orderKey(left, order, seed) - orderKey(right, order, seed);
    if (orderDifference) return orderDifference;
    return (
      timestamp(left.available_at ?? left.created_at) -
        timestamp(right.available_at ?? right.created_at) ||
      timestamp(left.created_at) - timestamp(right.created_at)
    );
  });
}
