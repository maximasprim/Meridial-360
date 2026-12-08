/**
 * The People area: Employees, Leave, Attendance and Payroll share one sidebar entry ("Employees") and a tab
 * strip across the top of each page. The four pages keep their own URLs, permissions and platform-admin menu
 * keys, so deep links, bookmarks, notifications, per-role access and "hide this menu for an organization" all
 * behave exactly as before - only the sidebar grouping and the tab strip are new.
 */
import { canAccessPath } from "@/lib/permissions";

export interface HrSection {
  href: string;
  label: string;
}

/** Tab order. The first entry is the area's home. */
export const HR_SECTIONS: HrSection[] = [
  { href: "/admin/employees", label: "Employees" },
  { href: "/admin/leave", label: "Leave" },
  { href: "/admin/attendance", label: "Attendance" },
  { href: "/admin/payroll", label: "Payroll" },
];

const onPath = (pathname: string, href: string) => pathname === href || pathname.startsWith(href + "/");

/** True for any page inside the People area (including /admin/employees/[id] and /admin/payroll/[id]). */
export function isHrPath(pathname: string): boolean {
  return HR_SECTIONS.some((s) => onPath(pathname, s.href));
}

/** The tab that owns `pathname`, or null outside the People area. */
export function activeHrSection(pathname: string): HrSection | null {
  return HR_SECTIONS.find((s) => onPath(pathname, s.href)) ?? null;
}

/**
 * The tabs this user may see: role permission AND not switched off for the organization (`isOff`, which the
 * shell builds from the platform-admin catalog). Order is preserved.
 */
export function visibleHrSections(
  permissions: string[] | undefined,
  isOff: (href: string) => boolean = () => false,
): HrSection[] {
  return HR_SECTIONS.filter((s) => canAccessPath(permissions, s.href) && !isOff(s.href));
}

/**
 * Where the single sidebar entry points: Employees when the user has it, otherwise the first People page they
 * can open (e.g. a payroll clerk with no Employees access lands on Payroll). null = hide the entry.
 */
export function hrNavTarget(
  permissions: string[] | undefined,
  isOff: (href: string) => boolean = () => false,
): string | null {
  const first = visibleHrSections(permissions, isOff)[0];
  return first ? first.href : null;
}
