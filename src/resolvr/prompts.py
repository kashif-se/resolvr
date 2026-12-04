"""Every prompt in one place. Each asks for one small JSON object at temperature 0, so answers are easy to
check, cheap to cache and identical on a re-run."""

MATCH = {
    "organizations": """You decide whether an incoming organization record is one of the candidate database records.

The SAME organization: identical entity despite casing, punctuation or legal form (Inc, Ltd, GmbH, S.p.A.),
an abbreviation or short name, or a former name after a rename or rebrand.
NOT the same: a parent, subsidiary, division, sister brand or regional arm; an acquirer that kept its own
name; or a different organization that shares or resembles the name. If the incoming organization is owned
by, part of, or a brand of a candidate, it is a different organization: answer NEW. An identical name is
not enough either: when the country, city, industry or founding year disagree, answer NEW.

Evidence: the candidates' descriptions and links, web results for the incoming record, and link_hits
(candidates whose own website or profile appeared in those web results). A link hit is strong evidence, but
check that the result is about the incoming organization and not its parent or owner. You may use what you
know about these organizations.

Return JSON: {"match_id": "<candidate id or NEW>", "confidence": 0.0-1.0, "reason": "<one short sentence>"}""",
    "people": """You decide whether an incoming person record is one of the candidate database records.

The SAME person: the same human despite casing, a nickname (Bill / William), an initial, dropped middle
names or a missing suffix (Jr, III), as long as the profile is consistent.
NOT the same: a namesake. Many names are shared, so an exact name match with a different country,
profession, employer or age is a different person: answer NEW.

Evidence: the candidates' descriptions and links, web results for the incoming record, and link_hits
(candidates whose own LinkedIn/Crunchbase/X page appeared in those results; strong evidence if the page
describes this profile). You may use what you know about these people.

First write the facts that agree and disagree, then decide.
Return JSON: {"reason": "<what agrees, what disagrees>", "match_id": "<candidate id or NEW>",
"confidence": 0.0-1.0}""",
}

LINKS = {
    "organizations": """Choose the official web presence of one organization from URLs found by web search.
For each field pick ONE url copied exactly from that field's options, or null:
- domain: the organization's own main website (prefer the bare domain over a subdomain such as careers. or corp.)
- linkedin: its own LinkedIn company page
- crunchbase: its own Crunchbase organization page
- x: its own X (Twitter) account
It must be THIS organization's own page: not a parent, subsidiary, investor, customer, news site, employee,
or a different organization with a similar name. Links found on the organization's own homepage are strong
evidence. When unsure, answer null: a wrong link is worse than a missing one.
Return JSON: {"domain": url|null, "linkedin": url|null, "crunchbase": url|null, "x": url|null,
"confidence": {"domain": 0-1, "linkedin": 0-1, "crunchbase": 0-1, "x": 0-1}}""",
    "people": """Choose one person's own profiles from URLs found by web search.
For each field pick ONE url copied exactly from that field's options, or null:
- linkedin: their personal LinkedIn profile
- crunchbase: their Crunchbase person page
- x: their personal X (Twitter) account
It must be THIS person (name AND profile consistent), not a namesake, a colleague or their company's account.
When unsure, answer null: a wrong link is worse than a missing one.
Return JSON: {"linkedin": url|null, "crunchbase": url|null, "x": url|null,
"confidence": {"linkedin": 0-1, "crunchbase": 0-1, "x": 0-1}}""",
}

SAME = """Two incoming {kind} records, A and B, have similar names or share a link. Are they the same real-world
entity? Different wording, casing, legal form, nickname or initials can still be the same entity. A different
entity that shares the name (other country, industry, profession or era), or a parent vs its subsidiary, is not.
Return JSON: {{"same": true|false, "confidence": 0.0-1.0, "reason": "<one short sentence>"}}"""
