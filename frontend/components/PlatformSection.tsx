import OfferCard from "@/components/OfferCard";
import { formatLatency } from "@/lib/format";
import type { PlatformResult } from "@/lib/types";

const MAX_OFFERS = 6;

export default function PlatformSection({
  result,
  retryHref,
}: {
  result: PlatformResult;
  retryHref: string;
}) {
  const isOk = result.status === "ok";
  const isWarming = result.status === "warming";
  const offers = result.offers.slice(0, MAX_OFFERS);
  const errorText = result.error?.trim() ?? "";

  return (
    <section
      aria-labelledby={`platform-${result.platform}`}
      className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-100 pb-2.5 dark:border-zinc-800">
        <h2
          id={`platform-${result.platform}`}
          className="text-base font-semibold tracking-tight text-zinc-900 dark:text-zinc-50"
        >
          {result.display_name}
        </h2>
        <div className="flex items-center gap-2">
          {isOk ? (
            <>
              {result.latency_ms > 0 ? (
                <span className="text-xs text-zinc-500 tabular-nums dark:text-zinc-400">
                  {formatLatency(result.latency_ms)}
                </span>
              ) : null}
              <span className="rounded bg-emerald-50 px-1.5 py-0.5 text-xs font-medium text-emerald-800 dark:bg-emerald-500/10 dark:text-emerald-300">
                Live
              </span>
            </>
          ) : isWarming ? (
            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-xs font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
              Starting
            </span>
          ) : (
            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-xs font-medium text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300">
              Couldn’t fetch right now
            </span>
          )}
        </div>
      </div>

      {isOk ? (
        offers.length > 0 ? (
          <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {offers.map((offer, index) => (
              <OfferCard
                key={`${offer.platform}-${offer.product_url}-${index}`}
                offer={offer}
                platformName={result.display_name}
              />
            ))}
          </div>
        ) : (
          <p className="mt-3 text-sm text-zinc-500 dark:text-zinc-400">
            No matching offers from {result.display_name} right now.
          </p>
        )
      ) : isWarming ? (
        <p className="mt-3 text-sm text-zinc-500 dark:text-zinc-400">
          Not queried yet — this store’s session is still warming up.
        </p>
      ) : (
        <div className="mt-3 rounded-md border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-zinc-950/40">
          <p className="text-xs break-words text-zinc-500 dark:text-zinc-400">
            {errorText || "No error details were returned."}
          </p>
          <a
            href={retryHref}
            className="mt-2 inline-flex text-sm font-medium text-emerald-700 underline underline-offset-2 dark:text-emerald-400"
          >
            Retry
          </a>
        </div>
      )}
    </section>
  );
}
