"use client";
import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { useSession } from "@/components/session";
import { Badge, Button, Card, Check, Dialog, Input, Loaded, Notice, Page, Select, Table, Tabs, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { dayOnly, fromLocalInput, LANGUAGES, toLocalInput, WEEKDAYS, words } from "@/lib/format";
import type { Business, Hours, Language, Service, Staff, User } from "@/lib/types";

const TABS: [string, string][] = [["business", "Business"], ["services", "Services and prices"], ["hours", "Hours and holidays"], ["staff", "Staff"], ["booking", "Booking rules"], ["assistant", "AI assistant"], ["account", "Logins"]];

export default function SettingsPage() {
  const { user } = useSession();
  const [tab, setTab] = useState("business");
  useEffect(() => {
    const wanted = new URLSearchParams(window.location.search).get("tab");
    if (TABS.some(([key]) => key === wanted)) setTab(wanted as string);
  }, []);
  const change = (key: string) => { setTab(key); window.history.replaceState(null, "", `?tab=${key}`); };
  const owner = user.role === "owner";
  return (
    <Page title="Settings">
      <Tabs tabs={TABS} active={tab} onChange={change} />
      {!owner && tab !== "account" && <div className="mb-4"><Notice tone="warn">Only the owner can change these settings.</Notice></div>}
      <fieldset disabled={!owner && tab !== "account"} className="min-w-0">
        {tab === "business" && <BusinessForm />}{tab === "services" && <Services />}{tab === "hours" && <><WeekHours /><Holidays /></>}{tab === "staff" && <StaffList />}
        {tab === "booking" && <BookingRules />}{tab === "assistant" && <Assistant />}{tab === "account" && <Account />}
      </fieldset>
    </Page>
  );
}

function useBusinessForm<K extends keyof Business>(keys: readonly K[]) {
  const { business, reloadBusiness } = useSession();
  const [form, setForm] = useState(() => Object.fromEntries(keys.map((k) => [k, business[k]])) as Pick<Business, K>);
  const [saved, setSaved] = useState(false);
  const action = useAction();
  const set = <F extends K>(key: F, value: Business[F]) => { setForm((old) => ({ ...old, [key]: value })); setSaved(false); };
  const save = async () => setSaved(await action.run(async () => { await api("/business", "PATCH", form); await reloadBusiness(); }));
  return { form, set, save, footer: <SaveBar busy={action.busy} error={action.error} saved={saved} /> };
}
const SaveBar = ({ busy, error, saved }: { busy: boolean; error: string; saved: boolean }) => (
  <div className="space-y-3"><Notice>{error}</Notice><div className="flex items-center gap-3"><Button type="submit" tone="primary" disabled={busy}>Save changes</Button>{saved && !error && <span role="status" className="text-accent">Saved</span>}</div></div>
);
const submit = (work: () => unknown) => (event: FormEvent) => { event.preventDefault(); void work(); };

function BusinessForm() {
  const { reloadBusiness } = useSession();
  const { form, set, save, footer } = useBusinessForm(["name", "description", "business_type", "address", "latitude", "longitude", "maps_url", "phone", "email", "website", "timezone", "currency"] as const);
  const logo = useAction();
  const number = (value: string) => (value === "" ? null : Number(value));
  return (
    <form onSubmit={submit(save)} className="space-y-6">
      <Card title="About"><div className="grid gap-4 sm:grid-cols-2">
        <Input label="Business name" required value={form.name} onChange={(e) => set("name", e.target.value)} />
        <Select label="Type" hint="Medical adds safety rules: no diagnosis or treatment advice, and emergencies are directed to emergency services." value={form.business_type} onChange={(e) => set("business_type", e.target.value as Business["business_type"])} options={[["general", "General"], ["medical", "Medical"]]} />
        <div className="sm:col-span-2"><TextArea label="Description" value={form.description} onChange={(e) => set("description", e.target.value)} /></div>
        <div><label className="font-medium" htmlFor="logo">Logo</label><input id="logo" type="file" accept="image/png,image/jpeg,image/webp" className="mt-1 block text-muted file:mr-3 file:rounded-md file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-ink"
          onChange={(e) => { const file = e.target.files?.[0]; if (file) void logo.run(async () => { const body = new FormData(); body.append("file", file); await api("/business/logo", "PUT", body); await reloadBusiness(); }); }} /><Notice>{logo.error}</Notice></div>
      </div></Card>
      <Card title="Contact and location"><div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2"><TextArea label="Address" rows={2} value={form.address} onChange={(e) => set("address", e.target.value)} /></div>
        <Input label="Latitude" type="number" step="any" min={-90} max={90} hint="With longitude, customers also get a map pin." value={form.latitude ?? ""} onChange={(e) => set("latitude", number(e.target.value))} /><Input label="Longitude" type="number" step="any" min={-180} max={180} value={form.longitude ?? ""} onChange={(e) => set("longitude", number(e.target.value))} />
        <Input label="Map link" type="url" value={form.maps_url} onChange={(e) => set("maps_url", e.target.value)} /><Input label="Phone" value={form.phone} onChange={(e) => set("phone", e.target.value)} />
        <Input label="Email" type="email" value={form.email} onChange={(e) => set("email", e.target.value)} /><Input label="Website" type="url" value={form.website} onChange={(e) => set("website", e.target.value)} />
        <Select label="Time zone" value={form.timezone} onChange={(e) => set("timezone", e.target.value)} options={[...new Set([form.timezone, ...Intl.supportedValuesOf("timeZone")])].map((z) => [z, z.replaceAll("_", " ")])} />
        <Input label="Currency" hint="Three letters, such as INR" required pattern="[A-Z]{3}" value={form.currency} onChange={(e) => set("currency", e.target.value.toUpperCase())} />
      </div></Card>
      {footer}
    </form>
  );
}

function BookingRules() {
  const { form, set, save, footer } = useBusinessForm(["default_duration_minutes", "slot_step_minutes", "buffer_minutes", "min_notice_minutes", "max_advance_days", "reminder_hours", "reminder_template"] as const);
  const [hours, setHours] = useState(form.reminder_hours.join(", "));
  const minutes = (key: "default_duration_minutes" | "slot_step_minutes" | "buffer_minutes" | "min_notice_minutes" | "max_advance_days", label: string, hint: string, min: number, max: number) =>
    <Input label={label} hint={hint} type="number" required min={min} max={max} value={form[key]} onChange={(e) => set(key, Number(e.target.value))} />;
  return (
    <form onSubmit={submit(save)} className="space-y-6">
      <Card title="Appointments"><div className="grid gap-4 sm:grid-cols-2">
        {minutes("default_duration_minutes", "Standard duration (minutes)", "Used when a service has no duration of its own.", 5, 720)}{minutes("slot_step_minutes", "Offer a start time every (minutes)", "30 offers 10:00, 10:30, 11:00…", 5, 720)}
        {minutes("buffer_minutes", "Gap after each appointment (minutes)", "Time to prepare for the next customer.", 0, 240)}{minutes("min_notice_minutes", "Minimum notice (minutes)", "How soon before a time it can still be booked.", 0, 43200)}
        {minutes("max_advance_days", "Book up to (days ahead)", "Customers cannot book later than this.", 1, 365)}
      </div></Card>
      <Card title="Reminders"><div className="grid gap-4 sm:grid-cols-2">
        <Input label="Hours before the appointment" hint="Separate with commas. Leave empty for no reminders. Only customers who agreed get them." pattern="\s*(\d+\s*(,\s*\d+\s*)*)?" value={hours} onChange={(e) => { setHours(e.target.value); set("reminder_hours", e.target.value.split(",").map(Number).filter((n) => n > 0)); }} />
        <Input label="Template name" hint="Used when the customer has not written in 24 hours." value={form.reminder_template} onChange={(e) => set("reminder_template", e.target.value)} />
      </div></Card>
      {footer}
    </form>
  );
}

function Assistant() {
  const { form, set, save, footer } = useBusinessForm(["ai_enabled", "tone", "greeting", "languages", "default_language", "escalation_keywords", "escalate_on_complaint", "max_failed_answers", "hourly_message_limit", "emergency_number", "business_type"] as const);
  const [keywords, setKeywords] = useState(form.escalation_keywords.join("\n"));
  const toggle = (language: Language) => set("languages", form.languages.includes(language) ? form.languages.filter((l) => l !== language) : [...form.languages, language]);
  return (
    <form onSubmit={submit(save)} className="space-y-6">
      <Card title="Replies"><div className="space-y-4">
        <Check label="Answer customers automatically" hint="Off: messages still arrive, and staff answer them all." checked={form.ai_enabled} onChange={(e) => set("ai_enabled", e.target.checked)} />
        <Input label="Conversation tone" placeholder="Warm, polite and concise" value={form.tone} onChange={(e) => set("tone", e.target.value)} />
        <TextArea label="Greeting" hint="Used in the default language. Leave empty for the standard greeting." value={form.greeting} onChange={(e) => set("greeting", e.target.value)} />
        <fieldset><legend className="mb-2 font-medium">Languages</legend><div className="flex flex-wrap gap-5">{(Object.keys(LANGUAGES) as Language[]).map((l) => <Check key={l} label={LANGUAGES[l]} checked={form.languages.includes(l)} onChange={() => toggle(l)} />)}</div></fieldset>
        <div className="max-w-xs"><Select label="Default language" value={form.default_language} onChange={(e) => set("default_language", e.target.value as Language)} options={form.languages.map((l) => [l, LANGUAGES[l]])} /></div>
      </div></Card>
      <Card title="When to bring in staff"><div className="space-y-4">
        <p className="text-muted">A customer who asks for a person always gets one.</p>
        <Check label="Hand over complaints" checked={form.escalate_on_complaint} onChange={(e) => set("escalate_on_complaint", e.target.checked)} />
        <TextArea label="Hand over when a message contains" hint="One word or phrase per line" value={keywords} onChange={(e) => { setKeywords(e.target.value); set("escalation_keywords", e.target.value.split("\n").map((k) => k.trim()).filter(Boolean)); }} />
        <div className="grid gap-4 sm:grid-cols-2">
          <Input label="Hand over after unanswered questions" type="number" required min={1} max={10} value={form.max_failed_answers} onChange={(e) => set("max_failed_answers", Number(e.target.value))} />
          <Input label="Messages per customer per hour" hint="Above this, staff take over. Protects against spam costs." type="number" required min={5} max={1000} value={form.hourly_message_limit} onChange={(e) => set("hourly_message_limit", Number(e.target.value))} />
          {form.business_type === "medical" && <Input label="Emergency number" required value={form.emergency_number} onChange={(e) => set("emergency_number", e.target.value)} />}
        </div>
      </div></Card>
      {footer}
    </form>
  );
}

const emptyService: Omit<Service, "id"> = { name: "", description: "", aliases: [], price_type: "fixed", price_min: null, price_max: null, price_approved: false, duration_minutes: null, is_bookable: true, is_active: true };
function Services() {
  const { business } = useSession();
  const { data, error, reload } = useApi<Service[]>("/services");
  const [editing, setEditing] = useState<(Omit<Service, "id"> & { id?: number }) | null>(null);
  const price = (s: Service) => {
    const money = (v: number | null) => new Intl.NumberFormat("en-IN", { style: "currency", currency: business.currency, maximumFractionDigits: 2, minimumFractionDigits: 0 }).format(v ?? 0);
    return { fixed: money(s.price_min), from: `From ${money(s.price_min)}`, range: `${money(s.price_min)} – ${money(s.price_max)}`, free: "Free", on_request: "On request" }[s.price_type];
  };
  return (
    <Card title="Services and prices" actions={<Button tone="primary" onClick={() => setEditing(emptyService)}><Plus size={16} />Add service</Button>}>
      <p className="mb-4 text-muted">The AI only tells customers prices you have approved. For anything else it says your team will confirm.</p>
      <Loaded data={data} error={error} empty="No services yet.">{(items) => <Table head={["Service", "Price", "Duration", "Booking", ""]}>{items.map((s) => (
        <tr key={s.id}><td><span className="font-medium">{s.name}</span> {!s.is_active && <Badge>Off</Badge>}<div className="max-w-md text-muted">{s.description}</div></td>
          <td>{price(s)} {s.price_type !== "on_request" && <Badge tone={s.price_approved ? "good" : "warn"}>{s.price_approved ? "Approved" : "Not approved"}</Badge>}</td>
          <td>{s.duration_minutes ?? business.default_duration_minutes} min</td><td>{s.is_bookable ? "Yes" : "No"}</td><td><Button tone="quiet" onClick={() => setEditing(s)}>Edit</Button></td></tr>))}</Table>}</Loaded>
      {editing && <ServiceDialog service={editing} onClose={() => setEditing(null)} onSaved={reload} />}
    </Card>
  );
}
function ServiceDialog({ service, onClose, onSaved }: { service: Omit<Service, "id"> & { id?: number }; onClose: () => void; onSaved: () => Promise<void> }) {
  const [form, setForm] = useState(service);
  const [aliases, setAliases] = useState(service.aliases.join(", "));
  const { busy, error, run } = useAction();
  const number = (value: string) => (value === "" ? null : Number(value));
  const priced = ["fixed", "from", "range"].includes(form.price_type);
  const path = `/services${service.id ? `/${service.id}` : ""}`;
  return (
    <Dialog title={service.id ? "Edit service" : "Add service"} onClose={onClose}>
      <form className="space-y-4" onSubmit={submit(async () => {
        const { name, description, price_type, price_min, price_max, price_approved, duration_minutes, is_bookable, is_active } = form;
        const body = { name, description, price_type, price_min: priced ? price_min : null, price_max: price_type === "range" ? price_max : null, price_approved, duration_minutes, is_bookable, is_active, aliases: aliases.split(",").map((a) => a.trim()).filter(Boolean) };
        if (await run(async () => { await api(path, service.id ? "PUT" : "POST", body); await onSaved(); })) onClose();
      })}>
        <Input label="Name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <TextArea label="Description" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
        <Input label="Other names customers use" hint="Separate with commas, in any language" value={aliases} onChange={(e) => setAliases(e.target.value)} />
        <div className="grid grid-cols-2 gap-4"><Select label="Price type" value={form.price_type} onChange={(e) => setForm({ ...form, price_type: e.target.value as Service["price_type"] })} options={[["fixed", "Fixed"], ["from", "Starting from"], ["range", "Range"], ["free", "Free"], ["on_request", "On request"]]} />
          <Input label="Duration (minutes)" type="number" min={5} max={720} placeholder="Standard" value={form.duration_minutes ?? ""} onChange={(e) => setForm({ ...form, duration_minutes: number(e.target.value) })} />
          {priced && <Input label={form.price_type === "range" ? "Lowest price" : "Price"} type="number" step="0.01" min={0} required value={form.price_min ?? ""} onChange={(e) => setForm({ ...form, price_min: number(e.target.value) })} />}
          {form.price_type === "range" && <Input label="Highest price" type="number" step="0.01" min={0} required value={form.price_max ?? ""} onChange={(e) => setForm({ ...form, price_max: number(e.target.value) })} />}</div>
        {form.price_type !== "on_request" && <Check label="Approve this price" hint="The AI may tell customers this price." checked={form.price_approved} onChange={(e) => setForm({ ...form, price_approved: e.target.checked })} />}
        <Check label="Customers can book this" checked={form.is_bookable} onChange={(e) => setForm({ ...form, is_bookable: e.target.checked })} /><Check label="Offer this service" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
        <Notice>{error}</Notice>
        <div className="flex justify-between"><Button type="submit" tone="primary" disabled={busy}>Save</Button>{service.id && <Button tone="danger" disabled={busy} onClick={async () => { if (await run(async () => { await api(path, "DELETE"); await onSaved(); })) onClose(); }}>Delete service</Button>}</div>
      </form>
    </Dialog>
  );
}

function HoursEditor({ hours, onChange }: { hours: Hours[]; onChange: (hours: Hours[]) => void }) {
  const update = (target: Hours, change: Partial<Hours>) => onChange(hours.map((h) => (h === target ? { ...h, ...change } : h)));
  return (
    <ul className="divide-y divide-line">{WEEKDAYS.map((name, weekday) => {
      const list = hours.filter((h) => h.weekday === weekday);
      return (
        <li key={name} className="flex flex-wrap items-start gap-3 py-2"><span className="w-28 pt-1.5 font-medium">{name}</span>
          <div className="flex-1 space-y-2">{list.length ? list.map((h, i) => (
            <div key={i} className="flex items-center gap-2"><Input label={`${name} from`} hideLabel type="time" required value={h.start_time} onChange={(e) => update(h, { start_time: e.target.value })} /><span>to</span><Input label={`${name} until`} hideLabel type="time" required value={h.end_time} onChange={(e) => update(h, { end_time: e.target.value })} />
              <Button tone="quiet" aria-label={`Remove ${name} hours`} onClick={() => onChange(hours.filter((x) => x !== h))}><Trash2 size={16} /></Button></div>)) : <span className="inline-block pt-1.5 text-muted">Closed</span>}</div>
          <Button tone="quiet" onClick={() => onChange([...hours, { weekday, start_time: list.length ? "14:00" : "10:00", end_time: "18:00" }])}><Plus size={16} />Add hours</Button></li>);
    })}</ul>
  );
}
function WeekHours() {
  const { data, error } = useApi<Hours[]>("/hours");
  return <Card title="Weekly hours" className="mb-6"><Loaded data={data} error={error}>{(hours) => <WeekForm initial={hours} />}</Loaded></Card>;
}
function WeekForm({ initial }: { initial: Hours[] }) {
  const [hours, setHours] = useState(initial);
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  return <form className="space-y-4" onSubmit={submit(async () => setSaved(await run(() => api("/hours", "PUT", hours))))}><HoursEditor hours={hours} onChange={(h) => { setHours(h); setSaved(false); }} /><SaveBar busy={busy} error={error} saved={saved} /></form>;
}
function Holidays() {
  const { data, error, reload } = useApi<{ id: number; day: string; name: string }[]>("/holidays");
  const [form, setForm] = useState({ day: "", name: "" });
  const action = useAction();
  return (
    <Card title="Holidays">
      <form className="mb-4 flex flex-wrap items-end gap-3" onSubmit={submit(async () => { if (await action.run(async () => { await api("/holidays", "POST", form); await reload(); })) setForm({ day: "", name: "" }); })}>
        <Input label="Date" type="date" required value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} /><Input label="Name" placeholder="Diwali" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /><Button type="submit" disabled={action.busy}>Add holiday</Button>
      </form>
      <Notice>{action.error}</Notice>
      <Loaded data={data} error={error} empty="No holidays added.">{(items) => <ul className="divide-y divide-line">{items.map((h) => <li key={h.id} className="flex items-center justify-between py-2"><span>{dayOnly(h.day)} {h.day.slice(0, 4)} · {h.name || "Closed"}</span><Button tone="quiet" aria-label={`Remove ${h.name || h.day}`} onClick={() => action.run(async () => { await api(`/holidays/${h.id}`, "DELETE"); await reload(); })}><Trash2 size={16} /></Button></li>)}</ul>}</Loaded>
    </Card>
  );
}

type StaffForm = Omit<Staff, "id"> & { id?: number };
function StaffList() {
  const { data, error, reload } = useApi<Staff[]>("/staff");
  const services = useApi<Service[]>("/services");
  const [editing, setEditing] = useState<StaffForm | null>(null);
  return (
    <Card title="Staff and calendars" actions={<Button tone="primary" onClick={() => setEditing({ name: "", title: "", is_active: true, google_calendar_id: "", service_ids: [], hours: [], time_off: [] })}><Plus size={16} />Add staff</Button>}>
      <p className="mb-4 text-muted">Each person, room or chair here can take one appointment at a time.</p>
      <Loaded data={data} error={error} empty="Add at least one person to take bookings.">{(items) => <Table head={["Name", "Services", "Hours", ""]}>{items.map((s) => (
        <tr key={s.id}><td><span className="font-medium">{s.name}</span> {!s.is_active && <Badge>Off</Badge>}<div className="text-muted">{s.title}</div></td><td>{s.service_ids.length ? s.service_ids.map((id) => services.data?.find((x) => x.id === id)?.name).join(", ") : "All"}</td><td>{s.hours.length ? "Own hours" : "Business hours"}</td><td><Button tone="quiet" onClick={() => setEditing(s)}>Edit</Button></td></tr>))}</Table>}</Loaded>
      {editing && services.data && <StaffDialog staff={editing} services={services.data} onClose={() => setEditing(null)} onSaved={reload} />}
    </Card>
  );
}
function StaffDialog({ staff, services, onClose, onSaved }: { staff: StaffForm; services: Service[]; onClose: () => void; onSaved: () => Promise<void> }) {
  const { business } = useSession();
  const [form, setForm] = useState(staff);
  const [away, setAway] = useState(staff.time_off.map((x) => ({ from: toLocalInput(x.starts_at, business.timezone), until: toLocalInput(x.ends_at, business.timezone), reason: x.reason })));
  const { busy, error, run } = useAction();
  const path = `/staff${staff.id ? `/${staff.id}` : ""}`;
  return (
    <Dialog title={staff.id ? "Edit staff" : "Add staff"} onClose={onClose} wide>
      <form className="space-y-5" onSubmit={submit(async () => {
        const { name, title, is_active, google_calendar_id, service_ids, hours } = form;
        const time_off = away.map((x) => ({ starts_at: fromLocalInput(x.from, business.timezone), ends_at: fromLocalInput(x.until, business.timezone), reason: x.reason }));
        if (await run(async () => { await api(path, staff.id ? "PUT" : "POST", { name, title, is_active, google_calendar_id, service_ids, hours, time_off }); await onSaved(); })) onClose();
      })}>
        <div className="grid gap-4 sm:grid-cols-2"><Input label="Name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /><Input label="Role" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></div>
        <Input label="Google Calendar ID" hint="Optional. Leave empty to use the calendar in Integrations." value={form.google_calendar_id} onChange={(e) => setForm({ ...form, google_calendar_id: e.target.value })} />
        <fieldset><legend className="mb-2 font-medium">Services <span className="font-normal text-muted">(none ticked means all)</span></legend><div className="flex flex-wrap gap-4">{services.map((s) => <Check key={s.id} label={s.name} checked={form.service_ids.includes(s.id)} onChange={(e) => setForm({ ...form, service_ids: e.target.checked ? [...form.service_ids, s.id] : form.service_ids.filter((x) => x !== s.id) })} />)}</div></fieldset>
        <fieldset><legend className="font-medium">Own hours <span className="font-normal text-muted">(leave all closed to follow business hours)</span></legend><HoursEditor hours={form.hours} onChange={(hours) => setForm({ ...form, hours })} /></fieldset>
        <fieldset><legend className="mb-2 font-medium">Time off</legend><div className="space-y-2">{away.map((x, i) => {
          const update = (change: Partial<typeof x>) => setAway(away.map((y) => (y === x ? { ...y, ...change } : y)));
          return <div key={i} className="flex flex-wrap items-end gap-2"><Input label="From" type="datetime-local" required value={x.from} onChange={(e) => update({ from: e.target.value })} /><Input label="Until" type="datetime-local" required value={x.until} onChange={(e) => update({ until: e.target.value })} /><Input label="Reason" value={x.reason} onChange={(e) => update({ reason: e.target.value })} /><Button tone="quiet" aria-label="Remove time off" onClick={() => setAway(away.filter((y) => y !== x))}><Trash2 size={16} /></Button></div>;
        })}<Button onClick={() => setAway([...away, { from: "", until: "", reason: "" }])}><Plus size={16} />Add time off</Button></div></fieldset>
        <Check label="Taking appointments" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} />
        <Notice>{error}</Notice>
        <div className="flex justify-between"><Button type="submit" tone="primary" disabled={busy}>Save</Button>{staff.id && <Button tone="danger" disabled={busy} onClick={async () => { if (await run(async () => { await api(path, "DELETE"); await onSaved(); })) onClose(); }}>Delete staff</Button>}</div>
      </form>
    </Dialog>
  );
}

function Account() {
  const { user } = useSession();
  const [form, setForm] = useState({ current: "", new: "" });
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <div className="space-y-6">
      <Card title="Change your password"><form className="max-w-sm space-y-4" onSubmit={submit(async () => { const done = await run(() => api("/auth/password", "POST", form)); setSaved(done); if (done) setForm({ current: "", new: "" }); })}>
        <Input label="Current password" type="password" autoComplete="current-password" required value={form.current} onChange={(e) => setForm({ ...form, current: e.target.value })} />
        <Input label="New password" type="password" autoComplete="new-password" required minLength={10} hint="At least 10 characters. Signs you out on other devices." value={form.new} onChange={(e) => setForm({ ...form, new: e.target.value })} />
        <SaveBar busy={busy} error={error} saved={saved} /></form></Card>
      {user.role === "owner" && <Team />}
    </div>
  );
}
function Team() {
  const { user } = useSession();
  const { data, error, reload } = useApi<User[]>("/auth/users");
  const blank = { name: "", email: "", password: "", role: "staff" };
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState(blank);
  const action = useAction();
  return (
    <Card title="Team logins" actions={<Button onClick={() => setAdding(true)}><Plus size={16} />Add login</Button>}>
      <p className="mb-4 text-muted">Staff can use conversations, customers, leads and appointments. Only owners change settings, credentials and costs.</p>
      <Loaded data={data} error={error}>{(items) => <Table head={["Name", "Email", "Role", "Status", ""]}>{items.map((u) => <tr key={u.id}><td className="font-medium">{u.name}</td><td>{u.email}</td><td>{words(u.role)}</td><td><Badge tone={u.is_active ? "good" : "plain"}>{u.is_active ? "Active" : "Blocked"}</Badge></td>
        <td>{u.id !== user.id && <Button tone="quiet" disabled={action.busy} onClick={() => action.run(async () => { await api(`/auth/users/${u.id}`, "PATCH", { is_active: !u.is_active }); await reload(); })}>{u.is_active ? "Block" : "Unblock"}</Button>}</td></tr>)}</Table>}</Loaded>
      {adding && <Dialog title="Add login" onClose={() => setAdding(false)}><form className="space-y-4" onSubmit={submit(async () => { if (await action.run(async () => { await api("/auth/users", "POST", form); await reload(); })) { setAdding(false); setForm(blank); } })}>
        <Input label="Name" required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /><Input label="Email" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
        <Input label="Password" type="password" autoComplete="new-password" minLength={10} required hint="At least 10 characters. Share it privately." value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <Select label="Role" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} options={[["staff", "Staff"], ["owner", "Owner"]]} /><Notice>{action.error}</Notice><Button type="submit" tone="primary" disabled={action.busy}>Add login</Button></form></Dialog>}
    </Card>
  );
}
