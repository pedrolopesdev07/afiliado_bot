"use client";

import { useQuery } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  FileClock,
  RefreshCw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { PurpleSelect } from "@/components/purple-select";

import HistoryCleanup from "@/components/history-cleanup";
import TaskMaintenance from "@/components/task-maintenance";
import WhatsAppOfferLogs from "@/components/whatsapp-offer-logs";

type OfferLog = {
  id: string;
  name: string;
  value: string;
  status: "published" | "not_published";
  mined_at: string;
  posted_at: string | null;
  potential_return: string | null;
  bot_id: string | null;
  bot_name: string | null;
  destination_id: string | null;
  destination_name: string | null;
};
type Bot = { id: string; name: string };
type Destination = { id: string; bot_id: string; name: string };

const money = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
});
const dateTime = new Intl.DateTimeFormat("pt-BR", {
  dateStyle: "short",
  timeStyle: "short",
});
const PAGE_SIZE = 10;
const localDate = (value: string) => {
  const date = new Date(value);
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

export default function Logs() {
  const [source, setSource] = useState("all");
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("source") === "whatsapp") setSource("whatsapp");
  }, []);
  const logs = useQuery({
    enabled: source !== "whatsapp",
    queryKey: ["logs"],
    queryFn: () => api<OfferLog[]>("/logs"),
    refetchInterval: 60000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: "always",
    staleTime: 0,
  });
  const bots = useQuery({
    queryKey: ["bots"],
    queryFn: () => api<Bot[]>("/bots"),
  });
  const destinations = useQuery({
    queryKey: ["telegram-destinations"],
    queryFn: () => api<Destination[]>("/telegram-destinations"),
  });
  const [search, setSearch] = useState("");
  const [date, setDate] = useState("");
  const [status, setStatus] = useState("all");
  const [sortOrder, setSortOrder] = useState("posted_newest");
  const [minimumValue, setMinimumValue] = useState("");
  const [maximumValue, setMaximumValue] = useState("");
  const [minimumReturn, setMinimumReturn] = useState("");
  const [maximumReturn, setMaximumReturn] = useState("");
  const [botId, setBotId] = useState("all");
  const [destinationId, setDestinationId] = useState("all");
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => {
    const term = search.trim().toLocaleLowerCase("pt-BR");
    return (logs.data ?? [])
      .filter((item) => {
        const itemValue = Number(item.value);
        const itemReturn = Number(item.potential_return ?? 0);
        const matchesDate =
          !date ||
          localDate(item.mined_at) === date ||
          (item.posted_at != null && localDate(item.posted_at) === date);
        return (
          (!term ||
            item.name.toLocaleLowerCase("pt-BR").includes(term) ||
            item.id.toLowerCase().includes(term)) &&
          (status === "all" || item.status === status) &&
          (botId === "all" || item.bot_id === botId) &&
          (destinationId === "all" || item.destination_id === destinationId) &&
          matchesDate &&
          (minimumValue === "" || itemValue >= Number(minimumValue)) &&
          (maximumValue === "" || itemValue <= Number(maximumValue)) &&
          (minimumReturn === "" || itemReturn >= Number(minimumReturn)) &&
          (maximumReturn === "" || itemReturn <= Number(maximumReturn))
        );
      })
      .sort((first, second) => {
        const byPosting = sortOrder.startsWith("posted");
        const firstDate = byPosting ? first.posted_at : first.mined_at;
        const secondDate = byPosting ? second.posted_at : second.mined_at;
        if (!firstDate && !secondDate) return 0;
        if (!firstDate) return 1;
        if (!secondDate) return -1;
        const difference =
          new Date(secondDate).getTime() - new Date(firstDate).getTime();
        return sortOrder.endsWith("newest") ? difference : -difference;
      });
  }, [
    date,
    botId,
    destinationId,
    logs.data,
    maximumReturn,
    maximumValue,
    minimumReturn,
    minimumValue,
    search,
    sortOrder,
    status,
  ]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const paginated = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const pageNumbers = Array.from(
    { length: totalPages },
    (_, index) => index + 1,
  ).filter(
    (number) =>
      number === 1 || number === totalPages || Math.abs(number - page) <= 1,
  );

  useEffect(
    () => setPage(1),
    [
      date,
      botId,
      destinationId,
      maximumReturn,
      maximumValue,
      minimumReturn,
      minimumValue,
      search,
      sortOrder,
      status,
    ],
  );

  const clearFilters = () => {
    setSearch("");
    setDate("");
    setStatus("all");
    setSortOrder("posted_newest");
    setMinimumValue("");
    setMaximumValue("");
    setMinimumReturn("");
    setMaximumReturn("");
    setBotId("all");
    setDestinationId("all");
  };

  return (
    <>
      <h1 className="mb-5 text-3xl font-black">Logs</h1>
      <HistoryCleanup/>
      <TaskMaintenance/>
      <section className="card mb-6">
        <label><span className="label">Informações dos logs</span><PurpleSelect ariaLabel="Filtrar origem dos logs" value={source} onChange={setSource} options={[
          {value: "all", label: "Todas as informações"},
          {value: "offers", label: "Ofertas mineradas e Telegram"},
          {value: "whatsapp", label: "Ofertas do WhatsApp"},
        ]}/></label>
      </section>
      {source !== "offers" && <div className="mb-7"><WhatsAppOfferLogs/></div>}
      {source !== "whatsapp" && <>
      <div className="mb-7">
        <p className="eyebrow">Histórico de ofertas</p>
        <h2 className="mt-2 text-xl font-bold">Ofertas mineradas e Telegram</h2>
        <p className="muted mt-2">
          Consulte todas as ofertas mineradas e acompanhe suas publicações.
        </p>
        <button
          className="btn-secondary mt-4"
          type="button"
          disabled={logs.isFetching}
          onClick={() => logs.refetch()}
        >
          <RefreshCw
            size={16}
            className={logs.isFetching ? "animate-spin" : ""}
          />
          {logs.isFetching ? "Atualizando lista..." : "Atualizar lista"}
        </button>
      </div>

      <section className="card mb-6">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 font-bold">
            <SlidersHorizontal size={18} />
            Filtros
          </div>
          <button
            className="btn-secondary px-3 py-2 text-xs"
            type="button"
            onClick={clearFilters}
          >
            <X size={14} />
            Limpar filtros
          </button>
        </div>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
          <label className="md:col-span-2">
            <span className="label">Nome ou ID</span>
            <span className="relative block">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-zinc-500"
                size={17}
              />
              <input
                className="pl-10"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Buscar oferta pelo nome ou ID"
              />
            </span>
          </label>
          <label>
            <span className="label">Data</span>
            <input
              type="date"
              value={date}
              onChange={(event) => setDate(event.target.value)}
            />
          </label>
          <label>
            <span className="label">Status</span>
            <PurpleSelect
              ariaLabel="Filtrar por status"
              value={status}
              onChange={setStatus}
              options={[
                { value: "all", label: "Todos" },
                { value: "published", label: "Publicado" },
                { value: "not_published", label: "Não publicado" },
              ]}
            />
          </label>
          <label>
            <span className="label">Bot cadastrado</span>
            <PurpleSelect
              ariaLabel="Filtrar por bot"
              value={botId}
              onChange={(value) => {
                setBotId(value);
                setDestinationId("all");
              }}
              options={[
                { value: "all", label: "Todos os bots" },
                ...(bots.data ?? []).map((item) => ({
                  value: item.id,
                  label: item.name,
                })),
              ]}
            />
          </label>
          <label>
            <span className="label">Grupo cadastrado</span>
            <PurpleSelect
              ariaLabel="Filtrar por grupo"
              value={destinationId}
              onChange={setDestinationId}
              options={[
                { value: "all", label: "Todos os grupos" },
                ...(destinations.data ?? [])
                  .filter((item) => botId === "all" || item.bot_id === botId)
                  .map((item) => ({ value: item.id, label: item.name })),
              ]}
            />
          </label>
          <label>
            <span className="label">Ordenar ofertas</span>
            <PurpleSelect
              ariaLabel="Ordenar ofertas"
              value={sortOrder}
              onChange={setSortOrder}
              options={[
                { value: "posted_newest", label: "Postados recentemente" },
                { value: "posted_oldest", label: "Postados mais antigos" },
                { value: "mined_newest", label: "Minerados recentemente" },
                { value: "mined_oldest", label: "Minerados mais antigos" },
              ]}
            />
          </label>
          <label>
            <span className="label">Valor mínimo</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={minimumValue}
              onChange={(event) => setMinimumValue(event.target.value)}
              placeholder="R$ 0,00"
            />
          </label>
          <label>
            <span className="label">Valor máximo</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={maximumValue}
              onChange={(event) => setMaximumValue(event.target.value)}
              placeholder="Sem limite"
            />
          </label>
          <label>
            <span className="label">Retorno mínimo</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={minimumReturn}
              onChange={(event) => setMinimumReturn(event.target.value)}
              placeholder="R$ 0,00"
            />
          </label>
          <label>
            <span className="label">Retorno máximo</span>
            <input
              type="number"
              min="0"
              step="0.01"
              value={maximumReturn}
              onChange={(event) => setMaximumReturn(event.target.value)}
              placeholder="Sem limite"
            />
          </label>
        </div>
      </section>

      <div className="mb-3 flex items-center justify-between gap-3 text-sm">
        <span className="muted">
          {filtered.length}{" "}
          {filtered.length === 1 ? "oferta encontrada" : "ofertas encontradas"}
          {filtered.length > 0 && ` · Página ${page} de ${totalPages}`}
        </span>
        <span className="flex items-center gap-2 text-xs text-emerald-300">
          <span
            className={`h-2 w-2 rounded-full bg-emerald-400 ${logs.isFetching ? "animate-pulse" : ""}`}
          />
          {logs.isFetching ? "Atualizando..." : "Atualização automática ativa"}
        </span>
      </div>

      {logs.isPending && (
        <div className="card muted text-center py-12">Carregando logs...</div>
      )}
      {logs.error && (
        <div className="card text-rose-400">{logs.error.message}</div>
      )}
      {!logs.isPending &&
        !logs.error &&
        (filtered.length ? (
          <div className="logs-table overflow-hidden rounded-[1.15rem] border">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1050px] text-left text-sm">
                <thead className="logs-table-head border-b text-xs uppercase tracking-wider">
                  <tr>
                    <th className="p-4">Oferta</th>
                    <th className="p-4">ID</th>
                    <th className="p-4">Valor</th>
                    <th className="p-4">Status</th>
                    <th className="p-4">Data da mineração</th>
                    <th className="p-4">Data da postagem</th>
                    <th className="p-4 text-right">Possível retorno</th>
                  </tr>
                </thead>
                <tbody className="logs-table-body divide-y">
                  {paginated.map((item) => (
                    <tr
                      className="logs-table-row transition-colors"
                      key={item.id}
                    >
                      <td className="max-w-[280px] p-4 font-semibold">
                        <span className="line-clamp-2">{item.name}</span>
                      </td>
                      <td
                        className="p-4 font-mono text-xs text-zinc-400"
                        title={item.id}
                      >
                        {item.id.slice(0, 8)}…
                      </td>
                      <td className="p-4 whitespace-nowrap">
                        {money.format(Number(item.value))}
                      </td>
                      <td className="p-4">
                        <span
                          className={`inline-flex rounded-full border px-2.5 py-1 text-xs font-bold ${item.status === "published" ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-300" : "border-zinc-400/20 bg-zinc-400/10 text-zinc-300"}`}
                        >
                          {item.status === "published"
                            ? "Publicado"
                            : "Não publicado"}
                        </span>
                      </td>
                      <td className="logs-table-date p-4 whitespace-nowrap">
                        {dateTime.format(new Date(item.mined_at))}
                      </td>
                      <td className="logs-table-date p-4 whitespace-nowrap">
                        {item.posted_at
                          ? dateTime.format(new Date(item.posted_at))
                          : "—"}
                      </td>
                      <td className="p-4 whitespace-nowrap text-right font-bold text-emerald-300">
                        {item.potential_return == null
                          ? "—"
                          : money.format(Number(item.potential_return))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {totalPages > 1 && (
              <nav
                className="logs-pagination flex flex-wrap items-center justify-center gap-2 border-t p-4"
                aria-label="Paginação dos logs"
              >
                <button
                  className="btn-secondary p-2.5"
                  type="button"
                  disabled={page === 1}
                  onClick={() => setPage((current) => current - 1)}
                  aria-label="Página anterior"
                >
                  <ChevronLeft size={17} />
                </button>
                {pageNumbers.map((number, index) => (
                  <span className="contents" key={number}>
                    {index > 0 && number - pageNumbers[index - 1] > 1 && (
                      <span className="px-1 text-zinc-500">…</span>
                    )}
                    <button
                      className={
                        number === page
                          ? "btn h-10 min-w-10 p-2"
                          : "btn-secondary h-10 min-w-10 p-2"
                      }
                      type="button"
                      onClick={() => setPage(number)}
                      aria-current={number === page ? "page" : undefined}
                    >
                      {number}
                    </button>
                  </span>
                ))}
                <button
                  className="btn-secondary p-2.5"
                  type="button"
                  disabled={page === totalPages}
                  onClick={() => setPage((current) => current + 1)}
                  aria-label="Próxima página"
                >
                  <ChevronRight size={17} />
                </button>
              </nav>
            )}
          </div>
        ) : (
          <div className="card muted py-14 text-center">
            <FileClock className="mx-auto mb-3 text-violet-300" />
            Nenhuma oferta encontrada com os filtros informados.
          </div>
        ))}
      </>}
    </>
  );
}
