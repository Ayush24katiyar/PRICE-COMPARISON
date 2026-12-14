"use client";

import { useRouter } from "next/navigation";

import {
  CHEAPEST_ONLY_HELP,
  PLATFORM_FILTERS,
  SORT_OPTIONS,
  parseSort,
  type SortKey,
  type ViewMode,
} from "@/lib/compare";

interface ResultControlsProps {
  query: string;
  lat?: string;
  lng?: string;
  pin?: string;
  label?: string;
  sort: SortKey;
  platforms: string[];
  view: ViewMode;
  cheapestOnly: boolean;
}

export default function ResultControls({
  query,
  lat,
  lng,
  pin,
  label,
  sort,
  platforms,
  view,
  cheapestOnly,
}: ResultControlsProps) {
  const router = useRouter();

  function navigate(next: {
    sort?: SortKey;
    platforms?: string[];
    view?: ViewMode;
    cheapestOnly?: boolean;
  }) {
    const nextSort = next.sort ?? sort;
    const nextPlatforms = next.platforms ?? platforms;
    const nextView = next.view ?? view;
    const nextCheapestOnly = next.cheapestOnly ?? cheapestOnly;

    const params = new URLSearchParams();
    params.set("q", query);
    if (lat) params.set("lat", lat);
    if (lng) params.set("lng", lng);
    if (pin) params.set("pin", pin);
    if (label) params.set("label", label);

    if (nextView === "platform") {
      params.set("view", "platform");
    } else {
      if (nextSort !== "cheapest") params.set("sort", nextSort);
      if (nextCheapestOnly) params.set("cheapest", "1");
    }

    if (nextPlatforms.length > 0) {
      params.set("platforms", [...nextPlatforms].sort().join(","));
    }

    router.replace(`/search?${params.toString()}`, { scroll: false });
  }

  function togglePlatform(slug: string) {
    const active = platforms.includes(slug);
    navigate({
      platforms: active
        ? platforms.filter((platform) => platform !== slug)
        : [...platforms, slug],
    });
  }

  const platformChips = (
    <div
      role="group"
      aria-label="Filter by store"
      className="flex flex-wrap items-center gap-1.5"
    >
      <span className="text-sm text-zinc-500 dark:text-zinc-400">
        Available on
      </span>
      {PLATFORM_FILTERS.map((filter) => {
        const active = platforms.includes(filter.slug);
        return (
          <button
            key={filter.slug}
            type="button"
            aria-pressed={active}
            onClick={() => togglePlatform(filter.slug)}
            className={`rounded-md border px-2.5 py-1 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-600 ${
              active
                ? "border-emerald-700 bg-emerald-700 text-white"
                : "border-zinc-300 bg-white text-zinc-700 hover:border-zinc-400 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
            }`}
          >
            {filter.label}
          </button>
        );
      })}
    </div>
  );

  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-3 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div
          role="group"
          aria-label="Results view"
          className="inline-flex rounded-md border border-zinc-300 p-0.5 dark:border-zinc-700"
        >
          <button
            type="button"
            aria-pressed={view === "product"}
            onClick={() => navigate({ view: "product" })}
            className={`rounded px-2.5 py-1 text-sm font-medium ${
              view === "product"
                ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                : "text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
            }`}
          >
            Compare by product
          </button>
          <button
            type="button"
            aria-pressed={view === "platform"}
            onClick={() => navigate({ view: "platform" })}
            className={`rounded px-2.5 py-1 text-sm font-medium ${
              view === "platform"
                ? "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"
                : "text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
            }`}
          >
            By platform
          </button>
        </div>

        {view === "product" ? (
          <>
            <label className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
              <span>Sort</span>
              <select
                value={sort}
                onChange={(event) =>
                  navigate({ sort: parseSort(event.target.value) })
                }
                className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm text-zinc-800 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-200"
              >
                {SORT_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>

            {platformChips}

            <button
              type="button"
              role="switch"
              aria-checked={cheapestOnly}
              aria-describedby="cheapest-only-help"
              title={CHEAPEST_ONLY_HELP}
              onClick={() => navigate({ cheapestOnly: !cheapestOnly })}
              className={`inline-flex items-center gap-2 rounded-md border px-2.5 py-1 text-sm ${
                cheapestOnly
                  ? "border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300"
                  : "border-zinc-300 bg-white text-zinc-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
              }`}
            >
              <span
                aria-hidden
                className={`h-2 w-2 rounded-full ${
                  cheapestOnly
                    ? "bg-emerald-600"
                    : "bg-zinc-300 dark:bg-zinc-600"
                }`}
              />
              Cheapest only
              <span className="text-xs text-zinc-500 dark:text-zinc-400">
                {cheapestOnly ? "on" : "off"}
              </span>
            </button>
            <span id="cheapest-only-help" className="sr-only">
              {CHEAPEST_ONLY_HELP}
            </span>
          </>
        ) : (
          platformChips
        )}
      </div>
    </div>
  );
}
