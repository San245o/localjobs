"""Public company leads; never treat a directory entry as a job or hiring email."""
import csv
from datetime import datetime, timezone, timedelta
import ipaddress
import re
from urllib.parse import urlencode, urljoin, urlparse

from bs4 import BeautifulSoup
from .core import CITY, ATS_HOSTS, domain, canonical, same_domain, uid

DATASET = "YashJO/startup-india-2026"
DATASET_URL = "https://huggingface.co/datasets/" + DATASET
API = "https://datasets-server.huggingface.co/filter"
BLOCKED = {"linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
           "youtube.com", "github.com", "google.com", "google.co.in", "linktr.ee",
           "startupindia.gov.in", "wellfound.com", "naukri.com", "indeed.com",
           "glassdoor.com", "ycombinator.com", "workatastartup.com", "huggingface.co",
           "wordpress.com", "wixsite.com", "blogspot.com", "notion.site", "notion.so",
           "bit.ly", "t.co", "amazon.com", "amazon.in", "wa.me", "getro.com",
           "medium.com", "elevationcapital.com", "kalaari.com", "together.fund",
           "nsrcel.org", "peakxv.com", *ATS_HOSTS}
TECH = re.compile(r"\b(?:software|technology|tech|saas|ai|artificial intelligence|machine learning|cloud|fintech|robotics|electronics|semiconductor|analytics|data|cybersecurity|iot|deeptech|deep tech|it services|enterprise|edtech|healthtech|biotech|aerospace|e-commerce|ecommerce)\b", re.I)
SOURCES = [
    {"name": "Kalaari Capital", "url": "https://kalaari.com/portfolio", "mode": "profiles"},
    {"name": "Elevation Capital", "url": "https://www.elevationcapital.com/portfolio", "mode": "profiles"},
    {"name": "Together Fund", "url": "https://www.together.fund/portfolio", "mode": "profiles"},
    {"name": "NSRCEL", "url": "https://nsrcel.org/portfolio/", "mode": "direct"},
]


def website_url(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value or any(ch.isspace() for ch in value) or "@" in value or "\\" in value:
        return None
    if not re.match(r"^[a-z][a-z0-9+.-]*://", value, re.I):
        value = "https://" + value
    try:
        p = urlparse(value)
        host = domain(value)
        if p.scheme not in ("http", "https") or p.username or p.password or p.port not in (None, 80, 443):
            return None
        if not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", host):
            return None
        if any(host == x or host.endswith("." + x) for x in BLOCKED):
            return None
        if host.endswith((".local", ".internal", ".invalid", ".test", ".localhost", ".recruitee.com", ".pinpointhq.com")):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        return f"{p.scheme}://{p.netloc.lower()}"
    except ValueError:
        return None


def candidate(name, website, source, evidence, location=""):
    website = website_url(website)
    if not website or not isinstance(name, str) or not name.strip():
        return None
    return {"id": uid(domain(website)), "name": name.strip()[:150], "website": website,
            "discovery_source": source, "discovery_url": evidence, "location": location[:150]}


def dataset_candidate(row):
    city, state = str(row.get("city") or ""), str(row.get("state") or "")
    if state.casefold() != "karnataka" and not CITY.search(city):
        return None
    categories = str(row.get("industries") or []) + " " + str(row.get("sectors") or [])
    if not CITY.search(city) and not TECH.search(categories):
        return None
    return candidate(row.get("startup_name"), row.get("website"), "Startup India dataset (community)",
                     DATASET_URL, ", ".join(x for x in (city, state) if x))


def discover_dataset(fetch, state, pages=5):
    """Use the documented dataset-viewer filter API; persist offset after valid pages."""
    state = dict(state or {})
    offset = max(0, int(state.get("offset", 0)))
    found, errors = [], []
    now = datetime.now(timezone.utc)
    if state.get("complete_at"):
        try:
            if now - datetime.fromisoformat(state["complete_at"]) < timedelta(days=30):
                return found, state, errors
        except ValueError:
            pass
        offset = 0
        state.pop("complete_at", None)
    for _ in range(pages):
        query = urlencode({"dataset": DATASET, "config": "default", "split": "train",
                           "where": '"state"=\'Karnataka\'', "orderby": '"id"', "offset": offset, "length": 100})
        try:
            payload, _ = fetch(API + "?" + query, as_json=True)
            rows = payload["rows"]
            if not isinstance(rows, list) or any(not isinstance(r.get("row"), dict) for r in rows):
                raise ValueError("Unexpected dataset response")
            for item in rows:
                c = dataset_candidate(item["row"])
                if c:
                    found.append(c)
            offset += len(rows)
            if len(rows) < 100 or offset >= payload.get("num_rows_total", float("inf")):
                state["complete_at"] = now.isoformat()
                break
        except Exception as e:
            errors.append({"source": "Startup India dataset", "error": str(e)[:180]})
            break
    state["offset"] = offset
    return found, state, errors


def clean_soup(markup):
    soup = BeautifulSoup(markup, "html.parser")
    for n in soup(["nav", "footer", "script", "style", "noscript"]):
        n.decompose()
    return soup


def profile_links(markup, final, source):
    prefix = urlparse(source["url"]).path.rstrip("/")
    found = set()
    for a in clean_soup(markup).select("a[href]"):
        target = urljoin(final, a["href"])
        if same_domain(target, source["url"]) and re.fullmatch(re.escape(prefix) + r"/[a-zA-Z0-9_-]+/?", urlparse(target).path):
            found.add(canonical(target.split("?", 1)[0]))
    return sorted(found)


def published_websites(markup, final, source, profile=True):
    soup = clean_soup(markup)
    found = []
    for a in soup.select("a[href]"):
        href = urljoin(final, a["href"])
        label = a.get_text(" ", strip=True)
        if same_domain(href, source["url"]):
            continue
        w = website_url(href)
        if not w:
            continue
        explicit = bool(re.fullmatch(r"(?:visit\s+)?(?:company\s+)?website(?:\s*[:↗→])?", label, re.I))
        url_label = website_url(label)
        explicit = explicit or bool(url_label and domain(url_label) == domain(w))
        if not explicit:
            continue
        if profile:
            heading = soup.find("h1")
            name = heading.get_text(" ", strip=True) if heading else ""
            if not name or name.lower() in {"portfolio details", "portfolio", "website"}:
                name = urlparse(final).path.strip("/").split("/")[-1].replace("-", " ").title()
        else:
            name = domain(w)
        c = candidate(name, w, source["name"] + " portfolio candidate", final)
        if c:
            found.append(c)
        if profile:
            break
    return found


def discover_directories(client_factory, state, now, browser=None, profile_budget=24):
    state = dict(state or {})
    found, errors = [], []
    stamp = datetime.fromisoformat(now)
    for source in SOURCES:
        name = source["name"]
        entry = state.setdefault(name, {})
        profiles = entry.setdefault("profiles", {})
        client = client_factory()
        try:
            last = entry.get("index_checked")
            if not last or stamp - datetime.fromisoformat(last) >= timedelta(days=7):
                markup, final = client.get(source["url"])
                if not same_domain(final, source["url"]):
                    raise ValueError("Directory redirected to another domain")
                links = profile_links(markup, final, source)
                direct = published_websites(markup, final, source, profile=False) if source["mode"] == "direct" else []
                if not links and not direct and browser and browser.available:
                    result = browser.render(final, source["url"], client)
                    if result:
                        markup, final, _ = result
                        links = profile_links(markup, final, source)
                        direct = published_websites(markup, final, source, profile=False) if source["mode"] == "direct" else []
                for link in links:
                    profiles.setdefault(link, {})
                found.extend(direct)
                if links or direct:
                    entry["index_checked"] = now
                else:
                    errors.append({"source": name, "error": "No explicit company links found; will retry"})
        except Exception as e:
            errors.append({"source": name, "error": str(e)[:180]})
        # Rotate each directory independently, rather than starving smaller sources.
        for link in sorted(profiles, key=lambda x: profiles[x].get("checked_at", ""))[:profile_budget // len(SOURCES)]:
            previous = profiles[link]
            last = previous.get("checked_at")
            interval = 3 if previous.get("error") else 30
            if last and stamp - datetime.fromisoformat(last) < timedelta(days=interval):
                continue
            try:
                markup, final = client.get(link)
                if not same_domain(final, source["url"]):
                    raise ValueError("Profile redirected outside directory")
                candidates = published_websites(markup, final, source)
                if not candidates and browser and browser.available:
                    result = browser.render(final, source["url"], client)
                    if result:
                        candidates = published_websites(result[0], result[1], source)
                found.extend(candidates)
                profiles[link] = {"checked_at": now, "matched": bool(candidates)}
            except Exception as e:
                profiles[link] = {"checked_at": now, "error": str(e)[:140]}
                errors.append({"source": name, "error": str(e)[:180]})
    return found, state, errors


def import_csv(path):
    """Optional operator-reviewed company list. No personal data is imported."""
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return [c for row in csv.DictReader(stream)
                if (c := candidate(row.get("name"), row.get("website"), "Reviewed CSV seed",
                                   "config/startup_seeds.csv", row.get("location") or ""))]


def select_companies(companies, jobs, now, budget, new_fraction=.5):
    """Reserve capacity for unseen leads and overdue existing employers."""
    if budget <= 0:
        return []
    stamp = datetime.fromisoformat(now)
    active = {j["company_id"] for j in jobs if j.get("status") == "open"}
    unseen, due = [], []
    for c in companies:
        if c.get("excluded") or c.get("feed_only"):
            continue
        if c.get("registry_board_pending"):
            due.append((1000, c))
            continue
        last = c.get("last_attempt")
        if not last:
            unseen.append(c)
            continue
        interval = 1 if c["id"] in active else 3 if c.get("emails") else 14 if c.get("crawl_status") == "failed" else 7
        try:
            age = (stamp - datetime.fromisoformat(last)).total_seconds()/86400
        except ValueError:
            age = interval
        if age >= interval:
            due.append((age / interval, c))
    unseen.sort(key=lambda c: (not bool(CITY.search(c.get("location") or "")), c.get("discovery_source") not in ("curated", "YC community directory"), c["name"].casefold(), c["id"]))
    due.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    refresh = [c for _, c in due]
    reserve = min(len(unseen), max(1, int(budget * new_fraction)))
    selected = unseen[:reserve] + refresh[:budget-reserve]
    if len(selected) < budget:
        selected.extend(unseen[reserve:reserve+budget-len(selected)])
    return selected
