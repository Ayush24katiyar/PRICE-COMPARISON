import type {
  LocationSource,
  RecentLocation,
  ResolvedLocation,
} from "@/lib/types";

export interface UserLocation {
  lat: number;
  lng: number;
  pincode?: string;
  label: string;
  area?: string | null;
  city?: string | null;
  state?: string | null;
}

const STORAGE_KEY = "qc.location";
const DEVICE_KEY = "qc.device";
const GEO_PROMPTED_KEY = "qc.geoPrompted";

const listeners = new Set<() => void>();
let cachedLocation: UserLocation | null | undefined;

export const DEFAULT_LOCATION: UserLocation = {
  lat: 28.5506021,
  lng: 77.3505128,
  pincode: "201303",
  label: "Sector 45, Noida 201303",
};

/** Short form for "example location" copy, derived from the single constant. */
export const EXAMPLE_LOCATION_LABEL =
  DEFAULT_LOCATION.label.split(",").pop()?.trim() || DEFAULT_LOCATION.label;

export class LocationError extends Error {
  /** HTTP status from the lookup proxy; 0 means the request never completed. */
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "LocationError";
    this.status = status;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isUserLocation(value: unknown): value is UserLocation {
  if (!isRecord(value)) return false;
  return (
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    typeof value.label === "string" &&
    value.label.length > 0 &&
    (value.pincode === undefined || typeof value.pincode === "string") &&
    isNullableString(value.area) &&
    isNullableString(value.city) &&
    isNullableString(value.state)
  );
}

function isNullableString(value: unknown): value is string | null | undefined {
  return value === undefined || value === null || typeof value === "string";
}

/** Reads the saved delivery location. Safe during SSR and when storage is blocked. */
export function loadLocation(): UserLocation | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed: unknown = JSON.parse(raw);
    return isUserLocation(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function saveLocation(location: UserLocation): void {
  cachedLocation = location;
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(location));
    } catch {
      // Storage can be full or disabled; the search URL still carries the location.
    }
  }
  listeners.forEach((listener) => listener());
}

/**
 * Anonymous, stable device id used only for saved-location recents. Persisted
 * before the geolocation prompt so the browser is never asked twice.
 */
export function getDeviceId(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const existing = window.localStorage.getItem(DEVICE_KEY);
    if (existing) return existing;

    const id =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `anon-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

    window.localStorage.setItem(DEVICE_KEY, id);
    return id;
  } catch {
    return null;
  }
}

/** Claims the one-time browser geolocation prompt; false means don't ask. */
export function claimGeolocationPrompt(): boolean {
  if (typeof window === "undefined") return false;
  try {
    if (window.localStorage.getItem(GEO_PROMPTED_KEY)) return false;
    window.localStorage.setItem(GEO_PROMPTED_KEY, "1");
    return true;
  } catch {
    return false;
  }
}

/** Fire-and-forget anonymous save of the location the user chose. */
export function reportLocationSaved(
  location: UserLocation,
  source: LocationSource,
): void {
  const deviceId = getDeviceId();
  if (!deviceId) return;

  try {
    void fetch("/api/location/save", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        device_id: deviceId,
        lat: location.lat,
        lng: location.lng,
        ...(location.pincode ? { pincode: location.pincode } : {}),
        label: location.label,
        source,
      }),
      keepalive: true,
    }).catch(() => {
      // The UI never depends on this request.
    });
  } catch {
    // Synchronous failures (e.g. blocked fetch) are ignored too.
  }
}

function isRecentLocation(value: unknown): value is RecentLocation {
  if (!isRecord(value)) return false;
  return (
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    (value.label === null || typeof value.label === "string") &&
    (value.pincode === null || typeof value.pincode === "string") &&
    isNullableString(value.area) &&
    isNullableString(value.city) &&
    isNullableString(value.state)
  );
}

/** Up to `limit` recent locations; any failure simply yields an empty list. */
export async function loadRecentLocations(limit = 4): Promise<UserLocation[]> {
  const deviceId = getDeviceId();
  if (!deviceId) return [];

  try {
    const response = await fetch(
      `/api/location/recent?device_id=${encodeURIComponent(deviceId)}&limit=${limit}`,
      { cache: "no-store", headers: { accept: "application/json" } },
    );
    if (!response.ok) return [];

    const payload: unknown = await response.json();
    if (!Array.isArray(payload)) return [];

    return payload
      .filter(isRecentLocation)
      .map((place) => ({
        lat: place.lat,
        lng: place.lng,
        pincode: place.pincode ?? undefined,
        area: place.area,
        city: place.city,
        state: place.state,
        label:
          place.label?.trim() ||
          place.area?.trim() ||
          place.city?.trim() ||
          `${place.lat.toFixed(3)}, ${place.lng.toFixed(3)}`,
      }))
      .slice(0, limit);
  } catch {
    return [];
  }
}

function subscribeToLocation(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function getClientLocationSnapshot(): UserLocation | null {
  if (cachedLocation === undefined) {
    cachedLocation = loadLocation();
  }
  return cachedLocation;
}

function getServerLocationSnapshot(): UserLocation | null {
  return null;
}

/** Store handles for `useStoredLocation` in the client-only hook module. */
export {
  getClientLocationSnapshot,
  getServerLocationSnapshot,
  subscribeToLocation,
};

export function locationLabel(place: {
  area?: string | null;
  city?: string | null;
  pincode?: string;
}): string {
  const pin = place.pincode?.trim();
  const area = place.area?.trim();
  const city = place.city?.trim();
  // Some lookups echo the PIN (or a bare numeric code) back as the area.
  const usableArea =
    area && area !== pin && !/^\d{4,6}$/.test(area) ? area : undefined;
  const locality = usableArea
    ? city && city !== usableArea
      ? `${usableArea}, ${city}`
      : usableArea
    : city || "Selected location";
  return pin ? `${locality} ${pin}` : locality;
}

async function readDetail(response: Response): Promise<string | null> {
  try {
    const body: unknown = await response.json();
    if (isRecord(body) && typeof body.detail === "string") return body.detail;
  } catch {
    // Non-JSON error body.
  }
  return null;
}

/**
 * Resolves a PIN code through the same-origin proxy (the backend URL is
 * server-side only). Throws LocationError with the upstream status so the UI
 * can distinguish "not found" from "service down".
 */
export async function resolvePincode(pin: string): Promise<UserLocation> {
  let response: Response;
  try {
    response = await fetch(
      `/api/location?pincode=${encodeURIComponent(pin)}`,
      { cache: "no-store", headers: { accept: "application/json" } },
    );
  } catch {
    throw new LocationError("Could not reach the PIN lookup service.", 0);
  }

  if (!response.ok) {
    const detail = await readDetail(response);
    throw new LocationError(
      detail ?? `PIN lookup failed with HTTP ${response.status}.`,
      response.status,
    );
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new LocationError("The PIN lookup returned unreadable data.", 502);
  }

  if (!isResolvedLocation(payload)) {
    throw new LocationError("The PIN lookup returned an unexpected response.", 502);
  }

  return {
    lat: payload.lat,
    lng: payload.lng,
    pincode: payload.pincode,
    label: locationLabel(payload),
    area: payload.area,
    city: payload.city,
    state: payload.state,
  };
}

function isResolvedLocation(value: unknown): value is ResolvedLocation {
  return (
    isRecord(value) &&
    typeof value.pincode === "string" &&
    typeof value.lat === "number" &&
    Number.isFinite(value.lat) &&
    typeof value.lng === "number" &&
    Number.isFinite(value.lng) &&
    isNullableString(value.area) &&
    isNullableString(value.city) &&
    isNullableString(value.state)
  );
}

/** Free-text place search via the same-origin proxy; throws LocationError. */
export async function searchPlaces(q: string): Promise<UserLocation[]> {
  let response: Response;
  try {
    response = await fetch(
      `/api/location/search?q=${encodeURIComponent(q)}&limit=5`,
      { cache: "no-store", headers: { accept: "application/json" } },
    );
  } catch {
    throw new LocationError("Could not reach location search.", 0);
  }

  if (!response.ok) {
    const detail = await readDetail(response);
    throw new LocationError(
      detail ?? `Location search failed with HTTP ${response.status}.`,
      response.status,
    );
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    throw new LocationError("Location search returned unreadable data.", 502);
  }

  if (!Array.isArray(payload)) {
    throw new LocationError("Location search returned an unexpected response.", 502);
  }

  return payload
    .map(placeToUserLocation)
    .filter((place): place is UserLocation => place !== null);
}

function placeToUserLocation(value: unknown): UserLocation | null {
  if (!isRecord(value)) return null;
  if (
    typeof value.lat !== "number" ||
    !Number.isFinite(value.lat) ||
    typeof value.lng !== "number" ||
    !Number.isFinite(value.lng)
  ) {
    return null;
  }

  const pincode =
    typeof value.pincode === "string" && value.pincode.trim()
      ? value.pincode.trim()
      : undefined;
  const area = typeof value.area === "string" ? value.area : null;
  const city = typeof value.city === "string" ? value.city : null;
  const state = typeof value.state === "string" ? value.state : null;

  const parts = [area, city, pincode]
    .map((part) => part?.trim())
    .filter((part): part is string => Boolean(part));
  const label =
    parts.length > 0
      ? parts.join(", ")
      : `${value.lat.toFixed(3)}, ${value.lng.toFixed(3)}`;

  return {
    lat: value.lat,
    lng: value.lng,
    pincode,
    label,
    area,
    city,
    state,
  };
}
