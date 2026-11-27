"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { safeHref } from "@/lib/api";
import { humanBytes } from "@/lib/format";
import type { Preview } from "@/lib/types";

/** Everything a person needs to decide whether to download one dataset. */
export function PreviewCard({ p }: { p: Preview }) {
  const href = safeHref(p.url);
  const more = p.size_is_lower_bound ? "+" : "";
  if (p.error) {
    return (
      <Card data-testid="preview-card">
        <CardHeader>
          <CardTitle className="text-base">{p.name ?? `Dataset ${p.dataset_id}`}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p className="text-destructive">{p.error}</p>
          {href && (
            <a href={href} target="_blank" rel="noopener noreferrer" className="underline">
              Open the dataset page
            </a>
          )}
        </CardContent>
      </Card>
    );
  }

  const about = p.about;
  const stats = Object.entries(about?.stats ?? {}).map(([k, v]) => `${k}: ${typeof v === "number" ? v.toLocaleString() : v}`);
  const meta = [about?.owner && `by ${about.owner}`, about?.updated && `updated ${about.updated}`, ...stats].filter(Boolean);

  return (
    <Card data-testid="preview-card">
      <CardHeader>
        <CardTitle className="text-base">{p.name}</CardTitle>
        {href && (
          <a href={href} target="_blank" rel="noopener noreferrer" className="text-sm underline">
            Open the dataset page
          </a>
        )}
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {about?.title && about.title.trim() !== p.name && <p className="text-muted-foreground">Listed as: {about.title}</p>}
        {about?.description && <p>{about.description}</p>}
        {meta.length > 0 && <p className="text-muted-foreground">{meta.join(" · ")}</p>}
        {about?.tags && about.tags.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {about.tags.map((t) => (
              <Badge key={t} variant="outline">
                {t}
              </Badge>
            ))}
          </div>
        )}
        <p className="font-medium">
          {p.source}: {(p.file_count ?? 0).toLocaleString()}
          {more} files, {humanBytes(p.total_bytes)}
          {more}, license: {p.license || "not stated"}
        </p>
        {p.exceeds_limit && (
          <p className="text-destructive">Larger than the {humanBytes(p.limit_bytes)} limit, so it can&apos;t be downloaded.</p>
        )}

        {p.summary && (
          <div className="space-y-1">
            <p className="text-xs font-semibold uppercase text-muted-foreground">
              What is inside ({p.summary.data_file_count.toLocaleString()} of {(p.file_count ?? 0).toLocaleString()}
              {more} files look like data)
            </p>
            <div className="overflow-x-auto">
              <table className="text-sm">
                <thead>
                  <tr className="text-left text-muted-foreground">
                    <th className="pr-6 font-normal">File type</th>
                    <th className="pr-6 font-normal">Files</th>
                    <th className="font-normal">Size</th>
                  </tr>
                </thead>
                <tbody>
                  {p.summary.by_type.map((t) => (
                    <tr key={t.ext}>
                      <td className="pr-6">{t.ext}</td>
                      <td className="pr-6">{t.files.toLocaleString()}</td>
                      <td>{humanBytes(t.bytes)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {p.summary.other_types > 0 && <p className="text-muted-foreground">…and {p.summary.other_types} other file types</p>}
          </div>
        )}

        {p.summary && p.summary.largest.length > 0 && (
          <details>
            <summary className="cursor-pointer text-muted-foreground">Largest files and folders</summary>
            <ul className="mt-1 list-disc pl-5 text-muted-foreground">
              {p.summary.largest.map((f) => (
                <li key={f.name}>
                  {f.name} ({humanBytes(f.size)})
                </li>
              ))}
              {p.summary.top_level.length > 1 &&
                p.summary.top_level.map((d) => (
                  <li key={d.name}>
                    {d.name} — {d.files.toLocaleString()} files
                  </li>
                ))}
            </ul>
          </details>
        )}

        {p.notes?.map((n) => (
          <p key={n} className="text-amber-700 dark:text-amber-400">
            {n}
          </p>
        ))}
      </CardContent>
    </Card>
  );
}
