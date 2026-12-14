"use client";

import LocationPicker from "@/components/LocationPicker";
import { DEFAULT_LOCATION, EXAMPLE_LOCATION_LABEL } from "@/lib/location";
import { useStoredLocation } from "@/lib/use-location";

/**
 * Shown only while the example default is in use. On the client it disappears
 * as soon as a real location is stored (URL sync also removes it server-side).
 */
export default function DefaultLocationBanner() {
  const storedLocation = useStoredLocation();
  if (storedLocation) return null;

  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-300 bg-zinc-100 px-3 py-2.5 dark:border-zinc-700 dark:bg-zinc-900">
      <p className="text-sm text-zinc-800 dark:text-zinc-300">
        Showing prices for an example location ({EXAMPLE_LOCATION_LABEL}) —
        prices change by area. Set yours.
        <span className="sr-only"> Default area: {DEFAULT_LOCATION.label}.</span>
      </p>
      <LocationPicker compact />
    </div>
  );
}
