"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useMe, useSignOut } from "@/components/auth";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "New search" },
  { href: "/jobs", label: "My searches" },
  { href: "/downloads", label: "Downloads" },
  { href: "/requests", label: "Access requests" },
  { href: "/settings", label: "Account" },
];

export function Nav() {
  const { data: user } = useMe();
  const signOut = useSignOut();
  const pathname = usePathname();

  return (
    <header className="border-b">
      <nav className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <Link href="/" className="mr-2 font-semibold">
          Research Data Discovery
        </Link>
        {user &&
          LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className={cn(
                "text-sm text-muted-foreground hover:text-foreground",
                (l.href === "/" ? pathname === "/" : pathname.startsWith(l.href)) && "font-medium text-foreground",
              )}
            >
              {l.label}
            </Link>
          ))}
        <div className="ml-auto flex items-center gap-3 text-sm">
          {user ? (
            <>
              <span className="text-muted-foreground">{user.email ?? user.name ?? "Signed in"}</span>
              <Button variant="outline" size="sm" onClick={() => signOut.mutate()} disabled={signOut.isPending}>
                Sign out
              </Button>
            </>
          ) : (
            user === null && (
              <>
                <Link href="/login" className="hover:underline">
                  Sign in
                </Link>
                <Link href="/signup" className="hover:underline">
                  Create account
                </Link>
              </>
            )
          )}
        </div>
      </nav>
    </header>
  );
}
