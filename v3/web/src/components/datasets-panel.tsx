"use client";

import { useQueries } from "@tanstack/react-query";
import { useState } from "react";
import { RequestAccess } from "@/components/access-request";
import { PreviewCard } from "@/components/download-review";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Progress } from "@/components/ui/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api, safeHref } from "@/lib/api";
import { humanBytes } from "@/lib/format";
import type { DatasetResult, DownloadView, Preview } from "@/lib/types";

const STATUS_VARIANT = { PUBLIC: "secondary", RESTRICTED: "outline", NOT_FOUND: "destructive" } as const;
const TERMINAL = new Set(["completed", "failed", "cancelled"]);

function DownloadProgress({ ids }: { ids: string[] }) {
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: ["download", id],
      queryFn: () => api<DownloadView>(`/downloads/${id}`),
      refetchInterval: (q: { state: { data?: DownloadView } }) => (q.state.data && TERMINAL.has(q.state.data.status) ? false : 2000),
    })),
  });
  return (
    <div className="space-y-3" data-testid="download-progress">
      <h3 className="font-medium">Downloads</h3>
      {results.map(({ data }, i) =>
        !data ? (
          <p key={ids[i]} className="text-sm text-muted-foreground">Loading…</p>
        ) : (
          <div key={data.request_id} className="space-y-1 rounded-lg border p-3 text-sm">
            <div className="flex items-center gap-2">
              <span className="flex-1 font-medium">{data.name}</span>
              <Badge variant={data.status === "failed" ? "destructive" : data.status === "completed" ? "secondary" : "outline"}>
                {data.status}
              </Badge>
            </div>
            <Progress
              value={
                data.status === "completed" ? 100 : data.total_bytes ? Math.min(99, (100 * data.bytes_downloaded) / data.total_bytes) : 0
              }
            />
            <p className="text-muted-foreground">
              {data.status === "completed"
                ? `${humanBytes(data.bytes_downloaded)} downloaded`
                : `${humanBytes(data.bytes_downloaded)}${data.total_bytes ? ` of about ${humanBytes(data.total_bytes)}` : ""}`}
            </p>
            {data.location && <p>Saved to: {data.location}</p>}
            {data.error && <p className="text-destructive">{data.error}</p>}
          </div>
        ),
      )}
    </div>
  );
}

const needsRequest = (d: DatasetResult) => d.status === "RESTRICTED" || d.status === "NOT_FOUND";

export function DatasetsPanel({ jobId, datasets }: { jobId: string; datasets: DatasetResult[] }) {
  const [requesting, setRequesting] = useState<DatasetResult | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [previews, setPreviews] = useState<Preview[] | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [downloadIds, setDownloadIds] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (id: number, on: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  async function preview() {
    setBusy(true);
    setError(null);
    setAcknowledged(false);
    try {
      const r = await api<{ previews: Preview[] }>("/downloads/preview", { method: "POST", json: { dataset_ids: [...selected] } });
      setPreviews(r.previews);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const confirmable = (previews ?? []).filter((p) => p.request_id && !p.exceeds_limit).map((p) => p.request_id!);

  async function confirm() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ results: { request_id: string; status?: string; error?: string }[] }>("/downloads/confirm", {
        method: "POST",
        json: { request_ids: confirmable, acknowledge_terms: acknowledged },
      });
      const failed = r.results.filter((x) => x.error);
      if (failed.length) setError(failed.map((x) => x.error).join("; "));
      setDownloadIds((prev) => [...prev, ...r.results.filter((x) => x.status === "confirmed").map((x) => x.request_id)]);
      setPreviews(null);
      setSelected(new Set());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function cancelPreviews() {
    await Promise.all(confirmable.map((id) => api(`/downloads/${id}/cancel`, { method: "POST", json: {} }).catch(() => undefined)));
    setPreviews(null);
  }

  if (!datasets.length) {
    return <p className="text-muted-foreground">No datasets yet. They appear here as papers are read.</p>;
  }

  return (
    <div className="space-y-6">
      <div className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-8" />
              <TableHead>Dataset</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Source</TableHead>
              <TableHead>Papers</TableHead>
              <TableHead>Access</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {datasets.map((d) => {
              const href = safeHref(d.url);
              return (
                <TableRow key={d.dataset_id} data-testid="dataset-row">
                  <TableCell>
                    <Checkbox
                      aria-label={`Select ${d.name}`}
                      disabled={!d.downloadable}
                      checked={selected.has(d.dataset_id)}
                      onCheckedChange={(on) => toggle(d.dataset_id, on)}
                    />
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    <div className="font-medium">{d.name}</div>
                    {d.aliases.length > 0 && <div className="text-xs text-muted-foreground">also called: {d.aliases.join("; ")}</div>}
                    {href && (
                      <a href={href} target="_blank" rel="noopener noreferrer" className="text-xs underline">
                        {d.downloadable ? "dataset page" : "open manually"}
                      </a>
                    )}
                  </TableCell>
                  <TableCell>
                    <Badge variant={d.status ? STATUS_VARIANT[d.status] : "outline"}>{d.status ?? "resolving…"}</Badge>
                  </TableCell>
                  <TableCell>{d.source ?? "—"}</TableCell>
                  <TableCell title={d.papers.map((p) => p.title).join("\n")}>{d.papers.length}</TableCell>
                  <TableCell>
                    {needsRequest(d) ? (
                      <Button variant="outline" size="sm" onClick={() => setRequesting(d)} aria-label={`Request access to ${d.name}`}>
                        Request access
                      </Button>
                    ) : d.downloadable ? (
                      <span className="text-xs text-muted-foreground">download</span>
                    ) : (
                      <span className="text-xs text-muted-foreground">open the page</span>
                    )}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </div>
      {requesting && (
        <RequestAccess key={requesting.dataset_id} jobId={jobId} dataset={requesting} onClose={() => setRequesting(null)} />
      )}
      <div className="space-y-1">
        <Button onClick={preview} disabled={busy || selected.size === 0}>
          Preview selected downloads
        </Button>
        <p className="text-xs text-muted-foreground">
          Only PUBLIC datasets on Kaggle, HuggingFace, Zenodo or GitHub can be downloaded automatically. Previewing only
          reads file lists and licenses; nothing is downloaded.
        </p>
      </div>

      {previews && (
        <section className="space-y-4" data-testid="review">
          <h3 className="font-medium">Review before downloading</h3>
          {previews.map((p) => (
            <PreviewCard key={p.request_id ?? `err-${p.dataset_id}`} p={p} />
          ))}
          <label className="flex items-start gap-2 text-sm">
            <Checkbox checked={acknowledged} onCheckedChange={(on) => setAcknowledged(on)} aria-label="I have reviewed" />
            <span>I have reviewed the sizes, licenses and terms above and want to download these datasets.</span>
          </label>
          <div className="flex gap-2">
            <Button onClick={confirm} disabled={busy || !acknowledged || confirmable.length === 0}>
              Confirm download
            </Button>
            <Button variant="outline" onClick={cancelPreviews} disabled={busy}>
              Cancel
            </Button>
          </div>
        </section>
      )}

      {error && <p className="text-sm text-destructive">{error}</p>}
      {downloadIds.length > 0 && <DownloadProgress ids={downloadIds} />}
    </div>
  );
}
