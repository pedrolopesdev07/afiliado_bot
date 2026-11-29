const BASE = process.env.NEXT_PUBLIC_API_URL || "/api/v1";
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public details?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "include",
    cache: "no-store",
    headers: { "X-OfertaBot-Request": "1", "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    if (response.status === 401 && typeof window !== "undefined" && window.location.pathname !== "/login") {
      window.location.replace("/login");
    }
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message =
      body?.error?.message ||
      (typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((item: { msg: string }) => item.msg).join("; ")
          : detail?.message) ||
      "Não foi possível concluir a operação.";
    throw new ApiError(message, response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}
