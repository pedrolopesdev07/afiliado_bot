"use client";

import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient, useMutation } from "@tanstack/react-query";
import { api } from "@/lib/api";

type Node = {
  power_state: string | null;
  provider_deadline: string | null;
  telemetry: {
    load_1m?: number;
    ram_available_bytes?: number;
    uptime_seconds?: number;
  } | null;
  name: string;
  provider: string;
  priority: number;
  monthly_minutes: number | null;
  reserve_minutes: number;
  used_minutes: number;
  enabled: boolean;
  state: string;
  architecture: string | null;
  heartbeat: string | null;
  disk_free_bytes: number | null;
  deadline: string | null;
};
type Overview = {
  control: {
    active: string | null;
    maintenance: boolean;
    online: boolean;
    reason: string;
  };
  nodes: Node[];
  events: { at: string; detail: string }[];
};
const unavailable = "Não disponível";
const date = (value: string | null) =>
  value ? new Date(value).toLocaleString("pt-BR") : unavailable;

export default function Infrastructure() {
  const cache = useQueryClient();
  const query = useQuery({
    queryKey: ["infra"],
    queryFn: () => api<Overview>("/infrastructure"),
    refetchInterval: 15000,
  });
  const [editing, setEditing] = useState<Node | null>(null);
  const mutation = useMutation({
    mutationFn: ({ path, body }: { path: string; body: object }) =>
      api("/infrastructure/" + path, {
        method: "PUT",
        body: JSON.stringify(body),
      }),
    onSuccess: () => {
      setEditing(null);
      void cache.invalidateQueries({ queryKey: ["infra"] });
    },
  });
  if (query.isError) return <p role="alert">{query.error.message}</p>;
  if (!query.data) return <p>Carregando infraestrutura…</p>;
  const { control, nodes, events } = query.data;
  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    if (!window.confirm("Salvar a configuração deste servidor?")) return;
    mutation.mutate({
      path: "node",
      body: {
        name: data.get("name"),
        provider: data.get("provider"),
        priority: Number(data.get("priority")),
        monthly_minutes: data.get("monthly_minutes")
          ? Number(data.get("monthly_minutes"))
          : null,
        reserve_minutes: Number(data.get("reserve_minutes")),
        enabled: data.has("enabled"),
      },
    });
  }
  return (
    <section className="grid gap-5">
      <h1 className="text-2xl font-bold">Infraestrutura</h1>
      <div className="card grid gap-2">
        <p>Controlador · {control.online ? "Online" : "Sem sinal"}</p>
        <p>{control.reason}</p>
        <p>
          Servidor em operação ·{" "}
          {control.online ? control.active || "Nenhum" : unavailable}
        </p>
        <p>Custo mensal · {unavailable}</p>
        <button
          className="btn-secondary"
          disabled={mutation.isPending}
          onClick={() => {
            if (window.confirm("Alterar o modo de operação das automações?"))
              mutation.mutate({
                path: "maintenance",
                body: { enabled: !control.maintenance },
              });
          }}
        >
          {control.maintenance
            ? "Ativar operação automática"
            : "Entrar em manutenção"}
        </button>
      </div>
      <h2 className="font-bold">Servidores ({nodes.length})</h2>
      {nodes.map((n) => (
        <article key={n.name} className="card grid gap-1">
          <strong>
            {n.name} · {n.state}
          </strong>
          <p>
            {n.provider} · prioridade {n.priority} ·{" "}
            {n.architecture || unavailable}
          </p>
          <p>Minutos autorizados no mês · {n.used_minutes} / {n.monthly_minutes ?? 'sem limite local'}</p>
          <p>Último sinal · {date(n.heartbeat)}</p>
          <p>Estado na nuvem · {n.power_state || unavailable}</p>
          <p>Carga média (1 min) · {n.telemetry?.load_1m ?? unavailable}</p>
          <p>
            RAM disponível ·{" "}
            {n.telemetry?.ram_available_bytes
              ? Math.round(n.telemetry.ram_available_bytes / 1048576) + " MiB"
              : unavailable}
          </p>
          <p>
            Disco livre ·{" "}
            {n.disk_free_bytes === null
              ? unavailable
              : Math.round(n.disk_free_bytes / 1073741824) + " GiB"}
          </p>
          <p>
            Limite desta execução · {date(n.provider_deadline || n.deadline)}
          </p>
          <button className="btn-secondary" onClick={() => setEditing(n)}>
            Editar servidor
          </button>
        </article>
      ))}
      <form
        key={editing?.name || "new"}
        className="card grid gap-3"
        onSubmit={save}
      >
        <h2 className="font-bold">
          {editing ? "Editar" : "Cadastrar"} servidor
        </h2>
        <label>
          Identificador
          <input
            name="name"
            required
            pattern="[a-z0-9\-]{1,64}"
            defaultValue={editing?.name}
            readOnly={!!editing}
          />
        </label>
        <label>
          Provedor
          <select name="provider" defaultValue={editing?.provider || "oracle"}>
            {["oracle", "instabox", "google", "manual"].map((p) => (
              <option key={p}>{p}</option>
            ))}
          </select>
        </label>
        <label>
          Prioridade (1 é a maior)
          <input
            type="number"
            name="priority"
            min={1}
            max={1000}
            required
            defaultValue={editing?.priority || 100}
          />
        </label>
        <label>
          <input
            type="checkbox"
            style={{ width: "auto" }}
            name="enabled"
            defaultChecked={editing?.enabled}
          />{" "}
          Habilitar para automações
        </label>
        <label>
          Limite mensal de minutos de operação
          <input
            name="monthly_minutes"
            type="number"
            min={1}
            max={44640}
            defaultValue={editing?.monthly_minutes ?? ""}
          />
        </label>
        <label>
          Margem de segurança (minutos)
          <input
            name="reserve_minutes"
            type="number"
            min={1}
            max={120}
            required
            defaultValue={editing?.reserve_minutes ?? 5}
          />
        </label>
        <button className="btn" disabled={mutation.isPending}>
          Salvar servidor
        </button>
        {editing && (
          <button type="button" onClick={() => setEditing(null)}>
            Cancelar
          </button>
        )}
      </form>
      {mutation.error && <p role="alert">{mutation.error.message}</p>}
      <h2 className="font-bold">Histórico</h2>
      <ul className="grid gap-2">
        {events.map((v, i) => (
          <li key={i}>
            {date(v.at)} · {v.detail}
          </li>
        ))}
      </ul>
    </section>
  );
}
