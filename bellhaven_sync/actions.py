"""Apply an approved proposal to the CRM. Only the review app calls this.

Every action re-reads the live account first so a decision made on stale data
can't clobber a change someone made in the meantime, and the billing SOP is
re-checked at apply time.
"""
from datetime import date

from . import config
from .matcher import money


class Stale(RuntimeError):
    pass


def _note(existing, msg):
    line = f"{config.NOTE_TAG} {date.today().isoformat()}: {msg}"
    return f"{existing}\n{line}" if existing else line


def _existing_same_facility(crm, body, fmap):
    """Guard against double-creates (e.g. a timed-out POST that actually succeeded)."""
    from .normalize import norm_street, zip5
    nk, sk, zk = fmap.get("name", "name"), fmap.get("street", "street"), fmap.get("zip", "zip")
    for a in crm.list_accounts(q=body.get(nk, "")):
        if norm_street(a.get(sk)) == norm_street(body.get(sk)) and zip5(a.get(zk)) == zip5(body.get(zk)) \
                and a.get("parent_id") == body.get("parent_id") and not a.get("duplicate_of_account"):
            return a
    return None


def apply(crm, p, fmap=None, checkpoint=lambda r: None):
    fmap = fmap or {}
    nk = fmap.get("note", "note")
    kind, pl = p["kind"], p["payload"]

    if kind == "create":
        existing = _existing_same_facility(crm, pl["body"], fmap)
        if existing:
            return {"created_id": existing["id"], "response": "already existed; nothing created"}
        created = crm.create_account(pl["body"])
        return {"created_id": created.get("id"), "response": created}

    if kind == "update_fields":
        live = crm.get_account(pl["account_id"])
        for k, v in pl.get("before", {}).items():
            if live.get(k) != v:
                raise Stale(f"{k} changed since proposal (was {v!r}, now {live.get(k)!r}); re-run the pipeline")
        return {"response": crm.update_account(pl["account_id"], pl["changes"])}

    if kind == "reparent":
        live = crm.get_account(pl["account_id"])
        if live.get("parent_id") != pl["from_parent"]:
            raise Stale(f"parent changed since proposal (now {live.get('parent_id')!r})")
        rev, ar = money(live.get("lifetime_revenue")), money(live.get("outstanding_ar"))
        if rev > 0 and ar > 0:
            raise Stale(f"SOP: account now has revenue {rev} and AR {ar}; must be a CHOW, not a re-parent")
        body = {"parent_id": pl["to_parent"],
                nk: _note(live.get(nk), f"re-parented from {pl['from_parent']} to {pl['to_parent']} "
                                        f"(revenue {rev:,.2f}, AR {ar:,.2f} -> direct re-parent per SOP)")}
        return {"response": crm.update_account(pl["account_id"], body)}

    if kind == "chow":
        old = crm.get_account(pl["old_account_id"])
        prior = p.get("result") or {}
        new_id = prior.get("created_id") or old.get("chow_current_account")
        if not new_id:  # resume safely if a previous attempt created the account but failed to link it
            existing = _existing_same_facility(crm, pl["body"], fmap)
            new_id = existing["id"] if existing else crm.create_account(pl["body"]).get("id")
            checkpoint({"created_id": new_id})
        upd = crm.update_account(pl["old_account_id"], {"chow_current_account": new_id})
        return {"created_id": new_id, "response": upd}

    if kind == "mark_duplicate":
        live = crm.get_account(pl["account_id"])
        body = {"duplicate_of_account": pl["survivor_id"], "status": "Inactive",
                nk: _note(live.get(nk), f"duplicate of {pl['survivor_id']}. {pl.get('reason', '')}".strip())}
        return {"response": crm.update_account(pl["account_id"], body)}

    if kind == "flag_review":
        live = crm.get_account(pl["account_id"])
        body = {"status": pl["status"], nk: _note(live.get(nk), pl["reason"])}
        return {"response": crm.update_account(pl["account_id"], body)}

    raise ValueError(f"unknown proposal kind {kind}")
