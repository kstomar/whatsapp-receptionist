"use client";
import { useState } from "react";
import { DailyChart, RankedBars } from "@/components/charts";
import { Card, Loaded, Page, Select, Stat } from "@/components/ui";
import { useApi } from "@/lib/api";
import { LANGUAGES, words } from "@/lib/format";

type Ranked = { name: string; count: number }[];
type Data = {
  daily: { day: string; received: number; sent: number; leads: number; appointments: number }[]; active_conversations: number; handoffs: number; handled_by_ai_percent: number | null;
  leads: number; appointments: number; intents: Ranked; languages: Ranked; handoff_reasons: Ranked; appointment_statuses: Ranked; services: Ranked;
};

export default function Analytics() {
  const [days, setDays] = useState(30);
  const { data, error } = useApi<Data>(`/analytics?days=${days}`);
  return (
    <Page title="Analytics" actions={<Select label="Period" hideLabel value={days} onChange={(e) => setDays(Number(e.target.value))} options={[[7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"], [365, "Last year"]]} />}>
      <Loaded data={data} error={error}>{(d) => (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Active conversations" value={d.active_conversations} /><Stat label="Handled without staff" value={d.handled_by_ai_percent === null ? "–" : `${d.handled_by_ai_percent}%`} note={`${d.handoffs} handed to staff`} />
            <Stat label="Leads" value={d.leads} /><Stat label="Appointments made" value={d.appointments} />
          </div>
          <Card title="Messages per day"><DailyChart rows={d.daily} series={[{ key: "received", label: "Received" }, { key: "sent", label: "Sent" }]} /></Card>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card title="New leads per day"><DailyChart rows={d.daily} series={[{ key: "leads", label: "Leads" }]} /></Card>
            <Card title="Appointments made per day"><DailyChart rows={d.daily} series={[{ key: "appointments", label: "Appointments" }]} /></Card>
            <Card title="What customers ask about"><RankedBars rows={d.intents} name={words} /></Card>
            <Card title="Booked services"><RankedBars rows={d.services} /></Card>
            <Card title="Why chats went to staff"><RankedBars rows={d.handoff_reasons} name={words} /></Card>
            <Card title="Languages"><RankedBars rows={d.languages} name={(l) => LANGUAGES[l] ?? l} /></Card>
          </div>
        </div>
      )}</Loaded>
    </Page>
  );
}
