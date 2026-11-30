import clsx from "clsx";
import { NavLink, Outlet } from "react-router-dom";
import { USE_MOCKS } from "../api/client";
import { DisclaimerBanner } from "./DisclaimerBanner";
import { ModeToggle } from "./ModeToggle";
import { useViewMode } from "../lib/viewMode";
import { HealthPill } from "./HealthPill";

const NAV = [
  { to: "/", label: "Home", patient: "Home", end: true },
  { to: "/cases", label: "Cases", patient: "My lab results" },
  { to: "/library", label: "Evidence Library", patient: "Sources" },
  { to: "/evaluate", label: "Doctor Panel", patient: "My care plans" },
];

export function Layout() {
  const mode = useViewMode();
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-line bg-paper/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3">
          <NavLink to="/" className="flex items-center gap-2 font-serif text-xl tracking-tight text-ink">
            <span className="inline-block h-4 w-1.5 rounded-sm bg-accent" aria-hidden />
            <span>Consensus<span className="text-accent"> Labs</span></span>
          </NavLink>
          <nav className="flex flex-wrap gap-1 text-sm">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  clsx(
                    "rounded-lg px-3 py-1.5 font-medium transition-colors",
                    isActive ? "bg-mint-pale text-mint-ink ring-1 ring-inset ring-green-200" : "text-body hover:bg-wash hover:text-ink",
                  )
                }
              >
                {mode === "patient" ? n.patient : n.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ModeToggle />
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
      <main className="mx-auto max-w-7xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  );
}
