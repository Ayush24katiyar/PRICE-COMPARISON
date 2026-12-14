import type { Metadata } from "next";
import Link from "next/link";

import ExampleChips from "@/components/ExampleChips";
import SearchBar from "@/components/SearchBar";
import { BRAND_NAME, PLATFORM_NAMES } from "@/lib/site";

export const metadata: Metadata = {
  title: { absolute: `${BRAND_NAME} — grocery price comparison` },
  description: `Compare the price of one grocery item across ${PLATFORM_NAMES.join(", ")}. Live prices, pack sizes, discounts and unit prices, side by side.`,
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    siteName: BRAND_NAME,
    title: `${BRAND_NAME} — grocery price comparison`,
    description: `Compare one grocery item across ${PLATFORM_NAMES.join(", ")}.`,
    url: "/",
  },
};

const steps = [
  {
    title: "Search one item",
    body: "Type a grocery item — milk, eggs, atta, anything on your list.",
  },
  {
    title: "Compare side by side",
    body: "See each store’s price, pack size, MRP and unit price in one place.",
  },
  {
    title: "Buy on the store",
    body: "Every result links to the store’s own product page. Checkout happens there.",
  },
];

export default function HomePage() {
  return (
    <div className="mx-auto w-full max-w-3xl px-4 pt-14 pb-20 sm:pt-24">
      <p className="text-xs font-semibold tracking-widest text-emerald-700 uppercase dark:text-emerald-400">
        Grocery prices, compared
      </p>
      <h1 className="mt-3 text-3xl font-semibold tracking-tight text-balance">
        One item. Every quick-commerce price.
      </h1>
      <p className="mt-4 max-w-xl text-base text-zinc-600 dark:text-zinc-400">
        Search a grocery item once and compare what {PLATFORM_NAMES.slice(0, -1).join(", ")} and{" "}
        {PLATFORM_NAMES[PLATFORM_NAMES.length - 1]} charge for it right now.
      </p>

      <div className="mt-8">
        <SearchBar />
      </div>

      <div className="mt-6">
        <ExampleChips label="Try" />
      </div>

      <div className="mt-16 grid gap-4 sm:grid-cols-3">
        {steps.map((step, index) => (
          <div
            key={step.title}
            className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900/40"
          >
            <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-400">
              0{index + 1}
            </span>
            <h2 className="mt-1 text-sm font-semibold">{step.title}</h2>
            <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
              {step.body}
            </p>
          </div>
        ))}
      </div>

      <p className="mt-10 text-xs text-zinc-500 dark:text-zinc-400">
        Prices are fetched from each store when you search. {BRAND_NAME} is not
        affiliated with these stores and does not set their prices.{" "}
        <Link
          href="/search?q=milk"
          className="font-medium text-emerald-700 underline-offset-2 hover:underline dark:text-emerald-300"
        >
          Start with milk
        </Link>
        .
      </p>
    </div>
  );
}
