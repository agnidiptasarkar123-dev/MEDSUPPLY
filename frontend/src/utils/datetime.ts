export const DEFAULT_DISPLAY_TIMEZONE = "Asia/Kolkata";

export function parseUtcIsoDate(raw: string | Date): Date {
  if (raw instanceof Date) return raw;
  const trimmed = raw.trim();
  // Pure YYYY-MM-DD date anchors cleanly at UTC noon to prevent local TZ date-shift
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    return new Date(`${trimmed}T12:00:00Z`);
  }
  const hasOffset = /(?:Z|[+-]\d{2}:\d{2})$/i.test(trimmed);
  return new Date(hasOffset ? trimmed : `${trimmed}Z`);
}

export function formatDisplayDateTime(
  raw: string | Date | null | undefined,
  timeZone: string = DEFAULT_DISPLAY_TIMEZONE,
): string {
  if (!raw) return "Unavailable";
  const dt = parseUtcIsoDate(raw);
  if (Number.isNaN(dt.getTime())) return String(raw);
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(dt);
}

export function formatDisplayDate(
  raw: string | Date | null | undefined,
  timeZone: string = DEFAULT_DISPLAY_TIMEZONE,
): string {
  if (!raw) return "Unavailable";
  const dt = parseUtcIsoDate(raw);
  if (Number.isNaN(dt.getTime())) return String(raw);
  return new Intl.DateTimeFormat("en-IN", {
    timeZone,
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(dt);
}

export function formatRelativeAge(
  lastRefreshMs: number | null,
  nowMs: number = Date.now(),
): string {
  if (lastRefreshMs === null) return "Pending sync";
  const diffSec = Math.max(0, Math.floor((nowMs - lastRefreshMs) / 1000));
  if (diffSec < 5) return "Just now";
  if (diffSec < 60) return `${diffSec}s ago`;
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m ago`;
  return `${Math.floor(mins / 60)}h ago`;
}

export function formatRemainingMinutes(
  expiresAtIso: string | null | undefined,
  nowMs: number = Date.now(),
): string {
  if (!expiresAtIso) return "N/A";
  const targetMs = parseUtcIsoDate(expiresAtIso).getTime();
  if (Number.isNaN(targetMs)) return "N/A";
  const mins = Math.max(0, Math.ceil((targetMs - nowMs) / 60_000));
  return mins === 0 ? "Expired" : `${mins} min remaining`;
}
