"use client";
import Link from "next/link";
import { useState } from "react";
import { DailyChart } from "@/components/charts";
import { Card, Empty, Loaded, Page, Select, Stat, Table } from "@/components/ui";
import { useApi } from "@/lib/api";
import { dollars, words } from "@/lib/format";

type Totals = { requests: number; input_tokens: number; output_tokens: number; cost_usd: number; failures: number };
type Data = { total: Totals; models: (Totals & { provider: string; model: string; purpose: string; latency_ms: number })[]; daily: { day: string; cost_usd: number }[]; whatsapp_messages: { type: string; count: number }[] };
const number = (value: number) => value.toLocaleString("en-IN");

export default function Usage() {
  const [days, setDays] = useState(30);
  const { data, error } = useApi<Data>(`/usage?days=${days}`);
  return (
    <Page title="Usage and costs" about="Estimates from token counts and the prices set in Integrations. Your provider's invoice is final, and Meta's message charges are billed separately."
      actions={<Select label="Period" hideLabel value={days} onChange={(e) => setDays(Number(e.target.value))} options={[[7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"]]} />}>
      <Loaded data={data} error={error}>{(d) => (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4"><Stat label="Estimated AI cost" value={dollars(d.total.cost_usd)} /><Stat label="AI requests" value={number(d.total.requests)} note={d.total.failures ? `${d.total.failures} failed` : undefined} />
            <Stat label="Tokens read" value={number(d.total.input_tokens)} /><Stat label="Tokens written" value={number(d.total.output_tokens)} /></div>
          <Card title="AI cost per day (USD)"><DailyChart rows={d.daily} series={[{ key: "cost_usd", label: "Cost" }]} format={dollars} /></Card>
          <Card title="By model and task" actions={<Link href="/integrations" className="text-accent underline">Edit prices</Link>}>{d.models.length ? (
            <Table head={["Model", "Task", "Requests", "Tokens read", "Tokens written", "Average time", "Cost"]}>{d.models.map((m) => (
              <tr key={`${m.provider}${m.model}${m.purpose}`} className="tabular-nums"><td>{m.model}<div className="text-xs text-muted">{words(m.provider)}</div></td><td>{words(m.purpose)}</td><td>{number(m.requests)}</td><td>{number(m.input_tokens)}</td><td>{number(m.output_tokens)}</td><td>{m.latency_ms} ms</td><td>{dollars(m.cost_usd)}</td></tr>))}
            </Table>) : <Empty>No AI requests in this period.</Empty>}</Card>
          <Card title="WhatsApp messages sent">{d.whatsapp_messages.length ? <Table head={["Type", "Messages"]}>{d.whatsapp_messages.map((m) => <tr key={m.type}><td>{words(m.type)}</td><td>{number(m.count)}</td></tr>)}</Table> : <Empty>None in this period.</Empty>}</Card>
        </div>
      )}</Loaded>
    </Page>
  );
}
