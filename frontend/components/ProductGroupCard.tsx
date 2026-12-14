import { capitalize, discountPercent, formatPrice } from "@/lib/format";
import type { Offer, ProductGroup } from "@/lib/types";

const MAX_VISIBLE_OFFERS = 4;

function isSameOffer(a: Offer, b: Offer): boolean {
  return (
    a.platform === b.platform &&
    a.title === b.title &&
    a.product_url === b.product_url
  );
}

export default function ProductGroupCard({
  group,
  platformNames,
}: {
  group: ProductGroup;
  platformNames: Record<string, string>;
}) {
  const nameFor = (slug: string) =>
    platformNames[slug] ?? capitalize(slug);

  const visible = group.offers.slice(0, MAX_VISIBLE_OFFERS);
  const extra = group.offers.slice(MAX_VISIBLE_OFFERS);
  const image =
    group.offers.find((offer) => Boolean(offer.image_url))?.image_url ?? null;
  const hasSaving =
    group.spread > 0 && group.cheapest.price < group.costliest.price;

  return (
    <article className="rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
      <header className="flex items-start gap-3 p-4">
        {image ? (
          // Adapter image hosts vary, so a plain fixed-size img avoids a
          // remotePatterns allowlist. Width/height reserve the box.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={image}
            alt={group.title}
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

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
            <h2 className="text-base leading-snug font-semibold text-zinc-900 dark:text-zinc-50">
              {group.title}
            </h2>
            <span className="text-xs text-zinc-500 dark:text-zinc-400">
              {group.platform_count}{" "}
              {group.platform_count === 1 ? "platform" : "platforms"}
            </span>
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-zinc-500 dark:text-zinc-400">
            {group.pack_size ? <span>{group.pack_size}</span> : null}
            {hasSaving ? (
              <span className="font-medium text-emerald-700 dark:text-emerald-400">
                Save {formatPrice(group.spread)} vs{" "}
                {nameFor(group.costliest.platform)}
              </span>
            ) : null}
          </div>
        </div>
      </header>

      <ul className="border-t border-zinc-100 px-4 dark:border-zinc-800">
        {visible.map((offer, index) => (
          <OfferRow
            key={`${offer.platform}-${offer.product_url}-${index}`}
            offer={offer}
            platformName={nameFor(offer.platform)}
            cheapest={isSameOffer(offer, group.cheapest)}
          />
        ))}
      </ul>

      {extra.length > 0 ? (
        <details className="group border-t border-zinc-100 px-4 dark:border-zinc-800">
          <summary className="cursor-pointer list-none py-2.5 text-sm font-medium text-emerald-700 select-none hover:underline dark:text-emerald-400">
            <span className="group-open:hidden">
              Show {extra.length} more{" "}
              {extra.length === 1 ? "price" : "prices"}
            </span>
            <span className="hidden group-open:inline">Show fewer prices</span>
          </summary>
          <ul className="pb-1">
            {extra.map((offer, index) => (
              <OfferRow
                key={`${offer.platform}-${offer.product_url}-extra-${index}`}
                offer={offer}
                platformName={nameFor(offer.platform)}
                cheapest={isSameOffer(offer, group.cheapest)}
              />
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  );
}

function OfferRow({
  offer,
  platformName,
  cheapest,
}: {
  offer: Offer;
  platformName: string;
  cheapest: boolean;
}) {
  const discount = discountPercent(offer.price, offer.mrp);
  const mrp = offer.mrp;
  const hasMrp = mrp !== null && mrp > offer.price;
  const unitPrice = offer.unit_price?.trim() ?? "";
  const href = offer.product_url.trim();

  return (
    <li
      className={`grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3 border-l-2 py-2.5 pr-0 pl-2 ${
        cheapest
          ? "border-emerald-600"
          : "border-transparent"
      }`}
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="truncate text-sm font-medium text-zinc-800 dark:text-zinc-200">
          {platformName}
        </span>
        {cheapest ? (
          <span className="shrink-0 rounded bg-emerald-50 px-1.5 py-0.5 text-xs font-semibold tracking-wide text-emerald-800 uppercase dark:bg-emerald-500/10 dark:text-emerald-300">
            Cheapest
          </span>
        ) : null}
        {!offer.in_stock ? (
          <span className="shrink-0 text-xs text-zinc-500 dark:text-zinc-400">
            Out of stock
          </span>
        ) : null}
      </div>

      <div className="text-right">
        <div className="flex items-baseline justify-end gap-1.5">
          <span className="text-base font-semibold text-zinc-900 tabular-nums dark:text-zinc-50">
            {formatPrice(offer.price)}
          </span>
          {hasMrp ? (
            <span className="text-xs text-zinc-500 line-through tabular-nums dark:text-zinc-400">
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
          <p className="text-xs text-zinc-500 dark:text-zinc-400">{unitPrice}</p>
        ) : null}
      </div>

      {href ? (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open ${offer.title} on ${platformName} in a new tab`}
          className="shrink-0 rounded-md px-1 text-sm font-medium text-emerald-700 hover:underline dark:text-emerald-400"
        >
          Open
        </a>
      ) : (
        <span className="shrink-0 text-xs text-zinc-400">No link</span>
      )}
    </li>
  );
}
