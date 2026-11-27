"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";

const schema = z.object({
  topic: z.string().trim().min(3, "describe your project in a few words").max(500, "at most 500 characters"),
  limit: z.enum(["10", "20", "30", "50"]),
  knownPapers: z.string().max(6000).optional(),
  aiExpansion: z.boolean(),
});

export function SearchForm() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema), defaultValues: { limit: "20", aiExpansion: false } });

  const onSubmit = form.handleSubmit(async ({ topic, limit, knownPapers, aiExpansion }) => {
    setError(null);
    const known_papers = (knownPapers ?? "")
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean)
      .slice(0, 20);
    try {
      const job = await api<{ job_id: string }>("/search", {
        method: "POST",
        json: { topic, limit: Number(limit), known_papers, ai_query_expansion: aiExpansion },
      });
      await queryClient.invalidateQueries({ queryKey: ["jobs"] });
      router.push(`/jobs/${job.job_id}`);
    } catch (e) {
      setError((e as Error).message);
    }
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle level={1}>New search</CardTitle>
        <CardDescription>
          Describe your project. We find related papers, read them, and list the datasets they used and where to get
          them. Nothing is downloaded until you confirm.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={onSubmit} className="space-y-5" noValidate>
          <div className="space-y-1.5">
            <Label htmlFor="topic">Project keywords or description</Label>
            <Textarea
              id="topic"
              rows={3}
              placeholder="e.g. hybrid quantum machine learning and hardware security for EV battery management"
              aria-invalid={!!form.formState.errors.topic}
              {...form.register("topic")}
            />
            {form.formState.errors.topic && <p className="text-sm text-destructive">{form.formState.errors.topic.message}</p>}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="knownPapers">Papers you already know (optional)</Label>
            <Textarea
              id="knownPapers"
              rows={3}
              placeholder={"One per line: a DOI, a doi.org link, or the exact title\n10.3390/app15179452"}
              {...form.register("knownPapers")}
            />
            <p className="text-xs text-muted-foreground">
              These are always included, and their references and citations are followed to find related work.
            </p>
          </div>
          <div className="space-y-1">
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-0.5" {...form.register("aiExpansion")} />
              <span>Use AI to suggest extra search phrases (off by default)</span>
            </label>
            <p className="pl-6 text-xs text-muted-foreground">
              If you tick this, your project description is sent to Google Gemini (or Groq if Gemini is busy) to suggest
              more phrases. Free-tier AI providers may keep and use what they receive. Either way, the description is
              sent as a search query to the paper indexes OpenAlex and Semantic Scholar. More in{" "}
              <Link href="/privacy" className="underline">
                privacy
              </Link>
              .
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-4">
            <div className="space-y-1.5">
              <Label htmlFor="limit">Papers to read</Label>
              <select id="limit" className="h-8 rounded-lg border bg-background px-2 text-sm" {...form.register("limit")}>
                {["10", "20", "30", "50"].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </div>
            <Button type="submit" disabled={form.formState.isSubmitting}>
              {form.formState.isSubmitting ? "Starting…" : "Search"}
            </Button>
          </div>
          {error && (
            <Alert variant="destructive">
              <AlertDescription>{error}</AlertDescription>
            </Alert>
          )}
        </form>
      </CardContent>
    </Card>
  );
}
