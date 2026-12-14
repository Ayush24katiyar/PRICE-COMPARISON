import type { Metadata } from "next";
import { Suspense } from "react";

import CheapestCard from "@/components/CheapestCard";
import DefaultLocationBanner from "@/components/DefaultLocationBanner";
import ExampleChips from "@/components/ExampleChips";
import PlatformSection from "@/components/PlatformSection";
import ProductGroupCard from "@/components/ProductGroupCard";
import ResultControls from "@/components/ResultControls";
import SearchBar from "@/components/SearchBar";
import WarmingNotice from "@/components/WarmingNotice";
import { lookupPincode, searchOffers, searchPlacesServer } from "@/lib/api";
import {
  PLATFORM_FILTERS,
  filterGroups,
  parsePlatforms,
  parseSort,
  parseView,
  sortGroups,
} from "@/lib/compare";
import { capitalize, formatFetchedAt } from "@/lib/format";
import {
  DEFAULT_LOCATION,
  locationLabel,
  type UserLocation,
} from "@/lib/location";
import { BRAND_NAME, PLATFORM_NAMES, platformList } from "@/lib/site";
import type { PlatformResult } from "@/lib/types";

type SearchPageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

interface ActiveLocation extends UserLocation {
  isDefault: boolean;
}

function firstValue(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function parseCoordinate(raw: string | undefined): number {
  if (!raw) return Number.NaN;
  return Number.parseFloat(raw);
}

function buildSearchHref(
  q: string,
  lat?: string,
  lng?: string,
  pin?: string,
  label?: string,
): string {
  const params = new URLSearchParams({ q });
  if (lat) params.set("lat", lat);
  if (lng) params.set("lng", lng);
  if (pin) params.set("pin", pin);
  if (label) params.set("label", label);
  return `/search?${params.toString()}`;
}

function displayNamesFor(results: PlatformResult[]): Record<string, string> {
  const names: Record<string, string> = {};
  for (const filter of PLATFORM_FILTERS) {
    names[filter.slug] = filter.label;
  }
  for (const result of results) {
    names[result.platform] = result.display_name;
  }
  return names;
}

async function resolveSearchLocation(
  rawLat: string | undefined,
  rawLng: string | undefined,
  rawPin: string | undefined,
  rawLabel: string | undefined,
): Promise<ActiveLocation> {
  const pin = rawPin && /^\d{6}$/.test(rawPin) ? rawPin : undefined;
  const lat = parseCoordinate(rawLat);
  const lng = parseCoordinate(rawLng);
  const hasCoordinates = Number.isFinite(lat) && Number.isFinite(lng);
  const savedLabel = rawLabel?.trim().slice(0, 120) || undefined;

  // A PIN in the URL also gives us the human-readable area for the heading.
  const lookup = pin ? await lookupPincode(pin) : null;
  let place = lookup?.ok ? lookup.data : null;

  // Defensive: the resolve endpoint may not know a PIN that place search does.
  if (!place && pin) {
    const byText = await searchPlacesServer(pin, 1);
    const first = byText.ok ? byText.data[0] : undefined;
    if (first) {
      place = {
        pincode: first.pincode ?? pin,
        lat: first.lat,
        lng: first.lng,
        area: first.area,
        city: first.city,
        state: first.state,
        source: first.source,
      };
    }
  }

  if (hasCoordinates) {
    const coords = `${lat.toFixed(3)}, ${lng.toFixed(3)}`;
    return {
      lat,
      lng,
      pincode: pin,
      label: place
        ? locationLabel(place)
        : savedLabel || (pin ? `${coords} · ${pin}` : coords),
      isDefault: false,
    };
  }

  if (place) {
    return {
      lat: place.lat,
      lng: place.lng,
      pincode: pin,
      label: locationLabel(place),
      area: place.area,
      city: place.city,
      state: place.state,
      isDefault: false,
    };
  }

  return {
    ...DEFAULT_LOCATION,
    pincode: pin ?? DEFAULT_LOCATION.pincode,
    isDefault: true,
  };
}

export async function generateMetadata({
  searchParams,
}: SearchPageProps): Promise<Metadata> {
  const q = firstValue((await searchParams).q)?.trim();

  if (!q) {
    return {
      title: "Search grocery prices",
      description: `Search a grocery item on ${BRAND_NAME} to compare prices across ${platformList()} in India.`,
      robots: { index: false, follow: true },
    };
  }

  const title = `${capitalize(q)} price comparison — ${PLATFORM_NAMES.join(", ")}`;
  const description = `Compare ${q} prices across ${platformList()} in India. See pack sizes, MRPs, discounts and unit prices side by side, then open the offer on the store.`;
  const path = `/search?q=${encodeURIComponent(q)}`;

  return {
    title,
    description,
    alternates: { canonical: path },
    openGraph: {
      type: "website",
      siteName: BRAND_NAME,
      title: `${title} | ${BRAND_NAME}`,
      description,
      url: path,
    },
  };
}

export default function SearchPage({ searchParams }: SearchPageProps) {
  return (
    <div className="mx-auto w-full max-w-[1100px] px-4 py-8 sm:py-10">
      <Suspense fallback={<SearchFallback />}>
        <SearchResults searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function SearchFallback() {
  return (
    <div aria-busy="true" className="space-y-4">
      <div className="h-8 w-72 animate-pulse rounded bg-zinc-200 dark:bg-zinc-800" />
      <div className="h-12 w-full animate-pulse rounded-lg bg-zinc-200 dark:bg-zinc-800" />
      <p className="text-sm text-zinc-500 dark:text-zinc-400">
        Comparing prices…
      </p>
    </div>
  );
}

async function SearchResults({ searchParams }: SearchPageProps) {
  const params = await searchParams;
  const q = firstValue(params.q)?.trim() ?? "";
  const rawLat = firstValue(params.lat);
  const rawLng = firstValue(params.lng);
  const rawPin = firstValue(params.pin);
  const rawLabel = firstValue(params.label);

  if (!q) {
    return (
      <>
        <h1 className="text-3xl font-semibold tracking-tight">
          Search grocery prices
        </h1>
        <p className="mt-2 max-w-prose text-sm text-zinc-600 dark:text-zinc-400">
          Type a grocery item to compare its price across {platformList()}.
        </p>
        <div className="mt-6">
          <SearchBar />
        </div>
        <div className="mt-6">
          <ExampleChips label="Popular searches" />
        </div>
      </>
    );
  }

  const location = await resolveSearchLocation(rawLat, rawLng, rawPin, rawLabel);
  const retryHref = buildSearchHref(q, rawLat, rawLng, rawPin, rawLabel);
  const response = await searchOffers(q, location.lat, location.lng, location.pincode);

  if (!response.ok) {
    const isUnreachable =
      response.error.code === "unreachable" || response.error.code === "timeout";

    return (
      <>
        <PageHeading q={q} location={location.label} />
        {location.isDefault ? <DefaultLocationBanner /> : null}
        <div className="mt-4">
          <SearchBar initialQuery={q} />
        </div>
        <div
          role="alert"
          className="mt-6 rounded-lg border border-zinc-300 bg-white p-5 dark:border-zinc-700 dark:bg-zinc-900"
        >
          <h2 className="text-xl font-semibold">
            {isUnreachable ? "Backend unreachable" : "Backend error"}
          </h2>
          <p className="mt-2 text-sm text-zinc-700 dark:text-zinc-300">
            {isUnreachable
              ? "The price service didn’t respond, so there are no live prices to show. Nothing is estimated."
              : "The price service answered, but not with comparison results."}
          </p>
          <p className="mt-2 text-xs break-words text-zinc-500 dark:text-zinc-400">
            {response.error.message}
          </p>
          <a
            href={retryHref}
            className="mt-4 inline-flex rounded-md border border-zinc-300 bg-white px-3 py-1.5 text-sm font-medium text-zinc-800 hover:border-emerald-600 hover:text-emerald-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:border-emerald-500 dark:hover:text-emerald-400"
          >
            Try again
          </a>
        </div>
        <div className="mt-6">
          <ExampleChips label="Try a different item" />
        </div>
      </>
    );
  }

  const data = response.data;
  const corrected =
    data.corrected_query.trim() === "" ? q : data.corrected_query.trim();
  const wasCorrected = corrected !== data.query.trim();
  const fetchedAt = formatFetchedAt(data.fetched_at);
  const platformNames = displayNamesFor(data.results);
  const warmingPlatforms = data.results.filter(
    (result) => result.status === "warming",
  );
  const failedPlatforms = data.results.filter(
    (result) => result.status !== "ok" && result.status !== "warming",
  );
  const allWarming =
    data.results.length > 0 &&
    data.results.every((result) => result.status === "warming");

  const sort = parseSort(firstValue(params.sort));
  const view = parseView(firstValue(params.view));
  const platforms = parsePlatforms(firstValue(params.platforms));
  const cheapestOnly = firstValue(params.cheapest) === "1";
  const groups = data.groups ?? [];
  const hasGroups = groups.length > 0;
  const clearHref = buildSearchHref(q, rawLat, rawLng, rawPin, rawLabel);
  const visibleGroups = sortGroups(
    filterGroups(groups, { platforms, cheapestOnly }),
    sort,
  );
  const visiblePlatforms =
    platforms.length > 0
      ? data.results.filter((result) => platforms.includes(result.platform))
      : data.results;

  return (
    <>
      <PageHeading q={corrected} location={location.label} />

      {wasCorrected ? (
        <p className="mt-1.5 text-sm text-zinc-600 dark:text-zinc-400">
          Showing results for{" "}
          <strong className="font-semibold text-zinc-900 dark:text-zinc-100">
            {corrected}
          </strong>{" "}
          instead of{" "}
          <span className="text-zinc-500 dark:text-zinc-400">{data.query}</span>.
        </p>
      ) : null}

      {location.isDefault ? <DefaultLocationBanner /> : null}

      <div className="mt-4">
        <SearchBar initialQuery={corrected} />
      </div>

      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-zinc-500 dark:text-zinc-400">
        <p>
          {hasGroups ? `${visibleGroups.length} of ${groups.length} products` : "Store-by-store prices"}
          {fetchedAt ? ` · checked ${fetchedAt} IST` : ""}
        </p>
        <a
          href={retryHref}
          className="font-medium text-emerald-700 underline-offset-2 hover:underline dark:text-emerald-400"
        >
          Refresh prices
        </a>
      </div>

      {failedPlatforms.length > 0 ? (
        <ul className="mt-3 flex flex-wrap gap-x-3 gap-y-1.5 text-xs">
          {failedPlatforms.map((result) => (
            <li
              key={result.platform}
              className="rounded-md border border-zinc-200 bg-white px-2 py-1 text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-400"
            >
              <span className="font-medium text-zinc-800 dark:text-zinc-200">
                {result.display_name}
              </span>
              {": couldn’t fetch right now"}
              {result.error ? (
                <span className="block text-xs text-zinc-500 dark:text-zinc-500">
                  {result.error}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {warmingPlatforms.length > 0 ? (
        <WarmingNotice
          platforms={warmingPlatforms.map((result) => result.display_name)}
          retryHref={retryHref}
        />
      ) : null}

      {hasGroups ? (
        <>
          <div className="mt-4">
            <ResultControls
              query={q}
              lat={rawLat}
              lng={rawLng}
              pin={rawPin}
              label={rawLabel}
              sort={sort}
              platforms={platforms}
              view={view}
              cheapestOnly={cheapestOnly}
            />
          </div>

          {view === "platform" ? (
            <div className="mt-4 space-y-3">
              {visiblePlatforms.map((result) => (
                <PlatformSection
                  key={result.platform}
                  result={result}
                  retryHref={retryHref}
                />
              ))}
              {visiblePlatforms.length === 0 ? (
                <NoMatch href={clearHref} message="No store sections match the selected platforms." />
              ) : null}
            </div>
          ) : visibleGroups.length > 0 ? (
            <div className="mt-4 space-y-3">
              {visibleGroups.map((group) => (
                <ProductGroupCard
                  key={group.key}
                  group={group}
                  platformNames={platformNames}
                />
              ))}
            </div>
          ) : (
            <NoMatch
              href={clearHref}
              message="No products match the selected store or cheapest-only filters."
            />
          )}
        </>
      ) : allWarming ? (
        <StartupPanel />
      ) : (
        <>
          <p className="mt-4 rounded-lg border border-zinc-200 bg-white px-4 py-3 text-sm text-zinc-600 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300">
            Product-level comparison isn’t available for this response yet, so
            prices are shown store by store.
          </p>

          {data.results.length === 0 ? (
            <EmptyState retryHref={retryHref} />
          ) : (
            <div className="mt-4 space-y-3">
              {data.results.map((result) => (
                <PlatformSection
                  key={result.platform}
                  result={result}
                  retryHref={retryHref}
                />
              ))}
            </div>
          )}
        </>
      )}

      {data.cheapest && !hasGroups ? (
        <div className="mt-4">
          <CheapestCard
            offer={data.cheapest}
            platformName={
              platformNames[data.cheapest.platform] ?? data.cheapest.platform
            }
          />
        </div>
      ) : null}

      <div className="mt-8">
        <ExampleChips label="Compare something else" />
      </div>
    </>
  );
}

function PageHeading({ q, location }: { q: string; location: string }) {
  return (
    <h1 className="text-3xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">
      {capitalize(q)} in {location}
    </h1>
  );
}

function NoMatch({ href, message }: { href: string; message: string }) {
  return (
    <div className="mt-4 rounded-lg border border-dashed border-zinc-300 bg-white p-8 text-center dark:border-zinc-700 dark:bg-zinc-900/40">
      <h2 className="text-xl font-semibold">No products matched</h2>
      <p className="mx-auto mt-1.5 max-w-prose text-sm text-zinc-600 dark:text-zinc-400">
        {message} Nothing is hidden or estimated.
      </p>
      <a
        href={href}
        className="mt-4 inline-flex rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
      >
        Clear filters
      </a>
    </div>
  );
}

function EmptyState({ retryHref }: { retryHref: string }) {
  return (
    <div className="mt-4 rounded-lg border border-dashed border-zinc-300 bg-white p-8 text-center dark:border-zinc-700 dark:bg-zinc-900/40">
      <h2 className="text-xl font-semibold">Nothing could be fetched</h2>
      <p className="mx-auto mt-1.5 max-w-prose text-sm text-zinc-600 dark:text-zinc-400">
        No store returned any results for this item, so there are no prices to
        show. Try again in a moment, or search for a different item.
      </p>
      <a
        href={retryHref}
        className="mt-4 inline-flex rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
      >
        Try again
      </a>
      <div className="mt-5 flex justify-center">
        <ExampleChips label="Popular searches" />
      </div>
    </div>
  );
}

function StartupPanel() {
  return (
    <div className="mt-4 rounded-lg border border-dashed border-zinc-300 bg-white p-8 text-center dark:border-zinc-700 dark:bg-zinc-900/40">
      <h2 className="text-xl font-semibold">The price service is starting up</h2>
      <p className="mx-auto mt-1.5 max-w-prose text-sm text-zinc-600 dark:text-zinc-400">
        Every store is still warming up its session, so none were queried for
        this search. The first search after a restart can take up to about two
        minutes. Nothing is estimated, and this page updates by itself when the
        stores are ready.
      </p>
    </div>
  );
}
