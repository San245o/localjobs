"""Discover company sites from an investor's own published portfolio.

Portfolio entries are leads only. Actual roles still require company/ATS evidence.
"""
from datetime import datetime, timezone
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .core import domain, same_domain, canonical, uid

ROOT_URL = "https://www.peakxv.com/our-companies"


def parse_company(markup, profile_url):
    soup = BeautifulSoup(markup, "html.parser")
    for node in soup(["script", "style", "nav", "footer"]):
        node.decompose()
    text = soup.get_text(" ", strip=True)
    # The portfolio's explicit Region field; never use its global office footer.
    if not re.search(r"\bregion\s+India\b", text, re.I):
        return None
    title = soup.find("h1")
    if not title:
        return None
    for a in soup.select("a[href]"):
        href = a["href"]
        label = a.get_text(" ", strip=True)
        # Peak XV labels the official website link with the URL itself.
        if not label.startswith(("https://", "http://")) or domain(label) != domain(href):
            continue
        if same_domain(href, ROOT_URL) or urlparse(href).scheme not in ("http", "https"):
            continue
        return {"id": uid(domain(href)), "name": title.get_text(" ", strip=True), "website": href,
                "discovery_source": "Peak XV portfolio · India candidate", "discovery_url": profile_url,
                "location": "India · role location checked separately"}
    return None


def discover_portfolio(client, state, now, page_budget=3, profile_budget=30, browser=None):
    state = dict(state or {})
    profiles = state.get("profiles", {})
    url = state.get("next_page") or ROOT_URL
    errors, candidates, visited = [], [], set()
    for _ in range(page_budget):
        if url in visited:
            break
        visited.add(url)
        try:
            markup, final = client.get(url)
            soup = BeautifulSoup(markup, "html.parser")
            if browser and not any(re.fullmatch(r"/companies/[\w-]+/?", urlparse(urljoin(final, a["href"])).path) for a in soup.select("a[href]")):
                try:
                    rendered = browser.render(final, ROOT_URL, client)
                    if rendered:
                        markup, final, _ = rendered
                        soup = BeautifulSoup(markup, "html.parser")
                except Exception as e:
                    errors.append({"source": "Peak XV browser fallback", "error": (str(e) or type(e).__name__)[:180]})
            for a in soup.select("a[href]"):
                target = urljoin(final, a["href"])
                if same_domain(target, ROOT_URL) and re.fullmatch(r"/companies/[\w-]+/?", urlparse(target).path):
                    profiles.setdefault(canonical(target), {})
            next_link = next((a for a in soup.select("a[href]") if a.get_text(" ", strip=True).lower() == "next"), None)
            target = urljoin(final, next_link["href"]) if next_link else ROOT_URL
            url = target if same_domain(target, ROOT_URL) and urlparse(target).path == "/our-companies" else ROOT_URL
            if url == ROOT_URL:
                break
        except Exception as e:
            errors.append({"source": "Peak XV discovery", "error": str(e)[:200]})
            break
    state["next_page"] = url
    # Revisit known profiles monthly; always prioritize profiles never checked.
    pending = sorted(profiles, key=lambda p: profiles[p].get("checked_at", ""))
    checked = 0
    for profile in pending:
        if checked >= profile_budget:
            break
        last = profiles[profile].get("checked_at")
        interval = 1 if profiles[profile].get("error") else 30
        if last and (datetime.fromisoformat(now)-datetime.fromisoformat(last)).days < interval:
            continue
        checked += 1
        try:
            markup, final = client.get(profile)
            company = parse_company(markup, final)
            profiles[profile] = {"checked_at": now, "matched": bool(company)}
            if company:
                candidates.append(company)
        except Exception as e:
            # Retry failed profiles after one day, rather than starving later ones.
            profiles[profile] = {"checked_at": now, "error": str(e)[:140]}
            errors.append({"source": "Peak XV profile", "error": str(e)[:180]})
    state["profiles"] = profiles
    state["last_checked"] = now
    state["profiles_checked_this_run"] = checked
    return candidates, state, errors
