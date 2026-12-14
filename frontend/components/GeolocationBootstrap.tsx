"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, useSyncExternalStore } from "react";

import LocationPicker from "@/components/LocationPicker";
import {
  DEFAULT_LOCATION,
  EXAMPLE_LOCATION_LABEL,
  claimGeolocationPrompt,
  loadLocation,
  reportLocationSaved,
  saveLocation,
} from "@/lib/location";
import { useStoredLocation } from "@/lib/use-location";

const subscribeToNothing = () => () => {};
const getHydrated = () => true;
const getServerHydrated = () => false;
const getGeolocationSupport = () =>
  typeof navigator !== "undefined" && "geolocation" in navigator;
const getServerGeolocationSupport = () => false;

/**
 * Tries browser geolocation on the first visit only, then leaves the default
 * location in place. Failures show a dismissible hint instead of blocking.
 */
export default function GeolocationBootstrap() {
  const router = useRouter();
  const pathname = usePathname();
  const storedLocation = useStoredLocation();
  const hydrated = useSyncExternalStore(
    subscribeToNothing,
    getHydrated,
    getServerHydrated,
  );
  const geolocationSupported = useSyncExternalStore(
    subscribeToNothing,
    getGeolocationSupport,
    getServerGeolocationSupport,
  );
  const [denied, setDenied] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    if (loadLocation()) return;
    if (typeof navigator === "undefined" || !("geolocation" in navigator)) return;
    if (!claimGeolocationPrompt()) return;

    navigator.geolocation.getCurrentPosition(
      (position) => {
        const { latitude, longitude } = position.coords;
        const next = {
          lat: latitude,
          lng: longitude,
          label: `${latitude.toFixed(3)}, ${longitude.toFixed(3)}`,
        };

        saveLocation(next);
        reportLocationSaved(next, "coords");

        const params = new URLSearchParams(window.location.search);
        params.set("lat", String(next.lat));
        params.set("lng", String(next.lng));
        params.delete("pin");
        params.set("label", next.label);
        const query = params.toString();
        router.replace(
          `${window.location.pathname}${query ? `?${query}` : ""}`,
        );
      },
      () => setDenied(true),
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 },
    );
  }, [router]);

  // The search page renders its own default-location banner.
  const showBanner =
    hydrated &&
    !dismissed &&
    !storedLocation &&
    pathname !== "/search" &&
    (denied || !geolocationSupported);

  if (!showBanner) return null;

  return (
    <div className="border-b border-zinc-200 bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="mx-auto flex w-full max-w-5xl flex-wrap items-center justify-between gap-2 px-4 py-2">
        <p className="text-xs text-zinc-700 dark:text-zinc-300">
          Using an example location ({EXAMPLE_LOCATION_LABEL}) — set yours for
          exact prices. Default area: {DEFAULT_LOCATION.label}.
        </p>
        <div className="flex items-center gap-2">
          <LocationPicker compact />
          <button
            type="button"
            onClick={() => setDismissed(true)}
            aria-label="Dismiss location hint"
            className="rounded-md px-2 py-1 text-xs font-medium text-zinc-700 hover:bg-zinc-200 dark:text-zinc-300 dark:hover:bg-zinc-800"
          >
            Dismiss
          </button>
        </div>
      </div>
    </div>
  );
}
