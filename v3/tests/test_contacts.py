"""Contact finding on real first-page text from the user's benchmark papers."""

import pytest

import mailer
from access_requests import compose
from contacts import access_phrases, find_emails

MDPI_FIRST_PAGE = """Quantum-Enhanced Battery Anomaly Detection in Smart Transportation Systems
Alexander Mutiso Mutua † and Ruairí de Fréin †,*
School of Electrical and Electronic Engineering, Technological University Dublin, D07 EWV4 Dublin, Ireland;
d22124754@mytudublin.ie
* Correspondence: ruairi.defrein@tudublin.ie
† These authors contributed equally to this work.
Licensee MDPI, Basel, Switzerland. Questions: permissions@mdpi.com"""

JIMAT_FIRST_PAGE = """Framework for Early Prediction of Lithium-Ion Battery Lifetime: A Hybrid Quantum-Classical Approach
Sheilla Rully Anggita1, Muhamad Akrom2*
*Corresponding Author:
email: m.akrom@dsn.dinus.ac.id"""

SN_FIRST_PAGE = """Alireza Valizadeh
1524560@alumni.brunel.ac.uk
Mohammad Hossein Amirhosseini
M.H.Amirhosseini@uel.ac.uk
Contact the journal at info@springernature.com"""


def test_corresponding_author_first_then_coauthors_and_publishers_dropped():
    emails = find_emails(MDPI_FIRST_PAGE)
    assert [e["email"] for e in emails] == ["ruairi.defrein@tudublin.ie", "d22124754@mytudublin.ie"]
    assert emails[0]["corresponding"] and not emails[1]["corresponding"]
    assert all(e["where"] == "first page" for e in emails)


def test_corresponding_marker_on_previous_line():
    assert find_emails(JIMAT_FIRST_PAGE) == [{"email": "m.akrom@dsn.dinus.ac.id", "corresponding": True, "where": "first page"}]


def test_plain_author_emails_without_marker_and_role_accounts_dropped():
    emails = find_emails(SN_FIRST_PAGE)
    assert [e["email"] for e in emails] == ["1524560@alumni.brunel.ac.uk", "m.h.amirhosseini@uel.ac.uk"]
    assert not any(e["corresponding"] for e in emails)


def test_first_page_ranks_before_body_and_duplicates_merge():
    emails = find_emails("Corresponding author: a@uni.edu", "data from b@lab.org or a@uni.edu")
    assert [(e["email"], e["where"]) for e in emails] == [("a@uni.edu", "first page"), ("b@lab.org", "paper text")]


def test_access_phrases():
    found =access_phrases("Data are available from the corresponding author upon reasonable request.")
    assert "upon reasonable request" in found and "available from the corresponding author" in found
    assert access_phrases("Code is on GitHub.") == []


def test_template_contains_only_what_the_user_gave():
    subject, body = compose("CALCE battery dataset", "Quantum-Enhanced Battery Anomaly Detection", 2025,
                            None, "Alex Researcher", "Example University", "I am predicting EV battery health with hybrid QML.")
    assert subject == "Request for access to CALCE battery dataset"
    assert body.startswith("Dear authors,")
    assert 'I am Alex Researcher, Example University. I read "Quantum-Enhanced Battery Anomaly Detection" (2025)' in body
    assert "I am predicting EV battery health with hybrid QML." in body
    assert body.rstrip().endswith("Alex Researcher\nExample University")


def test_production_refuses_to_log_account_emails(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RESEND_API_KEY"):
        mailer.send_email("a@example.org", "Reset", "https://site/reset?token=secret")
    monkeypatch.setenv("APP_ENV", "development")
    mailer.check_config()  # dev is allowed to print
