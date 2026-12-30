"use client";
import { Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useSession } from "@/components/session";
import { Badge, Button, Card, Dialog, Input, Loaded, Notice, Page, Select, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { words } from "@/lib/format";
import type { Template } from "@/lib/types";

const blank = { name: "appointment_reminder", language: "en", category: "UTILITY", body: "Hello {{1}}, this is a reminder of your {{2}} appointment on {{3}} at {{4}}. Reply here if you need to change it.", example: ["Asha", "Haircut", "Mon 5 Jan, 5:00 PM", "Glow Studio"] };

export default function Templates() {
  const { user, business } = useSession();
  const { data, error, reload } = useApi<Template[]>("/templates");
  const [editing, setEditing] = useState<Partial<Template> | null>(null);
  const action = useAction();
  const act = (path: string, method = "POST") => action.run(async () => { await api(`/templates${path}`, method); await reload(); });
  const owner = user.role === "owner";
  return (
    <Page title="WhatsApp templates" about="Outside 24 hours from a customer's last message, WhatsApp only delivers templates that Meta has approved."
      actions={owner && <><Button disabled={action.busy} onClick={() => act("/sync")}><RefreshCw size={16} />Sync with Meta</Button><Button tone="primary" onClick={() => setEditing(blank)}><Plus size={16} />New template</Button></>}>
      <div className="space-y-4">
        <Notice>{action.error}</Notice>
        {data && !data.some((t) => t.name === business.reminder_template && t.status === "APPROVED") && <Notice tone="warn">Reminders use the template “{business.reminder_template}”, which is not approved yet. Until then, reminders only reach customers who wrote in the last 24 hours.</Notice>}
        <Loaded data={data} error={error} empty="No templates yet.">{(items) => <div className="grid gap-4 lg:grid-cols-2">{items.map((t) => (
          <Card key={t.id} title={t.name} actions={<Badge tone={t.status === "APPROVED" ? "good" : t.status === "REJECTED" ? "bad" : t.status === "DRAFT" ? "plain" : "warn"}>{words(t.status.toLowerCase())}</Badge>}>
            <p className="text-xs text-muted">{t.language} · {words(t.category.toLowerCase())}</p><p className="my-3 whitespace-pre-wrap rounded-md bg-sunken p-3">{t.body}</p>
            {t.error && <Notice>{t.error}</Notice>}
            {owner && <div className="mt-3 flex gap-2">{["DRAFT", "REJECTED"].includes(t.status) && <><Button tone="primary" disabled={action.busy} onClick={() => act(`/${t.id}/submit`)}>Submit to Meta</Button><Button onClick={() => setEditing(t)}>Edit</Button></>}<Button tone="danger" disabled={action.busy} onClick={() => act(`/${t.id}`, "DELETE")}>Remove from list</Button></div>}
          </Card>))}</div>}</Loaded>
      </div>
      {editing && <Editor template={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </Page>
  );
}

function Editor({ template, onClose, onSaved }: { template: Partial<Template>; onClose: () => void; onSaved: () => Promise<void> }) {
  const [form, setForm] = useState({ name: template.name ?? "", language: template.language ?? "en", category: template.category ?? "UTILITY", body: template.body ?? "", example: template.example ?? [] });
  const { busy, error, run } = useAction();
  const count = new Set(form.body.match(/\{\{\d+\}\}/g)).size;
  const example = Array.from({ length: count }, (_, i) => form.example[i] ?? "");
  return (
    <Dialog title={template.id ? "Edit template" : "New template"} onClose={onClose}>
      <form className="space-y-4" onSubmit={async (e) => { e.preventDefault(); if (await run(async () => { await api(`/templates${template.id ? `/${template.id}` : ""}`, template.id ? "PUT" : "POST", { ...form, example }); await onSaved(); })) onClose(); }}>
        <Input label="Name" hint="Lowercase letters, numbers and underscores" required pattern="[a-z0-9_]+" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <div className="grid grid-cols-2 gap-4"><Select label="Language" value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })} options={[["en", "English"], ["en_US", "English (US)"], ["en_GB", "English (UK)"], ["hi", "Hindi"]]} />
          <Select label="Category" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} options={[["UTILITY", "Utility"], ["MARKETING", "Marketing"]]} /></div>
        <TextArea label="Message" rows={5} required maxLength={1024} hint="Reminder templates receive: {{1}} customer, {{2}} service, {{3}} date and time, {{4}} business." value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} />
        {example.map((value, i) => <Input key={i} label={`Example for {{${i + 1}}}`} required value={value} onChange={(e) => setForm({ ...form, example: Object.assign([...example], { [i]: e.target.value }) })} />)}
        <Notice>{error}</Notice><Button type="submit" tone="primary" disabled={busy}>Save draft</Button>
      </form>
    </Dialog>
  );
}
