"use client";
import { FileUp, Globe, Plus, RefreshCw, Trash2, Type } from "lucide-react";
import { useRef, useState } from "react";
import { useSession } from "@/components/session";
import { Badge, Button, Card, Check, Dialog, Input, Loaded, Notice, Page, Table, Tabs, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import { words } from "@/lib/format";
import type { Faq, Source } from "@/lib/types";

type Passage = { chunk_id: number; title: string; content: string; similarity: number };

export default function Knowledge() {
  const [tab, setTab] = useState("sources");
  return (
    <Page title="Knowledge base" about="The AI answers from this content only. If the answer is not here, it says so and offers your team.">
      <Tabs tabs={[["sources", "Documents and pages"], ["faqs", "FAQs"], ["test", "Test search"]]} active={tab} onChange={setTab} />
      {tab === "sources" ? <Sources /> : tab === "faqs" ? <Faqs /> : <Search />}
    </Page>
  );
}

function Sources() {
  const { user } = useSession();
  const owner = user.role === "owner";
  const { data, error, reload } = useApi<Source[]>("/knowledge", 4);
  const [adding, setAdding] = useState<"url" | "text" | null>(null);
  const [form, setForm] = useState({ url: "", title: "", content: "" });
  const action = useAction();
  const dialog = useAction();
  const file = useRef<HTMLInputElement>(null);
  const upload = (files: FileList | null) => action.run(async () => {
    for (const item of files ?? []) { const body = new FormData(); body.append("file", item); await api("/knowledge/files", "POST", body); }
    await reload();
  });
  return (
    <Card actions={owner && <div className="flex flex-wrap gap-2">
      <input ref={file} type="file" multiple hidden accept=".pdf,.docx,.txt,.md,.csv,.html" onChange={async (e) => { await upload(e.target.files); e.target.value = ""; }} />
      <Button tone="primary" disabled={action.busy} onClick={() => file.current?.click()}><FileUp size={16} />{action.busy ? "Working…" : "Upload files"}</Button>
      <Button onClick={() => setAdding("url")}><Globe size={16} />Add web page</Button><Button onClick={() => setAdding("text")}><Type size={16} />Write text</Button></div>}>
      <Notice>{action.error}</Notice>
      <Loaded data={data?.filter((s) => s.kind !== "faq")} error={error} empty="Nothing here yet. Upload a PDF or DOCX, or add a page from your website.">{(items) => (
        <Table head={["Title", "Type", "Status", "Passages", ""]}>{items.map((s) => (
          <tr key={s.id}><td className="max-w-sm"><div className="truncate font-medium">{s.title}</div><div className="truncate text-xs text-muted">{s.kind === "url" ? s.reference : s.preview}</div>{s.error && <div className="text-xs text-danger">{s.error}</div>}</td><td>{words(s.kind)}</td>
            <td><Badge tone={s.status === "ready" ? "good" : s.status === "failed" ? "bad" : "warn"}>{words(s.status)}</Badge></td><td>{s.chunk_count}</td>
            <td>{owner && <span className="flex justify-end"><Button tone="quiet" aria-label={`Read ${s.title} again`} onClick={() => action.run(async () => { await api(`/knowledge/${s.id}/reindex`, "POST"); await reload(); })}><RefreshCw size={16} /></Button>
              <Button tone="quiet" aria-label={`Delete ${s.title}`} onClick={() => action.run(async () => { await api(`/knowledge/${s.id}`, "DELETE"); await reload(); })}><Trash2 size={16} /></Button></span>}</td></tr>))}
        </Table>)}</Loaded>
      {adding && <Dialog title={adding === "url" ? "Add web page" : "Write text"} onClose={() => setAdding(null)}>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          if (await dialog.run(async () => { await (adding === "url" ? api("/knowledge/urls", "POST", { url: form.url }) : api("/knowledge/texts", "POST", { title: form.title, content: form.content })); await reload(); })) { setAdding(null); setForm({ url: "", title: "", content: "" }); }
        }}>
          {adding === "url" ? <Input label="Page address" type="url" required placeholder="https://" hint="Only this page is read, not the whole site." value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} />
            : <><Input label="Title" required value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /><TextArea label="Text" rows={10} required value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} /></>}
          <Notice>{dialog.error}</Notice><Button type="submit" tone="primary" disabled={dialog.busy}>Add</Button>
        </form>
      </Dialog>}
    </Card>
  );
}

function Faqs() {
  const { user } = useSession();
  const owner = user.role === "owner";
  const { data, error, reload } = useApi<Faq[]>("/faqs");
  const [editing, setEditing] = useState<Partial<Faq> | null>(null);
  const { busy, error: problem, run } = useAction();
  return (
    <Card actions={owner && <Button tone="primary" onClick={() => setEditing({ is_active: true })}><Plus size={16} />Add question</Button>}>
      <Loaded data={data} error={error} empty="No questions yet. Start with the five things customers ask most.">{(items) => <ul className="divide-y divide-line">{items.map((f) => (
        <li key={f.id} className="flex items-start gap-3 py-3"><div className="flex-1"><p className="font-medium">{f.question} {!f.is_active && <Badge>Off</Badge>}</p><p className="whitespace-pre-line text-muted">{f.answer}</p></div>{owner && <Button tone="quiet" onClick={() => setEditing(f)}>Edit</Button>}</li>))}</ul>}</Loaded>
      {editing && <Dialog title={editing.id ? "Edit question" : "Add question"} onClose={() => setEditing(null)}>
        <form className="space-y-4" onSubmit={async (e) => {
          e.preventDefault();
          const { question, answer, is_active } = editing;
          if (await run(async () => { await api(`/faqs${editing.id ? `/${editing.id}` : ""}`, editing.id ? "PUT" : "POST", { question, answer, is_active }); await reload(); })) setEditing(null);
        }}>
          <Input label="Question" required maxLength={200} value={editing.question ?? ""} onChange={(e) => setEditing({ ...editing, question: e.target.value })} />
          <TextArea label="Answer" hint="Prices written here count as approved." rows={5} required value={editing.answer ?? ""} onChange={(e) => setEditing({ ...editing, answer: e.target.value })} />
          <Check label="Use this answer" checked={editing.is_active ?? true} onChange={(e) => setEditing({ ...editing, is_active: e.target.checked })} />
          <Notice>{problem}</Notice>
          <div className="flex justify-between"><Button type="submit" tone="primary" disabled={busy}>Save</Button>{editing.id && <Button tone="danger" disabled={busy} onClick={async () => { if (await run(async () => { await api(`/faqs/${editing.id}`, "DELETE"); await reload(); })) setEditing(null); }}>Delete question</Button>}</div>
        </form>
      </Dialog>}
    </Card>
  );
}

function Search() {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Passage[] | null>(null);
  const { busy, error, run } = useAction();
  return (
    <Card title="See what the AI would read">
      <form className="flex items-end gap-2" onSubmit={async (e) => { e.preventDefault(); await run(async () => setFound(await api<Passage[]>("/knowledge/search", "POST", { query }))); }}>
        <div className="flex-1"><Input label="Customer question" required placeholder="Do you have parking?" value={query} onChange={(e) => setQuery(e.target.value)} /></div><Button type="submit" tone="primary" disabled={busy}>{busy ? "Searching…" : "Search"}</Button>
      </form>
      <div className="mt-4 space-y-3"><Notice>{error}</Notice>
        {found?.length === 0 && <p className="text-muted">Nothing relevant found. The AI would say it does not know.</p>}
        {found?.map((p) => <article key={p.chunk_id} className="rounded-md bg-sunken p-3"><h3 className="font-medium">{p.title} <span className="font-normal text-muted">{Math.round(p.similarity * 100)}% similar</span></h3><p className="mt-1 max-h-40 overflow-auto whitespace-pre-line">{p.content}</p></article>)}</div>
    </Card>
  );
}
