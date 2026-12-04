export function StatusBadge({ status }: { status: string }) {
  const normalized = status.toLowerCase();

  if (normalized === "blocked") {
    return (
      <span className="inline-flex items-center rounded-full border border-orange-200 bg-orange-50 px-2.5 py-0.5 text-xs font-medium text-orange-800">
        {status}
      </span>
    );
  }

  if (
    normalized === "completed" ||
    normalized === "success" ||
    normalized === "ok"
  ) {
    return (
      <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700">
        {status}
      </span>
    );
  }

  if (
    normalized.includes("reused") ||
    normalized.includes("previously downloaded")
  ) {
    return (
      <span className="inline-flex items-center rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-700">
        {status}
      </span>
    );
  }

  if (normalized === "running" || normalized === "downloaded") {
    return (
      <span className="inline-flex items-center rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
        {status}
      </span>
    );
  }

  if (normalized.includes("skipped")) {
    return (
      <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800">
        {status}
      </span>
    );
  }

  if (
    normalized.includes("fail") ||
    normalized.includes("invalid") ||
    normalized.includes("error")
  ) {
    return (
      <span className="inline-flex items-center rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700">
        {status}
      </span>
    );
  }

  return (
    <span className="inline-flex items-center rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600">
      {status}
    </span>
  );
}
