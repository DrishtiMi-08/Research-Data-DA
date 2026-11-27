"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { RequireAuth, useMe, useSignOut } from "@/components/auth";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, API_BASE, setCsrfToken } from "@/lib/api";

const LABEL: Record<string, string> = { google: "Google", github: "GitHub", orcid: "ORCID" };

function Providers() {
  const { data: user } = useMe();
  const queryClient = useQueryClient();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const { data: available } = useQuery({
    queryKey: ["providers"],
    queryFn: () => api<{ password: boolean; oauth: string[] }>("/auth/providers"),
    staleTime: Infinity,
  });
  if (!user) return null;
  const linked = new Set(user.providers);
  const all = [...new Set([...(available?.oauth ?? []), ...user.providers])];

  async function link(provider: string) {
    setError(null);
    try {
      const r = await api<{ start: string }>(`/auth/oauth/${provider}/link`, { method: "POST", json: {} });
      // An API route behind the /api proxy, not a page: OAuth needs a full-page redirect to the provider.
      // eslint-disable-next-line @next/next/no-location-assign-relative-destination
      window.location.assign(`${API_BASE}${r.start}`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function unlink(provider: string) {
    setError(null);
    try {
      await api(`/auth/oauth/${provider}`, { method: "DELETE" });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Sign-in methods</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {params.get("linked") && <p className="text-green-700">Linked {LABEL[params.get("linked")!] ?? params.get("linked")}.</p>}
        <div className="flex items-center gap-2">
          <span className="flex-1">Email and password</span>
          <Badge variant={user.has_password ? "secondary" : "outline"}>{user.has_password ? "set" : "not set"}</Badge>
        </div>
        {all.length === 0 && <p className="text-muted-foreground">Google, GitHub and ORCID sign-in are not configured on this server.</p>}
        {all.map((p) => (
          <div key={p} className="flex items-center gap-2">
            <span className="flex-1">{LABEL[p] ?? p}</span>
            {linked.has(p) ? (
              <Button variant="outline" size="sm" onClick={() => unlink(p)}>
                Unlink
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={() => link(p)}>
                Link
              </Button>
            )}
          </div>
        ))}
        {error && <p className="text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}

const CONFIRM_PHRASE = "delete my account";

function DeleteAccount() {
  const { data: user } = useMe();
  const queryClient = useQueryClient();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [confirm, setConfirm] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!user) return null;

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await api("/auth/account/delete", { method: "POST", json: { confirm, password: password || null } });
      setCsrfToken(null);
      queryClient.clear();
      router.push("/privacy?deleted=1");
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Delete account</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p>
          Permanently deletes your account, searches, uploaded PDFs, downloaded datasets, access-request drafts and
          linked sign-ins, and signs you out everywhere. This cannot be undone.
        </p>
        {!open ? (
          <Button variant="outline" onClick={() => setOpen(true)}>
            Delete my account…
          </Button>
        ) : (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="confirm-delete">
                Type <span className="font-mono">{CONFIRM_PHRASE}</span> to confirm
              </Label>
              <Input id="confirm-delete" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
            </div>
            {user.has_password && (
              <div className="space-y-1.5">
                <Label htmlFor="delete-password">Your password</Label>
                <Input id="delete-password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
              </div>
            )}
            <div className="flex gap-2">
              <Button variant="destructive" onClick={remove} disabled={busy || confirm.trim().toLowerCase() !== CONFIRM_PHRASE || (user.has_password && !password)}>
                {busy ? "Deleting…" : "Permanently delete"}
              </Button>
              <Button variant="ghost" onClick={() => setOpen(false)}>
                Cancel
              </Button>
            </div>
            {error && <p className="text-destructive">{error}</p>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function Account() {
  const { data: user } = useMe();
  const signOut = useSignOut();
  if (!user) return null;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Account</h1>
      <Card>
        <CardContent className="space-y-1 text-sm">
          <p>
            <span className="text-muted-foreground">Name: </span>
            {user.name ?? "—"}
          </p>
          <p>
            <span className="text-muted-foreground">Email: </span>
            {user.email ?? "none (signed in through a provider that doesn't share it)"}{" "}
            {user.email && <Badge variant={user.email_verified ? "secondary" : "outline"}>{user.email_verified ? "verified" : "unverified"}</Badge>}
          </p>
        </CardContent>
      </Card>
      <Suspense>
        <Providers />
      </Suspense>
      <Button variant="outline" onClick={() => signOut.mutate()}>
        Sign out
      </Button>
      <p className="text-sm text-muted-foreground">
        What we store and who else sees it: <Link href="/privacy" className="underline">privacy</Link>.
      </p>
      <DeleteAccount />
    </div>
  );
}

export default function SettingsPage() {
  return (
    <RequireAuth>
      <Account />
    </RequireAuth>
  );
}
