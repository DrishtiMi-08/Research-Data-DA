"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useMe } from "@/components/auth";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { asPlainText, gmailComposeUrl, MAILTO_SAFE_LENGTH, mailtoUrl } from "@/lib/compose";
import type { AccessRequest, DatasetContacts, DatasetResult } from "@/lib/types";
import { cn } from "@/lib/utils";

const STATUS_LABEL = { draft: "draft", opened: "opened in mail", sent: "sent" } as const;

export const NEVER_SENT_NOTE =
  "This site never sends email. These buttons open your own mail program with the draft filled in; you check it and press send there.";

/** Edit a saved draft and hand it to the user's own mail program. */
export function DraftEditor({ draft, onDeleted }: { draft: AccessRequest; onDeleted?: () => void }) {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState(draft);
  const [to, setTo] = useState(draft.to_email ?? "");
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [note, setNote] = useState<{ text: string; error?: boolean } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const current = { to_email: to.trim() || null, subject, body };
  const dirty = current.to_email !== saved.to_email || subject !== saved.subject || body !== saved.body;
  const mailto = mailtoUrl(current);

  async function update(changes: Record<string, unknown>, done?: string) {
    try {
      const next = await api<AccessRequest>(`/access-requests/${saved.id}`, { method: "POST", json: changes });
      setSaved(next);
      await queryClient.invalidateQueries({ queryKey: ["access-requests"] });
      if (done) setNote({ text: done });
    } catch (e) {
      setNote({ text: (e as Error).message, error: true });
    }
  }

  const save = () => update(current, "Saved.");
  // Keep the stored copy identical to what was handed to the mail program.
  const handedOff = () => update({ ...(dirty ? current : {}), ...(saved.status === "draft" ? { status: "opened" } : {}) });

  async function copy() {
    try {
      await navigator.clipboard.writeText(asPlainText(current));
      setNote({ text: "Copied to the clipboard." });
    } catch {
      setNote({ text: "Your browser blocked the clipboard; select the text and copy it instead.", error: true });
    }
  }

  async function remove() {
    try {
      await api(`/access-requests/${saved.id}`, { method: "DELETE" });
      await queryClient.invalidateQueries({ queryKey: ["access-requests"] });
      onDeleted?.();
    } catch (e) {
      setNote({ text: (e as Error).message, error: true });
    }
  }

  return (
    <div className="space-y-3 rounded-lg border p-4" data-testid="draft-editor">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="flex-1 font-medium">Request for {saved.dataset_name}</h4>
        <Badge variant={saved.status === "sent" ? "secondary" : "outline"} data-testid="draft-status">
          {STATUS_LABEL[saved.status]}
        </Badge>
      </div>
      {saved.paper_title && <p className="text-xs text-muted-foreground">Citing: {saved.paper_title}</p>}
      <div className="space-y-1.5">
        <Label htmlFor={`to-${saved.id}`}>To</Label>
        <Input id={`to-${saved.id}`} type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="the author's email" />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`subject-${saved.id}`}>Subject</Label>
        <Input id={`subject-${saved.id}`} value={subject} onChange={(e) => setSubject(e.target.value)} />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor={`body-${saved.id}`}>Message</Label>
        <Textarea id={`body-${saved.id}`} rows={14} value={body} onChange={(e) => setBody(e.target.value)} />
      </div>
      <p className="text-xs text-muted-foreground">{NEVER_SENT_NOTE}</p>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" onClick={save} disabled={!dirty}>
          Save changes
        </Button>
        <a className={cn(buttonVariants())} href={gmailComposeUrl(current)} target="_blank" rel="noopener noreferrer" onClick={handedOff}>
          Open in Gmail
        </a>
        <a className={cn(buttonVariants({ variant: "outline" }))} href={mailto} onClick={handedOff}>
          Open in mail app
        </a>
        <Button variant="outline" onClick={copy}>
          Copy
        </Button>
        {saved.status === "sent" ? (
          <Button variant="outline" onClick={() => update({ status: "draft" }, "Marked as not sent.")}>
            Mark as not sent
          </Button>
        ) : (
          <Button variant="outline" onClick={() => update({ ...(dirty ? current : {}), status: "sent" }, "Marked as sent.")}>
            I sent it
          </Button>
        )}
        {confirmDelete ? (
          <Button variant="destructive" onClick={remove}>
            Delete this draft
          </Button>
        ) : (
          <Button variant="ghost" onClick={() => setConfirmDelete(true)}>
            Delete…
          </Button>
        )}
      </div>
      {mailto.length > MAILTO_SAFE_LENGTH && (
        <p className="text-xs text-muted-foreground">
          This message is long; some desktop mail programs cut off long links. If yours does, use Copy instead.
        </p>
      )}
      {note && <p className={note.error ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>{note.text}</p>}
    </div>
  );
}

/** Who to ask for a restricted dataset, and a draft request to them. */
export function RequestAccess({ jobId, dataset, onClose }: { jobId: string; dataset: DatasetResult; onClose: () => void }) {
  const { data: user } = useMe();
  const contacts = useQuery({
    queryKey: ["contacts", jobId, dataset.dataset_id],
    queryFn: () => api<DatasetContacts>(`/jobs/${jobId}/datasets/${dataset.dataset_id}/contacts`),
  });
  const [recipient, setRecipient] = useState<string>("");
  const [other, setOther] = useState("");
  const [paperDoi, setPaperDoi] = useState<string>("");
  const [name, setName] = useState(user?.name ?? "");
  const [affiliation, setAffiliation] = useState("");
  const [purpose, setPurpose] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<AccessRequest | null>(null);

  if (contacts.isPending) return <p className="text-sm text-muted-foreground">Loading contacts…</p>;
  if (contacts.error) return <p className="text-sm text-destructive">{contacts.error.message}</p>;

  const papers = contacts.data.papers;
  const emails = [...new Map(papers.flatMap((p) => p.emails).map((e) => [e.email, e])).values()];
  const to = recipient === "other" ? other.trim() : recipient;
  const canCreate = name.trim().length > 0 && purpose.trim().length >= 10 && !busy;

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<AccessRequest>("/access-requests", {
        method: "POST",
        json: {
          job_id: jobId,
          dataset_id: dataset.dataset_id,
          paper_doi: paperDoi || null,
          to_email: to || null,
          sender_name: name.trim(),
          affiliation: affiliation.trim() || null,
          purpose: purpose.trim(),
        },
      });
      setDraft(r);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4 rounded-lg border p-4" data-testid="request-access">
      <div className="flex items-center gap-2">
        <h3 className="flex-1 font-medium">Request access to {dataset.name}</h3>
        <Button variant="ghost" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>

      <div className="space-y-3">
        <h4 className="text-sm font-medium">Who to ask</h4>
        {papers.map((p) => (
          <div key={p.paper_doi ?? p.paper_title} className="space-y-1 text-sm">
            <p className="font-medium">
              {p.paper_title ?? "Untitled paper"}
              {p.paper_year ? ` (${p.paper_year})` : ""}
            </p>
            {p.access_phrases.length > 0 && <p className="text-muted-foreground">The paper says the data is available “{p.access_phrases.join("”, “")}”.</p>}
            {p.emails.length > 0 ? (
              <ul className="space-y-1" data-testid="contact-emails">
                {p.emails.map((e) => (
                  <li key={e.email} className="flex flex-wrap items-center gap-2">
                    <span className="font-mono">{e.email}</span>
                    {e.corresponding && <Badge variant="secondary">corresponding author</Badge>}
                    <span className="text-xs text-muted-foreground">from the {e.where}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground">
                No email address is printed in what we could read of this paper
                {p.authors.length ? `. Authors: ${p.authors.join(", ")}` : ""}. Check the paper&apos;s first page or the
                authors&apos; university pages.
              </p>
            )}
          </div>
        ))}
        <p className="text-xs text-muted-foreground">
          Addresses are copied exactly as printed in the papers. We never guess or generate an address.
        </p>
      </div>

      {draft ? (
        <DraftEditor draft={draft} onDeleted={() => setDraft(null)} />
      ) : (
        <div className="space-y-3">
          <h4 className="text-sm font-medium">Write the request</h4>
          <fieldset className="space-y-1 text-sm">
            <legend className="mb-1">Send it to</legend>
            {emails.map((e) => (
              <label key={e.email} className="flex items-center gap-2">
                <input type="radio" name="recipient" value={e.email} checked={recipient === e.email} onChange={() => setRecipient(e.email)} />
                {e.email}
              </label>
            ))}
            <label className="flex items-center gap-2">
              <input type="radio" name="recipient" value="other" checked={recipient === "other"} onChange={() => setRecipient("other")} />
              Someone else
            </label>
            {recipient === "other" && (
              <Input aria-label="Recipient email" type="email" value={other} onChange={(e) => setOther(e.target.value)} placeholder="name@university.edu" />
            )}
            <label className="flex items-center gap-2">
              <input type="radio" name="recipient" value="" checked={recipient === ""} onChange={() => setRecipient("")} />
              Decide later
            </label>
          </fieldset>
          {papers.length > 1 && (
            <div className="space-y-1.5">
              <Label htmlFor="cite">Paper to mention</Label>
              <select id="cite" className="h-8 w-full rounded-lg border bg-background px-2 text-sm" value={paperDoi} onChange={(e) => setPaperDoi(e.target.value)}>
                {papers.map((p, i) => (
                  <option key={p.paper_doi ?? i} value={i === 0 ? "" : (p.paper_doi ?? "")}>
                    {p.paper_title}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="sender">Your name</Label>
              <Input id="sender" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="affiliation">Affiliation (optional)</Label>
              <Input id="affiliation" value={affiliation} onChange={(e) => setAffiliation(e.target.value)} maxLength={200} placeholder="University, lab or company" />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="purpose">What you will use the data for</Label>
            <Textarea
              id="purpose"
              rows={3}
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
              maxLength={1500}
              placeholder="e.g. I am building a hybrid quantum ML model to predict EV battery health for my final-year project."
            />
            <p className="text-xs text-muted-foreground">
              The draft is filled in from a fixed template on our server. Your name, affiliation and purpose are not sent
              to any AI service.
            </p>
          </div>
          <Button onClick={create} disabled={!canCreate}>
            {busy ? "Creating…" : "Create draft"}
          </Button>
          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
      )}
    </section>
  );
}
