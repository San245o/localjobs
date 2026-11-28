"""Bounded employer-site discovery. Sitemap entries are leads, not job evidence."""
import re
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup
from .core import canonical, same_domain

CAREER = re.compile(r"(?:^|[/_\s-])(?:careers?|jobs?|vacanc(?:y|ies)|open[-_\s]+positions?|join[-_\s]+(?:us|our[-_\s]+team)|work[-_\s]+with[-_\s]+us|internships?|hiring|recruitment|graduate[-_\s]+program(?:me)?)(?:$|[/_\s-])", re.I)
CONTACT = re.compile(r"(?:^|[/_\s-])(?:contact(?:[-_\s]+us)?|get[-_\s]+in[-_\s]+touch)(?:$|[/_\s-])", re.I)
NOISE = re.compile(r"(?:^|/)(?:blog|news|press|privacy|terms|support|resources|events)(?:/|$)", re.I)

def priority(url, label=""):
    path = urlparse(url).path
    if NOISE.search(path):
        return 0
    # Ignore query text; e.g. a product with a marketing campaign called "careers".
    if CAREER.search(path) or CAREER.search(label):
        return 3 if re.search(r"intern|graduate|junior|trainee", path+" "+label, re.I) else 2
    if CONTACT.search(path) or CONTACT.search(label):
        return 1
    return 0

def eligible_url(url, website):
    p = urlparse(url)
    return p.scheme in ("http", "https") and not p.username and not p.password and same_domain(url, website)

def page_links(markup, base, website):
    found = {}
    for a in BeautifulSoup(markup, "html.parser").select("a[href]"):
        url = canonical(urljoin(base, a["href"]))
        if eligible_url(url, website):
            score = priority(url, a.get_text(" ", strip=True))
            if score:
                found[url] = max(score, found.get(url, 0))
    return sorted(found, key=lambda u: (-found[u], len(u), u))

def sitemap_links(client, website, budget=3, max_urls=30):
    """Read only employer-domain sitemaps, with a small document and URL budget."""
    p = urlparse(website)
    origin = f"{p.scheme}://{p.netloc}"
    robot = getattr(client, "robots", {}).get(origin)
    published = robot.site_maps() if robot else []
    pending = list(dict.fromkeys((published or []) + [origin + "/sitemap.xml"]))
    checked, found, errors = set(), {}, []
    while pending and len(checked) < budget:
        url = pending.pop(0)
        if url in checked or not eligible_url(url, website):
            continue
        checked.add(url)
        try:
            markup, final = client.get(url)
            if not eligible_url(final, website):
                continue
            # No DTD/entity expansion, compressed or oversized documents.
            if re.search(r"<!DOCTYPE|<!ENTITY", markup, re.I):
                raise ValueError("DTD/entity declaration not allowed")
            root = ET.fromstring(markup)
            tag = root.tag.rsplit("}", 1)[-1]
            links = [n.text.strip() for n in root.iter() if n.tag.rsplit("}", 1)[-1] == "loc" and n.text]
            if tag == "sitemapindex":
                maps = [u for u in links if eligible_url(u, website) and not urlparse(u).path.endswith(".gz")]
                pending.extend(sorted(maps, key=lambda u: (-priority(u), not bool(re.search(r"career|job|page", u, re.I)), u))[:20])
            elif tag == "urlset":
                for u in links:
                    if eligible_url(u, website) and priority(u):
                        found[canonical(u)] = priority(u)
        except Exception as e:
            errors.append({"url": url, "error": str(e)[:180]})
    return sorted(found, key=lambda u: (-found[u], len(u), u))[:max_urls], errors
