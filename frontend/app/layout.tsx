import type { Metadata } from "next";
import Link from "next/link";

import GeolocationBootstrap from "@/components/GeolocationBootstrap";
import LocationPicker from "@/components/LocationPicker";
import { BRAND_NAME, PLATFORM_NAMES, SITE_URL } from "@/lib/site";
import "./globals.css";

const description = `Search a grocery item once and compare live prices across ${PLATFORM_NAMES.join(", ")} in India. Pack sizes, MRPs, discounts and unit prices, side by side.`;

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: `${BRAND_NAME} — grocery price comparison`,
    template: `%s | ${BRAND_NAME}`,
  },
  description,
  applicationName: BRAND_NAME,
  openGraph: {
    type: "website",
    siteName: BRAND_NAME,
    locale: "en_IN",
    url: "/",
    title: `${BRAND_NAME} — grocery price comparison`,
    description,
  },
  twitter: {
    card: "summary",
    title: `${BRAND_NAME} — grocery price comparison`,
    description,
  },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en-IN" className="h-full">
      <body className="flex min-h-full flex-col bg-zinc-50 text-zinc-900 antialiased dark:bg-zinc-950 dark:text-zinc-100">
        <header className="sticky top-0 z-40 border-b border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-950">
          <div className="mx-auto flex w-full max-w-[1100px] items-center justify-between gap-3 px-4 py-2.5">
            <Link
              href="/"
              className="shrink-0 text-base font-semibold tracking-tight text-zinc-900 hover:text-emerald-700 dark:text-zinc-50 dark:hover:text-emerald-400"
            >
              {BRAND_NAME}
            </Link>
            <div className="flex min-w-0 items-center gap-3">
              <p className="hidden text-xs text-zinc-500 md:block dark:text-zinc-400">
                Compare one item across stores
              </p>
              <LocationPicker />
            </div>
          </div>
        </header>

        <GeolocationBootstrap />

        <main className="flex flex-1 flex-col">{children}</main>

        <footer className="border-t border-zinc-200 dark:border-zinc-800">
          <div className="mx-auto w-full max-w-[1100px] px-4 py-6 text-xs text-zinc-500 dark:text-zinc-400">
            <p>
              Prices come from each store at the moment you search. {BRAND_NAME}{" "}
              doesn’t sell groceries or set these prices.
            </p>
          </div>
        </footer>
      </body>
    </html>
  );
}
