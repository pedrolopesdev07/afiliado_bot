"use client";
import {useState} from "react";
import {useMutation} from "@tanstack/react-query";
import {Sparkles} from "lucide-react";
import {api} from "@/lib/api";

export function LLMSuggestions({identity, kind = "offers", platform = "telegram", onApply}: {
  identity: string; kind?: "offers" | "candidates" | "queue"; platform?: "telegram" | "whatsapp"; onApply: (text: string) => void;
}) {
  const [tone, setTone] = useState("casual");
  const mutation = useMutation({mutationFn: () => api<{suggestions: {content: string; rationale: string}[]}>(`/${kind}/${identity}/suggest-message`, {
    method: "POST", body: JSON.stringify({tone, platform}),
  })});
  return <section className="rounded-xl border border-violet-400/20 p-3 space-y-3">
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label="Tom da sugestão" value={tone} onChange={e => setTone(e.target.value)} className="!w-auto">
        <option value="casual">Casual</option><option value="premium">Premium</option><option value="curiosity">Curiosidade</option><option value="urgency">Urgência comprovada</option>
      </select>
      <button type="button" className="btn-secondary" disabled={mutation.isPending} onClick={() => mutation.mutate()}><Sparkles size={16}/>{mutation.isPending ? "Criando sugestões..." : "Sugerir com IA"}</button>
    </div>
    <p className="muted text-xs">Usa os dados salvos da oferta. Confira os fatos antes de aplicar.</p>
    {mutation.error && <p role="alert" className="text-rose-500 text-sm">{mutation.error.message}</p>}
    {mutation.data?.suggestions.map((s, i) => <article key={i} className="space-y-2 border-t border-[var(--line)] pt-3">
      <p className="whitespace-pre-wrap break-words text-sm">{s.content}</p><p className="muted text-xs">{s.rationale}</p>
      <button type="button" className="btn-secondary" onClick={() => {onApply(s.content); mutation.reset();}}>Usar esta sugestão</button>
    </article>)}
  </section>;
}
