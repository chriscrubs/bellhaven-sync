import json
from . import config, matcher, scraper, store
from .crm import CRM


def _dump(name, obj):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (config.DATA_DIR / name).write_text(json.dumps(obj, indent=2, default=str))


def run(crm=None, web_session=None, db=None):
    crm = crm or CRM()
    db = db or store.connect()
    run_id = store.start_run(db)

    locations = scraper.scrape(session=web_session)
    accounts = crm.list_accounts()
    # list responses may be summaries; hydrate if billing / hierarchy fields are missing
    needed = ("parent_id", "lifetime_revenue", "outstanding_ar", "status")
    if accounts and any(k not in accounts[0] for k in needed):
        accounts = [crm.get_account(a["id"]) for a in accounts]
    proposals, noops, fmap, canonical = matcher.build(locations, accounts)

    _dump("locations.json", locations)
    _dump("accounts.json", accounts)
    _dump("fmap.json", fmap)
    _dump("noops.json", noops)

    stats = store.upsert_proposals(db, proposals, run_id)
    by_kind = {}
    for p in proposals:
        by_kind[p["kind"]] = by_kind.get(p["kind"], 0) + 1
    summary = {"locations": len(locations), "accounts": len(accounts), "parent_id": canonical["id"],
               "confident_no_change": len(noops), "findings_by_kind": by_kind, **stats}
    store.finish_run(db, run_id, summary)
    return summary
