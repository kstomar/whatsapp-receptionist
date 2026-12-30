"use client";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useSession } from "@/components/session";
import { Badge, Button, Card, Dialog, Empty, Input, Loaded, Notice, Page, Select } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { addDays, dayKey, timeOnly, words } from "@/lib/format";
import type { Appointment, Service, Staff } from "@/lib/types";

type Slot = { staff_id: number; staff: string; starts_at: string };
const tone = { booked: "good", cancelled: "bad", completed: "plain", no_show: "warn" } as const;
const heading = (day: string) => new Intl.DateTimeFormat("en-IN", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" }).format(new Date(day));

export default function Appointments() {
  const { business } = useSession();
  const today = dayKey(new Date(), business.timezone);
  const [start, setStart] = useState(today);
  const [adding, setAdding] = useState(false);
  const [moving, setMoving] = useState<Appointment | null>(null);
  const [cancelling, setCancelling] = useState<Appointment | null>(null);
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
  const { data, error, reload } = useApi<Appointment[]>(`/appointments?start=${start}&end=${days[6]}`, 15);
  const action = useAction();
  const setStatus = (a: Appointment, status: string) => action.run(async () => { await api(`/appointments/${a.id}`, "PATCH", { status }); await reload(); });
  return (
    <Page title="Appointments" about={`Times are in ${business.timezone.replace("_", " ")}.`} actions={<Button tone="primary" onClick={() => setAdding(true)}><Plus size={16} />Book appointment</Button>}>
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <Button aria-label="Previous week" onClick={() => setStart(addDays(start, -7))}><ChevronLeft size={16} /></Button>
        <div className="w-44"><Input label="Week starting" hideLabel type="date" value={start} onChange={(e) => e.target.value && setStart(e.target.value)} /></div>
        <Button aria-label="Next week" onClick={() => setStart(addDays(start, 7))}><ChevronRight size={16} /></Button>
        {start !== today && <Button tone="quiet" onClick={() => setStart(today)}>Today</Button>}
      </div>
      <Notice>{action.error}</Notice>
      <Loaded data={data} error={error}>{(all) => {
        const byDay = days.map((day) => [day, all.filter((a) => dayKey(new Date(a.starts_at), business.timezone) === day)] as const).filter(([, list]) => list.length);
        if (!byDay.length) return <Card><Empty>No appointments this week.</Empty></Card>;
        return <div className="space-y-5">{byDay.map(([day, list]) => (
          <Card key={day} title={heading(day)}>
            <ul className="divide-y divide-line">{list.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                <span className="w-36 font-medium tabular-nums">{timeOnly(a.starts_at, business.timezone)} – {timeOnly(a.ends_at, business.timezone)}</span>
                <span className="min-w-40 flex-1"><Link href={`/customers/${a.customer_id}`} className="font-medium text-accent hover:underline">{a.customer.label}</Link><span className="block text-muted">{a.service} · {a.staff}</span>
                  {a.calendar_error && <span className="block text-xs text-danger">Google Calendar: {a.calendar_error}</span>}</span>
                <Badge tone={tone[a.status]}>{words(a.status)}</Badge>
                {a.status === "booked" && <span className="flex flex-wrap gap-1">
                  {Date.parse(a.starts_at) > Date.now() ? <Button tone="quiet" onClick={() => setMoving(a)}>Move</Button> : <><Button tone="quiet" onClick={() => setStatus(a, "completed")}>Completed</Button><Button tone="quiet" onClick={() => setStatus(a, "no_show")}>No show</Button></>}
                  <Button tone="danger" onClick={() => setCancelling(a)}>Cancel</Button></span>}
              </li>))}
            </ul>
          </Card>))}</div>;
      }}</Loaded>
      {adding && <Book onClose={() => setAdding(false)} onDone={reload} />}
      {moving && <Book appointment={moving} onClose={() => setMoving(null)} onDone={reload} />}
      {cancelling && <Dialog title="Cancel this appointment?" onClose={() => setCancelling(null)}>
        <p className="mb-4">{cancelling.customer.label}, {cancelling.service}. The customer is not told automatically, so send them a message.</p>
        <div className="flex gap-2"><Button tone="danger" disabled={action.busy} onClick={async () => { if (await setStatus(cancelling, "cancelled")) setCancelling(null); }}>Cancel appointment</Button><Button onClick={() => setCancelling(null)}>Keep</Button></div>
      </Dialog>}
    </Page>
  );
}

function Book({ appointment, onClose, onDone }: { appointment?: Appointment; onClose: () => void; onDone: () => Promise<void> }) {
  const { business } = useSession();
  const services = useApi<Service[]>("/services");
  const staff = useApi<Staff[]>("/staff");
  const bookable = services.data?.filter((s) => s.is_bookable && s.is_active) ?? [];
  const [service, setService] = useState(appointment?.service_id ?? 0);
  const [staffId, setStaffId] = useState(0);
  const [day, setDay] = useState(dayKey(new Date(), business.timezone));
  const [slot, setSlot] = useState<Slot | null>(null);
  const [person, setPerson] = useState({ phone: "", name: "", notes: "" });
  const { busy, error, run } = useAction();
  const serviceId = service || bookable[0]?.id;
  const slots = useApi<Slot[]>(serviceId ? `/appointments/slots?service_id=${serviceId}&day=${day}${staffId ? `&staff_id=${staffId}` : ""}${appointment ? `&exclude=${appointment.id}` : ""}` : null);
  return (
    <Dialog title={appointment ? `Move ${appointment.customer.label}` : "Book appointment"} onClose={onClose} wide>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (!slot) return;
        const time = { staff_id: slot.staff_id, starts_at: slot.starts_at };
        const done = await run(async () => { await (appointment ? api(`/appointments/${appointment.id}/move`, "POST", time) : api("/appointments", "POST", { ...time, ...person, service_id: serviceId })); await onDone(); });
        if (done) onClose();
        else { setSlot(null); await slots.reload(); }
      }}>
        <div className="grid gap-4 sm:grid-cols-3">
          <Select label="Service" disabled={!!appointment} value={serviceId} onChange={(e) => { setService(Number(e.target.value)); setSlot(null); }} options={bookable.map((s) => [s.id, s.name])} />
          <Select label="Staff" value={staffId} onChange={(e) => { setStaffId(Number(e.target.value)); setSlot(null); }} options={[[0, "Anyone"], ...(staff.data ?? []).filter((s) => s.is_active).map((s): [number, string] => [s.id, s.name])]} />
          <Input label="Day" type="date" required value={day} onChange={(e) => { if (e.target.value) setDay(e.target.value); setSlot(null); }} />
        </div>
        <fieldset><legend className="mb-2 font-medium">Free times</legend>
          <Loaded data={slots.data} error={slots.error} empty="No free times on this day.">{(items) => <div className="flex max-h-52 flex-wrap gap-2 overflow-y-auto">{items.map((s) => {
            const active = slot?.starts_at === s.starts_at && slot.staff_id === s.staff_id;
            return <Button key={`${s.staff_id}${s.starts_at}`} tone={active ? "primary" : "secondary"} aria-pressed={active} onClick={() => setSlot(s)}>{timeOnly(s.starts_at, business.timezone)}{!staffId && (staff.data?.length ?? 0) > 1 && <span className="font-normal">{s.staff}</span>}</Button>;
          })}</div>}</Loaded>
        </fieldset>
        {!appointment && <div className="grid gap-4 sm:grid-cols-2">
          <Input label="WhatsApp number" hint="With country code, digits only" required pattern="\+?[0-9]{7,15}" placeholder="919876543210" value={person.phone} onChange={(e) => setPerson({ ...person, phone: e.target.value })} />
          <Input label="Name" required value={person.name} onChange={(e) => setPerson({ ...person, name: e.target.value })} />
        </div>}
        <Notice>{error}</Notice>
        <Button type="submit" tone="primary" disabled={!slot || busy}>{appointment ? "Move appointment" : "Book appointment"}</Button>
      </form>
    </Dialog>
  );
}
