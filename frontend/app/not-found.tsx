import Link from "next/link";

export default function NotFound() {
  return (
    <div className="mx-auto w-full max-w-3xl px-4 py-20">
      <p className="text-xs font-semibold tracking-widest text-emerald-700 uppercase dark:text-emerald-400">
        404
      </p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">
        That page doesn’t exist
      </h1>
      <p className="mt-3 text-sm text-zinc-600 dark:text-zinc-400">
        The link may be old, or the page may have moved. You can search for a
        grocery item from the home page.
      </p>
      <Link
        href="/"
        className="mt-6 inline-flex rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
      >
        Back to search
      </Link>
    </div>
  );
}
