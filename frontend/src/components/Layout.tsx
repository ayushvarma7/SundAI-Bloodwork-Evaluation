import clsx from "clsx";
import { NavLink, Outlet } from "react-router-dom";
import { USE_MOCKS } from "../api/client";
import { DisclaimerBanner } from "./DisclaimerBanner";
import { HealthPill } from "./HealthPill";

const NAV = [
  { to: "/", label: "Home", end: true },
  { to: "/cases", label: "Cases" },
  { to: "/library", label: "Evidence Library" },
  { to: "/evaluate", label: "Doctor Panel" },
];

export function Layout() {
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <NavLink to="/" className="text-base font-bold tracking-tight text-slate-900">
            Bloodwork → Action
          </NavLink>
          <nav className="flex flex-wrap gap-1 text-sm">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  clsx(
                    "rounded-md px-2.5 py-1.5 font-medium",
                    isActive ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
                  )
                }
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {USE_MOCKS && (
              <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-bold tracking-wider text-slate-600">
                MOCK DATA
              </span>
            )}
            <HealthPill />
          </div>
        </div>
        <DisclaimerBanner />
      </header>
      <main className="mx-auto max-w-7xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  );
}
