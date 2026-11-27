import { describe, expect, it } from "vitest";
import { asPlainText, gmailComposeUrl, mailtoUrl, safeRecipient } from "./compose";

const draft = { to_email: "m.akrom@dsn.dinus.ac.id", subject: "Request for access to CALCE & MIT", body: "Dear authors,\n\nThanks & regards" };

describe("compose links", () => {
  it("builds a Gmail compose URL with every field encoded", () => {
    const url = new URL(gmailComposeUrl(draft));
    expect(url.origin + url.pathname).toBe("https://mail.google.com/mail/");
    expect(url.searchParams.get("view")).toBe("cm");
    expect(url.searchParams.get("to")).toBe("m.akrom@dsn.dinus.ac.id");
    expect(url.searchParams.get("su")).toBe(draft.subject);
    expect(url.searchParams.get("body")).toBe(draft.body);
  });

  it("builds an RFC 6068 mailto link with CRLF line breaks", () => {
    const url = mailtoUrl(draft);
    expect(url.startsWith("mailto:m.akrom@dsn.dinus.ac.id?subject=Request%20for%20access%20to%20CALCE%20%26%20MIT&body=")).toBe(true);
    expect(url).toContain("Dear%20authors%2C%0D%0A%0D%0AThanks%20%26%20regards");
  });

  it("refuses recipients that could inject extra recipients or headers", () => {
    expect(safeRecipient("a@uni.edu?bcc=evil@x.com")).toBe("");
    expect(safeRecipient("a@uni.edu,b@uni.edu")).toBe("");
    expect(safeRecipient("a b@uni.edu")).toBe("");
    expect(safeRecipient(null)).toBe("");
    expect(mailtoUrl({ ...draft, to_email: "a@uni.edu&cc=x@y.z" }).startsWith("mailto:?subject=")).toBe(true);
  });

  it("copies as plain text", () => {
    expect(asPlainText({ ...draft, to_email: null })).toBe(`To: \nSubject: ${draft.subject}\n\n${draft.body}`);
  });
});
