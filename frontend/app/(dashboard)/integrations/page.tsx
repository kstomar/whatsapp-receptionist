"use client";
import { type ReactNode, useState } from "react";
import { Button, Card, Check, Input, Loaded, Notice, Page, Select, TextArea } from "@/components/ui";
import { api, useAction, useApi } from "@/lib/api";
import type { Integration } from "@/lib/types";

type FieldSpec = { name: string; label: string; hint?: string; kind?: "check" | "number" | "area"; options?: [string, string][]; secret?: boolean; show?: (config: Integration["config"]) => boolean };
const notMock = (key: string) => (c: Integration["config"]) => c[key] !== "mock" && c[key] !== "disabled";
const SPECS: { key: string; title: string; about: ReactNode; fields: FieldSpec[] }[] = [
  { key: "whatsapp", title: "WhatsApp Cloud API", about: "Find these values in your app at developers.facebook.com. In simulator mode nothing is sent to WhatsApp.", fields: [
    { name: "mode", label: "Mode", options: [["simulator", "Simulator"], ["live", "Live"]] }, { name: "phone_number_id", label: "Phone number ID" }, { name: "business_account_id", label: "WhatsApp Business Account ID" },
    { name: "graph_version", label: "Graph API version" }, { name: "access_token", label: "Access token", secret: true, hint: "Use a permanent system user token. Temporary tokens stop after 24 hours." }, { name: "app_secret", label: "App secret", secret: true, hint: "Checks that incoming messages really come from Meta." }] },
  { key: "llm", title: "Language model", about: "The offline model matches keywords and is only for testing. Connect a real model before you go live.", fields: [
    { name: "provider", label: "Provider", options: [["mock", "Offline test model"], ["anthropic", "Anthropic (Claude)"], ["openai", "OpenAI"], ["openai_compatible", "Other, OpenAI-compatible (Ollama, Groq, vLLM…)"]] },
    { name: "api_key", label: "API key", secret: true, show: notMock("provider") }, { name: "base_url", label: "Base URL", hint: "Leave empty for the provider's own address. Ollama on this computer: http://host.docker.internal:11434/v1", show: notMock("provider") },
    { name: "understanding_model", label: "Model for understanding messages", hint: "Runs on every message. A small, fast model works well.", show: notMock("provider") }, { name: "reply_model", label: "Model for replies and summaries", show: notMock("provider") },
    { name: "understanding_input_price", label: "Understanding: input price", hint: "USD per million tokens, for the cost page only", kind: "number", show: notMock("provider") }, { name: "understanding_output_price", label: "Understanding: output price", kind: "number", show: notMock("provider") },
    { name: "reply_input_price", label: "Replies: input price", kind: "number", show: notMock("provider") }, { name: "reply_output_price", label: "Replies: output price", kind: "number", show: notMock("provider") }] },
  { key: "transcription", title: "Voice messages", about: "Turns voice messages into text, using any service with OpenAI's transcription API.", fields: [
    { name: "provider", label: "Service", options: [["mock", "Offline test"], ["openai_compatible", "OpenAI-compatible"], ["disabled", "Off (ask customers to type)"]] }, { name: "base_url", label: "Base URL", show: notMock("provider") }, { name: "model", label: "Model", show: notMock("provider") },
    { name: "api_key", label: "API key", secret: true, show: notMock("provider") }, { name: "price_per_minute", label: "Price per minute (USD)", kind: "number", show: notMock("provider") }] },
  { key: "google_calendar", title: "Google Calendar", about: "Appointments are copied to your calendar, and events there block booking. Create a service account, then share your calendar with its email and allow it to change events.", fields: [
    { name: "enabled", label: "Use Google Calendar", kind: "check", hint: "If Google cannot be reached, the AI does not offer times and calls in your team." }, { name: "calendar_id", label: "Calendar ID", hint: "In the calendar's settings, under Integrate calendar" }, { name: "service_account_json", label: "Service account key (JSON)", kind: "area", secret: true }] },
  { key: "crm", title: "CRM", about: "Sends each new or changed lead as JSON to a web address, such as a Zapier, Make or n8n webhook.", fields: [
    { name: "enabled", label: "Send leads", kind: "check" }, { name: "webhook_url", label: "Webhook address" }, { name: "signing_secret", label: "Signing secret", secret: true, hint: "Optional. Adds an X-Signature-256 header (HMAC SHA-256)." }] },
];

export default function Integrations() {
  const { data, error, reload } = useApi<Integration[]>("/integrations");
  return (
    <Page title="Integrations" about="Keys are stored encrypted and never shown again.">
      <Loaded data={data} error={error}>{(items) => <div className="space-y-6">{SPECS.map((spec) => { const item = items.find((i) => i.key === spec.key); return item && <Editor key={spec.key} spec={spec} item={item} onSaved={reload} />; })}</div>}</Loaded>
    </Page>
  );
}

function Editor({ spec, item, onSaved }: { spec: (typeof SPECS)[number]; item: Integration; onSaved: () => Promise<void> }) {
  const [config, setConfig] = useState(item.config);
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [token, setToken] = useState("");
  const action = useAction();
  const save = () => action.run(async () => { setResult(null); await api(`/integrations/${spec.key}`, "PUT", { config, secrets }); setSecrets({}); setResult({ ok: true, message: "Saved" }); await onSaved(); });
  return (
    <Card title={spec.title}>
      <p className="mb-4 max-w-3xl text-muted">{spec.about}</p>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="grid gap-4 sm:grid-cols-2">{spec.fields.filter((f) => !f.show || f.show(config)).map((f) => {
          if (f.secret) {
            const props = { label: f.label, hint: f.hint, placeholder: item.secrets[f.name] ? "Saved. Enter a new value to replace it" : "Not set", value: secrets[f.name] ?? "", autoComplete: "off", onChange: (e: { target: { value: string } }) => setSecrets({ ...secrets, [f.name]: e.target.value }) };
            return f.kind === "area" ? <div key={f.name} className="sm:col-span-2"><TextArea {...props} rows={4} /></div> : <Input key={f.name} type="password" {...props} />;
          }
          const value = config[f.name];
          if (f.kind === "check") return <div key={f.name} className="sm:col-span-2"><Check label={f.label} hint={f.hint} checked={Boolean(value)} onChange={(e) => setConfig({ ...config, [f.name]: e.target.checked })} /></div>;
          if (f.options) return <Select key={f.name} label={f.label} options={f.options} value={String(value)} onChange={(e) => setConfig({ ...config, [f.name]: e.target.value })} />;
          return <Input key={f.name} label={f.label} hint={f.hint} type={f.kind === "number" ? "number" : "text"} step="any" min={0} value={String(value)} onChange={(e) => setConfig({ ...config, [f.name]: f.kind === "number" ? Number(e.target.value) : e.target.value })} />;
        })}</div>
        {spec.key === "whatsapp" && <div className="rounded-md bg-sunken p-4">
          <p className="font-medium">Webhook</p><p className="mt-1">In your Meta app, set the callback address to <code className="break-all">{typeof window === "undefined" ? "" : window.location.origin}/webhook/whatsapp</code> and subscribe to <code>messages</code>. It must be a public https address.</p>
          <div className="mt-3 flex flex-wrap items-center gap-3"><Button disabled={action.busy} onClick={() => action.run(async () => { setToken((await api<{ verify_token: string }>("/integrations/whatsapp/verify-token", "POST")).verify_token); await onSaved(); })}>{item.secrets.verify_token ? "Replace verify token" : "Create verify token"}</Button>
            {token ? <span>Copy it now, it is shown once: <code className="break-all font-semibold">{token}</code></span> : item.secrets.verify_token && <span className="text-muted">A verify token is saved.</span>}</div>
        </div>}
        <Notice>{action.error}</Notice>{result && !action.error && <Notice tone={result.ok ? "good" : "bad"}>{result.message}</Notice>}
        <div className="flex gap-2"><Button type="submit" tone="primary" disabled={action.busy}>Save</Button><Button disabled={action.busy} onClick={() => action.run(async () => { setResult(null); setResult(await api(`/integrations/${spec.key}/test`, "POST")); })}>Test saved settings</Button></div>
      </form>
    </Card>
  );
}
