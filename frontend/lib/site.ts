/** Brand and site-wide constants. Change the name here and it updates everywhere. */
export const BRAND_NAME = "QuickCompare";

export const SITE_URL = (
  process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"
).replace(/\/+$/, "");

export const EXAMPLE_QUERIES = ["milk", "eggs", "atta", "maggi"] as const;

/** Storefronts shown in copy and page titles. */
export const PLATFORM_NAMES = ["Blinkit", "Zepto", "Instamart"] as const;

/** "Blinkit, Zepto and Instamart" */
export function platformList(): string {
  return `${PLATFORM_NAMES.slice(0, -1).join(", ")} and ${PLATFORM_NAMES[PLATFORM_NAMES.length - 1]}`;
}
