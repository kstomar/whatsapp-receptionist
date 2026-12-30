"use client";
import { ArrowLeft, FileText, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, useAction, useApi } from "@/lib/api";
import { ago, dateTime, LANGUAGES, words } from "@/lib/format";
import type { Conversation, Message, Template } from "@/lib/types";
import { useSession } from "./session";
import { Badge, Button, Dialog, Empty, Input, Loaded, Notice, Select, TextArea } from "./ui";

export function Inbox({ mode }: { mode?: "human" }) {
  const [selected, setSelected] = useState<number | null>(null);
  const [search, setSearch] = useState("");
  const query = new URLSearchParams({ ...(mode ? { mode } : {}), ...(search ? { search } : {}) });
  const list = useApi<Conversation[]>(`/conversations?${query}`, 4);
  useEffect(() => {
    const wanted = Number(new URLSearchParams(window.location.search).get("id"));
    if (wanted) setSelected(wanted);
  }, []);
  return (
    <div className="grid h-[calc(100dvh-4.1rem)] grid-cols-[minmax(0,1fr)] md:h-dvh md:grid-cols-[20rem_minmax(0,1fr)]">
      <section className={`${selected ? "hidden md:flex" : "flex"} min-h-0 flex-col border-r border-line bg-surface`} aria-label="Conversation list">
        <div className="space-y-3 border-b border-line p-4">
          <h1 className="text-xl font-semibold">{mode ? "Human takeover" : "Conversations"}</h1>
          {mode && <p className="text-muted">The AI stays silent in these chats until you hand them back.</p>}
          <Input label="Search" hideLabel type="search" placeholder="Search name or number" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <Loaded data={list.data} error={list.error} empty={mode ? "No one is waiting for staff." : "No conversations yet. Try the simulator."}>{(items) => (
            <ul>{items.map((c) => (
              <li key={c.id}>
                <button type="button" onClick={() => setSelected(c.id)} aria-current={selected === c.id} className={`w-full border-b border-line px-4 py-3 text-left ${selected === c.id ? "bg-accent-soft" : "hover:bg-sunken"}`}>
                  <span className="flex items-center gap-2"><span className="min-w-0 flex-1 truncate font-medium">{c.customer.label}</span><span className="text-xs text-muted">{ago(c.last_message_at)}</span></span>
                  <span className="mt-0.5 flex items-center gap-2"><span className="min-w-0 flex-1 truncate text-muted">{c.preview}</span>
                    {c.mode === "human" && <Badge tone="warn">Staff</Badge>}{c.unread_count > 0 && <Badge tone="good">{c.unread_count}</Badge>}</span>
                </button>
              </li>))}
            </ul>
          )}</Loaded>
        </div>
      </section>
      {selected ? <Thread key={selected} id={selected} onBack={() => setSelected(null)} onChange={list.reload} /> : <div className="hidden place-items-center md:grid"><Empty>Choose a conversation.</Empty></div>}
    </div>
  );
}

function Thread({ id, onBack, onChange }: { id: number; onBack: () => void; onChange: () => Promise<void> }) {
  const { business } = useSession();
  const chat = useApi<Conversation>(`/conversations/${id}`, 4);
  const messages = useApi<Message[]>(`/conversations/${id}/messages`, 3);
  const [text, setText] = useState("");
  const [template, setTemplate] = useState(false);
  const { busy, error, run } = useAction();
  const bottom = useRef<HTMLDivElement>(null);
  const newest = messages.data?.at(-1)?.id;
  useEffect(() => {
    bottom.current?.scrollIntoView({ block: "end" });
    if (newest) void api(`/conversations/${id}/read`, "POST").then(onChange).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when a new message arrives
  }, [newest, id]);
  const act = (path: string, body?: unknown) => run(async () => {
    await api(`/conversations/${id}${path}`, "POST", body);
    await Promise.all([chat.reload(), messages.reload(), onChange()]);
  });
  if (!chat.data) return <div className="p-6">{chat.error ? <Notice>{chat.error}</Notice> : <p className="text-muted">Loading…</p>}</div>;
  const c = chat.data;
  const human = c.mode === "human";
  return (
    <section className="flex min-h-0 min-w-0 flex-col" aria-label={`Conversation with ${c.customer.label}`}>
      <header className="flex flex-wrap items-center gap-3 border-b border-line bg-surface px-4 py-3">
        <Button tone="quiet" className="md:hidden" onClick={onBack} aria-label="Back"><ArrowLeft size={18} /></Button>
        <div className="min-w-0 flex-1">
          <Link href={`/customers/${c.customer.id}`} className="block truncate font-semibold hover:underline">{c.customer.label}</Link>
          <span className="text-xs text-muted">{c.customer.phone ? `+${c.customer.phone}` : "Number hidden by WhatsApp"}{c.customer.language && ` · ${LANGUAGES[c.customer.language]}`}</span>
        </div>
        {human ? <Button disabled={busy} onClick={() => act("/release")}>Hand back to AI</Button> : <Button tone="primary" disabled={busy} onClick={() => act("/takeover")}>Take over</Button>}
      </header>
      <details className="border-b border-line bg-surface px-4 py-2" open={human}>
        <summary className="font-medium">Summary{human && c.handoff_reason && <span className="ml-2 font-normal text-muted">Reason: {words(c.handoff_reason)}{c.assigned_to && ` · ${c.assigned_to}`}</span>}</summary>
        <div className="flex items-start gap-3 py-2">
          <p className="flex-1 whitespace-pre-line">{c.summary || "No summary yet. One is written at handover and when a chat goes quiet."}</p>
          <Button tone="quiet" disabled={busy} onClick={() => act("/summary")} aria-label="Refresh summary"><RefreshCw size={16} /></Button>
        </div>
      </details>
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <Loaded data={messages.data} error={messages.error}>{(items) => <ol className="space-y-3">{items.map((m) => <Bubble key={m.id} message={m} timeZone={business.timezone} />)}</ol>}</Loaded>
        <div ref={bottom} />
      </div>
      <footer className="space-y-2 border-t border-line bg-surface p-4">
        <Notice>{error}</Notice>
        {!c.window_open && <Notice tone="warn">More than 24 hours since the customer last wrote. WhatsApp only allows an approved template now.</Notice>}
        {human && c.window_open && (
          <form className="flex items-end gap-2" onSubmit={async (e) => { e.preventDefault(); if (text.trim() && (await act("/messages", { text }))) setText(""); }}>
            <div className="flex-1"><TextArea label="Reply" hideLabel rows={2} placeholder="Write a reply" maxLength={4096} value={text} onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} /></div>
            <Button type="submit" tone="primary" disabled={busy || !text.trim()}>Send</Button>
          </form>
        )}
        <div className="flex items-center justify-between gap-2 text-muted">
          <span>{human ? "" : "The AI is answering. Take over to reply yourself."}</span>
          <Button tone="quiet" onClick={() => setTemplate(true)}><FileText size={16} />Send template</Button>
        </div>
      </footer>
      {template && <SendTemplate conversation={c} onClose={() => setTemplate(false)} onSent={messages.reload} />}
    </section>
  );
}

export function Attachment({ message }: { message: Message }) {
  if (!message.has_media) return null;
  const url = `/api/conversations/messages/${message.id}/media`;
  // eslint-disable-next-line @next/next/no-img-element -- private file behind the session cookie
  if (message.media_mime.startsWith("image/")) return <img src={url} alt={message.media_text || "Image from customer"} className="mb-1 max-h-64 rounded" />;
  if (message.media_mime.startsWith("audio/")) return <audio controls src={url} className="mb-1 max-w-full" />;
  return <a href={url} className="mb-1 flex items-center gap-2 underline"><FileText size={16} />{message.media_name || "Document"}</a>;
}

function Bubble({ message: m, timeZone }: { message: Message; timeZone: string }) {
  const out = m.direction === "out";
  const who = { customer: "Customer", bot: "AI", staff: "Staff", system: "Automatic" }[m.sender];
  return (
    <li className={`flex ${out ? "justify-end" : "justify-start"}`}>
      <div className="max-w-[min(36rem,85%)]">
        <div className={`rounded-lg px-3 py-2 ${out ? (m.sender === "staff" ? "bg-accent text-accent-ink" : "bg-accent-soft") : "border border-line bg-surface"}`}>
          <Attachment message={m} />
          <p className="whitespace-pre-wrap break-words">{m.body || (!m.has_media && `[${m.type}]`)}</p>
          {m.media_text && <details className="mt-1 text-xs"><summary>{m.type === "audio" ? "Transcript" : "Text found in file"}</summary><p className="max-h-40 overflow-auto whitespace-pre-wrap">{m.media_text}</p></details>}
          {!!m.payload.options?.length && <ul className="mt-2 flex flex-wrap gap-1.5">{m.payload.options.map((o) => <li key={o.id} className="rounded border border-line bg-surface px-2 py-0.5 text-xs text-ink">{o.title}</li>)}</ul>}
        </div>
        <div className={`mt-1 flex flex-wrap gap-x-2 text-xs text-muted ${out ? "justify-end" : ""}`}>
          <span>{who} · {dateTime(m.created_at, timeZone)}</span>
          {m.intent && <span>{words(m.intent)}</span>}
          {!!m.sources.length && <span>Source: {[...new Set(m.sources.map((s) => s.title))].join(", ")}</span>}
          {out && <span className={m.status === "failed" ? "text-danger" : ""}>{words(m.status)}{m.status === "failed" && `: ${m.error}`}</span>}
        </div>
      </div>
    </li>
  );
}

function SendTemplate({ conversation, onClose, onSent }: { conversation: Conversation; onClose: () => void; onSent: () => Promise<void> }) {
  const { data, error } = useApi<Template[]>("/templates");
  const [chosen, setChosen] = useState(0);
  const [values, setValues] = useState<string[]>([]);
  const action = useAction();
  const approved = data?.filter((t) => t.status === "APPROVED") ?? [];
  const template = approved.find((t) => t.id === chosen) ?? approved[0];
  if (data && !approved.length) return <Dialog title="Send template" onClose={onClose}><p>No approved templates yet. Create one on the Templates page.</p></Dialog>;
  return (
    <Dialog title="Send template" onClose={onClose}>
      <Loaded data={template} error={error}>{(t) => (
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (await action.run(() => api(`/conversations/${conversation.id}/template`, "POST", { template_id: t.id, values: Array.from({ length: t.variables }, (_, i) => values[i] ?? "") }))) { await onSent(); onClose(); }
        }}>
          {conversation.customer.opt_in_status !== "opted_in" && <Notice tone="warn">This customer has not agreed to receive messages. Record their consent on the customer page first.</Notice>}
          <Select label="Template" value={t.id} onChange={(e) => { setChosen(Number(e.target.value)); setValues([]); }} options={approved.map((x) => [x.id, `${x.name} (${x.language})`])} />
          {Array.from({ length: t.variables }, (_, i) => <Input key={i} label={`Value {{${i + 1}}}`} required placeholder={t.example[i]} value={values[i] ?? ""} onChange={(e) => setValues(Object.assign([...values], { [i]: e.target.value }))} />)}
          <p className="whitespace-pre-wrap rounded-md bg-sunken p-3">{t.body.replace(/\{\{(\d+)\}\}/g, (match, n) => values[Number(n) - 1] || match)}</p>
          <Notice>{action.error}</Notice>
          <Button type="submit" tone="primary" disabled={action.busy || conversation.customer.opt_in_status !== "opted_in"}>Send</Button>
        </form>
      )}</Loaded>
    </Dialog>
  );
}
