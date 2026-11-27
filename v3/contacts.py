"""Finding who to ask for a dataset: email addresses printed in the paper.

Corresponding-author emails are almost always on the first page ("Correspondence:",
"*Corresponding author", "E-mail:"). We only report addresses that literally
appear in the paper's text, never guessed ones, and mark the ones next to a
"corresponding" marker so the user can pick the right person.
"""

import re

EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
CORRESPONDING_RE = re.compile(r"correspond|\*\s*e-?mail|e-?mail\s*:|contact\s*:", re.IGNORECASE)
WINDOW = 160  # characters before an address in which a "corresponding" marker counts

# Addresses that belong to publishers or are role accounts, not authors.
PUBLISHER_DOMAINS = (
    "mdpi.com", "springer.com", "springernature.com", "elsevier.com", "wiley.com", "tandfonline.com",
    "frontiersin.org", "plos.org", "nature.com", "ieee.org", "acm.org", "crossref.org", "orcid.org",
)
ROLE_LOCAL_PARTS = {
    "info", "support", "help", "admin", "editor", "editorial", "editors", "journal", "permissions",
    "noreply", "no-reply", "contact", "office", "webmaster", "submissions", "publishing",
}


def _usable(email: str) -> bool:
    local, _, domain = email.lower().partition("@")
    if local in ROLE_LOCAL_PARTS:
        return False
    return not any(domain == d or domain.endswith("." + d) for d in PUBLISHER_DOMAINS)


def find_emails(front_matter: str = "", body: str = "") -> list[dict]:
    """[{email, corresponding, where}] in order of usefulness: corresponding-author
    addresses first, then other first-page addresses, then ones found elsewhere."""
    found: dict[str, dict] = {}
    for where, text in (("first page", front_matter or ""), ("paper text", body or "")):
        for m in EMAIL_RE.finditer(text):
            email = m.group(0).rstrip(".").lower()
            if not _usable(email):
                continue
            corresponding = bool(CORRESPONDING_RE.search(text[max(0, m.start() - WINDOW):m.start()]))
            entry = found.setdefault(email, {"email": email, "corresponding": False, "where": where})
            entry["corresponding"] = entry["corresponding"] or corresponding
    return sorted(found.values(), key=lambda e: (not e["corresponding"], e["where"] != "first page", e["email"]))


ACCESS_PHRASES = (
    "upon request", "upon reasonable request", "on request", "data sharing agreement", "data use agreement",
    "request access", "contact the corresponding author", "available from the corresponding author",
)


def access_phrases(text: str) -> list[str]:
    """How the paper says the data can be obtained, quoted back to the user."""
    low = (text or "").lower()
    return [p for p in ACCESS_PHRASES if p in low]
