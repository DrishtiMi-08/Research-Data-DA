"use client";

import Link from "next/link";
import { useMe } from "@/components/auth";
import { SearchForm } from "@/components/search-form";
import { buttonVariants } from "@/components/ui/button";

export default function Home() {
  const { data: user, isPending } = useMe();
  if (isPending) return <p className="text-muted-foreground">Loading…</p>;
  if (user) return <SearchForm />;

  return (
    <section className="mx-auto max-w-2xl space-y-6 py-10 text-center">
      <h1 className="text-3xl font-semibold tracking-tight">From a research topic to the data on your machine</h1>
      <p className="text-muted-foreground">
        Describe your project. We find the related papers, read them, list the datasets they used, find where each one
        can be downloaded, and fetch the public ones once you approve.
      </p>
      <div className="flex justify-center gap-3">
        <Link href="/signup" className={buttonVariants()}>
          Create an account
        </Link>
        <Link href="/login" className={buttonVariants({ variant: "outline" })}>
          Sign in
        </Link>
      </div>
    </section>
  );
}
