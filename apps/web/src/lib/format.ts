// One place that decides how dates are written on screen: day/month/year (27/10/2026).
// Display only. Dates sent to or received from the API stay ISO (2026-10-27), and <input type="date"> values stay ISO too.

const pad = (n: number) => String(n).padStart(2, "0");
const DATE_ONLY = /^(\d{4})-(\d{2})-(\d{2})$/;

type DateInput = string | number | Date | null | undefined;

/** 27/10/2026. A plain calendar date ("2026-10-27") is rewritten as text, so it can never slip a day with the time zone. */
export function formatDate(value: DateInput, empty = "-"): string {
  if (value === null || value === undefined || value === "") return empty;
  if (typeof value === "string") {
    const m = DATE_ONLY.exec(value.trim());
    if (m) return `${m[3]}/${m[2]}/${m[1]}`;
  }
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}`;
}

/** 27/10/2026, 3:00:00 AM - the date as above, then the time the way this browser writes it ("short" = 24-hour HH:mm). */
export function formatDateTime(value: DateInput, opts: { time?: "full" | "short"; empty?: string } = {}): string {
  const empty = opts.empty ?? "-";
  if (value === null || value === undefined || value === "") return empty;
  if (typeof value === "string" && DATE_ONLY.test(value.trim())) return formatDate(value, empty);   // no time to show
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return String(value);
  const time = opts.time === "short"
    ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
    : d.toLocaleTimeString();
  return `${formatDate(d)}, ${time}`;
}
