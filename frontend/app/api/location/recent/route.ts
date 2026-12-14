import { NextResponse } from "next/server";

import { getRecentLocations } from "@/lib/api";

/** Proxies recent anonymous locations for one device; the client fails soft. */
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const deviceId = params.get("device_id")?.trim() ?? "";

  if (!deviceId) {
    return NextResponse.json(
      { detail: "A device_id query parameter is required." },
      { status: 400 },
    );
  }

  const requested = Number.parseInt(params.get("limit") ?? "5", 10);
  const limit = Number.isFinite(requested)
    ? Math.min(Math.max(requested, 1), 10)
    : 5;

  const result = await getRecentLocations(deviceId, limit);

  if (!result.ok) {
    return NextResponse.json(
      { detail: result.error.message },
      { status: result.error.status ?? 502 },
    );
  }

  return NextResponse.json(result.data);
}
