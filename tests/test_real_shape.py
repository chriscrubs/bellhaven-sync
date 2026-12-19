"""Same scenarios, but with the CRM's real field names (account_id, billing_*, '(Parent Account)')."""
import copy, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent)); sys.path.insert(0, str(Path(__file__).resolve().parent))
tmp = tempfile.mkdtemp(); os.environ.update(BH_DATA_DIR=tmp, BH_DB_PATH=os.path.join(tmp, "p.db"), BH_BASE_URL="https://x.test")
import test_end_to_end as T
from bellhaven_sync import crm as crm_mod, store
from bellhaven_sync.pipeline import run
from bellhaven_sync.app import create_app
from fakes import FakeCRM, FakeWeb

REN = {"street": "billing_street", "city": "billing_city", "state": "billing_state", "zip": "billing_zip"}
def real(a):
    b = {REN.get(k, k): ("" if v is None else v) for k, v in a.items() if k != "care_offerings"}
    b["account_id"] = b.pop("id"); b["care_type"] = ", ".join({"Short-Term Rehabilitation & Nursing": "Skilled Nursing"}.get(c, c) for c in (a["care_offerings"] or []))
    if b["account_id"].startswith("P_"): b["name"] += " (Parent Account)"
    return b

class RealShapeCRM(FakeCRM):
    def __init__(self, accts):
        self.db = {a["account_id"]: copy.deepcopy(a) for a in accts}; self.writes = []
    def _out(self, a):
        return crm_mod._norm(copy.deepcopy(a))
    def list_accounts(self, page_size=100, **f):
        q = (f.get("q") or "").lower()
        return [self._out(a) for a in self.db.values() if q in a["name"].lower()]
    def get_account(self, i): return self._out(self.db[i])
    def create_account(self, body):
        i = "001NEW%04d" % len(self.db); self.db[i] = {"account_id": i, "lifetime_revenue": 0, "outstanding_ar": 0,
            "duplicate_of_account": "", "chow_current_account": "", **body}; return self._out(self.db[i])
    def update_account(self, i, body): self.db[i].update(body); return self._out(self.db[i])

crm = RealShapeCRM([real(a) for a in T.ACCOUNTS]); web = FakeWeb(T.SITES, home_only={"bellhaven-meadows-of-findlay"})
db = store.connect()
print(run(crm=crm, web_session=web, db=db))
for p in store.list_(db, "pending"): print(" ", p["kind"], p["title"])
app = create_app(crm=crm, db=db).test_client()
for p in store.list_(db, "pending"): app.post(f"/decide/{p['key']}", data={"action": "approve"})
assert not store.list_(db, "failed"), [(f["title"], f["error"]) for f in store.list_(db, "failed")]
a3 = crm.db["A3"]; new = crm.db[a3["chow_current_account"]]
assert new["parent_id"] == "P_BH" and new["care_type"] == "Skilled Nursing" and new["billing_zip"] == "48176", new
assert crm.db["A2"]["parent_id"] == "P_BH" and crm.db["A5b"]["duplicate_of_account"] == "A5"
s3 = run(crm=crm, web_session=web, db=db); assert s3["new"] == 0, s3
print("OK real shape")
