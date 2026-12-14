import type { ProductGroup } from "@/lib/types";

export type SortKey = "cheapest" | "saving" | "platforms";
export type ViewMode = "product" | "platform";

export const SORT_OPTIONS: readonly { value: SortKey; label: string }[] = [
  { value: "cheapest", label: "Cheapest first" },
  { value: "saving", label: "Biggest saving" },
  { value: "platforms", label: "Most platforms" },
];

export const PLATFORM_FILTERS = [
  { slug: "blinkit", label: "Blinkit" },
  { slug: "zepto", label: "Zepto" },
  { slug: "instamart", label: "Instamart" },
  { slug: "bigbasket", label: "BigBasket" },
] as const;

export const CHEAPEST_ONLY_HELP =
  "Shows products whose cheapest price is below the median of all product cheapest prices.";

export function parseSort(value: string | undefined): SortKey {
  return value === "saving" || value === "platforms" ? value : "cheapest";
}

export function parseView(value: string | undefined): ViewMode {
  return value === "platform" ? "platform" : "product";
}

export function parsePlatforms(value: string | undefined): string[] {
  if (!value) return [];
  const known = new Set<string>(PLATFORM_FILTERS.map((filter) => filter.slug));
  return Array.from(
    new Set(
      value
        .split(",")
        .map((item) => item.trim())
        .filter((item) => known.has(item)),
    ),
  );
}

/** Median of each group's cheapest price, or null when there are no groups. */
export function medianCheapestPrice(groups: ProductGroup[]): number | null {
  if (groups.length === 0) return null;
  const prices = groups
    .map((group) => group.cheapest.price)
    .filter((price) => Number.isFinite(price))
    .sort((a, b) => a - b);
  if (prices.length === 0) return null;
  const middle = Math.floor(prices.length / 2);
  return prices.length % 2 === 0
    ? (prices[middle - 1] + prices[middle]) / 2
    : prices[middle];
}

export function filterGroups(
  groups: ProductGroup[],
  {
    platforms,
    cheapestOnly,
  }: {
    platforms: string[];
    cheapestOnly: boolean;
  },
): ProductGroup[] {
  const median = cheapestOnly ? medianCheapestPrice(groups) : null;

  return groups.filter((group) => {
    if (
      median !== null &&
      !(group.cheapest.price < median)
    ) {
      return false;
    }
    if (platforms.length === 0) return true;
    const offered = new Set(group.offers.map((offer) => offer.platform));
    return platforms.every((platform) => offered.has(platform));
  });
}

export function sortGroups(groups: ProductGroup[], sort: SortKey): ProductGroup[] {
  const sorted = [...groups];
  sorted.sort((a, b) => {
    if (sort === "saving") {
      const spread = b.spread - a.spread;
      if (spread !== 0) return spread;
    }
    if (sort === "platforms") {
      const count = b.platform_count - a.platform_count;
      if (count !== 0) return count;
    }
    const price = a.cheapest.price - b.cheapest.price;
    if (price !== 0) return price;
    return a.title.localeCompare(b.title);
  });
  return sorted;
}
