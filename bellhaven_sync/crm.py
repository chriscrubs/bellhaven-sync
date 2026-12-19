"""Thin client for the CRM sandbox API."""
import time
import requests

from . import config


class CRMError(RuntimeError):
    pass


def _items(payload):
    """The list endpoint's envelope isn't documented; accept the common shapes."""
    if isinstance(payload, list):
        return payload
    for key in ("items", "results", "data", "accounts", "contacts"):
        if isinstance(payload, dict) and isinstance(payload.get(key), list):
            return payload[key]
    raise CRMError(f"Unrecognised list response shape: keys={list(payload)[:10]}")


def _norm(a):
    if isinstance(a, dict) and "id" not in a and "account_id" in a:
        a["id"] = a["account_id"]
    return a


class CRM:
    def __init__(self, token=None, api_base=None, session=None):
        self.token = token or config.TOKEN
        if not self.token:
            raise CRMError("Set BH_TOKEN to your candidate API token.")
        self.api = (api_base or config.API_BASE).rstrip("/")
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {self.token}", "Accept": "application/json"})

    def _req(self, method, path, **kw):
        url = self.api + path
        for attempt in range(4):
            r = self.s.request(method, url, timeout=30, **kw)
            if r.status_code in (429, 502, 503, 504) and attempt < 3:
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise CRMError(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
            return r.json() if r.content else {}
        raise CRMError(f"{method} {path} failed after retries")

    def me(self):
        return self._req("GET", "/me")

    def list_accounts(self, page_size=100, **filters):
        out, page, seen = [], 1, set()
        while True:
            payload = self._req("GET", "/accounts", params={**filters, "page": page, "page_size": page_size})
            batch = [_norm(a) for a in _items(payload)]
            new = [a for a in batch if a.get("id") not in seen]
            if not new:
                break
            out.extend(new)
            seen.update(a.get("id") for a in new)
            total = payload.get("total") if isinstance(payload, dict) else None
            if len(batch) < page_size or (total is not None and len(out) >= total):
                break
            page += 1
            if page > 200:
                break
        return out

    def get_account(self, account_id):
        return _norm(self._req("GET", f"/accounts/{account_id}"))

    def create_account(self, body):
        return _norm(self._req("POST", "/accounts", json=body))

    def update_account(self, account_id, body):
        return _norm(self._req("PATCH", f"/accounts/{account_id}", json=body))
