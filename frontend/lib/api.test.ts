import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("API response handling", () => {
  it("returns the saved offer and sends its edited message", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: "offer-1" })));
    vi.stubGlobal("fetch", fetch);
    const body = JSON.stringify({ message_text: "Oferta revisada" });
    expect(await api("/automation/publication-queue/1", { method: "PATCH", body })).toEqual({ id: "offer-1" });
    expect(fetch.mock.calls[0][1]).toMatchObject({ method: "PATCH", body });
  });

  it("shows a conflict instead of treating a blocked resend as successful", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ detail: "Este envio está em andamento ou já terminou." }), { status: 409 },
    )));
    await expect(api("/automation/publication-queue/1/action")).rejects.toMatchObject({
      name: "ApiError", status: 409, message: "Este envio está em andamento ou já terminou.",
    });
  });

  it("shows validation messages from the backend", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ detail: [{ msg: "Preço inválido" }, { msg: "Link inválido" }] }), { status: 422 },
    )));
    await expect(api("/offers/import")).rejects.toThrow("Preço inválido; Link inválido");
  });

  it("handles empty successes and non-JSON failures", async () => {
    vi.stubGlobal("fetch", vi.fn()
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response("Bad gateway", { status: 502 })));
    expect(await api("/offers/1", { method: "DELETE" })).toBeUndefined();
    await expect(api("/offers")).rejects.toBeInstanceOf(ApiError);
  });
});
