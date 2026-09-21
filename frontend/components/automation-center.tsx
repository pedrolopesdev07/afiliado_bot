"use client";
import {AssistantMarkdown} from "@/components/assistant-markdown";
import {LLMSuggestions} from "@/components/llm-suggestions";

import Link from "next/link";
import { useEffect, useState, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Save, Send, Trash2, Pause, Play } from "lucide-react";
import { api } from "@/lib/api";
import { DestinationPicker } from "@/components/destination-picker";
import {
  BotGroups,
  BotChoice,
  GroupChoice,
  PublicationPolicy,
  RhythmProfile,
  PlanDraft,
  PlanFields,
  CommissionReminder,
  defaultPolicy,
  emptyPlan,
  planPayload,
  brasiliaInput,
  weekDays,
} from "@/components/publication-controls";

type Candidate = {
  id: string;
  title: string;
  marketplace: string;
  current_price: string;
  image_url: string;
  affiliate_url: string | null;
  message_text: string | null;
};
type Queue = {
  delay_reason: string | null;
  eligible_at: string | null;
  bot_id: string;
  bot_name: string;
  destination_id: string;
  scheduled_for: string | null;
  expires_at: string | null;
  id: string;
  title: string;
  marketplace: string;
  destination: string;
  message_text: string;
  status: string;
  error: string | null;
  priority: number;
  link_batch_id: string | null;
};
type Settings = {
  policy: PublicationPolicy;
  repeat_block_days: number;
  enabled: boolean;
  minimum_interval_minutes: number;
  maximum_interval_minutes: number;
  hourly_limit: number;
  run_all_day: boolean;
  allowed_start_minute: number;
  allowed_end_minute: number;
};
const statusColors: Record<string, string> = {
  Revisar: "#007aff", Programadas: "#8854d0", Prontas: "#248a3d",
  "Aguardando regras": "#b87900", "Com falha": "#d93025",
};
const marketplaceName = (value: string) =>
  value === "mercado_livre"
    ? "Mercado Livre"
    : value === "shopee"
      ? "Shopee"
      : "Manual";
const statusName: Record<string, string> = {
  pending: "Aguardando envio",
  processing: "Enviando",
  completed: "Concluído",
  failed: "Falhou",
  cancelled: "Cancelado",
};
const delayLabels: Record<string, string> = {
  delivery_unknown: "Envio sem confirmação. Confira a mensagem no canal e informe o resultado abaixo.",
  sending: "Aguardando confirmação do Telegram",
  ready: "Pronta para processamento", paused: "Automação pausada", scheduled: "Programada",
  rhythm: "Intervalo entre posts", hours: "Fora do horário", weekday: "Dia não permitido",
  hourly: "Limite por hora", daily: "Limite diário", duplicate: "Produto repetido",
  expired: "Prazo encerrado", destination: "Bot ou grupo indisponível", retry: "Aguardando nova tentativa",
};
const validReview = (item: Pick<Candidate, "title" | "current_price" | "affiliate_url" | "message_text">) =>
  item.title.trim().length >= 5 && Number(item.current_price) > 0 &&
  /^https?:\/\/[^\s/]+(?:\/[^\s]*)?$/.test(item.affiliate_url ?? "") &&
  (item.message_text?.trim().length ?? 0) >= 50;
const hhmm = (value: number) =>
  `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
const minute = (value: string) => {
  const [h, m] = value.split(":").map(Number);
  return h * 60 + m;
};

function ReviewCard({
  item,
  destinations,
  selected,
  onSelect,
  refresh,
  onDirty,
}: {
  onDirty: (id: string, dirty: boolean) => void;
  item: Candidate;
  destinations: string[];
  selected: boolean;
  onSelect: () => void;
  refresh: () => void;
}) {
  const [plan, setPlan] = useState<PlanDraft>(emptyPlan);
  const [draft, setDraft] = useState({
    image_url: item.image_url,
    title: item.title,
    current_price: item.current_price,
    affiliate_url: item.affiliate_url ?? "",
    message_text: item.message_text ?? "",
  });
  const [persisted, setPersisted] = useState(draft);
  const [imageFailed, setImageFailed] = useState(false);
  const validImage = /^https?:\/\/[^\s/]+(?:\/[^\s]*)?$/.test(draft.image_url) && draft.image_url.length <= 2048;
  useEffect(() => { setImageFailed(false); }, [draft.image_url]);
  const latest = useRef(draft);
  latest.current = draft;
  const dirty =
    JSON.stringify(draft) !== JSON.stringify(persisted);
  useEffect(() => {
    if (dirty && selected) onSelect();
  }, [dirty, selected, onSelect]);
  const action = useMutation({
    mutationFn: async (mode: "save" | "queue" | "send" | "reject") => {
      if (mode === "reject")
        return api(`/candidates/${item.id}/reject`, {
          method: "POST",
          body: JSON.stringify({ reason: "Descartado na automação" }),
        });
      const snapshot = { ...latest.current };
      if (!/^https?:\/\/[^\s/]+(?:\/[^\s]*)?$/.test(snapshot.image_url) || snapshot.image_url.length > 2048)
        throw new Error("Informe um link HTTP ou HTTPS válido para a foto.");
      await api(`/automation/review/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify(snapshot),
      });
      setPersisted(snapshot);
      if (JSON.stringify(latest.current) === JSON.stringify(snapshot)) refresh();
      if (mode !== "save")
        await api(`/candidates/${item.id}/approve`, {
          method: "POST",
          body: JSON.stringify({
            ...draft,
            destination_ids: destinations,
            send_now: mode === "send",
            plan: planPayload(
              mode === "send" ? { ...plan, mode: "queue" } : plan,
            ),
          }),
        });
    },
    onSuccess: (_data, mode) => { if (mode !== "save") refresh(); },
  });
  useEffect(() => { onDirty(item.id, dirty || action.isPending); }, [item.id, dirty, action.isPending, onDirty]);
  useEffect(() => () => onDirty(item.id, false), [item.id, onDirty]);
  useEffect(() => {
    if (!dirty || !validImage || action.isPending || action.isError || !draft.title.trim() || !draft.message_text.trim() || Number(draft.current_price) <= 0) return;
    const timer = window.setTimeout(() => action.mutate("save"), 1000);
    return () => window.clearTimeout(timer);
  }, [draft, dirty, action.isPending, action.isError]);
  return (
    <article className="card grid gap-4 md:grid-cols-[112px_1fr]">
      <div className="space-y-2">
      {validImage && !imageFailed ? <img
        src={draft.image_url}
        alt={`Foto de ${draft.title}`}
        onError={() => setImageFailed(true)}
        className="h-28 w-28 rounded-xl object-contain"
      /> : <p className="muted flex h-28 w-28 items-center rounded-xl border border-[var(--line)] p-2 text-center text-xs">Prévia indisponível</p>}
      </div>
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-3">
          <p className="eyebrow">{marketplaceName(item.marketplace)}</p>
          <label className="flex items-center gap-2 text-sm">
            <input
              className="h-4 w-4"
              type="checkbox"
              disabled={dirty || action.isPending || !validReview(draft)}
              checked={selected && !dirty}
              onChange={onSelect}
            />
            {dirty ? "Salve a edição para selecionar" : "Selecionar"}
          </label>
        </div>
        <details className="rounded-xl border border-[var(--line)] p-3">
          <summary className="cursor-pointer text-sm font-semibold">Editar foto do anúncio</summary>
          <label className="mt-3 block">
            <span className="label">Link da foto</span>
            <input type="url" maxLength={2048} value={draft.image_url} placeholder="https://exemplo.com/foto.jpg"
              aria-invalid={!validImage} onChange={e => { action.reset(); setDraft({...draft, image_url: e.target.value}); }} />
          </label>
          <p className="muted mt-2 text-xs">Cole o link público direto da imagem. A foto será usada ao publicar e a alteração será salva automaticamente.</p>
          {!validImage && <p role="alert" className="status-warn mt-2 text-xs">Informe um link HTTP ou HTTPS válido.</p>}
          {imageFailed && <p role="status" className="status-warn mt-2 text-xs">Não foi possível carregar a prévia. Confira se o link abre a imagem sem login.</p>}
        </details>
        <div className="grid gap-3 sm:grid-cols-[1fr_150px]">
          <label>
            <span className="label">Produto</span>
            <input
              value={draft.title}
              maxLength={500}
              onChange={(e) => { action.reset(); setDraft({ ...draft, title: e.target.value }); }}
            />
          </label>
          <label>
            <span className="label">Preço (R$)</span>
            <input
              type="number"
              min="0.01"
              step="0.01"
              value={draft.current_price}
              onChange={(e) =>
                setDraft({ ...draft, current_price: e.target.value })
              }
            />
          </label>
        </div>
        <label className="block">
          <span className="label">Link afiliado</span>
          <input
            type="url"
            value={draft.affiliate_url}
            onChange={(e) =>
              setDraft({ ...draft, affiliate_url: e.target.value })
            }
          />
        </label>
        <label className="block">
          <span className="label">Mensagem para os grupos</span>
          <textarea
            rows={6}
            maxLength={1024}
            value={draft.message_text}
            onChange={(e) =>
              setDraft({ ...draft, message_text: e.target.value })
            }
          />
        </label>
        <p className="muted text-xs">
          Ao alterar o preço ou o link, confira também o texto da mensagem.
          As edições são salvas após 1 segundo de inatividade.
        </p>
        <p role="status" className="muted text-xs">{action.isPending ? "Salvando…" : dirty ? "Alterações não salvas" : "✓ Edição salva"}</p>
        <LLMSuggestions identity={item.id} kind="candidates" onApply={text => setDraft({...draft, message_text: text})}/><p className="muted text-xs">Checklist: {draft.title.trim().length >= 5 ? "✓" : "○"} título (5 caracteres) · {Number(draft.current_price) > 0 ? "✓" : "○"} preço positivo · {/https?:\/\//.test(draft.affiliate_url) ? "✓" : "○"} link · {draft.message_text.trim().length >= 50 ? "✓" : "○"} mensagem (50–1024 caracteres) · {destinations.length ? "✓" : "○"} destino</p>
        <details className="rounded-xl border border-[var(--line)] p-3">
          <summary className="cursor-pointer font-semibold text-sm">
            Prioridade, agendamento e prazo desta oferta
          </summary>
          <div className="mt-3">
            <PlanFields
              value={plan}
              onChange={setPlan}
              disabled={action.isPending}
            />
          </div>
        </details>
        <div className="flex flex-wrap gap-2">
          <button
            className="btn-secondary"
            disabled={action.isPending || !draft.message_text.trim()}
            onClick={() => action.mutate("save")}
          >
            <Save size={16} />
            Salvar edição
          </button>
          <button
            className="btn"
            disabled={
              action.isPending ||
              !destinations.length ||
              !validReview(draft) ||
              !draft.message_text.trim()
            }
            onClick={() => action.mutate("queue")}
          >
            <Check size={16} />
            Adicionar à fila
          </button>
          <button
            className="btn-secondary"
            disabled={
              action.isPending ||
              !destinations.length ||
              !validReview(draft) ||
              !draft.message_text.trim()
            }
            onClick={() => action.mutate("send")}
          >
            <Send size={16} />
            Postar agora
          </button>
          <button
            className="btn-danger inline-flex items-center gap-2"
            disabled={action.isPending}
            onClick={() => action.mutate("reject")}
          >
            <Trash2 size={16} />
            Descartar
          </button>
        </div>
        {action.error && (
          <p role="alert" className="status-warn">
            {action.error.message}
          </p>
        )}
        {action.isSuccess && (
          <p role="status" className="status-ok">
            Alteração salva.
          </p>
        )}
      </div>
    </article>
  );
}

function QueueCard({
  item,
  refresh,
  bots,
  groups,
}: {
  item: Queue;
  refresh: () => void;
  bots: BotChoice[];
  groups: GroupChoice[];
}) {
  const [message, setMessage] = useState(item.message_text);
  const explanation = useMutation({mutationFn: () => api<{answer: string}>(`/queue/${item.id}/diagnose`)});

  const [botId, setBotId] = useState(item.bot_id);
  const [destinationId, setDestinationId] = useState(item.destination_id);
  const [plan, setPlan] = useState<PlanDraft>({
    ...emptyPlan,
    mode:
      item.scheduled_for && new Date(item.scheduled_for) > new Date()
        ? "date"
        : "queue",
    scheduled_for: brasiliaInput(item.scheduled_for),
    expires_at: brasiliaInput(item.expires_at),
    priority: item.priority,
  });
  const locked = ["processing", "completed"].includes(item.status);
  const action = useMutation({
    mutationFn: (mode: "save" | "cancel" | "retry" | "send" | "confirm_sent" | "confirm_not_sent") =>
      api(
        `/automation/publication-queue/${item.id}${mode === "save" ? "" : "/action"}`,
        {
          method: mode === "save" ? "PATCH" : "POST",
          body: JSON.stringify(
            mode === "save"
              ? {
                  message_text: message,
                  priority: plan.priority,
                  plan: planPayload(plan),
                  destination_id: destinationId,
                }
              : { action: mode },
          ),
        },
      ),
    onSuccess: refresh,
  });
  return (
    <article className="card space-y-3">
      <div className="flex flex-wrap justify-between gap-2">
        <div>
          <p className="eyebrow">
            {marketplaceName(item.marketplace)} · {item.destination}
          </p>
          <h3 className="mt-2 font-bold">{item.title}</h3>
        </div>
        <span className="muted text-sm">
          {statusName[item.status] ?? item.status}
        </span>
      </div>
      {item.delay_reason && <p className="rounded-lg border border-[var(--line)] p-2 text-sm">{delayLabels[item.delay_reason] ?? item.delay_reason}{item.eligible_at && ` · A partir de ${new Date(item.eligible_at).toLocaleString("pt-BR", { timeZone: "America/Sao_Paulo" })}`}</p>}
      <button type="button" className="btn-secondary" disabled={explanation.isPending} onClick={() => explanation.mutate()}>{explanation.isPending ? "Analisando..." : "Explicar com IA"}</button>
      {explanation.error && <p role="alert" className="text-rose-500 text-sm">{explanation.error.message}</p>}
      {explanation.data && <AssistantMarkdown className="text-sm rounded-xl border border-[var(--line)] p-3">{explanation.data.answer}</AssistantMarkdown>}
      {item.status === "processing" && item.delay_reason === "delivery_unknown" && (
        <div className="flex flex-wrap gap-2">
          <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate("confirm_sent")}>
            Conferi: a mensagem chegou
          </button>
          <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate("confirm_not_sent")}>
            Conferi: a mensagem não chegou
          </button>
        </div>
      )}
      <p className="muted text-sm">
        Bot: {item.bot_name}
        {item.scheduled_for &&
          ` · Agendado para ${new Date(item.scheduled_for).toLocaleString("pt-BR", { timeZone: "America/Sao_Paulo" })}`}
        {item.expires_at &&
          ` · Retirar após ${new Date(item.expires_at).toLocaleString("pt-BR", { timeZone: "America/Sao_Paulo" })}`}
      </p>
      <details>
        <summary className="cursor-pointer text-sm font-semibold">
          Ver e editar mensagem
        </summary>
        <textarea
          aria-label="Mensagem da publicação"
          className="mt-3"
          rows={6}
          maxLength={1024}
          disabled={locked || action.isPending}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
        />
        {!locked && <LLMSuggestions identity={item.id} kind="queue" onApply={setMessage}/>}
        <p className="muted mt-2 text-xs">
          A edição da mensagem vale para todos os grupos desta oferta que ainda
          não receberam o envio.
        </p>
      </details>
      {!locked && (
        <details className="rounded-xl border border-[var(--line)] p-3">
          <summary className="cursor-pointer text-sm font-semibold">
            Editar bot, grupo, prioridade e agendamento
          </summary>
          <fieldset disabled={action.isPending} className="mt-4 space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <label>
                <span className="label">Bot</span>
                <select
                  value={botId}
                  onChange={(e) => {
                    setBotId(e.target.value);
                    setDestinationId("");
                  }}
                >
                  {bots.map((bot) => (
                    <option key={bot.id} value={bot.id}>
                      {bot.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span className="label">Grupo desta publicação</span>
                <select
                  value={destinationId}
                  onChange={(e) => setDestinationId(e.target.value)}
                >
                  <option value="">Escolha um grupo</option>
                  {groups
                    .filter(
                      (group) => group.bot_id === botId && group.bot_can_post,
                    )
                    .map((group) => (
                      <option key={group.id} value={group.id}>
                        {group.name}
                      </option>
                    ))}
                </select>
              </label>
            </div>
            <PlanFields value={plan} onChange={setPlan} />
          </fieldset>
        </details>
      )}
      {!locked && (
        <div className="flex flex-wrap items-end gap-2">
          <button
            className="btn-secondary"
            disabled={action.isPending || !message.trim() || !destinationId}
            onClick={() => action.mutate("save")}
          >
            Salvar
          </button>
          <button
            className="btn"
            disabled={
              action.isPending ||
              message !== item.message_text ||
              destinationId !== item.destination_id
            }
            onClick={() => action.mutate("send")}
          >
            Postar agora
          </button>
          {["failed", "cancelled"].includes(item.status) && (
            <button
              className="btn-secondary"
              disabled={action.isPending}
              onClick={() => action.mutate("retry")}
            >
              Voltar à fila
            </button>
          )}
          {item.status !== "cancelled" && (
            <button
              className="btn-danger"
              disabled={action.isPending}
              onClick={() => action.mutate("cancel")}
            >
              Cancelar envio
            </button>
          )}
        </div>
      )}
      {item.link_batch_id && (
        <p className="muted text-xs">
          Origem: lote de links.{" "}
          <Link
            href={`/mercado-livre/links?batch_id=${item.link_batch_id}`}
            className="underline"
          >
            Abrir lote
          </Link>
        </p>
      )}
      {(item.error || action.error) && (
        <p className="status-warn text-sm" role="alert">
          {action.error?.message || item.error}
        </p>
      )}
    </article>
  );
}

const rhythmPresets: RhythmProfile[] = [
        { name: "Agressivo", min: 15, max: 45, hour: 20, day: 100, start: 420, end: 1380, weekdays: [0,1,2,3,4,5], all_day: false, repeat: 14 },
        { name: "Equilibrado", min: 45, max: 120, hour: 10, day: 50, start: 480, end: 1260, weekdays: [0,1,2,3,4], all_day: false, repeat: 30 },
        { name: "Conservador", min: 120, max: 360, hour: 5, day: 20, start: 540, end: 1080, weekdays: [0,1,2,3], all_day: false, repeat: 60 },
];
const rhythmValues = (s: Settings): Omit<RhythmProfile, "name"> => ({
  min: s.minimum_interval_minutes, max: s.maximum_interval_minutes,
  hour: s.hourly_limit, day: s.policy.daily_limit, start: s.allowed_start_minute,
  end: s.allowed_end_minute, weekdays: [...s.policy.allowed_weekdays].sort(),
  repeat: s.repeat_block_days, all_day: s.run_all_day,
});
const matchesProfile = (s: Settings, p: RhythmProfile) => {
  const {name, ...values} = p;
  const current = rhythmValues(s);
  return (Object.keys(current) as (keyof typeof current)[]).every(key =>
    (current.all_day && (key === "start" || key === "end")) ||
    JSON.stringify(current[key]) === JSON.stringify(key === "weekdays" ? [...p.weekdays].sort() : values[key]));
};

function PublicationSettings({
  initial,
  refresh,
  bots,
  groups,
}: {
  initial: Settings;
  refresh: () => void;
  bots: BotChoice[];
  groups: GroupChoice[];
}) {
  const [settings, setSettings] = useState({
    ...initial,
    policy: { ...defaultPolicy, ...initial.policy },
  });
  const [applied, setApplied] = useState(settings);
  useEffect(() => {
    setSettings(current => ({...current, enabled: initial.enabled}));
    setApplied(current => ({...current, enabled: initial.enabled}));
  }, [initial.enabled]);
  const [profileName, setProfileName] = useState("");
  const [profileDeselected, setProfileDeselected] = useState(false);
  const [profileError, setProfileError] = useState("");
  const customProfiles = settings.policy.rhythm_profiles ?? [];
  const profiles = [...rhythmPresets, ...customProfiles];
  const selectedProfile = profileDeselected ? undefined : profiles.find(p => matchesProfile(settings, p));
  const activeProfile = [...rhythmPresets, ...(applied.policy.rhythm_profiles ?? [])].find(p => matchesProfile(applied, p));
  const [savedAt, setSavedAt] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      api<Settings>("/automation/publication-settings", {
        method: "PATCH",
        body: JSON.stringify(settings),
      }),
    onSuccess: (data) => { setApplied(data); setSettings(data); setSavedAt(new Date().toLocaleTimeString("pt-BR")); refresh(); },
  });
  return (
    <form
      className="card space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <fieldset disabled={save.isPending} className="space-y-5">
      <section className="space-y-4" aria-label="Perfis de ritmo">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="font-bold">Perfis de ritmo</h2>
          <span role="status" className="rounded-full border border-blue-300 bg-blue-50 px-3 py-1 text-sm font-semibold text-blue-700">
            {applied.enabled ? "Modo ativo" : "Modo configurado · automação pausada"}: {activeProfile?.name ?? "Ajuste manual"}
          </span>
        </div>
        <p className="muted text-sm">Escolha um modo ou crie o seu com os campos abaixo. Salve a automação para aplicar.</p>
        <div className="grid gap-3 sm:grid-cols-3">
          {profiles.map(preset => {
            const selected = selectedProfile === preset;
            const active = activeProfile?.name === preset.name;
            return <div key={preset.name} className="flex flex-col gap-2"><button type="button" aria-pressed={selected}
              className={`${selected ? "btn" : "btn-secondary"} h-full w-full !flex-col !items-stretch !p-4 !text-left`}
              onClick={() => {
                if (selected) {
                  setProfileDeselected(true);
                  return;
                }
                setProfileDeselected(false);
                setSettings({...settings, minimum_interval_minutes: preset.min, maximum_interval_minutes: preset.max, hourly_limit: preset.hour, allowed_start_minute: preset.start, allowed_end_minute: preset.end, run_all_day: preset.all_day, repeat_block_days: preset.repeat, policy: {...settings.policy, daily_limit: preset.day, allowed_weekdays: [...preset.weekdays]}});
              }}>
              <span className="flex flex-wrap items-center justify-between gap-2 font-bold"><span className="break-all">{preset.name}</span>{selected && <Check size={18} />}</span>
              <span className="mt-2 block text-xs opacity-80">{preset.min}–{preset.max} min entre posts · {preset.hour}/hora</span>
              <span className="mt-3 block text-xs font-semibold">{active ? (applied.enabled ? "Ativo agora" : "Configurado") : selected ? "Selecionado · salve para aplicar" : "Usar este modo"}</span>
            </button>
              {!rhythmPresets.includes(preset) && <button type="button" className="btn-danger inline-flex items-center justify-center gap-2 text-xs" aria-label={`Apagar modo ${preset.name}`} onClick={() => {
                setSettings({...settings, policy: {...settings.policy,
                  rhythm_profiles: customProfiles.filter(p => p !== preset),
                }});
                setProfileError("");
              }}><Trash2 size={14} /> Apagar modo</button>}
            </div>;
          })}
        </div>
        <button type="button" className="btn-secondary" onClick={() => {
          setSettings({...settings, policy: {...settings.policy, rhythm_profiles: []}});
          setProfileError("");
        }}>Restaurar modos padrão</button>
        <p className="muted text-xs">Restaurar remove os modos personalizados. Agressivo, Equilibrado e Conservador ficam sempre disponíveis. Exclusões e restauração são aplicadas ao salvar a automação.</p>
        <div className="rounded-xl border border-dashed border-[var(--line)] p-4 space-y-3">
          <h3 className="text-sm font-bold">Criar modo personalizado</h3>
          <p className="muted text-xs">Ajuste os intervalos, limites, horários, dias e repetição abaixo e dê um nome ao modo.</p>
          <div className="flex flex-wrap items-end gap-2">
            <label className="min-w-0 flex-1"><span className="label">Nome do modo</span><input value={profileName} maxLength={40} placeholder="Ex.: Fim de semana" onChange={e => { setProfileName(e.target.value); setProfileError(""); }} /></label>
            <button type="button" className="btn-secondary" disabled={save.isPending || customProfiles.length >= 20} onClick={e => {
              if (!e.currentTarget.form?.reportValidity()) return;
              const name = profileName.trim();
              if (!name || profiles.some(p => p.name.toLocaleLowerCase() === name.toLocaleLowerCase())) { setProfileError("Informe um nome único para o modo."); return; }
              const duplicate = [...rhythmPresets, ...customProfiles].find(p => matchesProfile(settings, p));
              if (duplicate) { setProfileError(`Estas configurações já pertencem ao modo ${duplicate.name}. Altere os campos ou restaure os modos padrão para reutilizá-lo.`); return; }
              setSettings({...settings, policy: {...settings.policy, rhythm_profiles: [...customProfiles, {...rhythmValues(settings), name}]}});
              setProfileName(""); setProfileError("");
            }}>Adicionar modo</button>
          </div>
          <p className="muted text-xs">Os modos adicionados serão guardados na conta ao salvar a automação. Limite de 20 modos personalizados.</p>
          {profileError && <p role="alert" className="status-warn text-sm">{profileError}</p>}
        </div>
        {JSON.stringify(settings) !== JSON.stringify(applied) && <p role="status" className="text-sm text-amber-700">Alterações pendentes. Salve para atualizar o modo aplicado.</p>}
      </section>
      <div className="flex flex-wrap justify-between gap-3">
        <h2 className="font-bold">Ritmo da fila de publicação</h2>
        <label className="flex items-center gap-2">
          <input
            className="h-5 w-5"
            type="checkbox"
            checked={settings.enabled}
            onChange={(e) =>
              setSettings({ ...settings, enabled: e.target.checked })
            }
          />
          Automação ativa
        </label>
      </div>
      <section className="space-y-3 rounded-xl border border-[var(--line)] p-4">
        <h3 className="font-bold">Bot e grupos padrão</h3>
        <BotGroups
          bots={bots}
          groups={groups}
          botId={settings.policy.bot_id ?? ""}
          selected={settings.policy.destination_ids}
          onChange={(botId, ids) =>
            setSettings({
              ...settings,
              policy: {
                ...settings.policy,
                bot_id: botId || null,
                destination_ids: ids,
              },
            })
          }
        />
        <p className="muted text-xs">
          Usados como seleção inicial nas novas aprovações. Os envios que já
          estão na fila mantêm seu destino; você pode editá-los individualmente.
        </p>
      </section>
      <section className="space-y-4 rounded-xl border border-[var(--line)] p-4"><h3 className="font-bold">Controle de fluxo</h3>
        <label>
          <span className="label">Preferência de plataforma</span>
          <select
            value={settings.policy.preferred_marketplace}
            onChange={(e) =>
              setSettings({
                ...settings,
                policy: {
                  ...settings.policy,
                  preferred_marketplace: e.target.value,
                },
              })
            }
          >
            <option value="none">Sem preferência</option>
            <option value="shopee">Shopee primeiro</option>
            <option value="mercado_livre">Mercado Livre primeiro</option>
          </select>
        </label>
<p className="muted text-xs">A prioridade individual vem antes da preferência de plataforma.</p></section>
      <section className="space-y-4 rounded-xl border border-[var(--line)] p-4"><h3 className="font-bold">Limites de ritmo</h3><p className="muted text-xs">Intervalos por grupo; limites por bot, compartilhados entre os grupos.</p>
      <div className="grid gap-4 sm:grid-cols-3">
        <label>
          <span className="label">Intervalo mínimo entre posts (min)</span>
          <input
            required
            type="number"
            min={1}
            max={1440}
            value={settings.minimum_interval_minutes}
            onChange={(e) =>
              setSettings({
                ...settings,
                minimum_interval_minutes: Number(e.target.value),
              })
            }
          />
        </label>
        <label>
          <span className="label">Intervalo máximo entre posts (min)</span>
          <input
            required
            type="number"
            min={settings.minimum_interval_minutes}
            max={1440}
            value={settings.maximum_interval_minutes}
            onChange={(e) =>
              setSettings({
                ...settings,
                maximum_interval_minutes: Number(e.target.value),
              })
            }
          />
        </label>
        <label>
          <span className="label">Máximo por hora por bot</span>
          <input
            required
            type="number"
            min={1}
            max={60}
            value={settings.hourly_limit}
            onChange={(e) =>
              setSettings({ ...settings, hourly_limit: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <span className="label">Horário de início</span>
          <input
            required
            type="time"
            disabled={settings.run_all_day}
            value={hhmm(settings.allowed_start_minute)}
            onChange={(e) =>
              setSettings({
                ...settings,
                allowed_start_minute: minute(e.target.value),
              })
            }
          />
        </label>
        <label>
          <span className="label">Horário de fim</span>
          <input
            required
            type="time"
            disabled={settings.run_all_day}
            value={hhmm(settings.allowed_end_minute)}
            onChange={(e) =>
              setSettings({
                ...settings,
                allowed_end_minute: minute(e.target.value),
              })
            }
          />
        </label>
        <label className="flex items-center gap-2">
          <input
            className="h-5 w-5"
            type="checkbox"
            checked={settings.run_all_day}
            onChange={(e) =>
              setSettings({ ...settings, run_all_day: e.target.checked })
            }
          />
          O dia inteiro
        </label>

        <label>
          <span className="label">Máximo por dia por bot</span>
          <input
            type="number"
            required
            min={0}
            max={1000}
            value={settings.policy.daily_limit}
            onChange={(e) =>
              setSettings({
                ...settings,
                policy: {
                  ...settings.policy,
                  daily_limit: Number(e.target.value),
                },
              })
            }
          />
          <span className="muted text-xs">0 para não limitar por dia</span>
        </label>
      </div>

</section>
      <section className="space-y-4 rounded-xl border border-[var(--line)] p-4"><h3 className="font-bold">Repetição, permanência e dias permitidos</h3><div className="grid gap-4 sm:grid-cols-2">
        <label>
          <span className="label">Não repetir produto no grupo por</span>
          <input
            type="number"
            required
            min={0}
            max={365}
            value={settings.repeat_block_days}
            onChange={(e) =>
              setSettings({
                ...settings,
                repeat_block_days: Number(e.target.value),
              })
            }
          />
          <span className="muted text-xs">dias · 0 permite repetição</span>
        </label>
        <label>
          <span className="label">Tempo máximo na fila (horas)</span>
          <input
            type="number"
            required
            min={0}
            max={8760}
            value={settings.policy.max_queue_age_hours}
            onChange={(e) =>
              setSettings({
                ...settings,
                policy: {
                  ...settings.policy,
                  max_queue_age_hours: Number(e.target.value),
                },
              })
            }
          />
          <span className="muted text-xs">
            0 sem limite · ofertas antigas são canceladas antes do envio
            automático
          </span>
        </label>
</div>
      <fieldset>
        <legend className="label">
          Dias permitidos para postagem automática
        </legend>
        <div className="flex flex-wrap gap-2">
          {weekDays.map((day, index) => (
            <label key={day} className="weekday-choice">
              <input
                className="weekday-input"
                type="checkbox"
                checked={settings.policy.allowed_weekdays.includes(index)}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    policy: {
                      ...settings.policy,
                      allowed_weekdays: e.target.checked
                        ? [...settings.policy.allowed_weekdays, index]
                        : settings.policy.allowed_weekdays.filter(
                            (d) => d !== index,
                          ),
                    },
                  })
                }
              />
              <span className="weekday-chip">
                <span className="weekday-check"><Check size={13} strokeWidth={3} /></span>
                {day}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
</section>
      <p className="muted text-xs">
        Horários de Brasília. Ao salvar, esta configuração também é aplicada aos
        lotes de links existentes. Um envio em andamento pode terminar após a
        pausa.
      </p>
      <button
        className="btn"
        disabled={save.isPending || !settings.policy.allowed_weekdays.length}
      >
        <Save size={16} />
        {save.isPending ? "Salvando..." : "Salvar automação"}
      </button>
      {save.error && (
        <p role="alert" className="status-warn">
          {save.error.message}
        </p>
      )}
      {save.isSuccess && (
        <p className="status-ok" role="status">
          Configuração salva às {savedAt}. As regras passam a valer nas próximas verificações da fila.
        </p>
      )}
      </fieldset>
    </form>
  );
}

export default function AutomationCenter() {
  const qc = useQueryClient();
  const dirtyReviews = useRef(new Set<string>());
  const [dirtyCount, setDirtyCount] = useState(0);
  const onDirty = useRef((id: string, dirty: boolean) => {
    if (dirty) dirtyReviews.current.add(id); else dirtyReviews.current.delete(id);
    setDirtyCount(dirtyReviews.current.size);
  }).current;
  const [tab, setTab] = useState("review");
  const [marketplace, setMarketplace] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [queueBotFilter, setQueueBotFilter] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [destinations, setDestinations] = useState<string[]>([]);
  const [botId, setBotId] = useState("");
  const [routingTouched, setRoutingTouched] = useState(false);
  const [bulkPlan, setBulkPlan] = useState<PlanDraft>(emptyPlan);
  const candidates = useQuery({
    queryKey: ["candidates"],
    queryFn: () => api<Candidate[]>("/candidates"),
    refetchInterval: 15000,
  });
  const queue = useQuery({
    queryKey: ["publication-queue"],
    queryFn: () => api<Queue[]>("/automation/publication-queue"),
    refetchInterval: 10000,
  });
  const settings = useQuery({
    queryKey: ["publication-settings"],
    queryFn: () => api<Settings>("/automation/publication-settings"),
  });
  const toggleAutomation = useMutation({
    mutationFn: (enabled: boolean) => api<Settings>("/automation/publication-settings/state", {
      method: "PATCH", body: JSON.stringify({enabled}),
    }),
    onSuccess: data => {
      qc.setQueryData(["publication-settings"], data);
      qc.invalidateQueries({queryKey: ["publication-queue"]});
    },
  });
  const groups = useQuery({
    queryKey: ["destinations"],
    queryFn: () => api<GroupChoice[]>("/telegram-destinations"),
  });
  const bots = useQuery({
    queryKey: ["bots"],
    queryFn: () => api<BotChoice[]>("/bots"),
  });
  useEffect(() => {
    if (settings.data && !routingTouched) {
      setBotId(settings.data.policy.bot_id ?? "");
      setDestinations(settings.data.policy.destination_ids);
    }
  }, [settings.data, routingTouched]);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["candidates"] });
    qc.invalidateQueries({ queryKey: ["publication-queue"] });
  };
  const clear = useMutation({
    mutationFn: () => api("/candidates/pending", { method: "DELETE" }),
    onSuccess: () => {
      setSelected([]);
      refresh();
    },
  });
  const selectedIds = selected.filter((id) =>
    candidates.data?.some((item) => item.id === id && validReview(item)) && !dirtyReviews.current.has(id),
  );
  const bulk = useMutation({
    mutationFn: () =>
      api<{ approved: number; sent: number }>("/candidates/approve-bulk", {
        method: "POST",
        body: JSON.stringify({
          candidate_ids: selectedIds,
          destination_ids: destinations,
          send_now: false,
          plan: planPayload(bulkPlan),
        }),
      }),
    onSuccess: () => {
      setSelected([]);
      refresh();
    },
  });
  const matches = (item: { marketplace: string; title: string }) =>
    (!marketplace || item.marketplace === marketplace) &&
    item.title.toLocaleLowerCase().includes(search.toLocaleLowerCase());
  const reviews = candidates.data?.filter(matches) ?? [];
  const publications =
    queue.data?.filter(
      (item) =>
        matches(item) &&
        (!queueBotFilter || item.bot_id === queueBotFilter) &&
        (!status ||
          (status === "scheduled"
            ? item.status === "pending" &&
              !!item.scheduled_for &&
              new Date(item.scheduled_for) > new Date()
            : item.status === status)),
    ) ?? [];
  const error =
    candidates.error ||
    queue.error ||
    settings.error ||
    bots.error ||
    groups.error ||
    bulk.error ||
    clear.error;
  return (
    <div className="space-y-6">
      <header>
        <p className="eyebrow">Revisar · Organizar · Publicar</p>
        <h1 className="mt-2 text-3xl font-bold">Automação</h1>
        <p className="muted mt-3">
          Gerencie as ofertas dos marketplaces e monte a fila de postagem nos
          seus grupos.
        </p>
      </header>
      <section className="card space-y-4" aria-label="Status atual">
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className={settings.data?.enabled ? "btn-secondary" : "btn"}
            disabled={!settings.data || toggleAutomation.isPending}
            onClick={() => toggleAutomation.mutate(!settings.data!.enabled)}>
            {settings.data?.enabled ? <Pause size={18} /> : <Play size={18} />}
            {toggleAutomation.isPending ? "Salvando..." : settings.data?.enabled ? "Pausar automação" : "Continuar automação"}
          </button>
          <p className="muted text-xs">A pausa suspende os próximos envios automáticos. Envios em andamento podem terminar.</p>
        </div>
        {toggleAutomation.error && <p role="alert" className="status-warn">{toggleAutomation.error.message}</p>}

        <div className="flex flex-wrap justify-between gap-3"><h2 className="font-bold">Status atual</h2><span className={`rounded-full px-3 py-1 text-sm font-semibold ${settings.data?.enabled ? "status-ok bg-green-500/10" : "status-warn bg-amber-500/10"}`}>{settings.data ? settings.data.enabled ? "Automação ativa" : "Automação pausada — próximos envios automáticos suspensos" : "Carregando estado…"}</span></div>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          {[ ["Revisar", candidates.data?.length ?? 0], ["Programadas", queue.data?.filter(q => q.status === "pending" && q.scheduled_for && new Date(q.scheduled_for) > new Date()).length ?? 0], ["Prontas", queue.data?.filter(q => q.delay_reason === "ready").length ?? 0], ["Aguardando regras", queue.data?.filter(q => q.status === "pending" && q.delay_reason !== "ready" && q.delay_reason !== "scheduled").length ?? 0], ["Com falha", queue.data?.filter(q => q.status === "failed").length ?? 0] ].map(([label, count]) => <div key={label} className="automation-status rounded-xl border p-3" style={{ "--status-color": statusColors[String(label)] } as React.CSSProperties}><p className="text-sm font-semibold">{label}</p><p className="text-2xl font-bold">{count}</p></div>)}
        </div>
        <p className="muted text-xs">Revisão: {candidates.data?.filter(q => q.marketplace === "mercado_livre").length ?? 0} Mercado Livre · {candidates.data?.filter(q => q.marketplace === "shopee").length ?? 0} Shopee. Publicação conta envios por grupo. Atualização a cada 10 segundos.</p>
      </section>
      <CommissionReminder />
      <nav aria-label="Etapas da automação" className="flex flex-wrap gap-2">
        {[
          ["review", `Revisar (${candidates.data?.length ?? 0})`],
          [
            "queue",
            `Publicação (${queue.data?.filter((q) => q.status === "pending").length ?? 0})`,
          ],
          ["settings", "Ritmo"],
        ].map(([value, label]) => (
          <button
            key={value}
            className={tab === value ? "btn" : "btn-secondary"}
            aria-pressed={tab === value}
            disabled={dirtyCount > 0 && value !== tab}
            onClick={() => setTab(value)}
          >
            {label}
          </button>
        ))}
      </nav>
      {error && (
        <p role="alert" className="status-warn">
          {error.message}
        </p>
      )}
      {tab !== "settings" && (
        <div className="card grid gap-4 sm:grid-cols-2">
          <label>
            <span className="label">Marketplace</span>
            <select
              disabled={dirtyCount > 0}
              value={marketplace}
              onChange={(e) => setMarketplace(e.target.value)}
            >
              <option value="">Todos os marketplaces</option>
              <option value="shopee">Shopee</option>
              <option value="mercado_livre">Mercado Livre</option>
              <option value="manual">Manual</option>
            </select>
          </label>
          <label>
            <span className="label">Buscar oferta</span>
            <input
              disabled={dirtyCount > 0}
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Nome do produto"
            />
          </label>
        </div>
      )}
      {tab === "review" && (
        <>
          <div className="card space-y-4">
            <BotGroups
              bots={bots.data ?? []}
              groups={groups.data ?? []}
              botId={botId}
              selected={destinations}
              onChange={(id, ids) => {
                setRoutingTouched(true);
                setBotId(id);
                setDestinations(ids);
              }}
            />
            <details className="rounded-xl border border-[var(--line)] p-3">
              <summary className="cursor-pointer font-semibold">
                Agendamento e prioridade das ofertas selecionadas
              </summary>
              <div className="mt-3">
                <PlanFields value={bulkPlan} onChange={setBulkPlan} />
              </div>
            </details>
            <div className="flex flex-wrap items-center gap-3">
              <button
                className="btn-secondary"
                onClick={() =>
                  setSelected(reviews.filter(validReview).filter(item => !dirtyReviews.current.has(item.id)).slice(0, 50).map((item) => item.id))
                }
              >
                Selecionar até 50 ofertas
              </button>
              <button className="btn-secondary" onClick={() => setSelected([])}>
                Desmarcar
              </button>
              <button
                className="btn-danger inline-flex items-center gap-2"
                disabled={clear.isPending || !candidates.data?.length}
                onClick={() => {
                  if (
                    window.confirm(
                      "Limpar todas as ofertas da fila de revisão, de todos os marketplaces?",
                    )
                  )
                    clear.mutate();
                }}
              >
                <Trash2 size={16} />
                Limpar fila
              </button>
              <button
                className="btn"
                disabled={
                  dirtyCount > 0 ||
                  !selectedIds.length ||
                  selectedIds.length > 50 ||
                  !destinations.length ||
                  bulk.isPending
                }
                onClick={() => bulk.mutate()}
              >
                Adicionar {selectedIds.length} à fila
              </button>
            </div>
            <p className="muted text-xs">
              A fila envia automaticamente quando a configuração de envio
              estiver ativa. Sem link afiliado, complete a oferta antes de
              aprovar.
            </p>
          </div>
          {bulk.isSuccess && (
            <p role="status" className="status-ok">
              Ofertas adicionadas à fila de publicação.
            </p>
          )}
          {candidates.isLoading && (
            <p className="muted">Carregando ofertas...</p>
          )}
          {dirtyCount > 0 && <p role="status" className="status-warn">{dirtyCount} oferta(s) com edição pendente. Aguarde o salvamento antes de aprovar em lote.</p>}
          {selectedIds.length > 0 && <aside className="card">Seleção: {selectedIds.length} ofertas · {destinations.length} grupos · {new Set(candidates.data?.filter(i => selectedIds.includes(i.id)).map(i => i.marketplace)).size} plataformas. Revise o agendamento acima antes de aprovar.</aside>}
          {reviews.map((item) => (
            <ReviewCard
              key={item.id}
              onDirty={onDirty}
              item={item}
              destinations={destinations}
              selected={selectedIds.includes(item.id)}
              onSelect={() =>
                setSelected((ids) =>
                  ids.includes(item.id)
                    ? ids.filter((id) => id !== item.id)
                    : [...ids, item.id],
                )
              }
              refresh={refresh}
            />
          ))}
          {!candidates.isLoading && !candidates.error && !reviews.length && (
            <div className="card muted">
              Nenhuma oferta para revisar.{" "}
              <Link className="text-violet-400 underline" href="/offers">
                Abrir mineradores
              </Link>
            </div>
          )}
        </>
      )}
      {tab === "queue" && (
        <>
          <label className="block max-w-xs">
            <span className="label">Filtrar por bot</span>
            <select
              value={queueBotFilter}
              onChange={(e) => setQueueBotFilter(e.target.value)}
            >
              <option value="">Todos os bots</option>
              {bots.data?.map((bot) => (
                <option key={bot.id} value={bot.id}>
                  {bot.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block max-w-xs">
            <span className="label">Status</span>
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Todos</option>
              <option value="scheduled">Agendadas para o futuro</option>
              {Object.entries(statusName).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {queue.isLoading && <p>Carregando fila...</p>}
          {[ ["scheduled", "Programadas"], ["pending", "Aguardando"], ["processing", "Enviando"], ["completed", "Concluídas"], ["failed", "Com erro"], ["cancelled", "Canceladas"] ].map(([stage, label]) => {
            const stageItems = publications.filter(item => (item.status === "pending" && item.scheduled_for && new Date(item.scheduled_for) > new Date() ? "scheduled" : item.status) === stage);
            return stageItems.length > 0 && <section key={stage} className="space-y-3"><h2 className="font-bold">{label} ({stageItems.length})</h2>{stageItems.map((item) => (
            <QueueCard
              key={`${item.id}:${item.message_text}:${item.priority}:${item.status}:${item.scheduled_for}:${item.expires_at}:${item.destination_id}`}
              bots={bots.data ?? []}
              groups={groups.data ?? []}
              item={item}
              refresh={refresh}
            />
          ))}
          </section>; })}
          {!queue.isLoading && !queue.error && !publications.length && (
            <p className="card muted">Nenhuma publicação neste filtro.</p>
          )}
        </>
      )}
      {tab === "settings" &&
        (settings.data ? (
          <PublicationSettings
            initial={settings.data}
            bots={bots.data ?? []}
            groups={groups.data ?? []}
            refresh={() =>
              qc.invalidateQueries({ queryKey: ["publication-settings"] })
            }
          />
        ) : (
          <p>Carregando configuração...</p>
        ))}
    </div>
  );
}
