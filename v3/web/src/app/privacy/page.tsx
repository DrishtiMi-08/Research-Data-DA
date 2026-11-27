import type { Metadata } from "next";

export const metadata: Metadata = { title: "Privacy · Research Data Discovery" };

// Every statement here is backed by code and, where marked (tested), by an
// automated test in v3/tests/test_privacy.py or test_auth.py. Keep it that way.

const OUTSIDE: [string, string, string][] = [
  ["OpenAlex, Semantic Scholar, Crossref", "Search phrases built from your project description, and DOIs or titles you add.", "Every search."],
  [
    "Google Gemini, or Groq when Gemini is busy",
    "Abstracts and passages about data and methods from the papers, including PDFs you upload (never the whole file or its first page). Your project description only if you tick “Use AI to suggest extra search phrases”.",
    "While papers are read. Free tiers may keep and use what they receive.",
  ],
  ["arXiv, publishers, OpenAlex", "Requests for a paper's open-access PDF. Nothing about you.", "While papers are read."],
  ["Kaggle, Hugging Face, Zenodo, GitHub, re3data", "Dataset names to look up; the download itself once you confirm it.", "While datasets are resolved, and on downloads you confirm."],
  ["Resend (email delivery)", "Your email address and the verification or password-reset message.", "When you sign up or reset your password."],
  ["Google, GitHub, ORCID", "That you are signing in to this site.", "Only if you choose to sign in with them."],
  [
    "Gmail or your mail app",
    "The access-request draft, passed on by your browser. The Gmail link carries the draft in its address, so it is saved in your browser history.",
    "Only when you click “Open in Gmail” or “Open in mail app”.",
  ],
];

export default async function PrivacyPage({ searchParams }: PageProps<"/privacy">) {
  const deleted = (await searchParams).deleted === "1";
  return (
    <article className="max-w-3xl space-y-6 text-sm leading-relaxed">
      {deleted && (
        <p className="rounded-lg border p-3 font-medium" role="status">
          Your account and all its data have been deleted, and you have been signed out everywhere.
        </p>
      )}
      <h1 className="text-xl font-semibold">Privacy</h1>

      <section className="space-y-2">
        <h2 className="text-base font-semibold">What we store, and who can see it</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            <b>Account:</b> email, name, and the ids of any linked Google, GitHub or ORCID accounts. Passwords are stored
            only as an argon2id hash, so they cannot be read back.
          </li>
          <li>
            <b>Searches:</b> your project description, the papers found, the datasets found, and any PDFs you upload.
          </li>
          <li>
            <b>Access-request drafts:</b> your name, affiliation, purpose, the recipient and the message.
          </li>
          <li>
            <b>Downloads:</b> the dataset files you confirmed, in a folder for your account only.
          </li>
          <li>
            <b>Sign-in:</b> a random session cookie that scripts on the page cannot read. The server keeps only a hash of
            it. It expires after 7 days without use, and after 30 days at most.
          </li>
        </ul>
        <p>
          Only you can see your searches, uploads, drafts and downloads. Asking for someone else&apos;s returns “not
          found”, and even the admin API key cannot list drafts. Server responses are marked “do not cache”, so shared
          computers and proxies don&apos;t keep copies.
        </p>
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-semibold">What leaves this server, and to whom</h2>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b">
                <th className="py-2 pr-3 font-medium">Service</th>
                <th className="py-2 pr-3 font-medium">What it receives</th>
                <th className="py-2 font-medium">When</th>
              </tr>
            </thead>
            <tbody>
              {OUTSIDE.map(([who, what, when]) => (
                <tr key={who} className="border-b align-top">
                  <td className="py-2 pr-3 font-medium">{who}</td>
                  <td className="py-2 pr-3">{what}</td>
                  <td className="py-2">{when}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-semibold">What we never do</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>Send email to authors for you. Nothing in this site can; you send requests from your own mail.</li>
          <li>Send your drafts, name, affiliation or purpose to an AI service. Drafts come from a fixed template.</li>
          <li>Send your project description to an AI service unless you tick the box for that search.</li>
          <li>Download anything without showing you the size, license and terms first and getting your confirmation.</li>
          <li>Use advertising, analytics or tracking scripts, or sell or share your data.</li>
          <li>
            Write passwords, sign-in links, or the titles and text of uploaded PDFs into server logs. The logs record
            ids and error types.
          </li>
        </ul>
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-semibold">Deleting your data</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            <b>Delete a search</b> (on the search&apos;s page) removes it, its papers, results and uploaded PDFs. Drafts
            written from it stay until you delete them, because they are your own text.
          </li>
          <li>
            <b>Delete your account</b> (under Account) removes everything above, including files on disk, and signs you
            out on every device.
          </li>
          <li>
            Kept after deletion: shared caches about <i>published</i> papers (their text passages and the dataset names
            found in them), and a shared list of dataset names and where to get them. None of these record who searched.
            Content from PDFs you upload is never put in these caches, though a dataset name found in an upload can join
            the shared list of names.
          </li>
        </ul>
      </section>

      <section className="space-y-2">
        <h2 className="text-base font-semibold">Limits</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            The person who runs the server has technical access to its database and disk, as with any hosted website.
          </li>
          <li>
            Once something reaches an outside service (the table above), how long that service keeps it is set by its
            own policy, not by us. Deleting your account here can&apos;t delete it there.
          </li>
          <li>Server backups, if the operator keeps them, may hold deleted data until they expire.</li>
        </ul>
      </section>
    </article>
  );
}
