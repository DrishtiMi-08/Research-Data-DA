"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type ReactNode, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { safeNext } from "@/components/auth";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, API_BASE } from "@/lib/api";

export const PASSWORD_RULE = z.string().min(10, "at least 10 characters").max(128, "at most 128 characters");
const email = z.string().trim().email("enter a valid email address");

const PROVIDER_LABEL: Record<string, string> = { google: "Google", github: "GitHub", orcid: "ORCID" };

const OAUTH_ERRORS: Record<string, string> = {
  oauth_failed: "Sign-in with that provider failed or was cancelled. Try again.",
  already_linked: "That account is already linked to a different user.",
  session_expired: "Your session expired. Sign in again.",
  disabled: "This account is disabled.",
  conflict: "Something changed while signing in. Try again.",
};

export function AuthCard({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <Card className="mx-auto w-full max-w-md">
      <CardHeader>
        <CardTitle level={1}>{title}</CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
      </CardHeader>
      <CardContent className="space-y-4">{children}</CardContent>
    </Card>
  );
}

function Field({ id, label, error, ...input }: { id: string; label: string; error?: string } & React.ComponentProps<typeof Input>) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} aria-invalid={!!error} {...input} />
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}

function ErrorAlert({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <Alert variant="destructive">
      <AlertDescription>{message}</AlertDescription>
    </Alert>
  );
}

function ProviderButtons() {
  const { data } = useQuery({
    queryKey: ["providers"],
    queryFn: () => api<{ password: boolean; oauth: string[] }>("/auth/providers"),
    staleTime: Infinity,
  });
  if (!data?.oauth.length) return null;
  return (
    <div className="space-y-2">
      {data.oauth.map((p) => (
        // A full-page navigation: the provider's sign-in page can't be fetched.
        <a
          key={p}
          href={`${API_BASE}/auth/oauth/${p}/start`}
          className="flex h-9 w-full items-center justify-center rounded-lg border text-sm font-medium hover:bg-muted"
        >
          Continue with {PROVIDER_LABEL[p] ?? p}
        </a>
      ))}
      <p className="text-center text-xs text-muted-foreground">or use your email</p>
    </div>
  );
}

// ---------- sign in ----------

const loginSchema = z.object({ email, password: z.string().min(1, "enter your password") });

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(OAUTH_ERRORS[params.get("error") ?? ""] ?? null);
  const form = useForm<z.infer<typeof loginSchema>>({ resolver: zodResolver(loginSchema) });

  const onSubmit = form.handleSubmit(async (values) => {
    setError(null);
    try {
      await api("/auth/login", { method: "POST", json: values });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.push(safeNext(params.get("next")));
    } catch (e) {
      setError((e as Error).message);
    }
  });

  return (
    <AuthCard title="Sign in">
      <ProviderButtons />
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field id="email" label="Email" type="email" autoComplete="email" error={form.formState.errors.email?.message} {...form.register("email")} />
        <Field id="password" label="Password" type="password" autoComplete="current-password" error={form.formState.errors.password?.message} {...form.register("password")} />
        <ErrorAlert message={error} />
        <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
          {form.formState.isSubmitting ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <div className="flex justify-between text-sm">
        <Link href="/forgot-password" className="text-muted-foreground hover:underline">
          Forgot password?
        </Link>
        <Link href="/signup" className="hover:underline">
          Create an account
        </Link>
      </div>
    </AuthCard>
  );
}

// ---------- sign up ----------

const signupSchema = z
  .object({ name: z.string().max(200).optional(), email, password: PASSWORD_RULE, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "passwords don't match" });

export function SignupForm() {
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof signupSchema>>({ resolver: zodResolver(signupSchema) });

  const onSubmit = form.handleSubmit(async ({ name, email, password }) => {
    setError(null);
    try {
      await api("/auth/signup", { method: "POST", json: { name: name || null, email, password } });
      setSentTo(email);
    } catch (e) {
      setError((e as Error).message);
    }
  });

  if (sentTo) {
    return (
      <AuthCard title="Check your email">
        <p>
          We sent a verification link to <strong>{sentTo}</strong>. Open it to finish creating your account. The link
          expires in 24 hours.
        </p>
        <ResendVerification email={sentTo} />
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Create an account">
      <ProviderButtons />
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field id="name" label="Name (optional)" autoComplete="name" {...form.register("name")} />
        <Field id="email" label="Email" type="email" autoComplete="email" error={form.formState.errors.email?.message} {...form.register("email")} />
        <Field id="password" label="Password (at least 10 characters)" type="password" autoComplete="new-password" error={form.formState.errors.password?.message} {...form.register("password")} />
        <Field id="confirm" label="Confirm password" type="password" autoComplete="new-password" error={form.formState.errors.confirm?.message} {...form.register("confirm")} />
        <ErrorAlert message={error} />
        <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
          {form.formState.isSubmitting ? "Creating…" : "Create account"}
        </Button>
      </form>
      <p className="text-sm">
        Already have an account?{" "}
        <Link href="/login" className="hover:underline">
          Sign in
        </Link>
      </p>
    </AuthCard>
  );
}

function ResendVerification({ email }: { email: string }) {
  const [state, setState] = useState<"idle" | "sending" | "sent">("idle");
  return (
    <Button
      variant="outline"
      disabled={state !== "idle"}
      onClick={async () => {
        setState("sending");
        await api("/auth/verify-email/resend", { method: "POST", json: { email } }).catch(() => undefined);
        setState("sent");
      }}
    >
      {state === "sent" ? "Sent again" : "Resend the email"}
    </Button>
  );
}

// ---------- verify email ----------

export function VerifyEmail() {
  const params = useSearchParams();
  const router = useRouter();
  const queryClient = useQueryClient();
  const token = params.get("token");
  const { error, isPending } = useQuery({
    queryKey: ["verify-email", token],
    queryFn: async () => {
      await api("/auth/verify-email", { method: "POST", json: { token } });
      await queryClient.invalidateQueries({ queryKey: ["me"] });
      router.replace("/");
      return true;
    },
    enabled: !!token,
    retry: false,
    staleTime: Infinity,
  });

  if (!token) return <AuthCard title="Verify your email"><ErrorAlert message="This link is missing its token." /></AuthCard>;
  return (
    <AuthCard title="Verify your email">
      {isPending ? <p>Verifying…</p> : <ErrorAlert message={error ? error.message : null} />}
      {error && (
        <p className="text-sm">
          Request a new link by <Link href="/signup" className="underline">signing up again</Link> with the same email.
        </p>
      )}
    </AuthCard>
  );
}

// ---------- forgot / reset password ----------

export function ForgotPasswordForm() {
  const [done, setDone] = useState(false);
  const form = useForm<{ email: string }>({ resolver: zodResolver(z.object({ email })) });
  const onSubmit = form.handleSubmit(async (values) => {
    await api("/auth/password/forgot", { method: "POST", json: values }).catch(() => undefined);
    setDone(true);
  });
  return (
    <AuthCard title="Reset your password" description="We'll email you a link to choose a new password.">
      {done ? (
        <p>If that address has an account, a reset link is on its way. It expires in 1 hour.</p>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          <Field id="email" label="Email" type="email" autoComplete="email" error={form.formState.errors.email?.message} {...form.register("email")} />
          <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
            Send reset link
          </Button>
        </form>
      )}
    </AuthCard>
  );
}

const resetSchema = z
  .object({ password: PASSWORD_RULE, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "passwords don't match" });

export function ResetPasswordForm() {
  const params = useSearchParams();
  const router = useRouter();
  const token = params.get("token");
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.infer<typeof resetSchema>>({ resolver: zodResolver(resetSchema) });
  const onSubmit = form.handleSubmit(async ({ password }) => {
    setError(null);
    try {
      await api("/auth/password/reset", { method: "POST", json: { token, password } });
      router.replace("/login?reset=1");
    } catch (e) {
      setError((e as Error).message);
    }
  });
  if (!token) return <AuthCard title="Choose a new password"><ErrorAlert message="This link is missing its token." /></AuthCard>;
  return (
    <AuthCard title="Choose a new password" description="This signs you out on every device.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <Field id="password" label="New password" type="password" autoComplete="new-password" error={form.formState.errors.password?.message} {...form.register("password")} />
        <Field id="confirm" label="Confirm new password" type="password" autoComplete="new-password" error={form.formState.errors.confirm?.message} {...form.register("confirm")} />
        <ErrorAlert message={error} />
        <Button type="submit" className="w-full" disabled={form.formState.isSubmitting}>
          Set new password
        </Button>
      </form>
    </AuthCard>
  );
}
