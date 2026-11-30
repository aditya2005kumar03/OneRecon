import { DemoBanner } from "@/features/demo/Demo";
import { Bot, FileCheck2, LayoutDashboard, ListChecks, LogOut, Moon, ScrollText, Sun, Users } from "lucide-react";
import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router";
import { Button } from "@/components/ui/button";
import { useAuth, useUser } from "@/features/auth/AuthProvider";
import { useTheme } from "@/hooks/useTheme";
import { cn } from "@/lib/cn";
import { Logo } from "./Logo";

interface NavItem { to: string; label: string; icon: ReactNode; end?: boolean; role?: "investigator" | "approver" }

export function AppShell() {
  const user = useUser();
  const { logout } = useAuth();
  const { theme, toggle } = useTheme();
  const isApprover = user.role === "approver";
  const work: NavItem[] = [
    { to: "/", label: "Dashboard", icon: <LayoutDashboard />, end: true },
    { to: "/breaks", label: isApprover ? "Approval queue" : "Investigation queue", icon: <FileCheck2 /> },
    { to: "/copilot", label: "AI copilot", icon: <Bot />, role: "investigator" },
  ];
  const config: NavItem[] = [
    { to: "/rules", label: "Business rules", icon: <ListChecks /> },
    { to: "/audit", label: "Audit trail", icon: <ScrollText /> },
    { to: "/users", label: "Users and roles", icon: <Users /> },
  ];
  const item = (n: NavItem) => (!n.role || n.role === user.role) && (
    <NavLink
      key={n.to} to={n.to} end={n.end}
      className={({ isActive }) => cn(
        "flex items-center gap-2.5 rounded-md px-3 py-2 text-[14px] no-underline [&_svg]:size-4",
        isActive ? "bg-navy-hover font-medium text-navy-fg shadow-[inset_3px_0_0_var(--teal)]" : "text-navy-muted hover:bg-navy-hover hover:text-navy-fg hover:no-underline",
      )}
    >
      {n.icon}{n.label}
    </NavLink>
  );
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">Skip to content</a>
      <aside className="hidden w-60 shrink-0 bg-navy md:block">
        <div className="sticky top-0 flex h-screen flex-col px-3 py-5">
        <div className="px-2"><Logo /></div>
        <nav aria-label="Main" className="mt-8 flex flex-col gap-0.5">{work.map(item)}</nav>
        <div className="mt-7 px-3 text-xs text-navy-muted">Configuration</div>
        <nav aria-label="Configuration" className="mt-2 flex flex-col gap-0.5">{config.map(item)}</nav>
        <p className="mt-auto px-3 text-xs leading-relaxed text-navy-muted">AI assists. Final decisions rest with authorised personnel.</p>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <DemoBanner />
        <header className="sticky top-0 z-30 border-b border-line bg-surface/95 backdrop-blur">
          <div className="flex h-14 items-center justify-between gap-3 px-4 md:px-6">
            <div className="md:hidden"><Logo dark={false} /></div>
            <div className="hidden text-[13px] text-muted md:block">Reconciliation workspace</div>
            <div className="flex items-center gap-1.5 sm:gap-3">
              <Button variant="ghost" size="icon" onClick={toggle} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"} title={theme === "dark" ? "Light theme" : "Dark theme"}>
                {theme === "dark" ? <Sun /> : <Moon />}
              </Button>
              <div className="hidden text-right leading-tight sm:block">
                <div className="whitespace-nowrap text-[13px] font-medium">{user.full_name || user.username}</div>
                <div className="whitespace-nowrap text-xs text-muted">{user.role === "approver" ? "Approver (checker)" : "Investigator (maker)"}</div>
              </div>
              <div className="grid size-8 shrink-0 place-items-center rounded-full bg-navy text-[13px] font-semibold text-navy-fg ring-1 ring-line-strong"
                   title={`${user.full_name || user.username} · ${user.role === "approver" ? "Approver (checker)" : "Investigator (maker)"}`} aria-hidden>
                {(user.username[0] ?? "?").toUpperCase()}
              </div>
              <Button variant="ghost" size="icon" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut /></Button>
            </div>
          </div>
          {/* phones: the sidebar is hidden, so the pages get their own scrollable row under the top bar */}
          <nav aria-label="Mobile" className="flex gap-5 overflow-x-auto pb-2.5 pl-4 pr-12 text-sm scrollbar-none [mask-image:linear-gradient(to_right,black_85%,transparent)] md:hidden">
            {[...work, ...config].filter((n) => !n.role || n.role === user.role).map((n) => (
              <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => cn("whitespace-nowrap py-1 no-underline", isActive ? "font-medium text-fg shadow-[inset_0_-2px_0_var(--teal)]" : "text-muted")}>{n.label}</NavLink>
            ))}
          </nav>
        </header>
        <main id="main" className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 md:px-6 md:py-7">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
