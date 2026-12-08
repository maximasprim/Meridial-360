"use client";

import Link from "next/link";
import { clsx } from "clsx";
import { activeHrSection, visibleHrSections } from "@/lib/hr-nav";

/**
 * Tab strip shared by Employees, Leave, Attendance and Payroll. Rendered once by the admin shell, so the four
 * pages themselves are untouched. Each tab is a real link to the page's existing URL.
 * With only one tab available (a role that can open just one of the four) the strip adds nothing and is omitted.
 */
export function HrTabs({
  pathname,
  permissions,
  isOff,
}: {
  pathname: string;
  permissions: string[] | undefined;
  isOff: (href: string) => boolean;
}) {
  const tabs = visibleHrSections(permissions, isOff);
  if (tabs.length < 2) return null;
  const active = activeHrSection(pathname);
  return (
    <nav aria-label="People" className="mb-4 -mx-1 overflow-x-auto overflow-y-hidden [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden">
      <ul className="flex w-full min-w-max gap-1 border-b border-hairline px-1">
        {tabs.map((t) => {
          const current = active?.href === t.href;
          return (
            <li key={t.href}>
              <Link
                href={t.href}
                aria-current={current ? "page" : undefined}
                className={clsx(
                  "-mb-px block whitespace-nowrap border-b-2 px-4 py-2 text-sm transition-colors",
                  current
                    ? "border-forest font-medium text-forest"
                    : "border-transparent text-muted hover:border-hairline hover:text-ink",
                )}
              >
                {t.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
