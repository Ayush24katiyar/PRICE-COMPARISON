import type { Offer } from "@/lib/types";
import { discountPercent, formatPrice } from "@/lib/format";

export default function OfferCard({
  offer,
  platformName,
}: {
  offer: Offer;
  platformName: string;
}) {
  const discount = discountPercent(offer.price, offer.mrp);
  const mrp = offer.mrp;
  const hasMrp = mrp !== null && mrp > offer.price;
  const unitPrice = offer.unit_price?.trim() ?? "";
  const packSize = offer.pack_size?.trim() ?? "";
  const href = offer.product_url.trim();

  return (
    <article className="flex h-full flex-col gap-3 rounded-lg border border-zinc-200 bg-white p-3.5 dark:border-zinc-800 dark:bg-zinc-900">
      <div className="flex items-start gap-3">
        {offer.image_url ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={offer.image_url}
            alt={offer.title}
            width={56}
            height={56}
            loading="lazy"
            decoding="async"
            referrerPolicy="no-referrer"
            className="h-14 w-14 shrink-0 rounded-md border border-zinc-100 bg-zinc-50 object-contain p-1 dark:border-zinc-800 dark:bg-zinc-950"
          />
        ) : (
          <div
            aria-hidden
            className="h-14 w-14 shrink-0 rounded-md border border-zinc-100 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-950"
          />
        )}
        <div className="min-w-0">
          <h3 className="line-clamp-2 text-sm leading-snug font-medium text-zinc-900 dark:text-zinc-100">
            {offer.title}
          </h3>
          {packSize ? (
            <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
              {packSize}
            </p>
          ) : null}
        </div>
      </div>

      <div className="mt-auto">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-base font-semibold text-zinc-900 tabular-nums dark:text-zinc-50">
            {formatPrice(offer.price)}
          </span>
          {hasMrp ? (
            <span className="text-sm text-zinc-500 line-through tabular-nums dark:text-zinc-400">
              {formatPrice(mrp)}
            </span>
          ) : null}
          {discount !== null ? (
            <span className="text-xs font-medium text-emerald-700 dark:text-emerald-400">
              {discount}% off
            </span>
          ) : null}
        </div>

        {unitPrice ? (
          <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
            {unitPrice}
          </p>
        ) : null}
        {!offer.in_stock ? (
          <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
            Out of stock
          </p>
        ) : null}

        {href ? (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Open ${offer.title} on ${platformName} in a new tab`}
            className="mt-2 inline-flex text-sm font-medium text-emerald-700 underline-offset-2 hover:underline dark:text-emerald-400"
          >
            Open on {platformName}
          </a>
        ) : (
          <p className="mt-2 text-xs text-zinc-400">No product link</p>
        )}
      </div>
    </article>
  );
}
