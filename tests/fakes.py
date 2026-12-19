"""In-memory stand-ins for the website and the CRM, used by the tests."""
import copy
import uuid


class Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.HTTPError(str(self.status_code))


def card(slug, name):
    return f'<div class="c"><h3><a href="/communities/{slug}">{name}</a></h3><p>X, OH</p></div>'


def detail(name, street, city, state, z, care, phone="(555) 555-0100"):
    tags = "".join(f"<span class='tag'>{c}</span>" for c in care)
    return f"""<html><body><h1>{name}</h1><dl>
<dt>Address</dt><dd>{street}<br>{city}, {state} {z}</dd>
<dt>Care Offerings</dt><dd>{tags}</dd><dt>Administrator</dt><dd>Pat</dd><dt>Phone</dt><dd>{phone}</dd></dl>
<p><a href="/communities">← Back to all communities</a></p></body></html>"""


class FakeWeb:
    def __init__(self, sites, home_only=()):
        self.headers = {}
        self.pages = {}
        listed = [s for s in sites if s[0] not in home_only]
        chunks = [listed[i:i + 3] for i in range(0, len(listed), 3)]
        base = "https://x.test/"
        home = "<html>" + "".join(card(s[0], s[1]) for s in sites if s[0] in home_only) + "</html>"
        self.pages[base] = home
        self.pages[base + "about"] = "<p>about</p>"
        for i, ch in enumerate(chunks, 1):
            nxt = f'<a href="/communities?page={i + 1}">Next →</a>' if i < len(chunks) else ""
            html = "".join(card(s[0], s[1]) for s in ch) + nxt
            self.pages[base + "communities" + ("" if i == 1 else f"?page={i}")] = html
        for s in sites:
            self.pages[base + "communities/" + s[0]] = detail(*s[1:])

    def get(self, url, timeout=None):
        return Resp(self.pages[url]) if url in self.pages else Resp("nf", 404)


class FakeCRM:
    def __init__(self, accounts):
        self.db = {a["id"]: copy.deepcopy(a) for a in accounts}
        self.writes = []

    def me(self):
        return {"candidate": "test"}

    def list_accounts(self, page_size=100, **filters):
        q = (filters.get("q") or "").lower()
        return [copy.deepcopy(a) for a in self.db.values() if q in (a.get("name") or "").lower()]

    def get_account(self, i):
        return copy.deepcopy(self.db[i])

    def create_account(self, body):
        i = "acc_" + uuid.uuid4().hex[:8]
        self.db[i] = {"id": i, "lifetime_revenue": 0, "outstanding_ar": 0, "duplicate_of_account": None,
                      "chow_current_account": None, **body}
        self.writes.append(("POST", i, body))
        return copy.deepcopy(self.db[i])

    def update_account(self, i, body):
        self.db[i].update(body)
        self.writes.append(("PATCH", i, body))
        return copy.deepcopy(self.db[i])


def acct(i, name, street, city, state, z, parent, rev=0, ar=0, status="Active", care=None, note=""):
    return {"id": i, "name": name, "street": street, "city": city, "state": state, "zip": z, "parent_id": parent,
            "status": status, "lifetime_revenue": rev, "outstanding_ar": ar, "note": note,
            "duplicate_of_account": None, "chow_current_account": None, "care_offerings": care,
            "phone": None}
