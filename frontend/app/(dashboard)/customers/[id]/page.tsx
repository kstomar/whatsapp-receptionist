"use client";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { useSession } from "@/components/session";
import { Badge, Button, Card, Dialog, Empty, Input, Loaded, Notice, Page, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { dateTime, words } from "@/lib/format";
import type { Appointment, Customer, Lead } from "@/lib/types";

type Detail = Customer & { conversation_id: number | null; summary: string; leads: Lead[]; appointments: Appointment[] };

export default function CustomerPage() {
  const { id } = useParams<{ id: string }>();
  const { data, error, reload } = useApi<Detail>(`/customers/${id}`);
  return <Loaded data={data} error={error}>{(c) => <View key={c.id} customer={c} reload={reload} />}</Loaded>;
}

function View({ customer: c, reload }: { customer: Detail; reload: () => Promise<void> }) {
  const { business, user } = useSession();
  const router = useRouter();
  const [form, setForm] = useState({ name: c.name, email: c.email, notes: c.notes });
  const [source, setSource] = useState("");
  const [erasing, setErasing] = useState(false);
  const [saved, setSaved] = useState(false);
  const save = useAction();
  const consent = useAction();
  const erase = useAction();
  const record = async (opted_in: boolean) => {
    if (await consent.run(async () => { await api(`/customers/${c.id}/consent`, "POST", { opted_in, source }); await reload(); })) setSource("");
  };
  return (
    <Page title={c.label} about={c.phone ? `+${c.phone}` : "Number hidden by WhatsApp"}
      actions={c.conversation_id && <Link href={`/conversations?id=${c.conversation_id}`} className="inline-flex min-h-9 items-center rounded-md bg-accent px-3 font-medium text-accent-ink">Open conversation</Link>}>
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Details">
          <form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); setSaved(await save.run(async () => { await api(`/customers/${c.id}`, "PATCH", form); await reload(); })); }}>
            <Input label="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <Input label="Email" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            <TextArea label="Notes" hint="Only staff see these." value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            <Notice>{save.error}</Notice>{saved && !save.error && <Notice tone="good">Saved</Notice>}
            <Button type="submit" tone="primary" disabled={save.busy}>Save</Button>
          </form>
        </Card>
        <Card title="Consent for reminders and updates">
          <p>{c.opt_in_status === "opted_in" && <>Agreed on {c.opt_in_at && dateTime(c.opt_in_at, business.timezone)}. Source: {words(c.opt_in_source)}.</>}
            {c.opt_in_status === "opted_out" && <>Opted out on {c.opted_out_at && dateTime(c.opted_out_at, business.timezone)}. Reminders and templates are blocked.</>}
            {c.opt_in_status === "unknown" && "Not asked yet. The AI asks after a booking."}</p>
          <div className="mt-4 space-y-3">
            <Input label="How did the customer tell you?" placeholder="For example: signed form at reception" value={source} onChange={(e) => setSource(e.target.value)} />
            <Notice>{consent.error}</Notice>
            <div className="flex gap-2"><Button disabled={source.trim().length < 3 || consent.busy} onClick={() => record(true)}>Record agreement</Button><Button disabled={source.trim().length < 3 || consent.busy} onClick={() => record(false)}>Record opt-out</Button></div>
          </div>
        </Card>
        <Card title="Enquiry summary"><p className="whitespace-pre-line">{c.summary || "No summary yet."}</p></Card>
        <Card title="Leads">{c.leads.length ? <ul className="space-y-3">{c.leads.map((l) => <li key={l.id}><Badge>{words(l.status)}</Badge> <span className="font-medium">{l.service}</span><p className="whitespace-pre-line text-muted">{l.requirement}</p></li>)}</ul> : <Empty>No leads.</Empty>}</Card>
        <Card title="Appointments">{c.appointments.length ? <ul className="divide-y divide-line">{c.appointments.map((a) => <li key={a.id} className="flex justify-between gap-3 py-2"><span>{a.service} · {dateTime(a.starts_at, business.timezone)}</span><Badge>{words(a.status)}</Badge></li>)}</ul> : <Empty>No appointments.</Empty>}</Card>
        {user.role === "owner" && <Card title="Erase customer data"><p className="mb-4">Permanently deletes messages, files, leads and appointments. Use this when a customer asks for their data to be removed.</p><Button tone="danger" onClick={() => setErasing(true)}>Erase customer</Button></Card>}
      </div>
      {erasing && <Dialog title={`Erase ${c.label}?`} onClose={() => setErasing(false)}>
        <p className="mb-4">All data about this customer is deleted, and booked appointments are removed. This cannot be undone.</p><Notice>{erase.error}</Notice>
        <div className="mt-4 flex gap-2"><Button tone="danger" disabled={erase.busy} onClick={async () => { if (await erase.run(() => api(`/customers/${c.id}`, "DELETE"))) router.push("/customers"); }}>Erase customer</Button><Button onClick={() => setErasing(false)}>Keep</Button></div>
      </Dialog>}
    </Page>
  );
}
