"use client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  const [serverReady, setServerReady] = useState(false);
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    async function checkServer() {
      try {
        const response = await fetch(`${process.env.NEXT_PUBLIC_API_URL || "/api/v1"}/auth/me`, {
          credentials: "include", cache: "no-store",
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
        });
        if (stopped) return;
        if (response.ok || response.status === 401) {
          setServerReady(true);
          return;
        }
      } catch {
        if (stopped) return;
      }
      timer = setTimeout(checkServer, 5000);
    }
    checkServer();
    return () => { stopped = true; controller.abort(); clearTimeout(timer); };
  }, [connectionAttempt]);
  const login = useMutation({
    mutationFn: (data: { email: string; password: string; code?: string }) =>
      api("/auth/login", { method: "POST", body: JSON.stringify(data) }),
    onSuccess: () => router.replace("/dashboard"),
    onError: (error) => {
      if (error instanceof ApiError && [502, 503, 504].includes(error.status)) {
        setServerReady(false);
        setConnectionAttempt((value) => value + 1);
      }
    },
  });
  return (
    <form
      className="card mx-auto grid max-w-md gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        if (!serverReady || login.isPending) return;
        const form = new FormData(e.currentTarget);
        login.mutate({
          code: String(form.get("code") || "") || undefined,
          email: String(form.get("email")),
          password: String(form.get("password")),
        });
      }}
    >
      <h1 className="text-2xl font-bold">Entrar no OfertaBot</h1>
      {!serverReady && <p role="status">Conectando ao servidor. Após um período sem uso, a inicialização pode levar alguns minutos. Aguarde o botão Entrar ficar disponível e use um código atualizado do autenticador.</p>}
      <label>
        <span className="label">E-mail</span>
        <input type="email" name="email" autoComplete="username" required />
      </label>
      <label>
        <span className="label">Senha</span>
        <input
          type="password"
          name="password"
          autoComplete="current-password"
          required
        />
      </label>
      <label>
        <span className="label">Código do autenticador</span>
        <input name="code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" />
      </label>
      {login.error && (
        <p role="alert" className="text-sm text-rose-400">
          {login.error instanceof ApiError && [502, 503, 504].includes(login.error.status)
            ? "O servidor está temporariamente indisponível. Estamos verificando a conexão."
            : login.error.message}
        </p>
      )}
      <button className="btn" disabled={!serverReady || login.isPending}>
        {!serverReady ? "Conectando..." : login.isPending ? "Entrando..." : "Entrar"}
      </button>
    </form>
  );
}
