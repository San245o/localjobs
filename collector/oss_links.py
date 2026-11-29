"""Company-published GitHub links become discovery candidates, not hiring claims."""
import re
from urllib.parse import urlparse
from bs4 import BeautifulSoup
from .core import domain, same_domain

IGNORE = {'login','signup','features','topics','marketplace','sponsors','settings','orgs',
          'users','search','collections','explore','about','pricing','enterprise'}


def company_github_links(markup, source_url, website):
    if not same_domain(source_url, website):
        return []
    soup = BeautifulSoup(markup, 'html.parser')
    brand = re.sub(r'\W+', '', domain(website).split('.')[0]).lower()
    found = {}
    for a in soup.select('a[href]'):
        p = urlparse(a['href'])
        bits = p.path.strip('/').split('/')
        owner = bits[0]
        if p.scheme != 'https' or p.hostname != 'github.com' or p.username or p.password:
            continue
        if owner.lower() in IGNORE or not re.fullmatch(r'[A-Za-z0-9-]{1,39}', owner):
            continue
        social = a.find_parent(['header','nav','footer']) is not None or 'github' in a.get('aria-label','').lower()
        brand_match = len(brand) >= 5 and brand == re.sub(r'\W+', '', owner).lower()
        if social or brand_match:
            found[owner.lower()] = {'login':owner, 'evidence_url':source_url}
    return list(found.values())
