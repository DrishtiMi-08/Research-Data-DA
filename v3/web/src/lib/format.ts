export function humanBytes(n: number | null | undefined): string {
  if (n == null) return "unknown size";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = n;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i++;
  }
  return `${value.toFixed(value >= 10 || i === 0 ? 0 : 1)} ${units[i]}`;
}

export function authorList(authors: string[], max = 3): string {
  if (!authors.length) return "";
  return authors.slice(0, max).join(", ") + (authors.length > max ? " et al." : "");
}

export function percent(x: number | null | undefined): string {
  return x == null ? "" : `${Math.round(x * 100)}%`;
}

export const JOB_PHASE: Record<string, string> = {
  queued: "Queued",
  discovering: "Searching for papers",
  processing: "Reading papers",
  completed: "Done",
  failed: "Failed",
};
