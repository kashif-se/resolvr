from resolvr.normalize import base_domain, canon, canon_domain, link_id, org_key, person_key


def test_org_key_folds_case_accents_and_legal_forms():
    assert org_key("Ørsted A/S") == org_key("orsted")
    assert org_key("The Acme Company, Inc.") == "acme"
    assert org_key("Oatly AB") == "oatly"


def test_person_key():
    assert person_key("J.D. Müller") == "jd muller"


def test_canon_per_field():
    assert canon("linkedin", "https://de.linkedin.com/company/acme/about?trk=x", "organizations") == \
        "https://www.linkedin.com/company/acme"
    assert canon("linkedin", "https://www.linkedin.com/in/jane-doe-123", "people") == \
        "https://www.linkedin.com/in/jane-doe-123"
    assert canon("linkedin", "https://www.linkedin.com/in/jane", "organizations") == ""  # wrong page type
    assert canon("crunchbase", "https://www.crunchbase.com/organization/acme/people", "organizations") == \
        "https://www.crunchbase.com/organization/acme"
    assert canon("x", "https://twitter.com/acme/status/1", "organizations") == "https://x.com/acme"
    assert canon("x", "https://x.com/intent/tweet", "organizations") == ""
    assert canon_domain("https://www.acme.io/about") == "acme.io"
    assert canon_domain("https://en.wikipedia.org/wiki/Acme") == ""


def test_link_id_and_base_domain():
    assert link_id("https://www.LinkedIn.com/company/Acme/") == link_id("linkedin.com/company/acme")
    assert link_id("https://twitter.com/acme") == "x.com/acme"
    assert base_domain("careers.oatly.com") == "oatly.com"
    assert base_domain("shop.acme.co.uk") == "acme.co.uk"
