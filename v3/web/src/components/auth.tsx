"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect } from "react";
import { api, ApiError, setCsrfToken } from "@/lib/api";
import type { User } from "@/lib/types";

type MeResponse = { user: User; csrf_token: string | null };

/** The signed-in user, or null when signed out. */
export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async (): Promise<User | null> => {
      try {
        const me = await api<MeResponse>("/auth/me");
        setCsrfToken(me.csrf_token);
        return me.user;
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) {
          setCsrfToken(null);
          return null;
        }
        throw e;
      }
    },
    retry: false,
    staleTime: 60_000,
  });
}

export function useSignOut() {
  const queryClient = useQueryClient();
  const router = useRouter();
  return useMutation({
    mutationFn: () => api("/auth/logout", { method: "POST", json: {} }),
    onSettled: () => {
      setCsrfToken(null);
      queryClient.clear();
      router.push("/login");
    },
  });
}

/** Renders children only for signed-in users; sends everyone else to /login. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { data: user, isPending, error } = useMe();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!isPending && !error && user === null) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    }
  }, [isPending, error, user, router, pathname]);

  if (error) return <p className="text-destructive">Could not reach the server: {error.message}</p>;
  if (isPending || user === null) return <p className="text-muted-foreground">Loading…</p>;
  return <>{children}</>;
}

/** Only allow redirects to paths inside this site (no open redirects). */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}
