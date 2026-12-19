"""Scrape every Bellhaven community from the public website.

Discovery is deliberately broad: the directory is paginated, and the home page
links to at least one community that the directory does not list, so we collect
/communities/<slug> links from the home page, /about and every directory page.
"""
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from . import config

SLUG_RE = re.compile(r"^/communities/([a-z0-9][a-z0-9-]*)/?$")
CITY_LINE_RE = re.compile(r"^(?P<city>.+?),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5})(?:-\d{4})?$")


def _get(session, url):
    r = session.get(url, timeout=30)
    r.raise_for_status()
    return r.text


def community_links(html, base):
    soup = BeautifulSoup(html, "html.parser")
    slugs = {}
    for a in soup.find_all("a", href=True):
        path = urlparse(urljoin(base, a["href"])).path
        m = SLUG_RE.match(path)
        if m:
            slugs[m.group(1)] = urljoin(base, path)
    next_link = None
    for a in soup.find_all("a", href=True):
        if "next" in a.get_text(" ", strip=True).lower():
            next_link = urljoin(base, a["href"])
    return slugs, next_link, soup


def parse_detail(html, url):
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.find("h1")
    rec = {
        "slug": SLUG_RE.match(urlparse(url).path).group(1),
        "url": url,
        "name": h1.get_text(" ", strip=True) if h1 else None,
        "street": None, "city": None, "state": None, "zip": None,
        "care_offerings": [], "administrator": None, "phone": None,
    }
    fields = {}
    for dt in soup.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is not None:
            fields[dt.get_text(" ", strip=True).lower()] = dd
    addr = fields.get("address")
    if addr is not None:
        lines = [s.strip() for s in addr.stripped_strings if s.strip()]
        for i, line in enumerate(lines):
            m = CITY_LINE_RE.match(line)
            if m:
                rec.update(city=m["city"], state=m["state"], zip=m["zip"])
                rec["street"] = " ".join(lines[:i]) or None
                break
        else:
            rec["street"] = lines[0] if lines else None
    care = fields.get("care offerings")
    if care is not None:
        tags = [c.get_text(" ", strip=True) for c in care.find_all(recursive=False)]
        rec["care_offerings"] = [t for t in tags if t] or [
            t.strip() for t in care.get_text(",", strip=True).split(",") if t.strip()]
    if "administrator" in fields:
        rec["administrator"] = fields["administrator"].get_text(" ", strip=True)
    if "phone" in fields:
        rec["phone"] = fields["phone"].get_text(" ", strip=True)
    return rec


def scrape(base_url=None, session=None):
    base = (base_url or config.BASE_URL).rstrip("/") + "/"
    s = session or requests.Session()
    s.headers.setdefault("User-Agent", "bellhaven-sync/1.0")

    slugs = {}
    found_on = {}
    for start in (base, urljoin(base, "about")):
        try:
            got, _, _ = community_links(_get(s, start), start)
        except requests.HTTPError:
            continue
        for k, v in got.items():
            slugs.setdefault(k, v)
            found_on.setdefault(k, "home/about page")

    url, pages = urljoin(base, "communities"), 0
    while url and pages < 50:
        got, nxt, _ = community_links(_get(s, url), url)
        for k, v in got.items():
            slugs.setdefault(k, v)
            found_on[k] = "directory"
        pages += 1
        url = nxt if nxt and nxt != url else None

    locations = []
    for slug, link in sorted(slugs.items()):
        rec = parse_detail(_get(s, link), link)
        rec["listed_in_directory"] = found_on.get(slug) == "directory"
        locations.append(rec)
    return locations
