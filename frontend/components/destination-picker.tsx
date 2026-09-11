"use client";

import {Check, RadioTower} from "lucide-react";

export type DestinationOption = {id: string; name: string; bot_can_post: boolean};

export function DestinationPicker({destinations, selected, onChange, compact = false}: {
  destinations: DestinationOption[];
  selected: string[];
  onChange: (ids: string[]) => void;
  compact?: boolean;
}) {
  const available = destinations.filter(destination => destination.bot_can_post);
  const toggle = (id: string) => onChange(
    selected.includes(id) ? selected.filter(item => item !== id) : [...selected, id]
  );
  return <div className="destination-picker">
    <div className="mb-2 flex items-center justify-between gap-3">
      <span className="label mb-0 flex items-center gap-2"><RadioTower size={15}/>Para onde enviar</span>
      {!!available.length && <button type="button" className="text-xs font-semibold text-violet-400" onClick={() => onChange(selected.length === available.length ? [] : available.map(item => item.id))}>
        {selected.length === available.length ? "Limpar" : "Selecionar todos"}
      </button>}
    </div>
    <div className={`grid gap-2 ${compact ? "sm:grid-cols-2" : "md:grid-cols-2 xl:grid-cols-3"}`}>
      {available.map(destination => {
        const active = selected.includes(destination.id);
        return <button type="button" key={destination.id} onClick={() => toggle(destination.id)} className={`destination-choice ${active ? "destination-choice-active" : ""}`} aria-pressed={active}>
          <span className="destination-check">{active && <Check size={13}/>}</span>
          <span className="min-w-0 truncate">{destination.name}</span>
        </button>;
      })}
    </div>
    {!available.length && <p className="muted rounded-xl border border-dashed p-3 text-xs">Nenhum grupo com permissão para publicar. Conecte um destino na tela Canais.</p>}
    {!!available.length && !selected.length && <p className="mt-2 text-xs text-amber-600">Selecione pelo menos um grupo.</p>}
  </div>;
}
