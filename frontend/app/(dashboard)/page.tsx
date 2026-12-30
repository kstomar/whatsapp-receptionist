"use client";
import { CheckCircle2, Circle } from "lucide-react";
import Link from "next/link";
import { useSession } from "@/components/session";
import { Card, Empty, Loaded, Page, Stat } from "@/components/ui";
import { useApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Appointment } from "@/lib/types";

type Overview = {
  waiting_for_staff: number; messages_today: number; new_leads_today: number; appointments_today: number; failed_messages_today: number;
  upcoming: Appointment[]; setup: Record<"business" | "services" | "knowledge" | "llm" | "whatsapp", boolean>;
};
const STEPS: [keyof Overview["setup"], string, string][] = [
  ["business", "Add your business name and address", "/settings"], ["services", "Add services and approve prices", "/settings?tab=services"],
  ["knowledge", "Add FAQs or documents", "/knowledge"], ["llm", "Connect a language model", "/integrations"], ["whatsapp", "Connect WhatsApp", "/integrations"],
];

export default function OverviewPage() {
  const { business, user } = useSession();
  const { data, error } = useApi<Overview>("/overview", 15);
  return (
    <Page title="Overview" about="What is happening today and what needs a person.">
      <Loaded data={data} error={error}>{(o) => (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Link href="/takeover"><Stat label="Waiting for staff" value={o.waiting_for_staff} /></Link>
            <Stat label="Messages today" value={o.messages_today} />
            <Link href="/leads"><Stat label="New leads today" value={o.new_leads_today} /></Link>
            <Link href="/appointments"><Stat label="Appointments today" value={o.appointments_today} /></Link>
            <Stat label="Failed to send today" value={o.failed_messages_today} />
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="Next appointments">
              {o.upcoming.length ? (
                <ul className="divide-y divide-line">{o.upcoming.map((a) => (
                  <li key={a.id} className="flex justify-between gap-4 py-2.5">
                    <Link href={`/customers/${a.customer_id}`} className="min-w-0 hover:underline"><span className="block truncate font-medium">{a.customer.label}</span><span className="text-muted">{a.service}</span></Link>
                    <span className="whitespace-nowrap">{dateTime(a.starts_at, business.timezone)}</span>
                  </li>))}
                </ul>
              ) : <Empty>No upcoming appointments.</Empty>}
            </Card>
            {user.role === "owner" && !Object.values(o.setup).every(Boolean) && (
              <Card title="Finish setting up">
                <ul className="space-y-1">{STEPS.map(([key, label, href]) => (
                  <li key={key}><Link href={href} className="flex items-center gap-3 rounded-md px-2 py-2 hover:bg-sunken">
                    {o.setup[key] ? <CheckCircle2 size={18} className="text-accent" aria-label="Done" /> : <Circle size={18} className="text-muted" aria-label="To do" />}
                    <span className={o.setup[key] ? "text-muted line-through" : ""}>{label}</span></Link></li>))}
                </ul>
                <p className="mt-3 text-muted">You can try everything in the <Link href="/simulator" className="text-accent underline">simulator</Link> before connecting anything.</p>
              </Card>
            )}
          </div>
        </div>
      )}</Loaded>
    </Page>
  );
}
