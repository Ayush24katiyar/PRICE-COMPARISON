"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { loadLocation } from "@/lib/location";

export default function SearchBar({ initialQuery = "" }: { initialQuery?: string }) {
  const router = useRouter();
  const [query, setQuery] = useState(initialQuery);
  const trimmed = query.trim();

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!trimmed) return;

    const params = new URLSearchParams({ q: trimmed });
    const saved = loadLocation();
    if (saved) {
      params.set("lat", String(saved.lat));
      params.set("lng", String(saved.lng));
      if (saved.pincode) params.set("pin", saved.pincode);
      params.set("label", saved.label);
    }

    router.push(`/search?${params.toString()}`);
  }

  return (
    <form
      role="search"
      action="/search"
      method="get"
      onSubmit={handleSubmit}
      className="flex w-full flex-col gap-2 sm:flex-row"
    >
      <label htmlFor="search-q" className="sr-only">
        Search for a grocery item
      </label>
      <input
        id="search-q"
        type="search"
        name="q"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search milk, eggs, atta…"
        autoComplete="off"
        enterKeyHint="search"
        className="w-full rounded-lg border border-zinc-300 bg-white px-3.5 py-2.5 text-base text-zinc-900 placeholder:text-zinc-400 focus:border-emerald-600 focus:ring-2 focus:ring-emerald-600/25 focus:outline-none dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
      />
      <button
        type="submit"
        className="shrink-0 rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-medium text-white transition-colors hover:bg-emerald-800 focus:ring-2 focus:ring-emerald-600/40 focus:ring-offset-2 focus:outline-none disabled:opacity-50 dark:focus:ring-offset-zinc-950"
        disabled={!trimmed}
      >
        Compare prices
      </button>
    </form>
  );
}
