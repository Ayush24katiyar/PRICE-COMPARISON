import type {
  LocationSource,
  Offer,
  PlaceSearchResult,
  PlatformResult,
  ProductGroup,
  RecentLocation,
  ResolvedLocation,
  SearchResponse,
} from "@/lib/types";

const DEFAULT_API_URL = "http://localhost:8000";
// Backend deadline is 20s, but a cold start can exceed the old 20s client timeout.
const REQUEST_TIMEOUT_MS = 30_000;
const PLATFORM_STATUSES: readonly string[] = [
  "ok",
  "warming",
  "unavailable",
  "error",
  "timeout",
];

export type ApiErrorCode = "timeout" | "unreachable" | "http" | "invalid_response";

export interface ApiError {
  code: ApiErrorCode;
  message: string;
  status?: number;
}

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: ApiError };

function apiBaseUrl(): string {
  return (process.env.API_URL ?? DEFAULT_API_URL).replace(/\/+$/, "");
}

function isTimeout(error: unknown): boolean {
  return (
    error instanceof Error &&
    (error.name === "TimeoutError" || error.name === "AbortError")
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isOffer(value: unknown): value is Offer {
  if (!isRecord(value)) return false;
  const nullableString = (field: unknown) =>
    field === null || typeof field === "string";
  const nullableNumber = (field: unknown) =>
    field === null ||
    (typeof field === "number" && Number.isFinite(field));
  return (
    typeof value.platform === "string" &&
    typeof value.title === "string" &&
    nullableNumber(value.price) &&
    typeof value.price === "number" &&
    nullableNumber(value.mrp) &&
    nullableString(value.pack_size) &&
    nullableString(value.unit_price) &&
    nullableString(value.image_url) &&
    typeof value.product_url === "string" &&
    typeof value.in_stock === "boolean" &&
    nullableNumber(value.unit_price_value) &&
    nullableString(value.unit_basis)
  );
}

function isPlatformResult(value: unknown): value is PlatformResult {
  if (!isRecord(value)) return false;
  return (
    typeof value.platform === "string" &&
    typeof value.display_name === "string" &&
    typeof value.status === "string" &&
    PLATFORM_STATUSES.includes(value.status) &&
    Array.isArray(value.offers) &&
    value.offers.every(isOffer) &&
    typeof value.latency_ms === "number" &&
    (value.error === null || typeof value.error === "string")
  );
}

function isSearchResponse(value: unknown): value is SearchResponse {
  if (!isRecord(value)) return false;
  const location = value.location;
  return (
    typeof value.query === "string" &&
    typeof value.corrected_query === "string" &&
    isRecord(location) &&
    typeof location.lat === "number" &&
    typeof location.lng === "number" &&
    Array.isArray(value.results) &&
    value.results.every(isPlatformResult) &&
    (value.cheapest === null || isOffer(value.cheapest)) &&
    (value.groups === undefined ||
      value.groups === null ||
      Array.isArray(value.groups)) &&
    (value.warming === undefined ||
      value.warming === null ||
      (Array.isArray(value.warming) &&
        value.warming.every((name) => typeof name === "string"))) &&
    (value.default_location_used === undefined ||
      value.default_location_used === null ||
      typeof value.default_location_used === "boolean") &&
    typeof value.fetched_at === "string"
  );
}

/**
 * Groups are new and may be partly populated while the backend lands. Keep the
 * ones we can read, derive missing summary fields, and let the page fall back to
 * per-platform sections if none survive.
 */
function normalizeProductGroup(value: unknown): ProductGroup | null {
  if (!isRecord(value)) return null;
  if (typeof value.key !== "string" || typeof value.title !== "string") {
    return null;
  }
  if (!Array.isArray(value.offers)) return null;

  const offers = value.offers.filter(isOffer);
  if (offers.length === 0) return null;

  const sortedOffers = [...offers].sort(
    (a, b) =>
      (a.unit_price_value ?? Number.POSITIVE_INFINITY) -
        (b.unit_price_value ?? Number.POSITIVE_INFINITY) ||
      a.price - b.price,
  );
  const costliestOrder = [...offers].sort(
    (a, b) =>
      (b.unit_price_value ?? Number.NEGATIVE_INFINITY) -
        (a.unit_price_value ?? Number.NEGATIVE_INFINITY) ||
      b.price - a.price,
  );
  const cheapest = isOffer(value.cheapest) ? value.cheapest : sortedOffers[0];
  const costliest = isOffer(value.costliest)
    ? value.costliest
    : costliestOrder[0];

  const spread =
    typeof value.spread === "number" && Number.isFinite(value.spread)
      ? value.spread
      : Math.max(0, costliest.price - cheapest.price);
  const platformCount =
    typeof value.platform_count === "number" &&
    Number.isFinite(value.platform_count)
      ? value.platform_count
      : new Set(sortedOffers.map((offer) => offer.platform)).size;
  const savingPct =
    typeof value.saving_pct === "number" && Number.isFinite(value.saving_pct)
      ? value.saving_pct
      : costliest.price > 0
        ? ((costliest.price - cheapest.price) / costliest.price) * 100
        : 0;

  return {
    key: value.key,
    title: value.title,
    pack_size: typeof value.pack_size === "string" ? value.pack_size : null,
    unit_basis: typeof value.unit_basis === "string" ? value.unit_basis : null,
    offers: sortedOffers,
    cheapest,
    costliest,
    spread,
    platform_count: platformCount,
    saving_pct: savingPct,
  };
}

function normalizeGroups(value: SearchResponse["groups"]): ProductGroup[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((group) => normalizeProductGroup(group))
    .filter((group): group is ProductGroup => group !== null);
}

/**
 * Fetches comparison results from the backend, returning a typed failure instead
 * of throwing so the page can show a "backend unreachable" state.
 */
export async function searchOffers(
  q: string,
  lat?: number,
  lng?: number,
  pincode?: string,
): Promise<ApiResult<SearchResponse>> {
  let url: URL;
  try {
    url = new URL(`${apiBaseUrl()}/api/v1/search`);
  } catch {
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "The price service address is not configured correctly.",
      },
    };
  }

  url.searchParams.set("q", q);
  if (lat !== undefined && lng !== undefined) {
    url.searchParams.set("lat", String(lat));
    url.searchParams.set("lng", String(lng));
  }
  if (pincode) {
    url.searchParams.set("pincode", pincode);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
  } catch (error) {
    if (isTimeout(error)) {
      return {
        ok: false,
        error: {
          code: "timeout",
          message: `The price service took longer than ${REQUEST_TIMEOUT_MS / 1000} seconds to respond.`,
        },
      };
    }
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "Could not reach the price service.",
      },
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      error: {
        code: "http",
        message: `The price service responded with HTTP ${response.status}.`,
        status: response.status,
      },
    };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The price service returned a response that was not valid JSON.",
      },
    };
  }

  if (!isSearchResponse(payload)) {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The price service returned data in an unexpected shape.",
      },
    };
  }

  const data: SearchResponse = {
    ...payload,
    groups: normalizeGroups(payload.groups),
  };
  return { ok: true, data };
}

export interface SaveLocationPayload {
  device_id: string;
  lat: number;
  lng: number;
  pincode?: string;
  label: string;
  source: LocationSource;
}

/** Persists an anonymous used location; the browser ignores the result. */
export async function saveLocationRecord(
  payload: SaveLocationPayload,
): Promise<ApiResult<null>> {
  let url: URL;
  try {
    url = new URL(`${apiBaseUrl()}/api/v1/location/save`);
  } catch {
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "The location service address is not configured correctly.",
      },
    };
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: "POST",
      cache: "no-store",
      headers: {
        "content-type": "application/json",
        accept: "application/json",
      },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    if (isTimeout(error)) {
      return {
        ok: false,
        error: { code: "timeout", message: "Saving the location timed out." },
      };
    }
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "Could not reach the location service.",
      },
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      error: {
        code: "http",
        message: `The location service responded with HTTP ${response.status}.`,
        status: response.status,
      },
    };
  }

  return { ok: true, data: null };
}

function isRecentLocation(value: unknown): value is RecentLocation {
  if (!isRecord(value)) return false;
  return (
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    typeof value.label === "string" &&
    (value.pincode === null || typeof value.pincode === "string")
  );
}

/** Recently used locations for a device; callers degrade to an empty list. */
export async function getRecentLocations(
  deviceId: string,
  limit = 5,
): Promise<ApiResult<RecentLocation[]>> {
  let url: URL;
  try {
    url = new URL(`${apiBaseUrl()}/api/v1/location/recent`);
  } catch {
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "The location service address is not configured correctly.",
      },
    };
  }

  url.searchParams.set("device_id", deviceId);
  url.searchParams.set("limit", String(limit));

  let response: Response;
  try {
    response = await fetch(url, {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    if (isTimeout(error)) {
      return {
        ok: false,
        error: { code: "timeout", message: "Loading recent locations timed out." },
      };
    }
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "Could not reach the location service.",
      },
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      error: {
        code: "http",
        message: `The location service responded with HTTP ${response.status}.`,
        status: response.status,
      },
    };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The location service returned unreadable data.",
      },
    };
  }

  if (!Array.isArray(payload)) {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The location service returned data in an unexpected shape.",
      },
    };
  }

  return { ok: true, data: payload.filter(isRecentLocation) };
}

function isResolvedLocation(value: unknown): value is ResolvedLocation {
  return (
    isRecord(value) &&
    typeof value.pincode === "string" &&
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    nullableString(value.area) &&
    nullableString(value.city) &&
    nullableString(value.state) &&
    typeof value.source === "string"
  );
}

function nullableString(value: unknown): boolean {
  return value === null || typeof value === "string";
}

/** Resolves a PIN code against the backend, preserving HTTP status for the UI. */
export async function lookupPincode(
  pincode: string,
): Promise<ApiResult<ResolvedLocation>> {
  let url: URL;
  try {
    url = new URL(`${apiBaseUrl()}/api/v1/location/resolve`);
  } catch {
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "The location service address is not configured correctly.",
      },
    };
  }

  url.searchParams.set("pincode", pincode);

  let response: Response;
  try {
    response = await fetch(url, {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    if (isTimeout(error)) {
      return {
        ok: false,
        error: {
          code: "timeout",
          message: "PIN lookup took longer than 10 seconds.",
        },
      };
    }
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "Could not reach the location service.",
      },
    };
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const detail =
      isRecord(payload) && typeof payload.detail === "string"
        ? payload.detail
        : `The location service responded with HTTP ${response.status}.`;
    return {
      ok: false,
      error: { code: "http", message: detail, status: response.status },
    };
  }

  if (!isResolvedLocation(payload)) {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The location service returned data in an unexpected shape.",
      },
    };
  }

  return { ok: true, data: payload };
}

function isPlaceSearchResult(value: unknown): value is PlaceSearchResult {
  return (
    isRecord(value) &&
    (value.pincode === null || typeof value.pincode === "string") &&
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    nullableString(value.area) &&
    nullableString(value.city) &&
    nullableString(value.state) &&
    typeof value.source === "string"
  );
}

/** Free-text place lookup (area, city or PIN); callers treat errors as soft. */
export async function searchPlacesServer(
  q: string,
  limit = 5,
): Promise<ApiResult<PlaceSearchResult[]>> {
  let url: URL;
  try {
    url = new URL(`${apiBaseUrl()}/api/v1/location/search`);
  } catch {
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "The location service address is not configured correctly.",
      },
    };
  }

  url.searchParams.set("q", q);
  url.searchParams.set("limit", String(limit));

  let response: Response;
  try {
    response = await fetch(url, {
      cache: "no-store",
      headers: { accept: "application/json" },
      signal: AbortSignal.timeout(10_000),
    });
  } catch (error) {
    if (isTimeout(error)) {
      return {
        ok: false,
        error: { code: "timeout", message: "Location search timed out." },
      };
    }
    return {
      ok: false,
      error: {
        code: "unreachable",
        message: "Could not reach the location service.",
      },
    };
  }

  if (!response.ok) {
    return {
      ok: false,
      error: {
        code: "http",
        message: `The location service responded with HTTP ${response.status}.`,
        status: response.status,
      },
    };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The location service returned unreadable data.",
      },
    };
  }

  if (!Array.isArray(payload)) {
    return {
      ok: false,
      error: {
        code: "invalid_response",
        message: "The location service returned data in an unexpected shape.",
      },
    };
  }

  return { ok: true, data: payload.filter(isPlaceSearchResult) };
}
