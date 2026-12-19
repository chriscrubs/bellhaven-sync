import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
tmp = tempfile.mkdtemp()
os.environ["BH_DATA_DIR"] = tmp
os.environ["BH_DB_PATH"] = os.path.join(tmp, "p.db")
os.environ["BH_BASE_URL"] = "https://x.test"

from bellhaven_sync import config, store  # noqa: E402
from bellhaven_sync.app import create_app  # noqa: E402
from bellhaven_sync.pipeline import run  # noqa: E402
from fakes import FakeCRM, FakeWeb, acct  # noqa: E402

AL, MS, RN = "Assisted Living", "Memory Support", "Short-Term Rehabilitation & Nursing"
SITES = [
    ("bellhaven-of-maplewood", "Bellhaven of Maplewood", "10 Elm Street", "Maplewood", "OH", "45001", [AL]),
    ("bellhaven-of-wooster", "Bellhaven of Wooster", "22 Oak Ave", "Wooster", "OH", "44691", [RN]),
    ("bellhaven-of-saline", "Bellhaven of Saline", "5 Mill Rd", "Saline", "MI", "48176", [RN]),
    ("bellhaven-of-goshen", "Bellhaven of Goshen", "9 Lincoln Way E", "Goshen", "IN", "46526", [AL]),
    ("bellhaven-of-erie", "Bellhaven Shores of Erie", "300 Bay Dr", "Erie", "PA", "16501", [AL, MS]),
    ("amberly-manor", "Amberly Manor", "77 Hudson Pkwy", "Hudson", "OH", "44236", [AL]),
    ("bellhaven-new", "Bellhaven of Tiffin", "1 New St", "Tiffin", "OH", "44883", [RN]),
    ("bellhaven-meadows-of-findlay", "Bellhaven Meadows of Findlay", "1800 N Blanchard St", "Findlay", "OH", "45840", [AL, MS]),
    ("bellhaven-of-marion", "Bellhaven of Marion", "4 Center St", "Marion", "OH", "43302", [RN]),
]
ACCOUNTS = [
    acct("P_BH", "Bellhaven Senior Living", "400 Bellhaven Way", "Columbus", "OH", "43215", None),
    acct("P_BH2", "Bellhaven Senior Living LLC", "400 Bellhaven Way", "Columbus", "OH", "43215", None),
    acct("P_HV", "Harborview Care Group", "1 Harbor", "Cleveland", "OH", "44101", None),
    acct("P_CT", "Cedar Trail Senior Communities", "2 Cedar", "Ann Arbor", "MI", "48104", None),
    # 1 exact, no change
    acct("A1", "Bellhaven of Maplewood", "10 Elm St", "Maplewood", "OH", "45001", "P_BH", care=[AL]),
    # 2 renamed + under Harborview, no revenue -> reparent + rename
    acct("A2", "Harborview of Wooster", "22 Oak Avenue", "Wooster", "OH", "44691", "P_HV", care=[RN]),
    # 3 under Cedar Trail, revenue and AR -> CHOW
    acct("A3", "Cedar Trail of Saline", "5 Mill Road", "Saline", "MI", "48176", "P_CT", rev=120000, ar=4500, care=[RN]),
    # 4 revenue but no AR -> direct reparent
    acct("A4", "Bellhaven of Goshen", "9 Lincoln Way East", "Goshen", "IN", "46526", "P_HV", rev=50000, ar=0, care=[AL]),
    # 5 duplicate pair for Erie
    acct("A5", "Bellhaven Shores of Erie", "300 Bay Drive", "Erie", "PA", "16501", "P_BH", rev=10, care=[AL]),
    acct("A5b", "Bellhaven Shores Erie", "300 Bay Dr Ste 2", "Erie", "PA", "16501", None, care=[AL, MS]),
    # 6 Amberly under duplicate parent, inactive
    acct("A6", "Amberly Manor", "77 Hudson Parkway", "Hudson", "OH", "44236", "P_BH2", status="Inactive", care=[AL]),
    # 7 under Bellhaven, not on website
    acct("A7", "Bellhaven of Sandusky", "8 Lake St", "Sandusky", "OH", "44870", "P_BH", care=[RN]),
    # 8 unrelated facility in a Bellhaven city
    acct("A8", "Marion Healthcare Center", "900 Other Rd", "Marion", "OH", "43302", None),
    # 9 Findlay exists but outdated name under Bellhaven
    acct("A9", "Bellhaven Findlay", "1800 North Blanchard Street", "Findlay", "OH", "45840", "P_BH", care=[AL]),
    # 10 Marion matched by name only? different address -> low confidence
    acct("A10", "Bellhaven of Marion", "12 Old Rd", "Marion", "OH", "43302", "P_BH", care=[RN]),
]


def test_everything():
    web = FakeWeb(SITES, home_only={"bellhaven-meadows-of-findlay"})
    crm = FakeCRM(ACCOUNTS)
    db = store.connect()

    s1 = run(crm=crm, web_session=web, db=db)
    print(s1)
    assert s1["locations"] == 9
    pend = store.list_(db, "pending")
    by = {}
    for p in pend:
        by.setdefault(p["kind"], []).append(p)
        print(p["kind"], p["confidence"], p["title"])
    assert {p["payload"]["old_account_id"] for p in by["chow"]} == {"A3"}
    assert {p["account_id"] for p in by["reparent"]} == {"A2", "A4", "A6"}
    assert {(p["account_id"], p["payload"]["survivor_id"]) for p in by["mark_duplicate"]} == {("P_BH2", "P_BH"), ("A5b", "A5")}
    assert [p["slug"] for p in by["create"]] == ["bellhaven-new"]
    assert {p["account_id"] for p in by["flag_review"]} == {"A7"}
    assert not any(p["account_id"] == "A3" for p in by.get("update_fields", []))  # CHOW leaves old untouched
    assert not any(p["account_id"] == "A8" for p in pend)

    # rerun: nothing new
    s2 = run(crm=crm, web_session=web, db=db)
    assert s2["new"] == 0, s2

    # reject one, approve the rest through the app
    app = create_app(crm=crm, db=db).test_client()
    flag = by["flag_review"][0]
    assert app.post(f"/decide/{flag['key']}", data={"action": "reject"}).status_code == 302
    for p in store.list_(db, "pending"):
        r = app.post(f"/decide/{p['key']}", data={"action": "approve"})
        assert r.status_code == 302
    failed = store.list_(db, "failed")
    assert not failed, [(f["title"], f["error"]) for f in failed]

    a3 = crm.db["A3"]
    assert a3["parent_id"] == "P_CT" and a3["name"] == "Cedar Trail of Saline"
    new = crm.db[a3["chow_current_account"]]
    assert new["parent_id"] == "P_BH" and new["name"] == "Bellhaven of Saline"
    assert crm.db["A2"]["parent_id"] == "P_BH" and crm.db["A2"]["name"] == "Bellhaven of Wooster"
    assert crm.db["A4"]["parent_id"] == "P_BH"
    assert crm.db["A5b"]["duplicate_of_account"] == "A5" and crm.db["A5b"]["status"] == "Inactive"
    assert crm.db["A6"]["parent_id"] == "P_BH" and crm.db["A6"]["status"] == "Active"
    assert crm.db["A7"]["status"] == "Active"  # rejected
    assert crm.db["A9"]["name"] == "Bellhaven Meadows of Findlay"

    # third run after approvals: nothing new, rejected item not re-proposed
    s3 = run(crm=crm, web_session=web, db=db)
    print(s3)
    assert s3["new"] == 0, (s3, [p["title"] for p in store.list_(db, "pending")])
    assert app.get("/?status=applied").status_code == 200
    assert app.get("/noops").status_code == 200


if __name__ == "__main__":
    test_everything()
    print("OK")
