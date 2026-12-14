"use client";

import { useSyncExternalStore } from "react";

import {
  getClientLocationSnapshot,
  getServerLocationSnapshot,
  subscribeToLocation,
  type UserLocation,
} from "@/lib/location";

/** Current saved delivery location; null until hydration (server snapshot is null). */
export function useStoredLocation(): UserLocation | null {
  return useSyncExternalStore(
    subscribeToLocation,
    getClientLocationSnapshot,
    getServerLocationSnapshot,
  );
}
