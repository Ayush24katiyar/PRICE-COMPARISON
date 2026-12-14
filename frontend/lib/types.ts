export type PlatformStatus =
  | "ok"
  | "warming"
  | "unavailable"
  | "error"
  | "timeout";

export interface Offer {
  platform: string;
  title: string;
  pack_size: string | null;
  price: number;
  mrp: number | null;
  unit_price: string | null;
  unit_price_value: number | null;
  unit_basis: string | null;
  image_url: string | null;
  product_url: string;
  in_stock: boolean;
}

export interface PlatformResult {
  platform: string;
  display_name: string;
  status: PlatformStatus;
  offers: Offer[];
  latency_ms: number;
  error: string | null;
}

export interface SearchLocation {
  lat: number;
  lng: number;
}

export interface ProductGroup {
  key: string;
  title: string;
  pack_size: string | null;
  unit_basis: string | null;
  offers: Offer[];
  cheapest: Offer;
  costliest: Offer;
  spread: number;
  platform_count: number;
  saving_pct: number;
}

export interface SearchResponse {
  query: string;
  corrected_query: string;
  location: SearchLocation;
  results: PlatformResult[];
  cheapest: Offer | null;
  groups?: ProductGroup[];
  warming?: string[] | null;
  default_location_used?: boolean | null;
  fetched_at: string;
}

export interface ResolvedLocation {
  pincode: string;
  lat: number;
  lng: number;
  area: string | null;
  city: string | null;
  state: string | null;
  source: string;
}

export interface PlaceSearchResult {
  pincode: string | null;
  lat: number;
  lng: number;
  area: string | null;
  city: string | null;
  state: string | null;
  source: string;
}

export type LocationSource = "pincode" | "coords";

/** Subset of the saved-location rows returned by /api/v1/location/recent. */
export interface RecentLocation {
  lat: number;
  lng: number;
  pincode: string | null;
  label: string | null;
  area: string | null;
  city: string | null;
  state: string | null;
}
