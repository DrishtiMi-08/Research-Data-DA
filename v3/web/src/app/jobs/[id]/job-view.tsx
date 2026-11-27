"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { RequireAuth } from "@/components/auth";
import { DatasetsPanel } from "@/components/datasets-panel";
import { PapersPanel } from "@/components/papers-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, ApiError } from "@/lib/api";
import { JOB_PHASE } from "@/lib/format";
import type { DatasetResult, JobView, Paper } from "@/lib/types";

const running = (status?: string) => status !== "completed" && status !== "failed";

/** Removes the search, its papers, results and uploaded PDFs. Drafts written
 * from it stay (they are the user's own text) and are deleted separately. */
function DeleteSearch({ id }: { id: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    try {
      await api(`/jobs/${id}`, { method: "DELETE" });
      queryClient.removeQueries({ queryKey: ["job", id] });
      await queryClient.invalidateQueries({ queryKey: ["jobs"] });
      router.push("/jobs");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      {confirming ? (
        <>
          <span>Delete this search, its results and any PDFs you uploaded to it?</span>
          <Button variant="destructive" size="sm" onClick={remove}>
            Delete search
          </Button>
          <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>
            Keep it
          </Button>
        </>
      ) : (
        <Button variant="ghost" size="sm" onClick={() => setConfirming(true)}>
          Delete this search…
        </Button>
      )}
      {error && <span className="text-destructive">{error}</span>}
    </div>
  );
}

function Results({ id }: { id: string }) {
  const papers = useQuery({
    queryKey: ["job", id, "papers"],
    queryFn: () => api<JobView & { papers: Paper[] }>(`/jobs/${id}/papers`),
    refetchInterval: (q) => (running(q.state.data?.status) ? 3000 : false),
    retry: (count, e) => !(e instanceof ApiError && e.status === 404) && count < 2,
  });
  const results = useQuery({
    queryKey: ["job", id, "results"],
    queryFn: () => api<JobView & { datasets: DatasetResult[] }>(`/jobs/${id}/results`),
    refetchInterval: () => (running(papers.data?.status) ? 3000 : false),
    enabled: !!papers.data,
  });

  if (papers.isPending) return <p className="text-muted-foreground">Loading…</p>;
  if (papers.error) {
    return papers.error instanceof ApiError && papers.error.status === 404 ? (
      <p>
        Search not found. <Link href="/jobs" className="underline">Back to my searches</Link>
      </p>
    ) : (
      <p className="text-destructive">{papers.error.message}</p>
    );
  }

  const job = papers.data;
  const pct = job.papers_total ? (100 * job.papers_done) / job.papers_total : 0;
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-xl font-semibold">{job.topic}</h1>
        <div className="flex items-center gap-3 text-sm">
          <Badge variant={job.status === "failed" ? "destructive" : job.status === "completed" ? "secondary" : "outline"} data-testid="job-status">
            {JOB_PHASE[job.status] ?? job.status}
          </Badge>
          <span className="text-muted-foreground">
            {job.papers_done}/{job.papers_total} papers read{job.papers_failed ? `, ${job.papers_failed} failed` : ""}
          </span>
        </div>
        {running(job.status) && <Progress value={pct} />}
        {job.error && <p className="text-sm text-destructive">{job.error}</p>}
        <DeleteSearch id={id} />
        {job.queries.length > 0 && (
          <details className="text-sm text-muted-foreground">
            <summary className="cursor-pointer">How this search ran</summary>
            <ul className="mt-1 list-disc pl-5">
              {job.queries.map((q) => (
                <li key={q}>{q}</li>
              ))}
            </ul>
          </details>
        )}
      </div>

      <Tabs defaultValue="papers">
        <TabsList>
          <TabsTrigger value="papers">Research papers ({job.papers.length})</TabsTrigger>
          <TabsTrigger value="datasets">Datasets ({results.data?.datasets.length ?? 0})</TabsTrigger>
        </TabsList>
        <TabsContent value="papers" className="pt-4">
          <PapersPanel jobId={id} papers={job.papers} />
        </TabsContent>
        <TabsContent value="datasets" className="pt-4">
          <DatasetsPanel jobId={id} datasets={results.data?.datasets ?? []} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

export function JobPageView({ id }: { id: string }) {
  return (
    <RequireAuth>
      <Results id={id} />
    </RequireAuth>
  );
}
