"use client";

import { DestinationPicker } from "@/components/destination-picker";
import type { QueueOrder } from "@/lib/publication-order";

export type BotChoice = { id: string; name: string; active: boolean; channel?: "whatsapp" };
export type GroupChoice = {
  id: string;
  bot_id: string;
  name: string;
  bot_can_post: boolean;
};
export type RhythmProfile = {
  random_mode?: "interval" | "hour" | "day"; random_posts?: number;
  name: string; min: number; max: number; hour: number; day: number;
  start: number; end: number; weekdays: number[]; repeat: number; all_day: boolean;
};
export type PublicationPolicy = {
  queue_order?: QueueOrder;
  queue_random_seed?: string;
  random_mode?: "interval" | "hour" | "day";
  random_posts?: number;
  typing_enabled?: boolean;
  typing_random?: boolean;
  typing_min_seconds?: number;
  typing_max_seconds?: number;
  rhythm_profiles?: RhythmProfile[];
  bot_id: string | null;
  destination_ids: string[];
  preferred_marketplace: string;
  allowed_weekdays: number[];
  daily_limit: number;
  max_queue_age_hours: number;
};
export type PlanDraft = {
  mode: "queue" | "date" | "weekday";
  scheduled_for: string;
  weekday: number;
  minute_of_day: number;
  expires_at: string;
  priority: number;
};
export const emptyPlan: PlanDraft = {
  mode: "queue",
  scheduled_for: "",
  weekday: 0,
  minute_of_day: 540,
  expires_at: "",
  priority: 0,
};
export const weekDays = [
  "Segunda",
  "Terça",
  "Quarta",
  "Quinta",
  "Sexta",
  "Sábado",
  "Domingo",
];
export const defaultPolicy: PublicationPolicy = {
  queue_order: "fifo",
  bot_id: null,
  destination_ids: [],
  preferred_marketplace: "none",
  allowed_weekdays: [0, 1, 2, 3, 4, 5, 6],
  daily_limit: 0,
  max_queue_age_hours: 0,
};
const time = (value: number) =>
  `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;

export function brasiliaInput(value: string | null) {
  if (!value) return "";
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Sao_Paulo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(value));
  const part = (type: string) => parts.find((p) => p.type === type)?.value;
  return `${part("year")}-${part("month")}-${part("day")}T${part("hour")}:${part("minute")}`;
}

export function planPayload(plan: PlanDraft) {
  if (plan.mode === "date" && !plan.scheduled_for)
    throw new Error("Informe a data e o horário para publicar.");
  const stamp = (value: string) =>
    value ? new Date(`${value}-03:00`).toISOString() : null;
  return {
    ...plan,
    scheduled_for: plan.mode === "date" ? stamp(plan.scheduled_for) : null,
    expires_at: stamp(plan.expires_at),
  };
}

export function PlanFields({
  value,
  onChange,
  disabled = false,
}: {
  value: PlanDraft;
  onChange: (value: PlanDraft) => void;
  disabled?: boolean;
}) {
  return (
    <fieldset disabled={disabled} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <label>
          <span className="label">Quando publicar</span>
          <select
            value={value.mode}
            onChange={(e) =>
              onChange({ ...value, mode: e.target.value as PlanDraft["mode"] })
            }
          >
            <option value="queue">Assim que chegar a vez na fila</option>
            <option value="date">Em uma data específica</option>
            <option value="weekday">No próximo dia da semana escolhido</option>
          </select>
        </label>
        {value.mode === "date" && (
          <label>
            <span className="label">Data e horário (Brasília)</span>
            <input
              type="datetime-local"
              value={value.scheduled_for}
              onChange={(e) =>
                onChange({ ...value, scheduled_for: e.target.value })
              }
            />
          </label>
        )}
        {value.mode === "weekday" && (
          <>
            <label>
              <span className="label">Dia da semana</span>
              <select
                value={value.weekday}
                onChange={(e) =>
                  onChange({ ...value, weekday: Number(e.target.value) })
                }
              >
                {weekDays.map((day, i) => (
                  <option key={day} value={i}>
                    {day}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="label">Horário (Brasília)</span>
              <input
                type="time"
                value={time(value.minute_of_day)}
                onChange={(e) => {
                  const [h, m] = e.target.value.split(":").map(Number);
                  onChange({ ...value, minute_of_day: h * 60 + m });
                }}
              />
            </label>
          </>
        )}
        <label>
          <span className="label">Prioridade desta oferta</span>
          <select
            value={value.priority}
            onChange={(e) =>
              onChange({ ...value, priority: Number(e.target.value) })
            }
          >
            <option value={0}>Normal</option>
            <option value={50}>Alta</option>
            <option value={100}>Urgente · primeira na fila</option>
            {![0, 50, 100].includes(value.priority) && (
              <option value={value.priority}>
                Personalizada ({value.priority})
              </option>
            )}
          </select>
        </label>
        <label>
          <span className="label">Retirar da fila após (opcional)</span>
          <input
            type="datetime-local"
            value={value.expires_at}
            onChange={(e) => onChange({ ...value, expires_at: e.target.value })}
          />
        </label>
      </div>
      <p className="muted text-xs">
        O agendamento é para um único envio, a partir do horário escolhido,
        respeitando os dias permitidos, a pausa e os limites da automação.
        “Postar agora” antecipa o envio. O prazo de retirada é um controle seu,
        separado da validade do link afiliado.
      </p>
    </fieldset>
  );
}

export function BotGroups({
  bots,
  groups,
  botId,
  selected,
  onChange,
}: {
  bots: BotChoice[];
  groups: GroupChoice[];
  botId: string;
  selected: string[];
  onChange: (botId: string, groups: string[]) => void;
}) {
  return (
    <div className="space-y-3">
      <label className="block">
        <span className="label">Bot ou número que vai publicar</span>
        <select value={botId} onChange={(e) => onChange(e.target.value, [])}>
          <option value="">Todos os canais — Telegram e WhatsApp</option>
          {bots
            .filter((bot) => bot.active)
            .map((bot) => (
              <option key={bot.id} value={bot.id}>
                {bot.name} - {bot.channel === "whatsapp" ? "WhatsApp" : "Telegram"}
              </option>
            ))}
        </select>
      </label>
      <DestinationPicker
          destinations={groups.filter(group => (!botId || group.bot_id === botId) && bots.some(bot => bot.id === group.bot_id && bot.active)).map(group => ({
            ...group, name: `${group.name} - ${bots.find(bot => bot.id === group.bot_id)?.channel === "whatsapp" ? "WhatsApp" : "Telegram"}`,
          }))}
          selected={selected}
          onChange={(ids) => onChange(botId, ids)}
        />
      <p className="muted text-sm">Em Todos os canais, selecione destinos do Telegram e WhatsApp para enviar a mesma oferta aos dois.</p>
    </div>
  );
}

export function CommissionReminder() {
  return <p className="rounded-xl border border-[var(--line)] p-4 text-sm">Validade para publicação: Mercado Livre 24 horas e Shopee 7 dias a partir da geração do link. Informe a data real quando o link tiver sido gerado fora do painel. Links vencidos ficam bloqueados até serem atualizados.</p>;
}
