import { NextResponse } from "next/server";

const DEFAULT_API_URL = "http://localhost:8000";
const READY_TIMEOUT_MS = 4_000;

/**
 * Tells the client whether every cold store session has warmed up. The target
 * is fixed here so this endpoint cannot be used as an open proxy.
 */
export async function GET() {
  const base = (process.env.API_URL ?? DEFAULT_API_URL).replace(/\/+$/, "");

  let ready = false;
  try {
    const response = await fetch(`${base}/api/v1/ready`, {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(READY_TIMEOUT_MS),
    });
    ready = response.status === 200;
  } catch {
    ready = false;
  }

  return NextResponse.json({ ready });
}
