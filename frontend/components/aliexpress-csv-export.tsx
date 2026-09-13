"use client";

import {useState} from "react";

export function CsvExport({urls, name}: {urls: string[]; name: string}) {
  const [header, setHeader] = useState("");
  const [error, setError] = useState("");
  return <div className="my-4 rounded-xl border border-violet-400/20 p-3">
    <label><span className="label">Cabeçalho do modelo CSV (opcional)</span>
      <input value={header} maxLength={150} onChange={e => setHeader(e.target.value)} placeholder="Deixe vazio para exportar somente links"/>
    </label>
    <p className="muted mt-2 text-xs">Uma coluna, até 150 produtos. Se o modelo baixado no portal tiver cabeçalho, informe o mesmo nome acima.</p>
    <button className="btn-secondary mt-3" onClick={() => {
      setError("");
      try {
        if (!urls.length || urls.length > 150) throw new Error("O CSV aceita de 1 a 150 produtos.");
        if (/^[=+@-]/.test(header.trim()) || /[\r\n]/.test(header)) throw new Error("Cabeçalho inválido.");
        const rows = urls.map(value => {
          const url = new URL(value);
          if (url.protocol !== "https:" || url.username || url.password || url.port ||
              !(url.hostname === "aliexpress.com" || url.hostname.endsWith(".aliexpress.com")) ||
              !/^\/item\/\d+\.html$/.test(url.pathname)) throw new Error("O lote contém um link de anúncio inválido.");
          return url.href;
        });
        if (header.trim()) rows.unshift(header.trim());
        const csv = rows.map(cell => `"${cell.replace(/"/g, '""')}"`).join("\r\n") + "\r\n";
        const url = URL.createObjectURL(new Blob([csv], {type: "text/csv;charset=utf-8"}));
        const anchor = document.createElement("a");
        anchor.href = url; anchor.download = `${name.replace(/[^a-z0-9_-]/gi, "-")}.csv`;
        document.body.append(anchor); anchor.click(); anchor.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (error) { setError(error instanceof Error ? error.message : "Não foi possível exportar."); }
    }}>Exportar CSV · {urls.length} links</button>
    {error && <p role="alert" className="status-warn mt-2">{error}</p>}
  </div>;
}
