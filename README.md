# bellhaven-sync

A daily pipeline. It scrapes every Bellhaven Senior Living community from the website, matches each one to the CRM, and queues the fixes it finds. A reviewer approves or rejects each fix in a small local app. **Nothing reaches the CRM until someone approves it.**

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export BH_TOKEN=bh_...            # your candidate token (kept out of the repo)

python -m bellhaven_sync inspect  # read-only: API shape, field map, parent accounts
python -m bellhaven_sync scrape   # read-only: what the website lists
python -m bellhaven_sync run      # scrape + match + queue proposals (no CRM writes)
python -m bellhaven_sync serve    # review app at http://127.0.0.1:5050
python tests/test_end_to_end.py   # offline test against a fake site + fake CRM
```

Schedule: `crontab.txt` (cron) or `.github/workflows/daily-sync.yml` (GitHub Actions).

## Layout

| file | role |
|---|---|
| `scraper.py` | Finds community links on the home page, /about and every directory page (by following "Next"). It then parses each detail page's `<dl>`: address, city/state/zip, care offerings, administrator and phone. |
| `matcher.py` | Scores each website location against each CRM account, assigns matches, and builds the proposals. |
| `store.py` | SQLite queue of proposals and decisions. This is what makes re-runs idempotent. |
| `actions.py` | Writes one approved proposal through the API. It re-reads the live account first. |
| `app.py` | Flask review UI: shows the evidence, approve/reject, a bulk approve, and a "run now" button. |

## Writeup

**Matching.** Each website location is scored against every CRM account that is a facility, meaning it isn't a parent company, a duplicate or an old CHOW record. Points come from: normalized street (abbreviations, directionals and suite numbers removed) up to 40, 5-digit ZIP 15, city+state 10, phone 10, and name up to 30. The name is compared fuzzily after removing brand and filler words, so "Harborview of Wooster" can still match "Bellhaven of Wooster" on its address. A name alone can never produce a confident match. Address is what proves identity, because names change at every acquisition.

Score bands: 60+ is a confident match. 40–59 is a match shown to the reviewer as LOW CONFIDENCE. Below 40, the location gets a new account. Assignment goes best score first, so one account can't match two locations. If several accounts match one location with confidence, they are duplicates. The survivor is chosen by revenue history first (so billing links don't break), then by being under Bellhaven already, being Active, and having the most complete record. The others get `duplicate_of_account` set to the survivor and become Inactive, with a note.

The Bellhaven parent is found by name. If more than one corporate Bellhaven account exists, the one that is Active, has the exact name and corporate address, and has the most children wins. The others are proposed as duplicates, and their children are re-parented.

**Classifications.**
- Confident match, no change: listed on the "no change" page.
- Field fix: name, address (street/city/state/zip), or setting status back to Active. Phone helps confirm a match but isn't synced, because the brief doesn't list it. Care offerings are shown as evidence, translated into the CRM's own care-type values (e.g. "Short-Term Rehabilitation & Nursing" becomes "Skilled Nursing"). They are written only on new accounts. The CRM holds one value per account while the website lists several, so overwriting existing values would be a guess.
- Wrong parent: follows the billing SOP. If lifetime revenue > 0 **and** outstanding AR > 0, it's a CHOW. A new account is created under Bellhaven, and the old account gets only `chow_current_account`; nothing else on it changes. Otherwise the existing account is re-parented directly. The SOP is checked again when the change is applied, in case the billing figures changed after the proposal was made.
- Not in CRM: a new account is created under Bellhaven.
- Under Bellhaven but not on the website: status becomes **Needs Review** and a note is added. The parent is left alone. The website shows the location is gone, but it doesn't show whether it was sold, closed or renamed. Deactivating it or moving it to another parent would be a guess.

**Re-runs.** Each proposal has a key: kind + subject + a hash of its payload, with dates and note text left out. A key that has already been decided is never queued again. A pending item that later runs no longer produce is marked superseded. Creates check for an existing account first, so a timed-out POST can't create a duplicate. A CHOW saves the new account's id before linking it, so a failed run can resume.

**AI use.** Claude read the brief and the site, then drafted the scraper, matcher, store and app. It also wrote a fake website and CRM covering every scenario: rename, wrong parent with and without AR, duplicates, a duplicate parent, inactive-but-listed, not on the site, home-page-only communities, and a near miss in the same city. I checked each proposal's evidence in the review app and made the judgment call on Union Square.

**Next.** Keep a change history per account so ownership changes can be dated. Pull in a second source, such as state licensing or CMS ownership data, to find who a dropped facility belongs to now. Send alerts when a whole group of facilities moves parent at once, which signals an acquisition. Add an "undo" in the app built from each change's before snapshot.
