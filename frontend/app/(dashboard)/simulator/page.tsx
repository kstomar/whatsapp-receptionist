"use client";
import { Mic, Paperclip, SendHorizontal } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Attachment } from "@/components/inbox";
import { useSession } from "@/components/session";
import { Button, Card, Input, Notice, Page } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { timeOnly } from "@/lib/format";
import type { Message, Option } from "@/lib/types";

type Chat = { conversation_id: number | null; mode: "bot" | "human"; opt_in_status?: string; busy: boolean; messages: Message[] };
const TRY = ["Hi", "What services do you offer?", "haircut ka price kitna hai?", "कल शाम 5 बजे अपॉइंटमेंट चाहिए", "I want to talk to a person", "STOP"];

export default function Simulator() {
  const { business } = useSession();
  const [phone, setPhone] = useState("919800000001");
  const [name, setName] = useState("Test Customer");
  const [text, setText] = useState("");
  const [voice, setVoice] = useState(false);
  const [note, setNote] = useState("");
  const valid = /^\d{7,15}$/.test(phone);
  const chat = useApi<Chat>(valid ? `/simulator/chat/${phone}` : null, 1.5);
  const { busy, error, run } = useAction();
  const file = useRef<HTMLInputElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const messages = chat.data?.messages ?? [];
  const last = messages.at(-1)?.id;
  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight }); }, [last]);
  const act = (work: () => Promise<unknown>) => run(async () => { setNote(""); await work(); await chat.reload(); });
  const send = (body: { text?: string; tap?: { id: string; title: string; kind: string } }) => act(() => api("/simulator/messages", "POST", { phone, name, ...body }));
  const sendFile = (item: File, transcript = "") => act(() => { const body = new FormData(); body.append("file", item); body.append("phone", phone); body.append("name", name); body.append("caption", text); body.append("transcript", transcript); return api("/simulator/files", "POST", body); });
  const submit = async () => {
    if (!text.trim()) return;
    if (await (voice ? sendFile(new File([text], "voice.ogg", { type: "audio/ogg" }), text) : send({ text }))) setText("");
  };
  return (
    <Page title="WhatsApp simulator" about="Chat as a customer. Messages take the same path as real ones, including signature checks, and nothing reaches WhatsApp.">
      {chat.error && <Notice tone="warn">{chat.error}</Notice>}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,26rem)_1fr]">
        <section className="flex h-[38rem] flex-col overflow-hidden rounded-lg border border-line bg-surface" aria-label="Simulated phone">
          <header className="border-b border-line px-4 py-3"><p className="font-semibold">{business.name}</p><p className="text-xs text-muted">{chat.data?.mode === "human" ? "Staff are handling this chat" : "AI receptionist"}</p></header>
          <div ref={scroller} className="min-h-0 flex-1 space-y-3 overflow-y-auto bg-sunken p-4" aria-live="polite">
            {!messages.length && <div><p className="mb-3 text-muted">Write a message, or try one:</p><div className="flex flex-wrap gap-2">{TRY.map((t) => <Button key={t} disabled={busy} onClick={() => send({ text: t })}>{t}</Button>)}</div></div>}
            {messages.map((m) => <Bubble key={m.id} message={m} zone={business.timezone} disabled={busy} onTap={(option) => send({ tap: { id: option.id, title: option.title, kind: m.type === "list" ? "list_reply" : "button_reply" } })} />)}
            {chat.data?.busy && <p className="text-muted" role="status">Typing…</p>}
          </div>
          <form className="flex items-end gap-1 border-t border-line p-3" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
            <input ref={file} type="file" hidden onChange={async (e) => { const item = e.target.files?.[0]; if (item && (await sendFile(item))) setText(""); e.target.value = ""; }} />
            <Button tone="quiet" aria-label="Attach a file" onClick={() => file.current?.click()}><Paperclip size={18} /></Button>
            <Button tone={voice ? "primary" : "quiet"} aria-label="Send as voice message" aria-pressed={voice} onClick={() => setVoice(!voice)}><Mic size={18} /></Button>
            <div className="flex-1"><Input label="Message" hideLabel placeholder={voice ? "Type what the customer says" : "Message"} value={text} onChange={(e) => setText(e.target.value)} /></div>
            <Button type="submit" tone="primary" aria-label="Send" disabled={busy || !valid || !text.trim()}><SendHorizontal size={18} /></Button>
          </form>
        </section>
        <div className="space-y-6">
          <Notice>{error}</Notice>{note && !error && <Notice tone="good">{note}</Notice>}
          <Card title="Customer"><div className="grid gap-4 sm:grid-cols-2"><Input label="Number" hint="Change it to be a different customer" inputMode="numeric" value={phone} onChange={(e) => setPhone(e.target.value.replace(/\D/g, ""))} /><Input label="WhatsApp profile name" value={name} onChange={(e) => setName(e.target.value)} /></div>
            {chat.data?.conversation_id && <p className="mt-4"><Link className="text-accent underline" href={`/conversations?id=${chat.data.conversation_id}`}>Open the staff view of this chat</Link></p>}</Card>
          <Card title="Test situations"><ul className="space-y-4">
            <Situation title="24 hours pass" about="Free replies stop working; only approved templates can be sent." button="Close the window" disabled={busy || !last} onClick={() => act(async () => { await api("/simulator/expire-window", "POST", { phone }); setNote("The 24-hour window is now closed. A new customer message opens it again."); })} />
            <Situation title="A reminder is due" about="Book an appointment first, and agree to reminders." button="Send reminders now" disabled={busy || !last} onClick={() => act(async () => {
              const results = await api<{ hours_before: number; status: string; reason: string }[]>("/simulator/run-reminders", "POST", { phone });
              setNote(results.length ? results.map((r) => `${r.hours_before} h before: ${r.status}${r.reason ? ` (${r.reason})` : ""}`).join(". ") : "No pending reminders for this customer.");
            })} />
            <Situation title="Start again" about="Deletes this simulated customer, with their messages and appointments." button="Delete and restart" disabled={busy || !last} onClick={() => act(() => api("/simulator/reset", "POST", { phone }))} />
          </ul></Card>
        </div>
      </div>
    </Page>
  );
}

const Situation = ({ title, about, button, ...rest }: { title: string; about: string; button: string; disabled: boolean; onClick: () => void }) => (
  <li className="flex flex-wrap items-center justify-between gap-3"><div><p className="font-medium">{title}</p><p className="text-muted">{about}</p></div><Button {...rest}>{button}</Button></li>
);

function Bubble({ message: m, zone, onTap, disabled }: { message: Message; zone: string; onTap: (option: Option) => void; disabled: boolean }) {
  const mine = m.direction === "in";
  return (
    <div className={`flex ${mine ? "justify-end" : "justify-start"}`}><div className="max-w-[88%]">
      <div className={`rounded-lg px-3 py-2 ${mine ? "bg-accent text-accent-ink" : "bg-surface"}`}><Attachment message={m} /><p className="whitespace-pre-wrap break-words">{m.body || (m.type === "audio" ? m.media_text : "")}</p><p className={`mt-1 text-right text-[11px] ${mine ? "opacity-80" : "text-muted"}`}>{timeOnly(m.created_at, zone)}</p></div>
      {!!m.payload.options?.length && <div className="mt-1.5 flex flex-wrap gap-1.5">{m.payload.options.map((o) => <Button key={o.id} disabled={disabled} onClick={() => onTap(o)}>{o.title}</Button>)}</div>}
    </div></div>
  );
}
