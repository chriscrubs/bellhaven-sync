"""Local review app. Nothing is written to the CRM except from the approve handlers."""
import json

from markupsafe import escape

from flask import Flask, abort, redirect, render_template_string, request, url_for

from . import actions, config, store

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Bellhaven sync review</title>
<style>
 body{font:14px/1.45 system-ui,sans-serif;margin:0;background:#f6f6f3;color:#222}
 header{background:#2d5a4a;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
 header a{color:#fff} main{padding:16px 24px;max-width:1300px}
 .tabs a{margin-right:14px} .tabs a.on{font-weight:700}
 .card{background:#fff;border:1px solid #ddd;border-radius:6px;margin:12px 0;padding:12px 16px}
 .kind{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;background:#e7e2d3;margin-right:6px}
 .chow{background:#f4c7c3}.reparent{background:#fde293}.mark_duplicate{background:#d7c8f0}
 .create{background:#c8e6c9}.update_fields{background:#cfe3f5}.flag_review{background:#eee}
 .low{color:#b00;font-weight:700} table{border-collapse:collapse;margin:6px 0} td,th{border:1px solid #e3e3e3;padding:3px 8px;vertical-align:top;text-align:left}
 th{background:#fafafa} .grid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
 .why{background:#fffbe6;padding:6px 10px;border-left:3px solid #e0b000;margin:6px 0}
 button{padding:5px 14px;border-radius:4px;border:1px solid #888;cursor:pointer}
 .ok{background:#2d7a4a;color:#fff;border-color:#2d7a4a}.no{background:#fff;color:#a00;border-color:#a00}
 .err{color:#a00} .muted{color:#777} code{font-size:12px}
 .status{float:right;font-weight:700}
</style></head><body>
<header><b>Bellhaven → CRM sync</b>
 {% for s,n in counts.items() %}<span>{{s}}: {{n}}</span>{% endfor %}
 <form method="post" action="{{url_for('run_now')}}" style="margin-left:auto"><button>Run pipeline now (no writes)</button></form>
</header><main>
{% if msg %}<div class="card">{{msg}}</div>{% endif %}
{% if run %}<div class="muted">Last run {{run.finished_at or run.started_at}} — {{run.summary}}</div>{% endif %}
<p class="tabs">{% for t in ['pending','applied','rejected','failed','superseded','all'] %}
 <a href="?status={{t}}" class="{{'on' if t==tab}}">{{t}}</a>{% endfor %}
 <a href="{{url_for('noops')}}">confident matches, no change</a></p>
{% if tab=='pending' and items %}
<form method="post" action="{{url_for('bulk')}}" id="bulk">
 <button class="ok" name="action" value="approve">Approve checked</button>
 <button class="no" name="action" value="reject">Reject checked</button>
 <label><input type="checkbox" onclick="document.querySelectorAll('.pick').forEach(c=>c.checked=this.checked)"> check all</label>
</form>{% endif %}
{% for p in items %}
<div class="card" id="{{p.key}}">
 <span class="status">{{p.status}}</span>
 {% if p.status=='pending' %}<input type="checkbox" class="pick" form="bulk" name="key" value="{{p.key}}">{% endif %}
 <span class="kind {{p.kind}}">{{p.kind}}</span>{% if p.confidence=='low' %}<span class="low">LOW CONFIDENCE</span> {% endif %}
 <b>{{p.title}}</b>
 <div class="why">{{p.evidence.why}}</div>
 {% set e = p.evidence %}
 {% if e.diff %}<table><tr><th>field</th><th>CRM now</th><th>website / proposed</th></tr>
  {% for f,d in e.diff.items() %}<tr><td>{{f}}</td><td>{{d.crm}}</td><td><b>{{d.website}}</b></td></tr>{% endfor %}</table>{% endif %}
 {% if e.sop %}<table><tr><th colspan=2>Billing SOP check</th></tr>
  <tr><td>lifetime_revenue</td><td>{{'{:,.2f}'.format(e.sop.lifetime_revenue)}}</td></tr>
  <tr><td>outstanding_ar</td><td>{{'{:,.2f}'.format(e.sop.outstanding_ar)}}</td></tr>
  <tr><td>decision</td><td><b>{{'CHOW: keep old account, create new under Bellhaven' if p.kind=='chow' else 'Direct re-parent'}}</b></td></tr></table>{% endif %}
 <div class="grid">
  {% if e.website %}<div><b>Website</b> <a href="{{e.website.url}}" target="_blank">{{e.website.url}}</a>{{ kv(e.website) }}</div>{% endif %}
  {% if e.crm %}<div><b>CRM account</b>{{ kv(e.crm) }}</div>{% endif %}
  {% if e.loser %}<div><b>Will be marked duplicate (loser)</b>{{ kv(e.loser) }}</div>{% endif %}
  {% if e.survivor %}<div><b>Survivor</b>{{ kv(e.survivor) }}</div>{% endif %}
  {% if e.current_parent %}<div><b>Current parent</b>{{ kv(e.current_parent) if e.current_parent is mapping else e.current_parent }}</div>{% endif %}
  {% if e.target_parent %}<div><b>Target parent</b>{{ kv(e.target_parent) }}</div>{% endif %}
 </div>
 {% if e.parts %}<div class="muted">Match score {{e.score}}: {{e.parts}}</div>{% endif %}
 {% if e.candidates %}<details><summary>Top candidates considered</summary><table><tr><th>id</th><th>name</th><th>score</th><th>evidence</th></tr>
  {% for c in e.candidates %}<tr><td><code>{{c.id}}</code></td><td>{{c.name}}</td><td>{{c.score}}</td><td>{{c.parts}}</td></tr>{% endfor %}</table></details>{% endif %}
 <details><summary>Exact API payload</summary><pre>{{p.payload | tojson(indent=2)}}</pre></details>
 {% if p.error %}<div class="err">Error: {{p.error}}</div>{% endif %}
 {% if p.result %}<details open><summary>Result</summary><pre>{{p.result | tojson(indent=2)}}</pre></details>{% endif %}
 {% if p.status in ('pending','failed') %}
 <form method="post" action="{{url_for('decide', key=p.key)}}" style="margin-top:8px">
  <input name="note" placeholder="reviewer note (optional)" size="40">
  <button class="ok" name="action" value="approve">Approve &amp; write to CRM</button>
  <button class="no" name="action" value="reject">Reject</button>
 </form>{% endif %}
</div>
{% else %}<p class="muted">Nothing here.</p>{% endfor %}
</main></body></html>"""

KV = """{% macro kv(d) %}<table>{% for k,v in d.items() if v not in (None, '', []) %}
<tr><th>{{k}}</th><td>{{ v|join(', ') if v is iterable and v is not string and v is not mapping else v }}</td></tr>{% endfor %}</table>{% endmacro %}"""


def create_app(crm=None, db=None):
    app = Flask(__name__)
    db = db or store.connect()
    state = {"crm": crm}

    def get_crm():
        if state["crm"] is None:
            from .crm import CRM
            state["crm"] = CRM()
        return state["crm"]

    def fmap():
        f = config.DATA_DIR / "fmap.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def render(tab, msg=None):
        items = store.list_(db, None if tab == "all" else tab)
        run = store.last_run(db)
        return render_template_string(KV + PAGE, items=items, tab=tab, counts=store.counts(db), run=run, msg=msg)

    def approve(key, note=None):
        p = store.get(db, key)
        if not p or p["status"] not in ("pending", "failed"):
            return f"{key}: not pending"
        store.set_status(db, key, "approved", reviewer_note=note)
        try:
            result = actions.apply(get_crm(), p, fmap(),
                                   checkpoint=lambda r: store.set_status(db, key, "approved", result=r))
        except Exception as exc:  # keep it retryable; show why
            store.set_status(db, key, "failed", error=str(exc))
            return f"FAILED {p['title']}: {exc}"
        store.set_status(db, key, "applied", result=result)
        return f"Applied: {p['title']}"

    @app.get("/")
    def index():
        return render(request.args.get("status", "pending"), request.args.get("msg"))

    @app.post("/decide/<key>")
    def decide(key):
        if not store.get(db, key):
            abort(404)
        action, note = request.form.get("action"), request.form.get("note") or None
        if action == "approve":
            msg = approve(key, note)
        elif action == "reject":
            store.set_status(db, key, "rejected", reviewer_note=note)
            msg = "Rejected."
        else:
            abort(400)
        return redirect(url_for("index", msg=msg))

    @app.post("/bulk")
    def bulk():
        keys, action = request.form.getlist("key"), request.form.get("action")
        msgs = []
        for k in keys:
            if action == "approve":
                msgs.append(approve(k))
            elif action == "reject":
                store.set_status(db, k, "rejected")
        return redirect(url_for("index", msg=" | ".join(msgs) or f"{len(keys)} {action}ed"))

    @app.post("/run")
    def run_now():
        from .pipeline import run
        try:
            summary = run(crm=get_crm(), db=db)
            msg = f"Run complete: {summary}"
        except Exception as exc:
            msg = f"Run failed: {exc}"
        return redirect(url_for("index", msg=msg))

    @app.get("/noops")
    def noops():
        f = config.DATA_DIR / "noops.json"
        rows = json.loads(f.read_text()) if f.exists() else []
        html = "<h3>Confident matches needing no change</h3><table border=1 cellpadding=4><tr><th>location</th><th>account</th><th>score</th></tr>"
        html += "".join(f"<tr><td>{escape(r['name'])}</td><td><code>{escape(r['account_id'])}</code></td><td>{r['score']}</td></tr>" for r in rows)
        return html + "</table><p><a href='/'>back</a></p>"

    return app
