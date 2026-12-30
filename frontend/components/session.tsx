"use client";
import { BarChart3, BookOpen, Bot, Calendar, CircleDollarSign, FileText, Headset, LayoutDashboard, LogOut, Menu, MessageSquare, Plug, Settings, Smartphone, Target, Users } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { createContext, type ReactNode, useContext, useState } from "react";
import { api, useApi } from "@/lib/api";
import type { Business, User } from "@/lib/types";
import { Notice } from "./ui";

type Session = { user: User; business: Business; reloadBusiness: () => Promise<void> };
const Context = createContext<Session | null>(null);
export function useSession(): Session {
  const session = useContext(Context);
  if (!session) throw new Error("useSession outside the dashboard");
  return session;
}

type Item = [href: string, label: string, icon: typeof Bot, ownerOnly?: boolean];
const NAVIGATION: Item[] = [
  ["/", "Overview", LayoutDashboard], ["/conversations", "Conversations", MessageSquare], ["/takeover", "Human takeover", Headset], ["/customers", "Customers", Users],
  ["/leads", "Leads", Target], ["/appointments", "Appointments", Calendar], ["/analytics", "Analytics", BarChart3], ["/knowledge", "Knowledge base", BookOpen],
  ["/templates", "Templates", FileText], ["/simulator", "Simulator", Smartphone], ["/settings", "Settings", Settings], ["/integrations", "Integrations", Plug, true],
  ["/usage", "Usage and costs", CircleDollarSign, true],
];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const user = useApi<User>("/auth/me");
  const business = useApi<Business>("/business");
  const waiting = useApi<{ waiting_for_staff: number }>("/overview", 20);
  if (!user.data || !business.data)
    return <main className="grid min-h-dvh place-items-center p-6">{user.error || business.error ? <Notice>{user.error || business.error}</Notice> : <p className="text-muted">Loading…</p>}</main>;
  const items = NAVIGATION.filter(([, , , ownerOnly]) => !ownerOnly || user.data?.role === "owner");
  return (
    <Context.Provider value={{ user: user.data, business: business.data, reloadBusiness: business.reload }}>
      <div className="min-h-dvh md:grid md:grid-cols-[15rem_1fr]">
        <aside className="border-b border-line bg-surface md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:border-b-0 md:border-r">
          <div className="flex items-center gap-3 p-4">
            {business.data.has_logo
              // eslint-disable-next-line @next/next/no-img-element -- served by the API behind the session cookie
              ? <img src="/api/business/logo" alt="" className="size-8 rounded object-cover" />
              : <span className="grid size-8 place-items-center rounded bg-accent text-accent-ink"><Bot size={18} /></span>}
            <span className="min-w-0 flex-1 truncate font-semibold">{business.data.name}</span>
            <button type="button" className="p-2 md:hidden" aria-expanded={open} aria-label="Menu" onClick={() => setOpen(!open)}><Menu size={20} /></button>
          </div>
          <nav className={`${open ? "block" : "hidden"} flex-1 overflow-y-auto px-2 pb-4 md:block`} aria-label="Main">
            {items.map(([href, label, Icon]) => {
              const active = href === "/" ? path === "/" : path.startsWith(href);
              return (
                <Link key={href} href={href} onClick={() => setOpen(false)} aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-3 rounded-md px-3 py-2 ${active ? "bg-accent-soft font-medium text-accent" : "hover:bg-sunken"}`}>
                  <Icon size={17} aria-hidden />{label}
                  {href === "/takeover" && !!waiting.data?.waiting_for_staff && <span className="ml-auto rounded bg-warn-soft px-1.5 text-xs font-semibold text-warn">{waiting.data.waiting_for_staff}</span>}
                </Link>
              );
            })}
          </nav>
          <div className={`${open ? "flex" : "hidden"} items-center gap-2 border-t border-line p-3 md:flex`}>
            <div className="min-w-0 flex-1"><div className="truncate font-medium">{user.data.name}</div><div className="truncate text-xs text-muted">{user.data.email}</div></div>
            <button type="button" aria-label="Sign out" className="rounded p-2 hover:bg-sunken" onClick={async () => { await api("/auth/logout", "POST"); window.location.href = "/login"; }}><LogOut size={17} /></button>
          </div>
        </aside>
        <main className="min-w-0">
          {!business.data.ai_enabled && <div className="p-4 pb-0"><Notice tone="warn">The AI receptionist is switched off. Customers get no automatic replies until you switch it on in Settings.</Notice></div>}
          {children}
        </main>
      </div>
    </Context.Provider>
  );
}
