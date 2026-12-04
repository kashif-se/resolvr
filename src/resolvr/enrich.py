"""Stage 4: canonical links (website, LinkedIn, Crunchbase, X) for records decided NEW.

The LLM may only pick a URL that we actually saw, in the field's canonical form, with enough confidence,
and never one owned by a database record (for a new entity that is almost always its parent, investor or a
namesake). Everything else stays blank, because a wrong link is worse than a missing one.
"""
from __future__ import annotations

import json

from . import prompts
from .match import clip, query_name
from .normalize import base_domain, canon, canon_domain, link_fields
from .records import Database, Record
from .services import Services

LINK_MIN_CONF = 0.65
MAX_OPTIONS = 8  # per field; keeps the prompt small


def social_query(rec: Record) -> str:
    """One search for all three profile sites. Google's OR must stay uppercase to be an operator."""
    sites = ("site:linkedin.com/company OR site:crunchbase.com/organization OR site:x.com"
             if rec.kind == "organizations" else "site:linkedin.com/in OR site:crunchbase.com/person OR site:x.com")
    return f'"{query_name(rec.name)}" ({sites})'


def collect_options(rec: Record, db: Database, svc: Services) -> dict[str, dict[str, str]]:
    """Candidate URLs per field, each with a short note on where it was seen."""
    hits = list(rec.evidence) + (svc.search.search(social_query(rec)) or [])
    options: dict[str, dict[str, str]] = {f: {} for f in link_fields(rec.kind)}
    for h in hits:
        for f in options:
            url = canon(f, h["link"], rec.kind)
            if url and url not in options[f] and not db.owner_of(url):
                options[f][url] = f"{clip(h['title'], 90)} | {clip(h['snippet'], 150)}"
    if rec.kind == "organizations":
        # A result on careers.acme.com still points at acme.com.
        for domain, note in list(options["domain"].items()):
            base = base_domain(domain)
            if base != domain and not db.owner_of(base):
                options["domain"].setdefault(base, f"parent domain of {domain} ({note})")
        # Domains that contain the name come first: those are the likely homepages worth fetching.
        squashed = rec.key.replace(" ", "")
        options["domain"] = dict(sorted(options["domain"].items(),
                                        key=lambda kv: squashed[:6] not in kv[0].replace("-", "")))
        # The organization's own homepage usually links its real profiles in the header or footer.
        for domain in list(options["domain"])[:2]:
            page = svc.fetch.page(f"https://{domain}")
            if not page:
                continue
            final = canon_domain(page["final_url"])
            for url in page["social"]:
                for f in ("linkedin", "crunchbase", "x"):
                    if canon(f, url, rec.kind) == url and not db.owner_of(url):
                        options[f][url] = f"linked from the homepage of {domain}"
            if final and final != domain and not db.owner_of(final):
                options["domain"].setdefault(final, f"{domain} redirects here")
    return {f: dict(list(v.items())[:MAX_OPTIONS]) for f, v in options.items()}


def enrich(rec: Record, db: Database, svc: Services) -> None:
    options = collect_options(rec, db, svc)
    if not any(options.values()):
        return
    user = json.dumps({"entity": {"name": rec.name, "text": rec.text}, "options": options}, ensure_ascii=False)
    out = svc.llm.complete_json(prompts.LINKS[rec.kind], user, max_tokens=250)
    if not out:
        return  # fallback: no links. Blank is always a valid answer.
    confs = out.get("confidence") if isinstance(out.get("confidence"), dict) else {}
    for f, seen in options.items():
        pick = out.get(f)
        if not isinstance(pick, str):
            continue
        url = canon(f, pick, rec.kind)
        try:
            conf = float(confs.get(f, 0))
        except (TypeError, ValueError):
            conf = 0.0
        if url in seen and conf >= LINK_MIN_CONF:
            rec.links[f], rec.link_conf[f] = url, conf
