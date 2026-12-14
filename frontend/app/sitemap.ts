import type { MetadataRoute } from "next";

import { EXAMPLE_QUERIES, SITE_URL } from "@/lib/site";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    {
      url: `${SITE_URL}/`,
      changeFrequency: "daily",
      priority: 1,
    },
    ...EXAMPLE_QUERIES.map((query) => ({
      url: `${SITE_URL}/search?q=${encodeURIComponent(query)}`,
      changeFrequency: "daily" as const,
      priority: 0.8,
    })),
  ];
}
