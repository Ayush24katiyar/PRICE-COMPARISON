import { NextResponse } from "next/server";

import { searchPlacesServer } from "@/lib/api";

/** Proxies free-text place search; the picker shows errors inline. */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const q = params.get("q")?.trim() ?? "";

  if (q.length < 2) {
    return NextResponse.json(
      { detail: "Enter at least 2 characters to search for a place." },
      { status: 422 },
    );
  }

  const requested = Number.parseInt(params.get("limit") ?? "5", 10);
  const limit = Number.isFinite(requested)
    ? Math.min(Math.max(requested, 1), 5)
    : 5;

  const result = await searchPlacesServer(q, limit);

  if (!result.ok) {
    return NextResponse.json(
      { detail: result.error.message },
      { status: result.error.status ?? 502 },
    );
  }

  return NextResponse.json(result.data);
}
