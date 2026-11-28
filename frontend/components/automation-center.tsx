"use client";

import Link from "next/link";
import {AffiliateLinkControl, AffiliateLifetime} from "@/components/affiliate-link-control";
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
import {
  queueOrderOptions,
  sortQueueItems,
  type QueueOrder,
} from "@/lib/publication-order";

type Candidate = {
  affiliate_generated_at: string | null;
  created_at: string;
  id: string;
  title: string;
  marketplace: string;
  current_price: string;
  image_url: string;
  affiliate_url: string | null;
  message_text: string | null;
};
type Queue = AffiliateLifetime & {
  channel?: "whatsapp";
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
  category?: string | null;
  current_price?: string | number | null;
  created_at?: string | null;
  available_at?: string | null;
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
  "Ofertas expiradas": "#d93025",
  "Em andamento": "#b87900", Enviados: "#248a3d",
  "Aguardando regras": "#b87900", "Com falha": "#d93025",
};
const marketplaceNames: Record<string, string> = {
  mercado_livre: "Mercado Livre",
  shopee: "Shopee",
  shein: "SHEIN",
  aliexpress: "AliExpress",
};
const marketplaceName = (value: string) => marketplaceNames[value] || "Manual";
const queueKey = (item: Queue) => `${item.channel ?? "telegram"}:${item.id}`;
const statusName: Record<string, string> = {
  pending: "Aguardando envio",
  processing: "Em andamento",
  completed: "Enviado",
  failed: "Falhou",
  cancelled: "Cancelado",
};
const delayLabels: Record<string, string> = {
  affiliate_expired: "Link afiliado expirado. Atualize o link e a data de geração para liberar o envio.",
  delivery_unknown: "Envio sem confirmação. Confira a mensagem no canal e informe o resultado abaixo.",
  sending: "Aguardando confirmação do envio",
  ready: "Pronta para processamento", paused: "Automação pausada", scheduled: "Programada",
  rhythm: "Intervalo entre posts", hours: "Fora do horário", weekday: "Dia não permitido",
  hourly: "Limite por hora", daily: "Limite diário", duplicate: "Produto repetido",
  expired: "Prazo encerrado", destination: "Bot ou grupo indisponível", retry: "Aguardando nova tentativa",
};
const delayFixes: Record<string, { label: string; tab: "settings" | "queue" }> = {
  paused: { label: "Revisar ritmo e ativação", tab: "settings" }, scheduled: { label: "Revisar agendamento", tab: "queue" }, retry: { label: "Ver nova tentativa", tab: "queue" },
  rhythm: { label: "Revisar ritmo", tab: "settings" }, hours: { label: "Revisar horário permitido", tab: "settings" }, weekday: { label: "Revisar dias permitidos", tab: "settings" },
  hourly: { label: "Revisar limite por hora", tab: "settings" }, daily: { label: "Revisar limite diário", tab: "settings" }, duplicate: { label: "Revisar bloqueio de repetição", tab: "settings" },
  destination: { label: "Escolher bot ou grupo", tab: "queue" }, expired: { label: "Revisar validade da publicação", tab: "queue" }, affiliate_expired: { label: "Atualizar link afiliado", tab: "queue" },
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
  availableDestinations,
  onDestinationsChange,
  selected,
  onSelect,
  refresh,
  onDirty,
}: {
  onDirty: (id: string, dirty: boolean) => void;
  item: Candidate;
  destinations: string[];
  availableDestinations: GroupChoice[];
  onDestinationsChange: (ids: string[]) => void;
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
    affiliate_generated_at: item.affiliate_generated_at,
    message_text: item.message_text ?? "",
  });
  const [persisted, setPersisted] = useState(draft);
  const [imageFailed, setImageFailed] = useState(false);
  const validImage = !draft.image_url || (/^https?:\/\/[^\s/]+(?:\/[^\s]*)?$/.test(draft.image_url) && draft.image_url.length <= 2048);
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
      if (snapshot.image_url && (!/^https?:\/\/[^\s/]+(?:\/[^\s]*)?$/.test(snapshot.image_url) || snapshot.image_url.length > 2048))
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
      {draft.image_url && validImage && !imageFailed ? <img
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
            <span className="label">Link da foto (opcional)</span>
            <input type="url" maxLength={2048} value={draft.image_url} placeholder="https://exemplo.com/foto.jpg"
              aria-invalid={!validImage} onChange={e => { action.reset(); setDraft({...draft, image_url: e.target.value}); }} />
          </label>
          <p className="muted mt-2 text-xs">Cole o link público direto da imagem ou deixe vazio para publicar somente o texto. A alteração será salva automaticamente.</p>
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
              setDraft({ ...draft, affiliate_url: e.target.value, affiliate_generated_at: null })
            }
          />
        </label>
        <label className="block"><span className="label">Geração do link afiliado (Brasília, opcional)</span><input type="datetime-local" value={brasiliaInput(draft.affiliate_generated_at)} max={brasiliaInput(new Date().toISOString())} onChange={e => setDraft({...draft, affiliate_generated_at: e.target.value ? new Date(`${e.target.value}-03:00`).toISOString() : null})}/><span className="muted text-xs">Informe quando gerou o link. Sem essa informação, o cadastro será usado como estimativa.</span></label>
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
        <p className="muted text-xs">Checklist: {draft.title.trim().length >= 5 ? "✓" : "○"} título (5 caracteres) · {Number(draft.current_price) > 0 ? "✓" : "○"} preço positivo · {/https?:\/\//.test(draft.affiliate_url) ? "✓" : "○"} link · {draft.message_text.trim().length >= 50 ? "✓" : "○"} mensagem (50–1024 caracteres) · {destinations.length ? "✓" : "○"} destino</p>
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
        <details className="rounded-xl border border-[var(--line)] p-3">
          <summary className="cursor-pointer font-semibold text-sm">Destino somente desta oferta</summary>
          <div className="mt-3">
            <DestinationPicker destinations={availableDestinations} selected={destinations} onChange={onDestinationsChange} />
          </div>
          <p className="muted mt-2 text-xs">Esta escolha vale apenas para esta oferta, inclusive na aprovação em lote.</p>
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
  openTab,
  openStatus,
}: {
  item: Queue;
  refresh: () => void;
  bots: BotChoice[];
  groups: GroupChoice[];
  openTab: (tab: "settings" | "queue") => void;
  openStatus: (status: string) => void;
}) {
  const [message, setMessage] = useState(item.message_text);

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
      <AffiliateLinkControl key={`${item.offer_id}:${item.affiliate_generated_at}:${item.affiliate_url}`} item={item} refresh={refresh}/>
      {item.delay_reason && (() => { const reason = item.delay_reason; const fix = delayFixes[reason]; return <div className="rounded-lg border border-[var(--line)] p-3 text-sm"><p>{delayLabels[reason] ?? reason}{item.eligible_at && ` · Elegível a partir de ${new Date(item.eligible_at).toLocaleString("pt-BR", { timeZone: "America/Sao_Paulo" })}`}</p>{fix && <button type="button" className="btn-secondary mt-2" onClick={() => { openTab(fix.tab); if (fix.tab === "queue") openStatus(reason === "scheduled" ? "scheduled" : ""); window.setTimeout(() => document.getElementById("automation-content")?.scrollIntoView({behavior: "smooth", block: "start"}), 0); }}>{fix.label}</button>}</div>; })()}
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
                <span className="label">Bot ou número</span>
                <select
                  value={botId}
                  onChange={(e) => {
                    setBotId(e.target.value);
                    setDestinationId("");
                  }}
                >
                  {bots.map((bot) => (
                    <option key={bot.id} value={bot.id}>
                      {bot.name} - {bot.channel === "whatsapp" ? "WhatsApp" : "Telegram"}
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
                        {group.name} - {bots.find(bot => bot.id === group.bot_id)?.channel === "whatsapp" ? "WhatsApp" : "Telegram"}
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
              item.affiliate_expired ||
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
  random_mode: s.policy.random_mode ?? "interval", random_posts: s.policy.random_posts ?? 1,
  min: s.minimum_interval_minutes, max: s.maximum_interval_minutes,
  hour: s.hourly_limit, day: s.policy.daily_limit, start: s.allowed_start_minute,
  end: s.allowed_end_minute, weekdays: [...s.policy.allowed_weekdays].sort(),
  repeat: s.repeat_block_days, all_day: s.run_all_day,
});
const matchesProfile = (s: Settings, p: RhythmProfile) => {
  const {name, ...values} = {random_mode: "interval", random_posts: 1, ...p};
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
                setSettings({...settings, minimum_interval_minutes: preset.min, maximum_interval_minutes: preset.max, hourly_limit: preset.hour, allowed_start_minute: preset.start, allowed_end_minute: preset.end, run_all_day: preset.all_day, repeat_block_days: preset.repeat, policy: {...settings.policy, random_mode: preset.random_mode ?? "interval", random_posts: preset.random_posts ?? 1, daily_limit: preset.day, allowed_weekdays: [...preset.weekdays]}});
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
            <option value="shein">SHEIN primeiro</option>
            <option value="aliexpress">AliExpress primeiro</option>
          </select>
        </label>
<p className="muted text-xs">A prioridade individual vem antes da preferência de plataforma.</p></section>
      <section className="space-y-4 rounded-xl border border-[var(--line)] p-4">
        <h3 className="font-bold">Horários aleatórios</h3>
        <label><span className="label">Modo de publicação</span><select value={settings.policy.random_mode ?? "interval"} onChange={e => setSettings({...settings, policy: {...settings.policy, random_mode: e.target.value as PublicationPolicy["random_mode"]}})}>
          <option value="interval">Intervalo entre posts</option><option value="hour">Minutos aleatórios dentro de cada hora</option><option value="day">Horários aleatórios durante o dia</option>
        </select></label>
        {settings.policy.random_mode && settings.policy.random_mode !== "interval" && <label><span className="label">Quantidade de horários por {settings.policy.random_mode === "hour" ? "hora" : "dia"}, por grupo</span><input type="number" min={1} max={60} value={settings.policy.random_posts ?? 1} onChange={e => setSettings({...settings, policy: {...settings.policy, random_posts: Number(e.target.value)}})}/></label>}
        <p className="muted text-xs">Os horários são sorteados por grupo a cada período, dentro da janela permitida. Pausas, intervalos e limites continuam valendo; a quantidade é um máximo de oportunidades de envio.</p>
      </section>
      <section className="space-y-4 rounded-xl border border-[var(--line)] p-4">
        <h3 className="font-bold">WhatsApp: mostrar “digitando...”</h3>
        <label><span className="label">Ativar antes do envio</span><select value={settings.policy.typing_enabled ? "yes" : "no"} onChange={e => setSettings({...settings, policy: {...settings.policy, typing_enabled: e.target.value === "yes"}})}><option value="no">Não</option><option value="yes">Sim</option></select></label>
        {settings.policy.typing_enabled && <div className="grid gap-3 sm:grid-cols-3">
          <label><span className="label">Aleatoriedade do delay</span><select value={settings.policy.typing_random === false ? "fixed" : "random"} onChange={e => setSettings({...settings, policy: {...settings.policy, typing_random: e.target.value === "random"}})}><option value="random">Aleatório entre mínimo e máximo</option><option value="fixed">Fixo</option></select></label>
          <label><span className="label">{settings.policy.typing_random === false ? "Delay" : "Delay mínimo"} (segundos)</span><input type="number" min={1} max={25} value={settings.policy.typing_min_seconds ?? 2} onChange={e => setSettings({...settings, policy: {...settings.policy, typing_min_seconds: Number(e.target.value), typing_max_seconds: Math.max(Number(e.target.value), settings.policy.typing_max_seconds ?? 8)}})}/></label>
          {settings.policy.typing_random !== false && <label><span className="label">Delay máximo (segundos)</span><input type="number" min={settings.policy.typing_min_seconds ?? 2} max={25} value={settings.policy.typing_max_seconds ?? 8} onChange={e => setSettings({...settings, policy: {...settings.policy, typing_max_seconds: Number(e.target.value)}})}/></label>}
        </div>}
      </section>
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
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("tab") === "queue") setTab("queue");
    if (["processing", "completed", "affiliate_expired"].includes(params.get("status") ?? "")) setStatus(params.get("status")!);
  }, []);
  const [marketplace, setMarketplace] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [queueBotFilter, setQueueBotFilter] = useState("");
  const [queueGroupFilter, setQueueGroupFilter] = useState("");
  const [queueOrder, setQueueOrder] = useState<QueueOrder>("fifo");
  const [selectedQueue, setSelectedQueue] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [destinations, setDestinations] = useState<string[]>([]);
  const [offerDestinations, setOfferDestinations] = useState<Record<string, string[]>>({});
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
  useEffect(() => {
    if (settings.data) setQueueOrder(settings.data.policy.queue_order ?? "fifo");
  }, [settings.data?.policy.queue_order]);
  const saveQueueOrder = useMutation({
    mutationFn: ({ order, reshuffle = false }: { order: QueueOrder; reshuffle?: boolean }) =>
      api<Settings>("/automation/publication-settings/order", {
        method: "PATCH",
        body: JSON.stringify({ queue_order: order, reshuffle }),
      }),
    onSuccess: (data) => qc.setQueryData(["publication-settings"], data),
    onError: () => {
      const saved = qc.getQueryData<Settings>(["publication-settings"]);
      if (saved) setQueueOrder(saved.policy.queue_order ?? "fifo");
    },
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
    queryKey: ["automation-destinations"],
    queryFn: () => api<GroupChoice[]>("/automation/destinations"),
  });
  const bots = useQuery({
    queryKey: ["automation-publishers"],
    queryFn: () => api<BotChoice[]>("/automation/publishers"),
  });
  useEffect(() => {
    if (settings.data && !routingTouched) {
      setBotId(settings.data.policy.bot_id ?? "");
      setDestinations(settings.data.policy.destination_ids);
    }
  }, [settings.data, routingTouched]);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["summary"] });
    qc.invalidateQueries({ queryKey: ["wa-queue"] });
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
  const clearExpired = useMutation({
    mutationFn: () => api<{ cleared: number }>("/automation/publication-queue/clear-expired", { method: "POST" }),
    onSuccess: refresh,
  });
  const clearUncertain = useMutation({
    mutationFn: () => api<{ cleared: number }>("/automation/publication-queue/clear-uncertain", { method: "POST" }),
    onSuccess: () => { setSelectedQueue([]); refresh(); },
  });
  const clearFailed = useMutation({
    mutationFn: () => api<{ cleared: number }>("/automation/publication-queue/clear-failed", { method: "POST" }),
    onSuccess: () => { setSelectedQueue([]); refresh(); },
  });
  const clearPending = useMutation({
    mutationFn: (items: Queue[] | null) => api<{ cleared: number }>("/automation/publication-queue/clear-pending", {
      method: "POST",
      body: JSON.stringify(items === null ? { all_pending: true } : {
        items: items.map(item => ({ id: item.id, channel: item.channel ?? "telegram" })),
      }),
    }),
    onSuccess: () => { setSelectedQueue([]); refresh(); },
  });
  const selectedIds = selected.filter((id) =>
    candidates.data?.some((item) => item.id === id && validReview(item)) && !dirtyReviews.current.has(id),
  );
  const bulk = useMutation({
    mutationFn: async () => {
      const batches = new Map<string, { ids: string[]; destinations: string[] }>();
      for (const id of selectedIds) {
        const targets = offerDestinations[id] ?? destinations;
        if (!targets.length) throw new Error("Escolha o destino de cada oferta selecionada.");
        const key = [...targets].sort().join(",");
        const batch = batches.get(key) ?? { ids: [], destinations: targets };
        batch.ids.push(id);
        batches.set(key, batch);
      }
      const result = { approved: 0, sent: 0 };
      for (const batch of batches.values()) {
        const response = await api<{ approved: number; sent: number }>("/candidates/approve-bulk", {
          method: "POST",
          body: JSON.stringify({ candidate_ids: batch.ids, destination_ids: batch.destinations,
            send_now: false, plan: planPayload(bulkPlan) }),
        });
        result.approved += response.approved;
        result.sent += response.sent;
      }
      return result;
    },
    onSuccess: () => {
      setSelected([]);
      refresh();
    },
    onError: refresh,
  });
  const matches = (item: { marketplace: string; title: string }) =>
    (!marketplace || item.marketplace === marketplace) &&
    item.title.toLocaleLowerCase().includes(search.toLocaleLowerCase());
  const reviews = candidates.data?.filter(matches) ?? [];
  const orderedQueue = sortQueueItems(
    queue.data ?? [],
    queueOrder,
    settings.data?.policy.preferred_marketplace ?? "none",
    settings.data?.policy.queue_random_seed ?? "",
  );
  const queueGroups = new Map<string, { id: string; bot_id: string; name: string }>();
  for (const group of groups.data ?? []) queueGroups.set(group.id, group);
  // Preserve filters for groups represented only in the publication history.
  for (const item of queue.data ?? []) {
    if (!queueGroups.has(item.destination_id)) queueGroups.set(item.destination_id, {
      id: item.destination_id, bot_id: item.bot_id, name: item.destination,
    });
  }
  const queueGroupOptions = [...queueGroups.values()]
    .filter(group => !queueBotFilter || group.bot_id === queueBotFilter)
    .sort((a, b) => a.name.localeCompare(b.name, "pt-BR"));
  const publications =
    orderedQueue.filter(
      (item) =>
        matches(item) &&
        (!queueBotFilter || item.bot_id === queueBotFilter) &&
        (!queueGroupFilter || item.destination_id === queueGroupFilter) &&
        (!status ||
          (status === "scheduled"
            ? item.status === "pending" &&
              !!item.scheduled_for &&
              new Date(item.scheduled_for) > new Date()
            : status === "affiliate_expired" ? item.affiliate_expired && ["pending", "failed"].includes(item.status)
            : status === "ready" ? item.status === "pending" && item.delay_reason === "ready"
            : status === "rules" ? item.status === "pending" && item.delay_reason !== "ready" && item.delay_reason !== "scheduled"
            : item.status === status)),
    ) ?? [];
  const pendingVisible = publications.filter(item => item.status === "pending");
  const rulesPendingVisible = pendingVisible.filter(item => item.delay_reason !== "ready" && item.delay_reason !== "scheduled");
  const selectedPending = pendingVisible.filter(item => selectedQueue.includes(queueKey(item)));
  const pendingCount = queue.data?.filter(item => item.status === "pending").length ?? 0;
  const error =
    candidates.error ||
    queue.error ||
    settings.error ||
    bots.error ||
    groups.error ||
    saveQueueOrder.error ||
    bulk.error ||
    clear.error || clearExpired.error || clearPending.error || clearFailed.error || clearUncertain.error;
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
          {[ ["Revisar", candidates.data?.length ?? 0], ["Programadas", queue.data?.filter(q => q.status === "pending" && q.scheduled_for && new Date(q.scheduled_for) > new Date()).length ?? 0], ["Prontas", queue.data?.filter(q => q.delay_reason === "ready").length ?? 0], ["Aguardando regras", queue.data?.filter(q => q.status === "pending" && q.delay_reason !== "ready" && q.delay_reason !== "scheduled").length ?? 0], ["Ofertas expiradas", new Set(queue.data?.filter(q => q.affiliate_expired && ["pending", "failed"].includes(q.status)).map(q => q.offer_id)).size], ["Com falha", queue.data?.filter(q => q.status === "failed").length ?? 0], ["Em andamento", queue.data?.filter(q => q.status === "processing").length ?? 0], ["Enviados", queue.data?.filter(q => q.status === "completed").length ?? 0] ].map(([label, count]) => <button type="button" key={label} onClick={() => {setTab(label === "Revisar" ? "review" : "queue"); setStatus(({"Em andamento": "processing", Enviados: "completed", Programadas: "scheduled", Prontas: "ready", "Aguardando regras": "rules", "Com falha": "failed", "Ofertas expiradas": "affiliate_expired"} as Record<string, string>)[String(label)] || ""); setMarketplace(""); setSearch(""); setQueueBotFilter(""); setQueueGroupFilter(""); setSelectedQueue([]); window.setTimeout(() => document.getElementById("automation-content")?.scrollIntoView({behavior: "smooth", block: "start"}), 0);}} className="automation-status rounded-xl border p-3 text-left cursor-pointer hover:brightness-95 focus-visible:ring-2" style={{ "--status-color": statusColors[String(label)] } as React.CSSProperties}><p className="text-sm font-semibold">{label}</p><p className="text-2xl font-bold">{count}</p></button>)}
        </div>
        <p className="muted text-xs">Revisão: {Object.entries(marketplaceNames).map(([marketplace, name]) => `${candidates.data?.filter(item => item.marketplace === marketplace).length ?? 0} ${name}`).join(" · ")}. Publicação conta envios por grupo. Atualização a cada 10 segundos.</p>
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
        <section className="card space-y-5" aria-label="Filtros das ofertas">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-bold">{tab === "queue" ? "Filtrar filas de publicação" : "Filtrar ofertas para revisão"}</h2>
              <p className="muted mt-1 text-sm">{tab === "queue" ? "Escolha o grupo para acompanhar as ofertas destinadas a ele." : "Encontre as ofertas que você quer revisar."}</p>
            </div>
            <button type="button" className="btn-secondary" disabled={dirtyCount > 0} onClick={() => {
              setMarketplace(""); setSearch(""); setStatus(""); setQueueBotFilter(""); setQueueGroupFilter(""); setSelectedQueue([]);
            }}>Limpar filtros</button>
          </div>
          <div className="grid items-end gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {tab === "queue" && (<>
          <label className="block sm:col-span-2">
            <span className="label">Fila do grupo de destino</span>
            <select
              value={queueGroupFilter}
              onChange={(event) => {
                setQueueGroupFilter(event.target.value);
                setStatus("pending");
                setSelectedQueue([]);
              }}
            >
              <option value="">Todos os grupos</option>
              {queueGroupOptions.map(group => {
                const publisher = bots.data?.find(bot => bot.id === group.bot_id)?.name
                  ?? queue.data?.find(item => item.destination_id === group.id)?.bot_name;
                const pending = queue.data?.filter(item => item.destination_id === group.id && item.status === "pending").length ?? 0;
                return <option key={group.id} value={group.id}>
                  {group.name}{publisher ? ` · ${publisher}` : ""} · {pending} aguardando
                </option>;
              })}
            </select>
          </label>
          <label className="block">
            <span className="label">Filtrar por bot ou número</span>
            <select
              value={queueBotFilter}
              onChange={(e) => {
                setQueueBotFilter(e.target.value);
                setQueueGroupFilter("");
                setSelectedQueue([]);
              }}
            >
              <option value="">Todos os bots e números</option>
              {bots.data?.map((bot) => (
                <option key={bot.id} value={bot.id}>
                  {bot.name}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="label">Status</span>
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Todos</option>
              <option value="scheduled">Agendadas para o futuro</option><option value="affiliate_expired">Ofertas expiradas</option><option value="ready">Prontas</option><option value="rules">Aguardando regras</option>
              {Object.entries(statusName).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
            </>)}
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
              <option value="shein">SHEIN</option>
              <option value="aliexpress">AliExpress</option>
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
          {tab === "queue" && <div className="border-t border-[var(--line)] pt-4">
          <p role="status" className="muted text-sm">
            {queueGroupFilter ? `Fila de ${queueGroups.get(queueGroupFilter)?.name ?? "grupo selecionado"}` : "Filas de todos os grupos"}
            {` · ${publications.length} publicação(ões) neste filtro · ${pendingVisible.length} aguardando envio`}
          </p>
            <p className="muted mt-1 text-xs">Ao escolher um grupo, a lista mostra primeiro as ofertas aguardando envio. Use Status para consultar os outros estados.</p>
          </div>}
          {tab === "queue" && <details className="border-t border-[var(--line)] pt-4">
            <summary className="cursor-pointer text-sm font-semibold">Ordem de postagem · {queueOrderOptions.find(option => option.value === queueOrder)?.label}</summary>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="label">Ordem de postagem</span>
            <select
              value={queueOrder}
              disabled={!settings.data || saveQueueOrder.isPending}
              onChange={(event) => {
                const order = event.target.value as QueueOrder;
                setQueueOrder(order);
                saveQueueOrder.mutate({ order });
              }}
            >
              {queueOrderOptions.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <div>
            <button
              type="button"
              className="btn-secondary mb-2"
              disabled={!settings.data || saveQueueOrder.isPending}
              onClick={() => saveQueueOrder.mutate({ order: "random", reshuffle: true })}
            >
              {saveQueueOrder.isPending ? "Salvando…" : "Embaralhar fila"}
            </button>
          <p className="muted text-sm">
            Cada clique gera e salva uma nova ordem aleatória para a fila. A configuração vale para todos os grupos.
          </p>
          <p className="muted text-sm">
            A lista é reordenada na hora e a escolha fica salva. Prioridades
            manuais e horários agendados continuam sendo respeitados.
            {(queueOrder === "masculine" || queueOrder === "feminine") &&
              " O gênero é identificado por palavras no título ou categoria e pode não ser detectado em todos os produtos."}
            {saveQueueOrder.isPending && " Salvando preferência…"}
          </p>
          </div>
            </div>
          </details>}
        </section>
      )}
      <div id="automation-content" className="scroll-mt-4" />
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
                  selectedIds.some(id => !(offerDestinations[id] ?? destinations).length) ||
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
              destinations={offerDestinations[item.id] ?? destinations}
              availableDestinations={groups.data ?? []}
              onDestinationsChange={ids => setOfferDestinations(current => ({ ...current, [item.id]: ids }))}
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
          <div className="card space-y-3">
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-secondary" disabled={clearPending.isPending || !(status === "rules" ? rulesPendingVisible : pendingVisible).length}
                onClick={() => setSelectedQueue((status === "rules" ? rulesPendingVisible : pendingVisible).map(queueKey))}>Selecionar {status === "rules" ? "aguardando regras" : "aguardando envio"} neste filtro</button>
              <button type="button" className="btn-secondary" disabled={clearPending.isPending || !selectedQueue.length}
                onClick={() => setSelectedQueue([])}>Desmarcar</button>
              <button type="button" className="btn-danger" disabled={clearPending.isPending || !selectedPending.length}
                onClick={() => {
                  if (window.confirm(`Cancelar ${selectedPending.length} publicação(ões) selecionada(s)?`)) clearPending.mutate(selectedPending);
                }}>Limpar selecionadas ({selectedPending.length})</button>
              <button type="button" className="btn-danger inline-flex items-center gap-2" disabled={clearPending.isPending || queue.isFetching || !pendingCount}
                onClick={() => {
                  if (window.confirm("Cancelar TODAS as publicações aguardando, incluindo agendadas e ocultas pelos filtros, no Telegram e WhatsApp?")) clearPending.mutate(null);
                }}><Trash2 size={16} />{clearPending.isPending ? "Limpando..." : "Cancelar envio de toda a fila"}</button>
            </div>
            <p className="muted text-sm">Cancelar envio remove ofertas aguardando, incluindo agendadas. Limpar toda a fila também inclui ofertas ocultas pelos filtros. Envios em andamento e histórico são preservados.</p>
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-danger inline-flex items-center gap-2"
                disabled={clearFailed.isPending || queue.isFetching || !queue.data?.some(item => item.status === "failed")}
                onClick={() => {
                  if (window.confirm("Limpar todas as ofertas com falha do Telegram e WhatsApp, incluindo as ocultas pelos filtros? Elas serão marcadas como canceladas.")) clearFailed.mutate();
                }}><Trash2 size={16} />{clearFailed.isPending ? "Limpando..." : "Limpar ofertas com falha"}</button>
              <p className="muted text-sm">Limpa todas as falhas, incluindo as ocultas pelos filtros. Os itens ficam no histórico de canceladas.</p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" className="btn-danger" disabled={clearUncertain.isPending || queue.isFetching}
                onClick={() => {
                  if (window.confirm('Remover da fila todas as tentativas com “Confira o grupo” iniciadas há mais de cinco minutos, incluindo as ocultas pelos filtros? O resultado permanece incerto. Isso não apaga mensagens já recebidas no grupo.')) clearUncertain.mutate();
                }}><Trash2 size={16} />{clearUncertain.isPending ? "Removendo..." : "Remover publicações sem confirmação"}</button>
              <span className="text-sm text-muted">Após cinco minutos, tentativas sem confirmação ficam isoladas e as próximas ofertas seguem sem reenviar a tentativa incerta.</span>
            </div>
            {clearUncertain.isSuccess && <p role="status" className="status-ok">{clearUncertain.data.cleared} publicação(ões) sem confirmação removida(s) da fila.</p>}
            {clearFailed.isSuccess && <p role="status" className="status-ok">{clearFailed.data.cleared} publicação(ões) com falha limpa(s).</p>}
            {clearPending.isSuccess && <p role="status" className="status-ok">{clearPending.data.cleared} publicação(ões) cancelada(s).</p>}
          </div>
          {status === "affiliate_expired" && <div className="space-y-2">
            <button type="button" className="btn-secondary"
              disabled={clearExpired.isPending || !queue.data?.some(item => item.affiliate_expired && ["pending", "failed"].includes(item.status))}
              onClick={() => {
                if (window.confirm("Limpar todas as ofertas expiradas da sua fila, incluindo as ocultas pelos filtros? As publicações pendentes ou com falha serão canceladas. O histórico de envios será preservado.")) clearExpired.mutate();
              }}>
              {clearExpired.isPending ? "Limpando..." : "Limpar ofertas expiradas"}
            </button>
            <p className="muted text-sm">Limpa todas as ofertas expiradas do Telegram e WhatsApp, incluindo as ocultas pelos filtros.</p>
            {clearExpired.isSuccess && <p role="status" className="status-ok">Limpeza concluída: {clearExpired.data.cleared} publicação(ões) cancelada(s).</p>}
          </div>}
          {status === "processing" && <p className="card text-sm">Estes itens estão sendo enviados ou aguardam confirmação. Quando houver envio sem confirmação, confira a mensagem no grupo e informe o resultado no item. Para WhatsApp, abra os detalhes em Logs.</p>}
          {queue.isLoading && <p>Carregando fila...</p>}
          {[ ["scheduled", "Programadas"], ["pending", "Aguardando"], ["processing", "Em andamento"], ["completed", "Enviados"], ["failed", "Com erro"], ["cancelled", "Canceladas"] ].map(([stage, label]) => {
            const stageItems = publications.filter(item => (item.status === "pending" && item.scheduled_for && new Date(item.scheduled_for) > new Date() ? "scheduled" : item.status) === stage);
            return stageItems.length > 0 && <section key={stage} className="space-y-3"><h2 className="font-bold">{label} ({stageItems.length})</h2>{stageItems.map((item) => (
            <div key={queueKey(item)} className="space-y-2">
              {item.status === "pending" && <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" className="h-4 w-4" disabled={clearPending.isPending}
                  checked={selectedQueue.includes(queueKey(item))}
                  onChange={event => setSelectedQueue(ids => event.target.checked ? [...ids, queueKey(item)] : ids.filter(id => id !== queueKey(item)))} />
                Selecionar {item.title}
              </label>}
            {item.channel === "whatsapp" ? <WhatsAppQueueCard key={`${item.id}:${item.affiliate_generated_at}:${item.message_text}`} item={item} refresh={refresh}/> : <QueueCard
              key={`${item.id}:${item.affiliate_generated_at}:${item.message_text}:${item.priority}:${item.status}:${item.scheduled_for}:${item.expires_at}:${item.destination_id}`}
              bots={bots.data ?? []}
              groups={groups.data ?? []}
              item={item}
              refresh={refresh}
              openTab={setTab}
              openStatus={setStatus}
            />}
            </div>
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


function WhatsAppQueueCard({item, refresh}: {item: Queue; refresh: () => void}) {
  const action = useMutation({mutationFn: (action: string) => { if (action === "send" && item.affiliate_expired) throw new Error("Atualize o link expirado antes de enviar."); return api(`/whatsapp/queue/${item.id}/action`, {method: "POST", body: JSON.stringify({action})}); }, onSuccess: refresh});
  return <article className="card space-y-3"><h3 className="font-bold">{item.title}</h3><p>{item.bot_name} · {item.destination}</p><AffiliateLinkControl item={item} refresh={refresh}/><p className="whitespace-pre-wrap text-sm">{item.message_text}</p><p className="muted text-sm">{statusName[item.status] ?? item.status} · {delayLabels[item.delay_reason ?? ""] ?? ""}</p>{item.error && <p role="alert">{item.error}</p>}{action.error && <p role="alert">{action.error.message}</p>}<div className="flex gap-3">{item.status === "pending" && <><button className="btn" disabled={action.isPending || item.affiliate_expired} onClick={() => action.mutate("send")}>Postar agora</button><button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate("cancel")}>Cancelar</button></>}{item.status === "failed" && <button className="btn-secondary" disabled={action.isPending} onClick={() => action.mutate("retry")}>Tentar novamente</button>}<Link className="btn-secondary" href="/logs?source=whatsapp">Ver detalhes e conferir envio</Link></div></article>;
}
