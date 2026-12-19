"""CLI.

  python -m bellhaven_sync inspect   # show API shape + Bellhaven-related accounts (read only)
  python -m bellhaven_sync scrape    # print scraped locations (read only)
  python -m bellhaven_sync run       # scrape + match + queue proposals (no CRM writes)
  python -m bellhaven_sync serve     # review app on http://127.0.0.1:5050
"""
import json
import sys

from . import config


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd == "inspect":
        from .crm import CRM
        from .matcher import field_map
        crm = CRM()
        print("me:", json.dumps(crm.me(), indent=2))
        accts = crm.list_accounts()
        print(f"\n{len(accts)} accounts. Field map: {json.dumps(field_map(accts))}")
        print("\nSample account:", json.dumps(accts[0], indent=2) if accts else None)
        from collections import Counter
        f = field_map(accts)
        print("\ncare values:", dict(Counter(str(a.get(f["care"])) for a in accts)))
        print("status values:", dict(Counter(str(a.get("status")) for a in accts)))
        ids = {a["id"] for a in accts}
        parents = Counter(a.get("parent_id") for a in accts if a.get("parent_id"))
        print("\nParent accounts (id, name, children):")
        for pid, n in parents.most_common():
            name = next((a.get("name") for a in accts if a["id"] == pid), "(not in list)")
            print(f"  {pid}  {name!r}  children={n}")
        print("\nBellhaven / Harborview / Cedar Trail named accounts:")
        for a in accts:
            nm = (a.get("name") or "").lower()
            if any(w in nm for w in ("bellhaven", "harborview", "cedar trail")):
                print(f"  {a['id']}  {a.get('name')!r}  parent={a.get('parent_name') or a.get('parent_id')}  "
                      f"status={a.get('status')}  rev={a.get('lifetime_revenue')}  ar={a.get('outstanding_ar')}")
        print(f"\nunique ids: {len(ids)}")
    elif cmd == "scrape":
        from .scraper import scrape
        locs = scrape()
        print(json.dumps(locs, indent=2))
        print(f"{len(locs)} locations", file=sys.stderr)
    elif cmd == "run":
        from .pipeline import run
        print(json.dumps(run(), indent=2))
    elif cmd == "serve":
        from .app import create_app
        create_app().run(host="127.0.0.1", port=int(argv[2]) if len(argv) > 2 else 5050, debug=False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
