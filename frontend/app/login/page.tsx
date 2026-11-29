"use client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";

export default function Login() {
  const router = useRouter();
  const login = useMutation({
    mutationFn: (data: { email: string; password: string; code?: string }) =>
      api("/auth/login", { method: "POST", body: JSON.stringify(data) }),
    onSuccess: () => router.replace("/dashboard"),
  });
  return (
    <form
      className="card mx-auto grid max-w-md gap-4"
      onSubmit={(e) => {
        e.preventDefault();
        const form = new FormData(e.currentTarget);
        login.mutate({
          code: String(form.get("code") || "") || undefined,
          email: String(form.get("email")),
          password: String(form.get("password")),
        });
      }}
    >
      <h1 className="text-2xl font-bold">Entrar no OfertaBot</h1>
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
          <label>
        <span className="label">Código do autenticador</span>
        <input name="code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" />
      </label>
      {login.error.message}
        </p>
      )}
      <button className="btn" disabled={login.isPending}>
        {login.isPending ? "Entrando..." : "Entrar"}
      </button>
    </form>
  );
}
