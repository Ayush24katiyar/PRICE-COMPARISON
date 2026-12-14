import Link from "next/link";

import { EXAMPLE_QUERIES } from "@/lib/site";

export default function ExampleChips({ label }: { label: string }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-xs font-medium tracking-wide text-zinc-500 uppercase dark:text-zinc-400">
        {label}
      </span>
      {EXAMPLE_QUERIES.map((item) => (
        <Link
          key={item}
          href={`/search?q=${encodeURIComponent(item)}`}
          className="rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-sm text-zinc-700 transition-colors hover:border-emerald-600 hover:text-emerald-700 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-300 dark:hover:border-emerald-500 dark:hover:text-emerald-400"
        >
          {item}
        </Link>
      ))}
    </div>
  );
}
