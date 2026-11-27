"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { DraftEditor, NEVER_SENT_NOTE } from "@/components/access-request";
import { RequireAuth } from "@/components/auth";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import type { AccessRequest } from "@/lib/types";

function Requests() {
  const { data, isPending, error } = useQuery({
    queryKey: ["access-requests"],
    queryFn: () => api<{ requests: AccessRequest[] }>("/access-requests"),
  });
  if (isPending) return <p className="text-muted-foreground">Loading…</p>;
  if (error) return <p className="text-destructive">{error.message}</p>;
  if (!data.requests.length) {
    return (
      <p className="text-muted-foreground">
        No requests yet. Open a search, go to Datasets, and choose “Request access” on a restricted dataset.
      </p>
    );
  }
  return (
    <ul className="space-y-3">
      {data.requests.map((r) => (
        <li key={r.id}>
          <details className="rounded-lg border" data-testid="request-item">
            <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-4 py-3">
              <span className="flex-1 font-medium">{r.dataset_name}</span>
              <span className="text-sm text-muted-foreground">{r.to_email ?? "no recipient yet"}</span>
              <Badge variant={r.status === "sent" ? "secondary" : "outline"}>{r.status}</Badge>
              <span className="text-xs text-muted-foreground">{new Date(r.updated_at).toLocaleString()}</span>
            </summary>
            <div className="space-y-2 px-4 pb-4">
              {r.job_id ? (
                <Link href={`/jobs/${r.job_id}`} className="text-xs underline">
                  Back to the search
                </Link>
              ) : (
                <p className="text-xs text-muted-foreground">The search this came from was deleted.</p>
              )}
              <DraftEditor draft={r} />
            </div>
          </details>
        </li>
      ))}
    </ul>
  );
}

export default function RequestsPage() {
  return (
    <RequireAuth>
      <h1 className="mb-1 text-xl font-semibold">Access requests</h1>
      <p className="mb-4 text-sm text-muted-foreground">{NEVER_SENT_NOTE} Only you can see these drafts.</p>
      <Requests />
    </RequireAuth>
  );
}
