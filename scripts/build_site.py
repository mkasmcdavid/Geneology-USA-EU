#!/usr/bin/env python3
"""
build_site.py - Build interactive visual pedigree tree (tree.html), tree.json,
and ancestors.csv from tickets/A-*.json.

Standardized Python 3 stdlib port of steveruizok's build-site.mjs (zero deps).

Usage:
  python3 build_site.py --root=<dir> --title="Genealogy of Jane Doe" \
      [--out=<dir>] [--clean] [--records-dir=evidence] [--records-map=records.json]
"""

import csv
import datetime
import html as html_mod
import io
import json
import os
import re
import sys
from pathlib import Path


def parse_args(argv):
    flags = {}
    for a in argv:
        if a.startswith("--"):
            eq = a.find("=")
            if eq == -1:
                flags[a[2:]] = True
            else:
                flags[a[2:eq]] = a[eq + 1 :]
    return flags


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def digits_key(s):
    d = re.sub(r"\D", "", str(s or ""))
    return int(d) if d else 10**9


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(
            'Usage: python3 build_site.py --root=<dir> --title="Genealogy of Jane Doe" '
            "[--out=<dir>] [--clean] [--records-dir=evidence] [--records-map=records.json]"
        )
        return

    flags = parse_args(sys.argv[1:])
    root = Path(str(flags.get("root") or os.environ.get("GENEALOGY_ROOT") or os.getcwd())).resolve()
    out = Path(str(flags.get("out") or root)).resolve()
    clean = bool(flags.get("clean"))
    title = str(flags.get("title") or "Interactive Family Tree")
    records_dir = str(flags.get("records-dir") or "")
    records_map = str(flags.get("records-map") or "")

    tickets_dir = root / "tickets"
    comms_dir = root / "comms"
    out.mkdir(parents=True, exist_ok=True)

    if not tickets_dir.exists():
        print(f"ERROR: Tickets directory not found: {tickets_dir}", file=sys.stderr)
        sys.exit(1)

    raw_tickets = []
    for p in tickets_dir.iterdir():
        if p.is_file() and p.suffix == ".json":
            t = json.loads(p.read_text(encoding="utf-8"))
            nd = tickets_dir / f"{t['id']}.notes"
            if not clean and nd.exists():
                t["notes"] = [
                    json.loads(nf.read_text(encoding="utf-8"))
                    for nf in sorted(nd.iterdir())
                    if nf.is_file() and nf.suffix == ".json"
                ]
            else:
                t["notes"] = []
            raw_tickets.append(t)

    raw_tickets.sort(key=lambda t: t.get("ahnentafel") if t.get("ahnentafel") is not None else 10**9)

    media_by_id = {}

    def add_media(tid, item):
        arr = media_by_id.setdefault(tid, [])
        if not any(x["src"] == item["src"] for x in arr):
            arr.append(item)

    if records_map and (root / records_map).exists():
        m = json.loads((root / records_map).read_text(encoding="utf-8"))
        for tid, lst in m.items():
            for it in lst:
                add_media(tid, {"src": it, "caption": Path(it).name} if isinstance(it, str) else it)
    elif records_dir:
        abs_rec = (out / records_dir).resolve()
        if abs_rec.exists():
            for dirpath, _, filenames in os.walk(abs_rec):
                for fname in sorted(filenames):
                    if re.search(r"\.(jpe?g|png|webp|gif)$", fname, re.I):
                        full = Path(dirpath) / fname
                        rel = os.path.relpath(full, out).replace(os.sep, "/")
                        matches = re.findall(r"\bA-\d+|\bA\d+(?=-|_|\.)", fname)
                        caption = re.sub(r"[-_]+", " ", re.sub(r"\.[^.]+$", "", fname))
                        for tok in matches:
                            norm = tok if "-" in tok else f"A-{tok[1:]}"
                            add_media(norm, {"src": rel, "caption": caption})

    by_ahn = {t["ahnentafel"]: t for t in raw_tickets if t.get("ahnentafel")}
    by_id = {t["id"]: t for t in raw_tickets}
    by_status, by_confidence, by_generation = {}, {}, {}
    leaves, broken_deps = [], []

    for t in raw_tickets:
        st = t.get("status", "open")
        cf = t.get("confidence", "unverified")
        by_status[st] = by_status.get(st, 0) + 1
        by_confidence[cf] = by_confidence.get(cf, 0) + 1
        if t.get("generation"):
            gk = str(t["generation"])
            by_generation[gk] = by_generation.get(gk, 0) + 1
        for d in t.get("dependsOn") or []:
            if d not in by_id:
                broken_deps.append(f"{t['id']} -> missing {d}")
        ahn = t.get("ahnentafel")
        if ahn and (ahn * 2) not in by_ahn and (ahn * 2 + 1) not in by_ahn:
            leaves.append(t)

    ancestors = []
    for t in raw_tickets:
        deps = t.get("dependsOn") or []
        blocks = sorted(list(t.get("blocks") or []), key=digits_key)
        base = {
            "id": t["id"],
            "ahnentafel": t.get("ahnentafel"),
            "generation": t.get("generation"),
            "relation": t.get("relation") or "",
            "title": t.get("title") or t["id"],
            "status": t.get("status") or "open",
            "confidence": t.get("confidence") or "unverified",
            "childId": deps[0] if deps else None,
            "parentIds": blocks,
            "summary": t.get("summary") or "",
            "warmingEvidenceNeeded": t.get("warmWith") or "",
            "updatedAt": t.get("updatedAt") or "",
        }
        media = media_by_id.get(t["id"])
        if media:
            base["media"] = media
        if not clean and t.get("notes"):
            base["notes"] = t["notes"]
        ancestors.append(base)

    stats = {
        "generatedAt": now_iso(),
        "totalNodes": len(raw_tickets),
        "maxGeneration": max([0] + [t.get("generation") or 0 for t in raw_tickets]),
        "byStatus": by_status,
        "byConfidence": by_confidence,
        "byGeneration": by_generation,
        "terminalLeafCount": len(leaves),
        "nonColdLeaves": [f"{l['id']} ({l['status']})" for l in leaves if l.get("status") not in ("cold", "low_confidence")],
        "brokenDeps": broken_deps,
    }

    payload = {"stats": stats, "ancestors": ancestors}
    if not clean and comms_dir.exists():
        messages = []
        for ch in comms_dir.iterdir():
            if not ch.is_dir():
                continue
            for f in ch.iterdir():
                if f.is_file() and f.suffix == ".json":
                    try:
                        messages.append(json.loads(f.read_text(encoding="utf-8")))
                    except Exception:
                        pass
        messages.sort(key=lambda m: m.get("at", ""))
        payload["messages"] = messages

    data_dir = (out / "data") if clean else out
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "tree.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ID", "Ahnentafel", "Generation", "Relation", "Name / Title", "Status", "Confidence", "Child ID", "Parent IDs", "Summary", "Warming Evidence Needed"])
    for a in ancestors:
        w.writerow([
            a["id"],
            "" if a["ahnentafel"] is None else a["ahnentafel"],
            "" if a["generation"] is None else a["generation"],
            a["relation"],
            a["title"],
            a["status"],
            a["confidence"],
            a["childId"] or "",
            ", ".join(a["parentIds"]),
            a["summary"],
            a["warmingEvidenceNeeded"],
        ])
    (data_dir / "ancestors.csv").write_text(buf.getvalue(), encoding="utf-8")

    html_data = json.dumps({"stats": stats, "ancestors": ancestors}, ensure_ascii=False).replace("<", "\\u003c")
    html_title = html_mod.escape(title, quote=True)

    html_out = HTML_TEMPLATE.replace("__HTML_TITLE__", html_title).replace("__HTML_DATA__", html_data)
    (out / "tree.html").write_text(html_out, encoding="utf-8")
    print(json.dumps({"out": str(out), "clean": clean, **stats}, indent=2))


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>__HTML_TITLE__</title>
<style>
  :root { --bg:#101011; --card:#222326; --muted:#acb1ba; --text:#f1f5f9; --border:#393b40; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.5 -apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif; background:var(--bg); color:var(--text); display:flex; flex-direction:column; height:100dvh; overflow:hidden; }
  header { padding:14px 22px; border-bottom:1px solid var(--border); background:#17181a; }
  h1 { margin:0 0 6px; font-size:20px; }
  .meta { color:var(--muted); font-size:12px; display:flex; gap:14px; flex-wrap:wrap; }
  .controls { margin-top:10px; display:flex; gap:7px; flex-wrap:wrap; align-items:center; }
  input, select, button { background:var(--card); color:var(--text); border:1px solid var(--border); border-radius:6px; padding:6px 10px; font-size:13px; }
  .controls input { width:220px; min-width:120px; }
  button { cursor:pointer; }
  button:hover { border-color:#64748b; }
  #zoom { display:flex; align-items:center; gap:4px; }
  #scale { min-width:58px; }
  #matches { color:var(--muted); font-size:12px; }
  main { display:flex; flex:1; min-height:0; position:relative; }
  #tree { flex:1; min-width:0; padding:24px; overflow:auto; }
  #detail { position:relative; width:min(400px,100%); border-left:1px solid var(--border); padding:20px; background:#18191c; overflow:auto; overflow-wrap:anywhere; }
  #close { float:right; margin-left:8px; }
  .hidden { display:none !important; }
  ul.branch { list-style:none; margin:0; padding-left:20px; border-left:1px dashed #334155; }
  ul.root { padding-left:0; border-left:none; }
  li.node { margin:4px 0; }
  .row { display:flex; align-items:center; gap:8px; padding:5px 8px; border-radius:6px; cursor:pointer; border:1px solid transparent; }
  .row:hover { background:#222326; border-color:#393b40; }
  .row.active { background:#222326; border-color:#60a5fa; }
  .badge { font-size:11px; padding:1px 6px; border-radius:99px; font-weight:600; text-transform:uppercase; letter-spacing:.03em; }
  .st-complete { background:#14532d; color:#86efac; }
  .st-partial { background:#1e3a5f; color:#93c5fd; }
  .st-cold { background:#27272a; color:#d4d4d8; }
  .st-low_confidence { background:#7c2d12; color:#fdba74; }
  .st-living { background:#581c87; color:#e9d5ff; }
  .st-open, .st-in_progress { background:#3f3f46; color:#e4e4e7; }
  .ahn { font-family:ui-monospace,SFMono-Regular,Menlo,monospace; color:var(--muted); font-size:12px; min-width:44px; }
  .title { font-weight:500; }
  .toggle { font-family:monospace; color:var(--muted); width:14px; text-align:center; user-select:none; }
  #tree.graph { cursor:grab; --gap:40px; --line:2px solid #676b70; }
  #tree.dragging { cursor:grabbing; user-select:none; }
  .graph ul.branch { padding:0; border:0; margin:0; width:max-content; }
  .graph li.node { display:flex; position:relative; gap:var(--gap); margin:0; }
  .graph li.node + li.node { margin-top:34px; }
  .graph .row {
    --accent:#a7adb6; --tint:#212225;
    width:268px; height:96px; position:relative; display:block; padding:10px 11px;
    background:linear-gradient(155deg,#212225,var(--tint)); border:1px solid #44464a;
    border-left:4px solid var(--accent); border-radius:5px; font-size:13px; line-height:1.35;
  }
  .graph [data-status="complete"] > .row, .graph [data-status="complete"] > .node-stack > .row { --accent:#72bd76; --tint:#242f2b; }
  .graph [data-status="partial"] > .row, .graph [data-status="partial"] > .node-stack > .row { --accent:#6babff; --tint:#253042; }
  .graph [data-status="living"] > .row, .graph [data-status="living"] > .node-stack > .row { --accent:#c3a1ef; --tint:#30293b; }
  .graph [data-status="low_confidence"] > .row, .graph [data-status="low_confidence"] > .node-stack > .row { --accent:#ffad77; --tint:#382b25; }
  .graph .row:is(:hover,.active,:focus-visible) { outline:2px solid var(--accent); }
  .graph .title, .graph .ahn { font-family:inherit; font-weight:600; font-size:13px; color:inherit; }
  .graph .ahn::after { content:": "; }
  .graph .badge { position:absolute; bottom:10px; left:11px; background:none; padding:0; font-weight:400; text-transform:none; color:#dadee4; letter-spacing:0; font-size:12px; }
  .graph .badge::before { content:""; display:inline-block; width:8px; height:8px; background:var(--accent); border-radius:50%; margin-right:6px; }
  .graph .confidence { display:none; }
  .graph .toggle { position:absolute; bottom:6px; right:6px; width:24px; height:24px; border:1px solid #56595f; border-radius:50%; line-height:21px; font-size:16px; }
  .graph .toggle:hover { background:#47494e; color:white; }
  .graph .toggle.empty { display:none; }
  .graph .pic-dot { position:absolute; top:8px; right:8px; font-size:11px; color:var(--muted); }
  .graph [data-parent] > li::before, .graph [data-parent] > li + li::after {
    content:""; position:absolute; right:100%; top:47px; width:var(--gap); border-top:var(--line);
  }
  .graph [data-parent] > li:first-child:not(:only-child)::after {
    content:""; position:absolute; top:47px; right:calc(100% + 19px); width:19px;
    height:calc(100% + 26px); border-top:var(--line); border-right:var(--line); border-radius:0 9px 0 0;
  }
  .graph [data-parent] > li + li::before { display:none; }
  .graph [data-parent] > li + li::after { top:39px; height:8px; width:19px; border:0; border-left:var(--line); border-bottom:var(--line); border-radius:0 0 0 9px; }
  .sec { margin-top:16px; }
  .sec h3 { font-size:12px; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin:0 0 6px; }
  .box { background:var(--card); border:1px solid var(--border); border-radius:8px; padding:10px 12px; white-space:pre-wrap; font-size:13px; }
  .rel-link { color:#93c5fd; text-decoration:none; cursor:pointer; }
  .rel-link:hover { text-decoration:underline; }
  .gallery { display:grid; grid-template-columns:repeat(auto-fill,minmax(140px,1fr)); gap:8px; }
  .gallery figure { margin:0; background:var(--card); border:1px solid var(--border); border-radius:6px; overflow:hidden; cursor:zoom-in; }
  .gallery img { width:100%; height:110px; object-fit:cover; display:block; }
  .gallery figcaption { padding:5px 7px; font-size:11px; color:var(--muted); line-height:1.3; }
  .note { background:var(--card); border-left:3px solid #60a5fa; padding:8px 10px; border-radius:4px; margin-bottom:8px; font-size:12px; white-space:pre-wrap; }
  .note .nh { color:var(--muted); font-size:11px; margin-bottom:4px; }
  #lightbox { position:fixed; inset:0; background:rgba(0,0,0,.88); z-index:50; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:24px; cursor:zoom-out; }
  [hidden] { display:none !important; }
  #tabs { display:flex; gap:6px; margin-top:10px; border-bottom:1px solid var(--border); padding-bottom:0; }
  .tab-btn { background:transparent; border:1px solid transparent; border-bottom:2px solid transparent; border-radius:6px 6px 0 0; color:var(--muted); padding:6px 14px; font-size:13px; font-weight:500; cursor:pointer; }
  .tab-btn:hover { color:var(--text); background:#1f2023; }
  .tab-btn.active { color:var(--text); border-bottom-color:#60a5fa; background:#222326; }
  #fulltree { flex:1; min-width:0; padding:24px; overflow:auto; }
  #fulltree.graph { cursor:grab; --gap:40px; --line:2px solid #676b70; }
  #fulltree.dragging { cursor:grabbing; user-select:none; }
  #compacttree { flex:1; min-width:0; padding:24px; overflow:auto; }
  #compacttree.graph { cursor:grab; --gap:40px; --line:2px solid #676b70; }
  #compacttree.dragging { cursor:grabbing; user-select:none; }
  .graph li.node.col-node > .row { border-style:dashed; border-left-width:4px; opacity:0.94; }
  .graph li.node.col-node > .row .ahn { color:#c4b5fd; }
  /* Exact first-project inline compact sibling cards (.node-stack + .sib-stack) */
  .graph .node-stack { display:flex; flex-direction:column; gap:8px; width:268px; flex-shrink:0; }
  .graph .sib-stack { display:flex; flex-direction:column; gap:6px; padding-left:14px; border-left:2px dashed #6b7280; margin-left:10px; }
  .graph .sib-card {
    --accent:#94a3b8; --tint:#252932;
    width:244px; padding:7px 10px; background:linear-gradient(155deg,#212225,var(--tint) 75%);
    border:1px dashed #6b7280; border-left:4px solid var(--accent); border-radius:5px;
    font-size:12px; line-height:1.3; cursor:pointer;
  }
  .graph .sib-card[data-status="complete"] { --accent:#4ade80; --tint:#1a3626; border-color:#3a7d55; border-left-color:var(--accent); }
  .graph .sib-card[data-status="partial"] { --accent:#60a5fa; --tint:#1b2f4d; border-color:#38689f; border-left-color:var(--accent); }
  .graph .sib-card[data-status="living"] { --accent:#c084fc; --tint:#311e47; border-color:#6b4194; border-left-color:var(--accent); }
  .graph .sib-card[data-status="low_confidence"] { --accent:#fb923c; --tint:#3f2618; border-color:#8e4f28; border-left-color:var(--accent); }
  .graph .sib-card:is(:hover,.active,:focus-visible) { outline:2px solid var(--accent); }
  .graph .sib-card .sib-head { display:flex; justify-content:space-between; align-items:center; gap:6px; margin-bottom:2px; font-size:10.5px; color:var(--accent); text-transform:uppercase; letter-spacing:.04em; font-weight:600; }
  .graph .sib-card .sib-title { font-weight:600; color:var(--text); }
  .graph .sib-card .sib-sub { font-size:11px; color:var(--muted); margin-top:2px; }
  .outline .sib-stack { display:flex; flex-direction:column; gap:4px; margin:4px 0 4px 28px; padding-left:10px; border-left:2px dashed #6b7280; }
  .outline .sib-card { padding:4px 8px; background:#1c1d20; border:1px dashed #4b5563; border-radius:5px; font-size:12px; cursor:pointer; }
  .outline .sib-card .sib-head { display:inline-flex; gap:6px; color:#93c5fd; font-size:11px; margin-right:6px; }
  .outline .sib-card .sib-title { font-weight:600; }
  .outline .sib-card .sib-sub { color:var(--muted); font-size:11px; }
  #collaterals { flex:1; min-width:0; padding:24px; overflow:auto; }
  .col-group { margin-bottom:22px; }
  .col-group h2 { font-size:14px; margin:0 0 10px; color:#e2e8f0; border-bottom:1px solid var(--border); padding-bottom:5px; }
  .col-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(290px,1fr)); gap:12px; }
  .col-card { --accent:#a7adb6; background:#1c1d20; border:1px solid #393b40; border-left:4px solid var(--accent); border-radius:6px; padding:12px 14px; cursor:pointer; transition:border-color .12s; }
  .col-card[data-status="complete"] { --accent:#72bd76; }
  .col-card[data-status="partial"] { --accent:#6babff; }
  .col-card[data-status="low_confidence"] { --accent:#ffad77; }
  .col-card[data-status="living"] { --accent:#c3a1ef; }
  .col-card:hover, .col-card.active { outline:2px solid var(--accent); }
  .col-head { display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:4px; }
  .col-rel { font-size:12px; color:var(--muted); margin-bottom:6px; }
  .col-sum { font-size:12px; color:#cbd5e1; display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical; overflow:hidden; }
  #lightbox img { max-width:94vw; max-height:84vh; border-radius:6px; box-shadow:0 12px 40px rgba(0,0,0,.6); }
  #lightbox p { color:#e2e8f0; margin:10px 0 0; font-size:13px; text-align:center; }
  @media (max-width:980px) {
    #detail { position:absolute; right:0; inset-block:0; z-index:2; border-left:1px solid var(--border); }
    header { padding:10px; } h1 { font-size:16px; } #meta { display:none; }
    .controls { margin-top:6px; } .controls input { width:155px; }
    #tree { padding:14px; }
  }
</style>
</head>
<body>
<header>
  <h1>__HTML_TITLE__</h1>
  <div class="meta" id="meta"></div>
  <div id="tabs" role="tablist">
    <button class="tab-btn active" id="tab-direct" role="tab" aria-selected="true" onclick="switchTab('direct')">Direct Line (Ahnentafel)</button>
    <button class="tab-btn" id="tab-compact" role="tab" aria-selected="false" onclick="switchTab('compact')">Full Tree (Compact Siblings)</button>
    <button class="tab-btn" id="tab-full" role="tab" aria-selected="false" onclick="switchTab('full')">Full Tree (Expanded)</button>
    <button class="tab-btn" id="tab-collaterals" role="tab" aria-selected="false" onclick="switchTab('collaterals')">Siblings &amp; Collaterals</button>
  </div>
  <div class="controls">
    <select id="view" aria-label="View"><option value="graph">Tree view</option><option value="outline">Outline</option></select>
    <input type="search" id="q" placeholder="Filter by name, place, ID..." />
    <select id="st">
      <option value="">All statuses</option>
      <option value="complete">complete</option>
      <option value="partial">partial</option>
      <option value="cold">cold</option>
      <option value="low_confidence">low_confidence</option>
      <option value="living">living</option>
    </select>
    <button onclick="expandAll(true)">Expand all</button>
    <button onclick="expandAll(false)">Collapse Gen 5+</button>
    <div id="zoom">
      <button onclick="zoomBy(1/1.2)" aria-label="Zoom out">−</button>
      <button id="scale" onclick="fit(true)" title="Fit to width (minimum 35%)"></button>
      <button onclick="zoomBy(1.2)" aria-label="Zoom in">+</button>
    </div>
    <span id="matches" aria-live="polite"></span>
  </div>
</header>
<main>
  <div id="tree" class="graph"></div>
  <div id="compacttree" class="graph" hidden></div>
  <div id="fulltree" class="graph" hidden></div>
  <div id="collaterals" hidden></div>
  <aside id="detail" hidden></aside>
</main>
<div id="lightbox" hidden onclick="this.hidden=true"><img id="lb-img" alt="" /><p id="lb-cap"></p></div>
<script>
const DATA = __HTML_DATA__;
const byAhn = new Map(DATA.ancestors.filter(t => t.ahnentafel).map(t => [t.ahnentafel, t]));
const byId = new Map(DATA.ancestors.map(t => [t.id, t]));
const collateralsList = DATA.ancestors.filter(t => !t.ahnentafel);
const collateralsByParent = new Map();
collateralsList.forEach(t => {
  const pk = t.childId || 'UNLINKED';
  if(!collateralsByParent.has(pk)) collateralsByParent.set(pk, []);
  collateralsByParent.get(pk).push(t);
});
let currentTab = 'direct';
document.getElementById('tab-collaterals').textContent = 'Siblings & Collaterals (' + collateralsList.length + ')';
const meta = document.getElementById('meta');
meta.innerHTML = [
  'Nodes: <b>' + DATA.stats.totalNodes + '</b>',
  'Generations: <b>1–' + DATA.stats.maxGeneration + '</b>',
  'Complete: <b>' + (DATA.stats.byStatus.complete||0) + '</b>',
  'Partial: <b>' + (DATA.stats.byStatus.partial||0) + '</b>',
  'Cold: <b>' + (DATA.stats.byStatus.cold||0) + '</b>',
  'Low-conf: <b>' + (DATA.stats.byStatus.low_confidence||0) + '</b>',
  'Updated: ' + DATA.stats.generatedAt.slice(0,10)
].map(s => '<span>'+s+'</span>').join('');
function esc(s){return String(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','"':'&quot;','>':'&gt;'}[c]));}
function buildBranch(n, includeSibs=false, pfx=''){
  const t = byAhn.get(n);
  if(!t) return '';
  const sibs = includeSibs ? (collateralsByParent.get(t.id) || []).slice().sort((a,b)=>a.id.localeCompare(b.id, undefined, {numeric:true})) : [];
  const hasKids = byAhn.has(n*2) || byAhn.has(n*2+1) || sibs.length > 0;
  const sibHtml = sibs.map(s => {
    const spic = (s.media && s.media.length) ? '<span class="pic-dot" title="'+s.media.length+' record image(s)">📷'+s.media.length+'</span>' : '';
    return '<li class="node col-node" data-id="'+s.id+'" data-gen="'+(t.generation ? t.generation - 1 : '')+'" data-status="'+s.status+'" data-text="'+esc((s.id+' '+s.title+' '+s.summary+' '+s.relation).toLowerCase())+'">' +
      '<div class="row" tabindex="0" role="button" onclick="selectNode(\\''+s.id+'\\', this)">' +
      '<span class="toggle empty">·</span>' +
      '<span class="ahn">'+esc(s.id)+'</span>' +
      '<span class="title">'+esc(s.title)+'</span>' + spic +
      '<span class="badge st-'+s.status+'">'+s.status+'</span>' +
      '<span class="confidence" style="color:var(--muted);font-size:11px">Collateral · '+s.confidence+'</span>' +
      '</div></li>';
  }).join('');
  const kidsHtml = hasKids ? '<ul class="branch" data-parent="'+pfx+t.id+'">'+buildBranch(n*2, includeSibs, pfx)+buildBranch(n*2+1, includeSibs, pfx)+sibHtml+'</ul>' : '';
  const pic = (t.media && t.media.length) ? '<span class="pic-dot" title="'+t.media.length+' record image(s)">📷'+t.media.length+'</span>' : '';
  return '<li class="node" data-id="'+t.id+'" data-gen="'+t.generation+'" data-status="'+t.status+'" data-text="'+esc((t.id+' '+t.title+' '+t.summary+' '+t.relation).toLowerCase())+'">' +
    '<div class="row" tabindex="0" role="button" onclick="selectNode(\\''+t.id+'\\', this)">' +
    '<span class="toggle '+(hasKids?'':'empty')+'" title="Toggle branch" onclick="event.stopPropagation();toggleNode(\\''+pfx+t.id+'\\',this)">'+(hasKids?'▾':'·')+'</span>' +
    '<span class="ahn">'+t.id+'</span>' +
    '<span class="title">'+esc(t.title)+'</span>' + pic +
    '<span class="badge st-'+t.status+'">'+t.status+'</span>' +
    '<span class="confidence" style="color:var(--muted);font-size:11px">G'+t.generation+' · '+t.confidence+'</span>' +
    '</div>' + kidsHtml + '</li>';
}
function buildCompactBranch(n, pfx='c-'){
  const t = byAhn.get(n);
  if(!t) return '';
  const sibs = (collateralsByParent.get(t.id) || []).slice().sort((a,b)=>a.id.localeCompare(b.id, undefined, {numeric:true}));
  const hasKids = byAhn.has(n*2) || byAhn.has(n*2+1);
  const kidsHtml = hasKids ? '<ul class="branch" data-parent="'+pfx+t.id+'">'+buildCompactBranch(n*2, pfx)+buildCompactBranch(n*2+1, pfx)+'</ul>' : '';
  const pic = (t.media && t.media.length) ? '<span class="pic-dot" title="'+t.media.length+' record image(s)">📷'+t.media.length+'</span>' : '';
  const sibStackHtml = sibs.length
    ? '<div class="sib-stack">' + sibs.map(s => {
        const spic = (s.media && s.media.length) ? ' 📷'+s.media.length : '';
        return '<div class="sib-card" tabindex="0" role="button" data-id="'+s.id+'" data-status="'+s.status+'" data-text="'+esc((s.id+' '+s.title+' '+s.summary+' '+s.relation).toLowerCase())+'" onclick="event.stopPropagation();selectNode(\\''+s.id+'\\', this)">' +
          '<div class="sib-head"><span>'+esc(s.id)+' · Collateral</span><span>'+esc(s.status)+spic+'</span></div>' +
          '<div class="sib-title">'+esc(s.title)+'</div>' +
          (s.relation ? '<div class="sib-sub">'+esc(s.relation)+'</div>' : '') +
          '</div>';
      }).join('') + '</div>'
    : '';
  const rowHtml = '<div class="row" tabindex="0" role="button" onclick="selectNode(\\''+t.id+'\\', this)">' +
    '<span class="toggle '+(hasKids?'':'empty')+'" title="Toggle parents" onclick="event.stopPropagation();toggleNode(\\''+pfx+t.id+'\\',this)">'+(hasKids?'▾':'·')+'</span>' +
    '<span class="ahn">'+t.id+'</span>' +
    '<span class="title">'+esc(t.title)+'</span>' + pic +
    '<span class="badge st-'+t.status+'">'+t.status+'</span>' +
    '<span class="confidence" style="color:var(--muted);font-size:11px">G'+t.generation+' · '+t.confidence+'</span>' +
    '</div>';
  return '<li class="node" data-id="'+t.id+'" data-gen="'+t.generation+'" data-status="'+t.status+'" data-text="'+esc((t.id+' '+t.title+' '+t.summary+' '+t.relation).toLowerCase())+'">' +
    '<div class="node-stack">' + rowHtml + sibStackHtml + '</div>' + kidsHtml + '</li>';
}
document.getElementById('tree').innerHTML = '<ul class="branch root">'+buildBranch(1, false, '')+'</ul>';
document.getElementById('compacttree').innerHTML = '<ul class="branch root">'+buildCompactBranch(1, 'c-')+'</ul>';
document.getElementById('fulltree').innerHTML = '<ul class="branch root">'+buildBranch(1, true, 'f-')+'</ul>';
function buildCollaterals(){
  const groups = new Map();
  collateralsList.forEach(t => {
    const pk = t.childId || 'UNLINKED';
    if(!groups.has(pk)) groups.set(pk, []);
    groups.get(pk).push(t);
  });
  const sortedKeys = Array.from(groups.keys()).sort((a,b) => {
    const ta = byId.get(a), tb = byId.get(b);
    return (ta?.ahnentafel ?? 1e9) - (tb?.ahnentafel ?? 1e9) || a.localeCompare(b);
  });
  document.getElementById('collaterals').innerHTML = sortedKeys.length
    ? sortedKeys.map(pk => {
        const p = byId.get(pk);
        const heading = p
          ? 'Children / Collaterals of <a class="rel-link" onclick="revealAndSelect(\\''+pk+'\\')">'+esc(pk+' — '+p.title)+'</a>'
          : 'Unlinked Collaterals';
        const cards = groups.get(pk).sort((a,b)=>a.id.localeCompare(b.id, undefined, {numeric:true})).map(t => {
          const pic = (t.media && t.media.length) ? ' · 📷'+t.media.length : '';
          return '<div class="col-card" tabindex="0" role="button" data-id="'+t.id+'" data-status="'+t.status+'" data-text="'+esc((t.id+' '+t.title+' '+t.summary+' '+t.relation+' '+pk).toLowerCase())+'" onclick="selectNode(\\''+t.id+'\\', this)">' +
            '<div class="col-head"><span><span class="ahn">'+esc(t.id)+'</span> <b>'+esc(t.title)+'</b>'+pic+'</span><span class="badge st-'+t.status+'">'+t.status+'</span></div>' +
            '<div class="col-rel">'+esc(t.relation || 'Collateral')+' · confidence: '+esc(t.confidence)+'</div>' +
            '<div class="col-sum">'+esc(t.summary || '—')+'</div></div>';
        }).join('');
        return '<section class="col-group"><h2>'+heading+'</h2><div class="col-grid">'+cards+'</div></section>';
      }).join('')
    : '<p style="color:var(--muted)">No sibling or collateral tickets recorded.</p>';
}
buildCollaterals();
function activeTreeEl(){
  if(currentTab === 'compact') return document.getElementById('compacttree');
  if(currentTab === 'full') return document.getElementById('fulltree');
  return document.getElementById('tree');
}
function activeRootEl(){
  return activeTreeEl().firstElementChild;
}
function switchTab(tab){
  currentTab = tab;
  const isDirect = tab === 'direct';
  const isCompact = tab === 'compact';
  const isFull = tab === 'full';
  const isCol = tab === 'collaterals';
  document.getElementById('tab-direct').classList.toggle('active', isDirect);
  document.getElementById('tab-direct').setAttribute('aria-selected', isDirect);
  document.getElementById('tab-compact').classList.toggle('active', isCompact);
  document.getElementById('tab-compact').setAttribute('aria-selected', isCompact);
  document.getElementById('tab-full').classList.toggle('active', isFull);
  document.getElementById('tab-full').setAttribute('aria-selected', isFull);
  document.getElementById('tab-collaterals').classList.toggle('active', isCol);
  document.getElementById('tab-collaterals').setAttribute('aria-selected', isCol);
  document.getElementById('tree').hidden = !isDirect;
  document.getElementById('compacttree').hidden = !isCompact;
  document.getElementById('fulltree').hidden = !isFull;
  document.getElementById('collaterals').hidden = !isCol;
  document.getElementById('zoom').classList.toggle('hidden', isCol || view.value !== 'graph');
  document.getElementById('view').classList.toggle('hidden', isCol);
  applyFilter();
  if(!isCol){
    const g = view.value === 'graph';
    activeTreeEl().classList.toggle('graph', g);
    activeTreeEl().classList.toggle('outline', !g);
    if(g) fit(); else setScale(1);
  }
}
function toggleNode(id, el){
  const ul = document.querySelector('ul[data-parent="'+id+'"]');
  if(!ul) return;
  ul.classList.toggle('hidden');
  if(el) el.textContent = ul.classList.contains('hidden') ? '▸' : '▾';
}
function revealAndSelect(id){
  const t = byId.get(id);
  if(t && !t.ahnentafel && currentTab !== 'full' && currentTab !== 'compact'){
    switchTab('collaterals');
    const card = document.querySelector('.col-card[data-id="'+id+'"]');
    if(card){
      selectNode(id, card);
      card.scrollIntoView({block:'center', behavior:'smooth'});
    } else selectNode(id, null);
    return;
  }
  if(currentTab === 'collaterals') switchTab('direct');
  const container = activeTreeEl();
  const target = container.querySelector('.sib-card[data-id="'+id+'"]') || container.querySelector('li.node[data-id="'+id+'"]');
  if(!target) return;
  for(let ul=target.parentElement; ul && ul !== container; ul=ul.parentElement){
    if(ul.dataset && ul.dataset.parent && ul.classList.contains('hidden')) toggleNode(ul.dataset.parent, ul.parentElement.querySelector(':scope > .row > .toggle, :scope > .node-stack > .row > .toggle'));
  }
  const clickEl = target.matches('.sib-card') ? target : target.querySelector(':scope > .row, :scope > .node-stack > .row');
  selectNode(id, clickEl);
  clickEl.scrollIntoView({block:'center', inline:'center', behavior:'smooth'});
}
function expandAll(open){
  activeTreeEl().querySelectorAll('ul.branch[data-parent]').forEach(ul=>{
    const li = ul.closest('li.node');
    const hide = !open && Number(li.dataset.gen) >= 4;
    ul.classList.toggle('hidden', hide);
    const tg = li.querySelector(':scope > .row > .toggle');
    if(tg && tg.textContent !== '·') tg.textContent = hide ? '▸' : '▾';
  });
}
function openLightbox(src, cap){
  document.getElementById('lb-img').src = src;
  document.getElementById('lb-cap').textContent = cap || '';
  document.getElementById('lightbox').hidden = false;
}
function relLink(id){
  const r = byId.get(id);
  if(!r) return esc(id);
  return '<a class="rel-link" onclick="revealAndSelect(\\''+id+'\\')">'+esc(id+' — '+r.title)+'</a>';
}
function selectNode(id, rowEl){
  document.querySelectorAll('.row.active, .col-card.active, .sib-card.active').forEach(r=>r.classList.remove('active'));
  if(rowEl) rowEl.classList.add('active');
  const t = byId.get(id);
  const d = document.getElementById('detail');
  const directParents = (t.parentIds || []).filter(pid => { const r = byId.get(pid); return !r || !!r.ahnentafel; });
  const collateralKids = (t.parentIds || []).filter(pid => { const r = byId.get(pid); return r && !r.ahnentafel; });
  const childLabel = t.ahnentafel ? 'Child' : 'Parent / Anchor';
  const child = t.childId ? relLink(t.childId) : (t.ahnentafel ? 'None (proband)' : 'None');
  const parents = directParents.length ? directParents.map(relLink).join('<br>') : 'None recorded';
  const collatHtml = collateralKids.length ? '<br><b>Collaterals / Siblings:</b><br>'+collateralKids.map(relLink).join('<br>') : '';
  const mediaHtml = (t.media && t.media.length)
    ? '<div class="sec"><h3>Records &amp; Images ('+t.media.length+')</h3><div class="gallery">' +
      t.media.map(m => '<figure onclick="openLightbox(\\''+esc(m.src).replace(/'/g,"\\\\'")+'\\',\\''+esc(m.caption).replace(/'/g,"\\\\'")+'\\')"><img loading="lazy" src="'+esc(m.src)+'" alt="'+esc(m.caption)+'" /><figcaption>'+esc(m.caption)+'</figcaption></figure>').join('') +
      '</div></div>'
    : '';
  const notesHtml = (t.notes && t.notes.length)
    ? '<div class="sec"><h3>Notes ('+t.notes.length+')</h3>' + t.notes.map(n => '<div class="note"><div class="nh">'+esc(n.at.slice(0,19).replace('T',' '))+' · <b>'+esc(n.from)+'</b> · ['+esc(n.kind)+']</div>'+esc(n.body)+'</div>').join('') + '</div>'
    : '';
  d.hidden = false;
  d.scrollTop = 0;
  d.innerHTML = '<button id="close" onclick="closeDetail()" aria-label="Close details">×</button>' +
    '<h2 style="margin:0 0 6px;font-size:17px">'+esc(t.id+': '+t.title)+'</h2>' +
    '<div class="meta"><span>'+(t.generation ? 'Gen '+t.generation : 'Collateral')+'</span><span>'+esc(t.relation)+'</span><span class="badge st-'+t.status+'">'+t.status+'</span><span>confidence: <b>'+t.confidence+'</b></span></div>' +
    '<div class="sec"><h3>Relationships</h3><div class="box"><b>'+childLabel+':</b> '+child+(t.ahnentafel ? '<br><b>Parents:</b><br>'+parents+collatHtml : '')+'</div></div>' +
    '<div class="sec"><h3>Summary</h3><div class="box">'+esc(t.summary||'—')+'</div></div>' +
    (t.warmingEvidenceNeeded ? '<div class="sec"><h3>Evidence Needed for Future Research</h3><div class="box">'+esc(t.warmingEvidenceNeeded)+'</div></div>' : '') +
    mediaHtml + notesHtml;
}
function applyFilter(){
  const q = document.getElementById('q').value.trim().toLowerCase();
  const st = document.getElementById('st').value;
  if(currentTab === 'collaterals'){
    let count = 0;
    document.querySelectorAll('.col-card').forEach(card => {
      const ok = (!q || card.dataset.text.includes(q)) && (!st || card.dataset.status === st);
      card.classList.toggle('hidden', !ok);
      if(ok) count++;
    });
    document.querySelectorAll('.col-group').forEach(g => {
      g.classList.toggle('hidden', !g.querySelector('.col-card:not(.hidden)'));
    });
    document.getElementById('matches').textContent = (q || st) ? count+' matches' : '';
    return;
  }
  const container = activeTreeEl();
  const results = [];
  container.querySelectorAll('li.node').forEach(li=>{
    const ok = (!q || li.dataset.text.includes(q)) && (!st || li.dataset.status === st);
    if(ok) results.push(li);
    li.querySelector(':scope > .row').style.opacity = ok ? '1' : '0.22';
  });
  document.getElementById('matches').textContent = (q || st) ? results.length+' matches' : '';
  if(q || st){
    const first = results[0];
    if(!first) return;
    for(let ul=first.parentElement; ul && ul.dataset && ul.dataset.parent; ul=ul.parentElement.parentElement){
      if(ul.classList.contains('hidden')) toggleNode(ul.dataset.parent, ul.parentElement.querySelector(':scope > .row > .toggle'));
    }
    first.querySelector('.row').scrollIntoView({block:'center', inline:'center'});
  } else container.scrollTo(0,0);
}
document.getElementById('q').addEventListener('input', applyFilter);
document.getElementById('st').addEventListener('change', applyFilter);
const tree = document.getElementById('tree'), compacttree = document.getElementById('compacttree'), fulltree = document.getElementById('fulltree');
const detail = document.getElementById('detail'), view = document.getElementById('view');
let scale = 1;
function setScale(v){
  scale = Math.min(1.75, Math.max(.35, v));
  activeRootEl().style.zoom = scale;
  document.getElementById('scale').textContent = Math.round(scale*100)+'%';
}
function fit(fullWidth=false){
  const el = activeTreeEl(), r = activeRootEl();
  const w = r.getBoundingClientRect().width / scale;
  setScale(Math.max(fullWidth ? .35 : .68, Math.min(1, (el.clientWidth-50)/w)));
  el.scrollTo(0,0);
}
function zoomBy(f){
  const el = activeTreeEl();
  const old = scale;
  setScale(scale*f);
  el.scrollTo(el.scrollLeft*scale/old, el.scrollTop*scale/old);
}
function closeDetail(){
  detail.hidden = true;
  document.querySelectorAll('.row.active, .col-card.active, .sib-card.active').forEach(r=>r.classList.remove('active'));
}
view.onchange = () => {
  const g = view.value === 'graph';
  const el = activeTreeEl();
  el.classList.toggle('graph', g);
  el.classList.toggle('outline', !g);
  document.getElementById('zoom').classList.toggle('hidden', !g);
  if(g) fit(); else setScale(1);
  (el.querySelector('.active') || activeRootEl().querySelector('.row')).scrollIntoView({block:'nearest', inline:'nearest'});
};
document.addEventListener('keydown', e => {
  if(e.key === 'Escape'){
    if(!document.getElementById('lightbox').hidden) document.getElementById('lightbox').hidden = true;
    else closeDetail();
  }
  if(e.target.matches('.row, .sib-card, .col-card') && ['Enter',' '].includes(e.key)){ e.preventDefault(); e.target.click(); }
});
let drag, dragEl;
[tree, compacttree, fulltree].forEach(el => {
  el.addEventListener('pointerdown', e => {
    if(view.value !== 'graph' || e.pointerType !== 'mouse' || e.button !== 0) return;
    if(e.target.closest('button, .toggle, a, input, select')) return;
    dragEl = el;
    drag = { x:e.clientX, y:e.clientY, left:el.scrollLeft, top:el.scrollTop };
    e.preventDefault();
  });
});
window.addEventListener('pointermove', e => {
  if(!drag || !dragEl) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if(!dragEl.hasPointerCapture(e.pointerId)){
    if(Math.hypot(dx, dy) < 5) return;
    dragEl.setPointerCapture(e.pointerId);
    dragEl.classList.add('dragging');
  }
  dragEl.scrollTo(drag.left - dx, drag.top - dy);
});
for(const ev of ['pointerup','pointercancel','blur']) window.addEventListener(ev, () => { if(dragEl) dragEl.classList.remove('dragging'); drag = null; dragEl = null; });
fit();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
