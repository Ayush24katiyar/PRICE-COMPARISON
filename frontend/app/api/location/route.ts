import { NextResponse } from "next/server";

import { lookupPincode } from "@/lib/api";

const PIN_PATTERN = /^\d{6}$/;

/**
 * Same-origin proxy for PIN lookups: the browser cannot call API_URL directly
 * (it is server-side only) and this keeps CORS out of the client.
 */
export async function GET(request: Request) {
  const pincode = new URL(request.url).searchParams.get("pincode")?.trim() ?? "";

  if (!PIN_PATTERN.test(pincode)) {
    return NextResponse.json(
      { detail: "PIN code must be exactly 6 digits." },
      { status: 422 },
    );
  }

  const result = await lookupPincode(pincode);

  if (!result.ok) {
    const status =
      result.error.status ?? (result.error.code === "timeout" ? 504 : 502);
    return NextResponse.json({ detail: result.error.message }, { status });
  }

  return NextResponse.json(result.data);
}
