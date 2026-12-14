import { NextResponse } from "next/server";

import { saveLocationRecord } from "@/lib/api";

const SOURCES: readonly string[] = ["pincode", "coords"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isCoordinate(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

/**
 * Proxy for the anonymous location save. Only the documented fields are
 * forwarded; headers, IPs and any other request data are never persisted.
 */
export async function POST(request: Request) {
  let payload: unknown;
  try {
    payload = await request.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON body." }, { status: 400 });
  }

  if (!isRecord(payload)) {
    return NextResponse.json(
      { detail: "Location payload must be an object." },
      { status: 422 },
    );
  }

  const { device_id, lat, lng, pincode, label, source } = payload;

  if (
    typeof device_id !== "string" ||
    device_id.length === 0 ||
    !isCoordinate(lat) ||
    !isCoordinate(lng) ||
    typeof label !== "string" ||
    label.length === 0 ||
    typeof source !== "string" ||
    !SOURCES.includes(source) ||
    (pincode !== undefined && typeof pincode !== "string")
  ) {
    return NextResponse.json(
      { detail: "Location payload is incomplete or malformed." },
      { status: 422 },
    );
  }

  const result = await saveLocationRecord({
    device_id,
    lat,
    lng,
    label,
    source: source as "pincode" | "coords",
    ...(typeof pincode === "string" && pincode ? { pincode } : {}),
  });

  if (!result.ok) {
    return NextResponse.json(
      { detail: result.error.message },
      { status: result.error.status ?? 502 },
    );
  }

  return NextResponse.json({ ok: true });
}
