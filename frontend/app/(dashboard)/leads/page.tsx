"use client";
import { Download } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/components/session";
import { Button, Card, Dialog, Input, Loaded, Notice, Page, Select, Table, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { dateTime, words } from "@/lib/format";
import type { Lead } from "@/lib/types";

const STATUSES = ["new", "contacted", "qualified", "won", "lost"] as const;

export default function Leads() {
  const { business } = useSession();
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<Lead | null>(null);
  const { data, error, reload } = useApi<Lead[]>(`/leads${status ? `?status=${status}` : ""}`, 15);
  const change = useAction();
  return (
    <Page title="Leads" about="Enquiries the AI captured, one open lead per customer." actions={<a href="/api/leads.csv" className="inline-flex min-h-9 items-center gap-2 rounded-md border border-line bg-surface px-3 font-medium hover:bg-sunken"><Download size={16} />Export CSV</a>}>
      <Card>
        <div className="mb-4 w-48"><Select label="Status" value={status} onChange={(e) => setStatus(e.target.value)} options={[["", "All"], ...STATUSES.map((s): [string, string] => [s, words(s)])]} /></div>
        <Notice>{change.error}</Notice>
        <Loaded data={data} error={error} empty="No leads here yet.">{(leads) => (
          <Table head={["Customer", "Service", "Requirement", "Preferred time", "Updated", "Status", ""]}>{leads.map((l) => (
            <tr key={l.id}>
              <td><Link href={`/customers/${l.customer.id}`} className="font-medium text-accent hover:underline">{l.customer.label}</Link><div className="text-xs text-muted">{l.customer.phone && `+${l.customer.phone}`}</div></td>
              <td>{l.service ?? "–"}</td><td className="max-w-xs whitespace-pre-line">{l.requirement || "–"}{l.crm_error && <div className="text-xs text-danger">CRM: {l.crm_error}</div>}</td><td>{l.preferred_time || "–"}</td>
              <td className="whitespace-nowrap">{dateTime(l.updated_at, business.timezone)}</td>
              <td className="min-w-32"><Select label="Lead status" hideLabel value={l.status} options={STATUSES.map((s) => [s, words(s)])} onChange={(e) => change.run(async () => { await api(`/leads/${l.id}`, "PATCH", { status: e.target.value }); await reload(); })} /></td>
              <td><Button tone="quiet" onClick={() => setEditing(l)}>Edit</Button></td>
            </tr>))}
          </Table>
        )}</Loaded>
      </Card>
      {editing && <Edit lead={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </Page>
  );
}

function Edit({ lead, onClose, onSaved }: { lead: Lead; onClose: () => void; onSaved: () => Promise<void> }) {
  const [form, setForm] = useState({ requirement: lead.requirement, preferred_time: lead.preferred_time, budget: lead.budget, notes: lead.notes });
  const { busy, error, run } = useAction();
  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });
  return (
    <Dialog title={lead.customer.label} onClose={onClose}>
      <form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); if (await run(async () => { await api(`/leads/${lead.id}`, "PATCH", form); await onSaved(); })) onClose(); }}>
        <TextArea label="Requirement" value={form.requirement} onChange={set("requirement")} /><Input label="Preferred time" value={form.preferred_time} onChange={set("preferred_time")} />
        <Input label="Budget" value={form.budget} onChange={set("budget")} /><TextArea label="Notes" value={form.notes} onChange={set("notes")} />
        <Notice>{error}</Notice><Button type="submit" tone="primary" disabled={busy}>Save</Button>
      </form>
    </Dialog>
  );
}
