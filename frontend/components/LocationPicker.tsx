"use client";

import { useRouter } from "next/navigation";
import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import {
  DEFAULT_LOCATION,
  EXAMPLE_LOCATION_LABEL,
  LocationError,
  loadRecentLocations,
  reportLocationSaved,
  resolvePincode,
  saveLocation,
  searchPlaces,
  type UserLocation,
} from "@/lib/location";
import type { LocationSource } from "@/lib/types";
import { useStoredLocation } from "@/lib/use-location";

type LookupState = "idle" | "searching" | "resolving" | "locating";

const subscribeToNothing = () => () => {};
const getGeolocationSupport = () =>
  typeof navigator !== "undefined" && "geolocation" in navigator;
const getServerGeolocationSupport = () => false;

function lookupErrorMessage(error: unknown): string {
  if (!(error instanceof LocationError)) {
    return "Something went wrong. Try again, or use your location.";
  }
  if (error.status === 404) {
    return "No match for that PIN code. Try an area or city name.";
  }
  if (error.status === 422) {
    return "Search needs at least 2 characters.";
  }
  if (error.status === 0 || error.status >= 500) {
    return "Location search is unavailable right now. Try again shortly.";
  }
  return error.message;
}

function geolocationMessage(error: GeolocationPositionError): string {
  if (error.code === error.PERMISSION_DENIED) {
    return "Location permission was denied. Search for an area or PIN instead.";
  }
  if (error.code === error.POSITION_UNAVAILABLE) {
    return "Your browser couldn’t determine your location. Search for an area or PIN.";
  }
  return "Getting your location took too long. Try again or search manually.";
}

function subtitleFor(location: UserLocation): string {
  const parts = [location.city, location.state, location.pincode]
    .map((part) => part?.trim())
    .filter((part): part is string => Boolean(part));
  return parts.length > 0
    ? parts.join(" · ")
    : `${location.lat.toFixed(3)}, ${location.lng.toFixed(3)}`;
}

export default function LocationPicker({ compact = false }: { compact?: boolean }) {
  const router = useRouter();
  const storedLocation = useStoredLocation();
  const hasUserLocation = Boolean(storedLocation);
  const location = storedLocation ?? DEFAULT_LOCATION;

  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const [suggestions, setSuggestions] = useState<UserLocation[]>([]);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [lookupState, setLookupState] = useState<LookupState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [noMatches, setNoMatches] = useState(false);
  const [recent, setRecent] = useState<UserLocation[]>([]);
  const geolocationSupported = useSyncExternalStore(
    subscribeToNothing,
    getGeolocationSupport,
    getServerGeolocationSupport,
  );

  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const debounceRef = useRef<number | null>(null);
  const requestRef = useRef(0);

  useEffect(() => {
    if (!open) return;

    inputRef.current?.focus();

    function handlePointerDown(event: PointerEvent) {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    }

    function handleKeyDown(event: globalThis.KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    }

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  useEffect(
    () => () => {
      if (debounceRef.current !== null) {
        window.clearTimeout(debounceRef.current);
      }
    },
    [],
  );

  function resetSearch() {
    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    requestRef.current += 1;
    setTerm("");
    setSuggestions([]);
    setActiveIndex(-1);
    setNoMatches(false);
    setError(null);
    setLookupState("idle");
  }

  function applyLocation(next: UserLocation, source: LocationSource) {
    saveLocation(next);
    reportLocationSaved(next, source);
    setOpen(false);
    resetSearch();

    const params = new URLSearchParams(window.location.search);
    params.set("lat", String(next.lat));
    params.set("lng", String(next.lng));
    if (next.pincode) {
      params.set("pin", next.pincode);
    } else {
      params.delete("pin");
    }
    params.set("label", next.label);

    const query = params.toString();
    router.replace(`${window.location.pathname}${query ? `?${query}` : ""}`, {
      scroll: false,
    });
  }

  async function runSearch(candidate: string) {
    const requestId = ++requestRef.current;
    setLookupState("searching");
    setError(null);
    setNoMatches(false);

    try {
      const results = await searchPlaces(candidate);
      if (requestId !== requestRef.current) return;
      setSuggestions(results);
      setActiveIndex(results.length > 0 ? 0 : -1);
      setNoMatches(results.length === 0);
      setLookupState("idle");
    } catch (lookupError) {
      if (requestId !== requestRef.current) return;
      setSuggestions([]);
      setActiveIndex(-1);
      setNoMatches(false);
      setLookupState("idle");
      setError(lookupErrorMessage(lookupError));
    }
  }

  async function resolvePin(pin: string) {
    const requestId = ++requestRef.current;
    setLookupState("resolving");
    setError(null);
    setSuggestions([]);
    setActiveIndex(-1);
    setNoMatches(false);

    try {
      const resolved = await resolvePincode(pin);
      if (requestId !== requestRef.current) return;
      applyLocation(resolved, "pincode");
    } catch (lookupError) {
      if (requestId !== requestRef.current) return;
      if (
        lookupError instanceof LocationError &&
        (lookupError.status === 404 || lookupError.status === 422)
      ) {
        // Not a resolvable PIN by itself; the free-text endpoint may know it.
        void runSearch(pin);
        return;
      }
      setLookupState("idle");
      setError(lookupErrorMessage(lookupError));
    }
  }

  function scheduleLookup(raw: string) {
    const candidate = raw.trim();
    setError(null);
    setNoMatches(false);
    setSuggestions([]);
    setActiveIndex(-1);

    if (debounceRef.current !== null) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    requestRef.current += 1;

    if (candidate.length === 0) {
      setLookupState("idle");
      return;
    }

    if (/^\d{6}$/.test(candidate)) {
      void resolvePin(candidate);
      return;
    }

    if (candidate.length < 2) {
      setLookupState("idle");
      return;
    }

    setLookupState("searching");
    debounceRef.current = window.setTimeout(() => {
      void runSearch(candidate);
    }, 350);
  }

  function handleTermChange(value: string) {
    setTerm(value);
    scheduleLookup(value);
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const candidate = term.trim();
    if (!candidate) return;

    if (suggestions.length > 0) {
      const chosen =
        activeIndex >= 0 && activeIndex < suggestions.length
          ? suggestions[activeIndex]
          : suggestions[0];
      applyLocation(chosen, chosen.pincode ? "pincode" : "coords");
      return;
    }

    if (/^\d{6}$/.test(candidate)) {
      void resolvePin(candidate);
      return;
    }

    if (candidate.length >= 2) {
      void runSearch(candidate);
    }
  }

  function handleInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && suggestions.length > 0) {
      event.preventDefault();
      setActiveIndex((current) => (current + 1) % suggestions.length);
      return;
    }
    if (event.key === "ArrowUp" && suggestions.length > 0) {
      event.preventDefault();
      setActiveIndex(
        (current) => (current - 1 + suggestions.length) % suggestions.length,
      );
    }
  }

  function handleTogglePanel() {
    const next = !open;
    setOpen(next);
    setError(null);
    if (next) {
      resetSearch();
      void loadRecentLocations(4).then(setRecent);
    }
  }

  function handleUseMyLocation() {
    if (!geolocationSupported) return;

    setLookupState("locating");
    setError(null);

    navigator.geolocation.getCurrentPosition(
      (position) => {
        const { latitude, longitude } = position.coords;
        applyLocation(
          {
            lat: latitude,
            lng: longitude,
            label: `${latitude.toFixed(3)}, ${longitude.toFixed(3)}`,
          },
          "coords",
        );
      },
      (geoError) => {
        setLookupState("idle");
        setError(geolocationMessage(geoError));
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 },
    );
  }

  const busy = lookupState !== "idle";
  const showRecents = term.trim().length < 2 && recent.length > 0;

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label="Set delivery location"
        onClick={handleTogglePanel}
        className={
          compact
            ? "max-w-[16rem] truncate rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-sm font-medium text-zinc-800 hover:border-emerald-600 hover:text-emerald-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
            : "max-w-[18rem] truncate rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs text-zinc-700 hover:border-emerald-600 hover:text-emerald-700 sm:text-sm dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300"
        }
      >
        {hasUserLocation ? (
          <span className="font-semibold text-zinc-900 dark:text-zinc-100">
            {location.label}
          </span>
        ) : (
          <span>
            <span className="text-zinc-500 dark:text-zinc-400">Example: </span>
            {EXAMPLE_LOCATION_LABEL} — set your location
          </span>
        )}
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label="Set delivery location"
          className="absolute right-0 z-50 mt-2 w-[min(22rem,calc(100vw-2rem))] rounded-lg border border-zinc-200 bg-white p-3 shadow-sm dark:border-zinc-700 dark:bg-zinc-900"
        >
          <p className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
            Set delivery location
          </p>
          <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
            Prices change by area. The default is only an example.
          </p>

          <button
            type="button"
            onClick={handleUseMyLocation}
            disabled={busy || !geolocationSupported}
            className="mt-2.5 w-full rounded-md bg-emerald-700 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-800 disabled:opacity-50"
          >
            {lookupState === "locating"
              ? "Getting your location…"
              : "Use my location"}
          </button>
          {!geolocationSupported ? (
            <p className="mt-1.5 text-xs text-zinc-500 dark:text-zinc-400">
              Geolocation isn’t available in this browser. Search for an area or
              PIN instead.
            </p>
          ) : null}

          <form onSubmit={handleSubmit} className="mt-3">
            <label htmlFor="location-query" className="sr-only">
              Area, city or PIN code
            </label>
            <div className="relative">
              <input
                ref={inputRef}
                id="location-query"
                type="text"
                value={term}
                onChange={(event) => handleTermChange(event.target.value)}
                onKeyDown={handleInputKeyDown}
                placeholder="Area, city or PIN code"
                autoComplete="off"
                role="combobox"
                aria-expanded={suggestions.length > 0 || noMatches}
                aria-controls="location-suggestions"
                aria-autocomplete="list"
                aria-activedescendant={
                  activeIndex >= 0 && suggestions[activeIndex]
                    ? `location-option-${activeIndex}`
                    : undefined
                }
                aria-describedby={error ? "location-error" : undefined}
                className="w-full rounded-md border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-emerald-600 focus:outline-none focus:ring-2 focus:ring-emerald-600/25 dark:border-zinc-700 dark:bg-zinc-950 dark:text-zinc-100"
              />
              {lookupState === "searching" || lookupState === "resolving" ? (
                <span className="absolute top-1/2 right-2 -translate-y-1/2 text-xs text-zinc-400">
                  {lookupState === "resolving" ? "Resolving…" : "Searching…"}
                </span>
              ) : null}
            </div>
          </form>

          <div id="location-suggestions" aria-live="polite">
            {suggestions.length > 0 ? (
              <ul role="listbox" aria-label="Location suggestions" className="mt-1.5 max-h-64 overflow-y-auto">
                {suggestions.map((suggestion, index) => (
                  <li
                    key={`${suggestion.lat}-${suggestion.lng}-${suggestion.label}`}
                    role="option"
                    aria-selected={index === activeIndex}
                  >
                    <button
                      type="button"
                      id={`location-option-${index}`}
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={() =>
                        applyLocation(
                          suggestion,
                          suggestion.pincode ? "pincode" : "coords",
                        )
                      }
                      className={`w-full rounded-md px-2 py-1.5 text-left ${
                        index === activeIndex
                          ? "bg-emerald-50 dark:bg-emerald-500/10"
                          : "hover:bg-zinc-50 dark:hover:bg-zinc-800"
                      }`}
                    >
                      <span className="block truncate text-sm text-zinc-800 dark:text-zinc-200">
                        {suggestion.label}
                      </span>
                      <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400">
                        {subtitleFor(suggestion)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : noMatches ? (
              <p className="mt-2 rounded-md bg-zinc-50 px-2 py-1.5 text-xs text-zinc-600 dark:bg-zinc-950 dark:text-zinc-400">
                No matches for “{term.trim()}”. Try another area, city or PIN.
              </p>
            ) : null}
          </div>

          {showRecents ? (
            <div className="mt-2 border-t border-zinc-100 pt-2 dark:border-zinc-800">
              <p className="text-xs font-medium tracking-wide text-zinc-500 uppercase dark:text-zinc-400">
                Recent
              </p>
              <ul className="mt-1 space-y-0.5">
                {recent.map((item, index) => (
                  <li key={`${item.lat}-${item.lng}-${index}`}>
                    <button
                      type="button"
                      onClick={() =>
                        applyLocation(item, item.pincode ? "pincode" : "coords")
                      }
                      className="w-full truncate rounded-md px-2 py-1.5 text-left text-sm text-zinc-700 hover:bg-zinc-50 dark:text-zinc-300 dark:hover:bg-zinc-800"
                    >
                      {item.label}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {error ? (
            <p
              id="location-error"
              role="alert"
              className="mt-2 text-xs text-red-700 dark:text-red-400"
            >
              {error}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
