"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { RequireAuth } from "@/components/auth";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import { JOB_PHASE } from "@/lib/format";
import type { JobView } from "@/lib/types";

function JobList() {
  const { data, isPending, error } = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<{ jobs: JobView[] }>("/jobs"),
  });
  if (isPending) return <p className="text-muted-foreground">Loading…</p>;
  if (error) return <p className="text-destructive">{error.message}</p>;
  if (!data.jobs.length) {
    return (
      <p className="text-muted-foreground">
        No searches yet. <Link href="/" className="underline">Start one</Link>.
      </p>
    );
  }
  return (
    <ul className="divide-y rounded-lg border">
      {data.jobs.map((j) => (
        <li key={j.job_id}>
          <Link href={`/jobs/${j.job_id}`} className="flex flex-wrap items-center gap-3 px-4 py-3 hover:bg-muted">
            <span className="flex-1 font-medium">{j.topic}</span>
            <span className="text-sm text-muted-foreground">
              {j.papers_done}/{j.papers_total} papers
            </span>
            <Badge variant={j.status === "failed" ? "destructive" : j.status === "completed" ? "secondary" : "outline"}>
              {JOB_PHASE[j.status] ?? j.status}
            </Badge>
            {j.created_at && <span className="text-xs text-muted-foreground">{new Date(j.created_at).toLocaleString()}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

export default function JobsPage() {
  return (
    <RequireAuth>
      <h1 className="mb-4 text-xl font-semibold">My searches</h1>
      <JobList />
    </RequireAuth>
  );
}
