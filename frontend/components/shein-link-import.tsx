"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type { SheinCapture } from "@/lib/shein-links";

export function SheinLinkImport({
  onLoad,
  disabled,
}: {
  onLoad: (capture: SheinCapture) => void;
  disabled: boolean;
}) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [errors, setErrors] = useState<{ url: string; error: string }[]>([]);
  async function preview() {
    setBusy(true);
    setMessage("");
    setErrors([]);
    try {
      const result = await api<
        SheinCapture & { errors: { url: string; error: string }[] }
      >("/shein/links/preview", {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      if (result.items.length) onLoad(result);
      setErrors(result.errors);
      setMessage(
        `${result.items.length} ofertas carregadas para conferir nos resultados abaixo.`,
      );
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Falha ao buscar ofertas.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card space-y-4" aria-label="Colar links SHEIN">
      <h2 className="text-lg font-bold">Colar links da SHEIN</h2>
      <p className="muted text-sm">
        Cole links de produtos ou links afiliados, um por linha, para carregar
        as ofertas. Você poderá conferir os dados antes de enviar para revisão.
      </p>
      <label className="block">
        Links da SHEIN (até 50)
        <textarea
          rows={5}
          className="mt-2"
          value={text}
          disabled={disabled || busy}
          onChange={(event) => setText(event.target.value)}
          placeholder={
            "https://br.shein.com/Produto-p-123456.html\nhttps://onelink.shein.com/..."
          }
        />
      </label>
      <button
        className="btn"
        type="button"
        disabled={disabled || busy || !text.trim()}
        onClick={() => void preview()}
      >
        {busy ? "Buscando ofertas…" : "Carregar ofertas pelos links"}
      </button>
      {message && <p role="status">{message}</p>}
      {errors.length > 0 && (
        <div className="space-y-2 text-sm" role="alert">
          <p>
            Estes links precisam de atenção. Quando a SHEIN bloquear a leitura,
            use a captura da extensão.
          </p>
          {errors.map((item) => (
            <p className="break-words" key={item.url}>
              {item.url} — {item.error}
            </p>
          ))}
        </div>
      )}
    </section>
  );
}
