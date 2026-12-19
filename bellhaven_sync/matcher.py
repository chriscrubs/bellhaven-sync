"""Match scraped locations to CRM accounts and turn the result into proposals.

Nothing here writes to the CRM. Output is a list of proposal dicts that the
store persists and the review app shows.
"""
import hashlib
import json
from datetime import date

from . import config
from .normalize import (care_set, digits, is_bellhaven_corporate_name, norm_street, norm_text,
                        similarity, street_number, token_jaccard, zip5)

# --------------------------------------------------------------------------- field mapping
CANDIDATES = {
    "name": ["name", "account_name"],
    "street": ["billing_street", "street", "address", "street_address", "address1", "address_line1"],
    "city": ["billing_city", "city"],
    "state": ["billing_state", "state"],
    "zip": ["billing_zip", "zip", "zip_code", "postal_code", "zipcode"],
    "phone": ["phone", "phone_number"],
    "care": ["care_type", "care_offerings", "care_types", "services", "offerings", "service_lines"],
    "parent_id": ["parent_id"],
    "status": ["status"],
    "note": ["note", "notes"],
    "lifetime_revenue": ["lifetime_revenue"],
    "outstanding_ar": ["outstanding_ar"],
    "duplicate_of": ["duplicate_of_account", "duplicate_of_account_id"],
    "chow": ["chow_current_account", "chow_current_account_id"],
}


def field_map(accounts):
    keys = set()
    for a in accounts:
        keys.update(a.keys())
    fmap = {}
    for logical, opts in CANDIDATES.items():
        fmap[logical] = next((o for o in opts if o in keys), None)
    # documented fields: fall back to the documented names even if every value is absent
    for logical, default in (("parent_id", "parent_id"), ("status", "status"), ("note", "note"),
                             ("duplicate_of", "duplicate_of_account"), ("chow", "chow_current_account"),
                             ("name", "name"), ("street", "street"), ("city", "city"),
                             ("state", "state"), ("zip", "zip")):
        fmap[logical] = fmap[logical] or default
    return fmap


def g(acct, fmap, logical):
    k = fmap.get(logical)
    return acct.get(k) if k else None


def money(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


# --------------------------------------------------------------------------- scoring
def score(loc, acct, fmap):
    parts = {}
    s_loc, s_acc = norm_street(loc.get("street")), norm_street(g(acct, fmap, "street"))
    if s_loc and s_loc == s_acc:
        parts["street exact"] = 40
    elif s_loc and s_acc and street_number(s_loc) == street_number(s_acc) and token_jaccard(s_loc, s_acc) >= 0.5:
        parts["street similar"] = 25
    if zip5(loc.get("zip")) and zip5(loc.get("zip")) == zip5(g(acct, fmap, "zip")):
        parts["zip"] = 15
    if norm_text(loc.get("city")) and norm_text(loc.get("city")) == norm_text(g(acct, fmap, "city")) \
            and norm_text(loc.get("state")) == norm_text(g(acct, fmap, "state")):
        parts["city+state"] = 10
    if fmap.get("phone") and digits(loc.get("phone")) and digits(loc.get("phone")) == digits(g(acct, fmap, "phone")):
        parts["phone"] = 10
    if norm_text(loc.get("name")) == norm_text(g(acct, fmap, "name")):
        parts["name exact"] = 30
    else:
        sim = similarity(loc.get("name"), g(acct, fmap, "name"))
        if sim >= 0.5:
            parts[f"name similar ({sim:.2f})"] = round(25 * sim)
    has_address_evidence = any(k.startswith("street") or k == "zip" or k == "phone" for k in parts)
    total = sum(parts.values())
    if not has_address_evidence:
        total = min(total, config.CONFIDENT - 1)  # a name alone is never a confident match
    return total, parts


def snapshot(acct, fmap):
    keys = ["name", "street", "city", "state", "zip", "phone", "care", "parent_id", "status",
            "lifetime_revenue", "outstanding_ar", "duplicate_of", "chow", "note"]
    return {"id": acct.get("id"), **{k: g(acct, fmap, k) for k in keys if fmap.get(k)}}


def survivor_rank(acct, fmap, canonical_id, sc):
    return (
        money(g(acct, fmap, "lifetime_revenue")) > 0,          # billing history lives here
        g(acct, fmap, "parent_id") == canonical_id,
        (g(acct, fmap, "status") or "").lower() == "active",
        sum(1 for v in acct.values() if v not in (None, "", [], 0)),
        sc,
    )


# --------------------------------------------------------------------------- proposals
def _stable(obj):
    """Drop dated / free-text parts so the same finding hashes the same on every run."""
    if isinstance(obj, dict):
        return {k: _stable(v) for k, v in obj.items()
                if k not in ("reason", "before") and not (isinstance(v, str) and config.NOTE_TAG in v)}
    if isinstance(obj, list):
        return [_stable(v) for v in obj]
    return obj


def _key(kind, subject, payload):
    blob = json.dumps(_stable(payload), sort_keys=True, default=str)
    return f"{kind}:{subject}:{hashlib.sha1(blob.encode()).hexdigest()[:12]}"


def proposal(kind, subject, title, payload, evidence, confidence="high", account_id=None, slug=None):
    return {"key": _key(kind, subject, payload), "kind": kind, "subject": subject, "title": title,
            "payload": payload, "evidence": evidence, "confidence": confidence,
            "account_id": account_id, "slug": slug}


CARE_SYNONYMS = {
    "assisted living": ["assisted living"],
    "memory support": ["memory care", "memory support", "memory"],
    "short term rehabilitation and nursing": ["skilled nursing", "short term rehabilitation and nursing",
                                              "rehabilitation", "rehab", "nursing"],
}


def care_vocab(accounts, fmap):
    vals = set()
    for a in accounts:
        v = g(a, fmap, "care")
        if isinstance(v, list):
            vals.update(x for x in v if x)
        elif v:
            vals.update(x.strip() for x in str(v).split(",") if x.strip())
    return sorted(vals)


def map_care(offerings, vocab):
    """Translate website care offerings into the CRM's own care_type values."""
    out = []
    for o in offerings or []:
        syns = CARE_SYNONYMS.get(norm_text(o), [norm_text(o)])
        hit = next((v for syn in syns for v in vocab if norm_text(v) == syn), None) \
            or next((v for syn in syns for v in vocab if syn in norm_text(v)), None)
        out.append(hit or o)
    return list(dict.fromkeys(out))


def website_fields(loc, fmap, care_template=None, vocab=()):
    out = {fmap["name"]: loc["name"], fmap["street"]: loc["street"], fmap["city"]: loc["city"],
           fmap["state"]: loc["state"], fmap["zip"]: loc["zip"]}
    if fmap.get("phone") and loc.get("phone"):
        out[fmap["phone"]] = loc["phone"]
    if fmap.get("care") and loc.get("care_offerings"):
        mapped = map_care(loc["care_offerings"], vocab)
        out[fmap["care"]] = mapped if isinstance(care_template, list) else ", ".join(mapped)
    return out


def field_diffs(loc, acct, fmap):
    changes = {}
    if norm_text(loc.get("name")) != norm_text(g(acct, fmap, "name")):
        changes[fmap["name"]] = loc["name"]
    if loc.get("street") and norm_street(loc["street"]) != norm_street(g(acct, fmap, "street")):
        changes[fmap["street"]] = loc["street"]
    if loc.get("city") and norm_text(loc["city"]) != norm_text(g(acct, fmap, "city")):
        changes[fmap["city"]] = loc["city"]
    if loc.get("state") and norm_text(loc["state"]) != norm_text(g(acct, fmap, "state")):
        changes[fmap["state"]] = loc["state"]
    if loc.get("zip") and zip5(loc["zip"]) != zip5(g(acct, fmap, "zip")):
        changes[fmap["zip"]] = loc["zip"]
    # Phone is used as match evidence only. It isn't one of the fields the brief asks us to sync, so
    # overwriting it would add changes nobody asked for. Set BH_SYNC_PHONE=1 to include it.
    if config.SYNC_PHONE and fmap.get("phone") and loc.get("phone") \
            and digits(loc["phone"]) != digits(g(acct, fmap, "phone")):
        changes[fmap["phone"]] = loc["phone"]
    return changes


def build(locations, accounts, today=None):
    today = today or date.today().isoformat()
    fmap = field_map(accounts)
    by_id = {a["id"]: a for a in accounts}
    has_children = {g(a, fmap, "parent_id") for a in accounts if g(a, fmap, "parent_id")}
    care_template = next((g(a, fmap, "care") for a in accounts if g(a, fmap, "care") not in (None, "")), None)
    vocab = care_vocab(accounts, fmap)

    # ---- find the Bellhaven parent account(s)
    bh_parents = [a for a in accounts if is_bellhaven_corporate_name(g(a, fmap, "name"))]
    if not bh_parents:
        raise RuntimeError("No Bellhaven parent account found in CRM; create it first.")

    def parent_rank(a):
        kids = sum(1 for x in accounts if g(x, fmap, "parent_id") == a["id"])
        return (not g(a, fmap, "duplicate_of"),
                (g(a, fmap, "status") or "").lower() == "active",
                norm_text(g(a, fmap, "name")).replace("parent account", "").strip() == norm_text(config.PARENT_NAME),
                config.PARENT_ADDRESS_HINT.lower() in str(g(a, fmap, "street") or "").lower(),
                kids)
    bh_parents.sort(key=parent_rank, reverse=True)
    canonical = bh_parents[0]
    cid = canonical["id"]
    bh_parent_ids = {a["id"] for a in bh_parents}
    parent_like = has_children | bh_parent_ids

    proposals, noops = [], []

    for dup in bh_parents[1:]:
        if g(dup, fmap, "duplicate_of") == cid:
            continue
        proposals.append(proposal(
            "mark_duplicate", dup["id"], f"Duplicate parent account: {g(dup, fmap, 'name')}",
            {"account_id": dup["id"], "survivor_id": cid,
             "reason": f"Duplicate Bellhaven corporate account; surviving parent is {cid}."},
            {"loser": snapshot(dup, fmap), "survivor": snapshot(canonical, fmap),
             "why": "Both look like the Bellhaven corporate parent. Survivor chosen by: not already a duplicate, "
                    "Active, exact name, corporate address, most child facilities."},
            account_id=dup["id"]))

    # facility candidates: not a parent company, not a historical (dup / CHOW'd) record
    facilities = [a for a in accounts if a["id"] not in parent_like
                  and not g(a, fmap, "duplicate_of") and not g(a, fmap, "chow")]

    # ---- score every pair, then assign greedily, best first
    scored = {}
    for loc in locations:
        rows = []
        for a in facilities:
            sc, parts = score(loc, a, fmap)
            if sc >= config.POSSIBLE:
                rows.append((sc, parts, a))
        rows.sort(key=lambda r: r[0], reverse=True)
        scored[loc["slug"]] = rows

    claimed = set()
    for loc in sorted(locations, key=lambda l: -(scored[l["slug"]][0][0] if scored[l["slug"]] else 0)):
        rows = [r for r in scored[loc["slug"]] if r[2]["id"] not in claimed]
        cand_evidence = [{"id": a["id"], "name": g(a, fmap, "name"), "score": sc, "parts": parts}
                         for sc, parts, a in scored[loc["slug"]][:5]]
        if not rows:
            body = website_fields(loc, fmap, care_template, vocab)
            body.update({fmap["parent_id"]: cid, fmap["status"]: "Active",
                         fmap["note"]: f"{config.NOTE_TAG} {today}: created from {loc['url']}"})
            proposals.append(proposal(
                "create", loc["slug"], f"New account: {loc['name']} ({loc['city']}, {loc['state']})",
                {"body": body}, {"website": loc, "candidates": cand_evidence,
                                 "why": f"No CRM facility scored >= {config.POSSIBLE} against this location."},
                slug=loc["slug"]))
            continue

        confident = [r for r in rows if r[0] >= config.CONFIDENT]
        cluster = confident if confident else rows[:1]
        cluster.sort(key=lambda r: survivor_rank(r[2], fmap, cid, r[0]), reverse=True)
        sc, parts, acct = cluster[0]
        conf = "high" if sc >= config.CONFIDENT else "low"
        claimed.update(r[2]["id"] for r in cluster)
        base_ev = {"website": loc, "crm": snapshot(acct, fmap), "score": sc, "parts": parts,
                   "candidates": cand_evidence,
                   "care": {"website": loc.get("care_offerings"), "website_in_crm_terms": map_care(loc.get("care_offerings"), vocab),
                            "crm": g(acct, fmap, "care")}}
        produced = False

        for dsc, dparts, d in cluster[1:]:
            produced = True
            proposals.append(proposal(
                "mark_duplicate", d["id"], f"Duplicate of {g(acct, fmap, 'name')}: {g(d, fmap, 'name')}",
                {"account_id": d["id"], "survivor_id": acct["id"],
                 "reason": f"Same facility as {acct['id']} ({loc['url']})."},
                {"website": loc, "loser": snapshot(d, fmap), "loser_score": dsc, "loser_parts": dparts,
                 "survivor": snapshot(acct, fmap), "survivor_score": sc,
                 "why": "Both accounts match this website location. Survivor ranked by: has revenue history, "
                        "already under Bellhaven, Active, most complete record, match score."},
                account_id=d["id"], slug=loc["slug"]))

        wrong_parent = g(acct, fmap, "parent_id") != cid
        rev, ar = money(g(acct, fmap, "lifetime_revenue")), money(g(acct, fmap, "outstanding_ar"))
        cur_parent = by_id.get(g(acct, fmap, "parent_id"))
        parent_ev = {"current_parent": snapshot(cur_parent, fmap) if cur_parent else g(acct, fmap, "parent_id"),
                     "target_parent": snapshot(canonical, fmap),
                     "sop": {"lifetime_revenue": rev, "outstanding_ar": ar,
                             "rule": "revenue > 0 AND AR > 0 -> CHOW (new account); otherwise re-parent directly"}}

        if wrong_parent and rev > 0 and ar > 0:
            produced = True
            body = website_fields(loc, fmap, care_template, vocab)
            body.update({fmap["parent_id"]: cid, fmap["status"]: "Active",
                         fmap["note"]: f"{config.NOTE_TAG} {today}: CHOW successor of {acct['id']} "
                                       f"(old account kept for billing: revenue {rev:,.2f}, AR {ar:,.2f})."})
            proposals.append(proposal(
                "chow", acct["id"], f"CHOW: new Bellhaven account for {loc['name']}",
                {"old_account_id": acct["id"], "body": body},
                {**base_ev, **parent_ev, "why": "Wrong parent, and the account has revenue history AND open AR. "
                 "Old account is left untouched except chow_current_account -> new id."},
                confidence=conf, account_id=acct["id"], slug=loc["slug"]))
            continue  # the old account must stay exactly as it is

        if wrong_parent:
            produced = True
            proposals.append(proposal(
                "reparent", acct["id"], f"Re-parent {g(acct, fmap, 'name')} -> {g(canonical, fmap, 'name')}",
                {"account_id": acct["id"], "from_parent": g(acct, fmap, "parent_id"), "to_parent": cid},
                {**base_ev, **parent_ev, "why": "Location is on the Bellhaven website but the account sits under "
                 "another parent. SOP allows a direct re-parent (no revenue history or no open AR)."},
                confidence=conf, account_id=acct["id"], slug=loc["slug"]))

        changes = field_diffs(loc, acct, fmap)
        if (g(acct, fmap, "status") or "").lower() != "active":
            changes[fmap["status"]] = "Active"
        if changes:
            produced = True
            before = {k: acct.get(k) for k in changes}
            proposals.append(proposal(
                "update_fields", acct["id"], f"Update {g(acct, fmap, 'name')}: {', '.join(changes)}",
                {"account_id": acct["id"], "changes": changes, "before": before},
                {**base_ev, "diff": {k: {"crm": before[k], "website": v} for k, v in changes.items()},
                 "why": "Matched account differs from the website (website treated as source of truth)."},
                confidence=conf, account_id=acct["id"], slug=loc["slug"]))

        if not produced:
            noops.append({"slug": loc["slug"], "name": loc["name"], "account_id": acct["id"], "score": sc,
                          "confidence": conf})
        elif conf == "low":
            pass

    # ---- accounts under Bellhaven that the website no longer lists
    for a in facilities:
        if a["id"] in claimed or g(a, fmap, "parent_id") not in bh_parent_ids:
            continue
        if (g(a, fmap, "status") or "").lower() in ("needs review", "inactive"):
            continue
        proposals.append(proposal(
            "flag_review", a["id"], f"Not on website: {g(a, fmap, 'name')}",
            {"account_id": a["id"], "status": "Needs Review",
             "reason": "Under Bellhaven in CRM but not listed on bellhaven website "
                       f"as of {today}; possibly sold or closed. Parent left unchanged pending research."},
            {"crm": snapshot(a, fmap),
             "why": "No website location matched this account. We can't tell from the site who owns it now, "
                    "so it is flagged rather than re-parented or deactivated."},
            account_id=a["id"]))

    return proposals, noops, fmap, canonical
