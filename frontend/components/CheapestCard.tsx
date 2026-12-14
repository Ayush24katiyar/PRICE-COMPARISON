import type { Offer } from "@/lib/types";
import { discountPercent, formatPrice } from "@/lib/format";

export default function CheapestCard({
  offer,
  platformName,
}: {
  offer: Offer;
  platformName: string;
}) {
  const discount = discountPercent(offer.price, offer.mrp);
  const packSize = offer.pack_size?.trim() ?? "";
  const unitPrice = offer.unit_price?.trim() ?? "";
  const href = offer.product_url.trim();

  return (
    <aside
      aria-labelledby="cheapest-heading"
      className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-4 dark:border-emerald-500/30 dark:bg-emerald-500/10"
    >
      <p className="text-xs font-semibold tracking-widest text-emerald-800 uppercase dark:text-emerald-300">
        Cheapest right now
      </p>
      <div className="mt-2.5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <h2
            id="cheapest-heading"
            className="truncate text-base font-semibold tracking-tight"
          >
            {offer.title}
          </h2>
          <p className="mt-0.5 text-sm text-zinc-600 dark:text-zinc-300">
            {platformName}
            {packSize ? ` · ${packSize}` : ""}
          </p>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className="text-2xl font-bold text-zinc-900 tabular-nums dark:text-zinc-50">
              {formatPrice(offer.price)}
            </span>
            {offer.mrp !== null && offer.mrp > offer.price ? (
              <span className="text-sm text-zinc-500 line-through tabular-nums dark:text-zinc-400">
                {formatPrice(offer.mrp)}
              </span>
            ) : null}
            {discount !== null ? (
              <span className="rounded bg-white px-1.5 py-0.5 text-xs font-medium text-emerald-700 dark:bg-zinc-900 dark:text-emerald-300">
                {discount}% off
              </span>
            ) : null}
            {unitPrice ? (
              <span className="text-xs text-zinc-600 dark:text-zinc-300">
                {unitPrice}
              </span>
            ) : null}
          </div>
        </div>
        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Open ${offer.title} on ${platformName} in a new tab`}
            className="inline-flex shrink-0 items-center self-start rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800 sm:self-auto"
          >
            Open on {platformName}
          </a>
        ) : (
          <span className="self-start text-xs text-zinc-500 dark:text-zinc-400">
            No product link
          </span>
        )}
      </div>
    </aside>
  );
}
