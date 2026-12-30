"use client";
import Link from "next/link";
import { useState } from "react";
import { Badge, Button, Card, Empty, Input, Loaded, Page, Table } from "@/components/ui";
import { useApi } from "@/lib/api";
import { ago, LANGUAGES, words } from "@/lib/format";
import type { Customer } from "@/lib/types";

const SIZE = 50;
const consentTone = { opted_in: "good", opted_out: "bad", unknown: "plain" } as const;

export default function Customers() {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const { data, error } = useApi<{ total: number; items: (Customer & { last_message_at: string | null })[] }>(`/customers?${new URLSearchParams({ search, limit: String(SIZE), offset: String(page * SIZE) })}`);
  return (
    <Page title="Customers" about="Everyone who has written to you or been booked by staff.">
      <Card>
        <div className="mb-4 max-w-sm"><Input label="Search" hideLabel type="search" placeholder="Search name, number or email" value={search} onChange={(e) => { setSearch(e.target.value); setPage(0); }} /></div>
        <Loaded data={data} error={error}>{({ items, total }) => items.length ? (
          <>
            <Table head={["Name", "Number", "Language", "Messages consent", "Last message"]}>{items.map((c) => (
              <tr key={c.id}>
                <td><Link href={`/customers/${c.id}`} className="font-medium text-accent hover:underline">{c.label}</Link></td>
                <td>{c.phone ? `+${c.phone}` : "Hidden"}</td><td>{LANGUAGES[c.language] ?? "–"}</td>
                <td><Badge tone={consentTone[c.opt_in_status]}>{c.opt_in_status === "unknown" ? "Not asked" : words(c.opt_in_status)}</Badge></td><td>{ago(c.last_message_at) || "–"}</td>
              </tr>))}
            </Table>
            {total > SIZE && <div className="mt-4 flex items-center justify-between"><span className="text-muted">{page * SIZE + 1}–{Math.min(total, (page + 1) * SIZE)} of {total}</span>
              <span className="flex gap-2"><Button disabled={!page} onClick={() => setPage(page - 1)}>Previous</Button><Button disabled={(page + 1) * SIZE >= total} onClick={() => setPage(page + 1)}>Next</Button></span></div>}
          </>
        ) : <Empty>{search ? "No customer matches." : "No customers yet."}</Empty>}</Loaded>
      </Card>
    </Page>
  );
}
