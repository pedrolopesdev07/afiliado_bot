import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const nonce = crypto.randomUUID().replaceAll("-", "");
  const development = process.env.NODE_ENV === "development";
  const scripts = development ? "'unsafe-eval'" : "";
  const api = process.env.NEXT_PUBLIC_API_URL;
  const origin = api?.startsWith("http") ? new URL(api).origin : "";
  const policy = [
    "default-src 'self'", `script-src 'self' 'nonce-${nonce}' 'strict-dynamic' ${scripts}`,
    "style-src 'self' 'unsafe-inline'", "img-src 'self' data: blob: https:",
    `connect-src 'self' ${origin}`, "object-src 'none'", "frame-ancestors 'none'",
    "form-action 'self'", "base-uri 'none'",
  ].join("; ");
  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({request: {headers}});
  response.headers.set("Content-Security-Policy", policy);
  response.headers.set("Cache-Control", "private, no-store");
  return response;
}

export const config = {matcher: ["/((?!api/|_next/|extensions/|favicon.ico|icon.svg).*)"]};
