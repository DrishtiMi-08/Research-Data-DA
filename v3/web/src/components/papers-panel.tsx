"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, safeHref } from "@/lib/api";
import { authorList, percent } from "@/lib/format";
import type { Paper } from "@/lib/types";

function AddPapers({ jobId }: { jobId: string }) {
  const queryClient = useQueryClient();
  const [reference, setReference] = useState("");
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: ["job", jobId] });

  async function addByReference() {
    if (!reference.trim()) return;
    setBusy(true);
    setMessage({ text: "Looking it up…" });
    try {
      const r = await api<{ title: string }>(`/jobs/${jobId}/papers`, { method: "POST", json: { reference: reference.trim() } });
      setMessage({ text: `Added: ${r.title}` });
      setReference("");
      await refresh();
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true });
    } finally {
      setBusy(false);
    }
  }

  async function upload() {
    const file = fileRef.current?.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage({ text: `Uploading ${file.name}…` });
    const form = new FormData();
    form.append("file", file);
    try {
      const r = await api<{ title: string; doi: string | null }>(`/jobs/${jobId}/uploads`, { method: "POST", form });
      setMessage({ text: `Uploaded: ${r.title}${r.doi ? ` (${r.doi})` : ""}` });
      if (fileRef.current) fileRef.current.value = "";
      await refresh();
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 rounded-lg border p-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-64 flex-1 space-y-1.5">
          <Label htmlFor="addRef">Add a paper you know (DOI or exact title)</Label>
          <Input
            id="addRef"
            value={reference}
            onChange={(e) => setReference(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && addByReference()}
            placeholder="10.1109/… or the paper's title"
          />
        </div>
        <Button variant="outline" onClick={addByReference} disabled={busy || !reference.trim()}>
          Add paper
        </Button>
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-64 flex-1 space-y-1.5">
          <Label htmlFor="pdf">Upload a paper&apos;s PDF (for papers the publisher blocks us from reading)</Label>
          <Input id="pdf" ref={fileRef} type="file" accept="application/pdf" />
        </div>
        <Button variant="outline" onClick={upload} disabled={busy}>
          Upload PDF
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">
        The PDF is stored privately with this search and deleted when you delete the search or your account. To find
        dataset names, passages about data and methods (not the whole file) are sent to Google Gemini or Groq. Don&apos;t
        upload anything you are not allowed to share with those services.
      </p>
      {message && <p className={message.error ? "text-sm text-destructive" : "text-sm text-muted-foreground"}>{message.text}</p>}
    </div>
  );
}

function ReadBadge({ paper }: { paper: Paper }) {
  if (paper.status === "pending") return <Badge variant="outline">reading…</Badge>;
  if (paper.status === "failed") return <Badge variant="destructive">failed</Badge>;
  if (paper.text_used === "full text") return <Badge variant="secondary">full text</Badge>;
  if (paper.text_used === "abstract") return <Badge variant="outline">abstract only</Badge>;
  return <Badge variant="outline">no text</Badge>;
}

export function PapersPanel({ jobId, papers }: { jobId: string; papers: Paper[] }) {
  return (
    <div className="space-y-4">
      <AddPapers jobId={jobId} />
      <p className="text-sm text-muted-foreground">
        Sorted by relevance to your description. Datasets are often named only in the full text, so &quot;abstract
        only&quot; papers may be missing some.
      </p>
      <ol className="space-y-3">
        {papers.map((p, i) => {
          const href = safeHref(p.url);
          return (
            <li key={`${p.doi ?? p.title}-${i}`} className="rounded-lg border p-3" data-testid="paper">
              <div className="flex flex-wrap items-start gap-2">
                <span className="text-sm text-muted-foreground">{i + 1}.</span>
                <div className="min-w-0 flex-1 space-y-1">
                  {href ? (
                    <a href={href} target="_blank" rel="noopener noreferrer" className="font-medium hover:underline">
                      {p.title ?? "(untitled)"}
                    </a>
                  ) : (
                    <span className="font-medium">{p.title ?? "(untitled)"}</span>
                  )}
                  <p className="text-sm text-muted-foreground">
                    {[authorList(p.authors), p.venue, p.year].filter(Boolean).join(" · ")}
                  </p>
                  {p.found_by && <p className="text-xs text-muted-foreground">found by: {p.found_by}</p>}
                  <p className="text-sm">
                    <span className="text-muted-foreground">Datasets named: </span>
                    {p.status === "failed"
                      ? <span className="text-destructive">{p.error ?? "could not be read"}</span>
                      : p.datasets.length
                        ? p.datasets.join("; ")
                        : p.status === "pending" ? "…" : "none"}
                  </p>
                  {p.abstract && (
                    <details className="text-sm">
                      <summary className="cursor-pointer text-muted-foreground">Abstract</summary>
                      <p className="mt-1">{p.abstract}</p>
                    </details>
                  )}
                </div>
                <div className="flex flex-col items-end gap-1">
                  <ReadBadge paper={p} />
                  {p.relevance != null && <span className="text-xs text-muted-foreground">relevance {percent(p.relevance)}</span>}
                </div>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
