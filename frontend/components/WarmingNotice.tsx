"use client";

import { useEffect, useRef } from "react";
import { useRouter } from "next/navigation";

const POLL_INTERVAL_MS = 5_000;
const MAX_POLLS = 20;

function joinPlatforms(names: string[]): string {
  if (names.length <= 2) return names.join(" and ");
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

interface WarmingNoticeProps {
  platforms: string[];
  retryHref: string;
}

/**
 * Cold store sessions are not queried, so the page can paint partial prices
 * immediately. Poll the readiness proxy and refresh the server component once
 * the cold sessions are up.
 */
export default function WarmingNotice({
  platforms,
  retryHref,
}: WarmingNoticeProps) {
  const router = useRouter();
  const refreshed = useRef(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;

    async function poll() {
      if (cancelled) return;
      attempts += 1;

      let ready = false;
      try {
        const response = await fetch("/api/health", { cache: "no-store" });
        if (response.ok) {
          const payload: unknown = await response.json();
          ready =
            typeof payload === "object" &&
            payload !== null &&
            (payload as { ready?: unknown }).ready === true;
        }
      } catch {
        ready = false;
      }

      if (cancelled) return;

      if (ready) {
        if (!refreshed.current) {
          refreshed.current = true;
          router.refresh();
        }
        return;
      }

      if (attempts < MAX_POLLS) {
        timer = setTimeout(poll, POLL_INTERVAL_MS);
      }
    }

    timer = setTimeout(poll, POLL_INTERVAL_MS);

    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [router]);

  const names = platforms.filter((name) => name.trim() !== "");
  if (names.length === 0) return null;

  const subject = joinPlatforms(names);
  const verb = names.length === 1 ? "is" : "are";
  const pronoun = names.length === 1 ? "It" : "They";
  const aux = names.length === 1 ? "wasn’t" : "weren’t";

  return (
    <div className="mt-3 rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-zinc-900 dark:text-zinc-50">
          {subject} {verb} still starting up.
        </p>
        <a
          href={retryHref}
          className="text-sm font-medium text-emerald-700 underline-offset-2 hover:underline dark:text-emerald-400"
        >
          Refresh prices
        </a>
      </div>
      <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
        {pronoun} {aux} queried for this search, so these prices are partial —
        nothing is estimated.
      </p>
    </div>
  );
}
