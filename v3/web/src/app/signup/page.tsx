import { Suspense } from "react";
import { SignupForm } from "@/components/auth-forms";

export default function Page() {
  // The form reads the URL's query string, which is only known in the browser.
  return (
    <Suspense>
      <SignupForm />
    </Suspense>
  );
}