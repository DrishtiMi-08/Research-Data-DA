// Links that hand a draft to the user's own mail program. Everything happens
// in the browser: the app never sends the email and never sees the user's
// mailbox. Opening the Gmail link puts the draft in the URL, so it lands in
// the browser history like any other page visit.

export type Draft = { to_email: string | null; subject: string; body: string };

// Only plain addresses go into a link; anything that could add extra
// recipients or headers (?, &, #, commas, spaces) is dropped.
const SIMPLE_EMAIL = /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/;

export function safeRecipient(email: string | null | undefined): string {
  return email && SIMPLE_EMAIL.test(email) ? email : "";
}

export function gmailComposeUrl(d: Draft): string {
  const params = new URLSearchParams({ view: "cm", fs: "1", to: safeRecipient(d.to_email), su: d.subject, body: d.body });
  return `https://mail.google.com/mail/?${params.toString()}`;
}

/** RFC 6068 mailto: line breaks are CRLF, everything percent-encoded. */
export function mailtoUrl(d: Draft): string {
  const enc = (s: string) => encodeURIComponent(s.replace(/\r?\n/g, "\r\n"));
  return `mailto:${safeRecipient(d.to_email)}?subject=${enc(d.subject)}&body=${enc(d.body)}`;
}

/** Some mail programs cut off mailto links around 2000 characters. */
export const MAILTO_SAFE_LENGTH = 1900;

export function asPlainText(d: Draft): string {
  return `To: ${d.to_email ?? ""}\nSubject: ${d.subject}\n\n${d.body}`;
}
