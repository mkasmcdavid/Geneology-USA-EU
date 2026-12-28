#!/usr/bin/env python3
"""
sync_workspace.py - Single-Source-of-Truth auto-sync for the unified genealogy skill.

Reads canonical tickets/A-*.json and tickets/A-*.notes/*.json (written via tk.py)
and automatically generates all downstream views with zero double-logging:
  1. tree.html, tree.json, ancestors.csv  (via build_site.py)
  2. research-state.md                    (compact <80-line session handoff)
  3. registers/*.csv                      (sliday evidence_audit.py-compatible CSVs)
  4. ledger.json                          (GRA verify_evidence.py-compatible quote ledger)

Usage:
  python3 scripts/sync_workspace.py --root=<dir> [--title="Family Tree"] [--records-dir=evidence] [--audit] [--clean]
"""

import csv
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

SKILL_SCRIPTS = Path(__file__).resolve().parent

STATUS_TO_GPS = {
    "complete": "probable",
    "partial": "possible",
    "living": "probable",
    "cold": "unresolved",
    "low_confidence": "unresolved",
    "open": "unresolved",
    "in_progress": "possible",
}

CONF_MAP = {
    "high": "high",
    "medium": "moderate",
    "moderate": "moderate",
    "low": "low",
    "unverified": "low",
}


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


def load_tickets(tickets_dir: Path):
    items = []
    if not tickets_dir.exists():
        return items
    for p in tickets_dir.iterdir():
        if p.is_file() and p.suffix == ".json":
            t = json.loads(p.read_text(encoding="utf-8"))
            nd = tickets_dir / f"{t['id']}.notes"
            notes = []
            if nd.exists():
                for nf in sorted(nd.iterdir()):
                    if nf.is_file() and nf.suffix == ".json":
                        notes.append(json.loads(nf.read_text(encoding="utf-8")))
            t["_notes"] = notes
            items.append(t)
    items.sort(key=lambda t: (t.get("ahnentafel") if t.get("ahnentafel") is not None else 10**9, str(t.get("id", ""))))
    return items


def write_csv(path: Path, fieldnames: list, rows: list):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fieldnames})


def build_registers(root: Path, tickets: list):
    reg_dir = root / "registers"
    persons, artifacts, claims, relationships, searches = [], [], [], [], []
    ledger_entries = []

    art_seq = 1
    claim_seq = 1
    rel_seq = 1
    search_seq = 1

    ticket_artifacts = {}
    ticket_igroups = {}

    for t in tickets:
        tid = t["id"]
        living = "living" if t.get("status") == "living" else "deceased"
        art_ids = []
        igroups = set()

        for n in t.get("_notes", []):
            kind = n.get("kind", "note")
            gps = n.get("gps") or {}

            if kind == "search":
                sid = f"S-{search_seq:04d}"
                search_seq += 1
                searches.append({
                    "search_id": sid,
                    "timestamp": n.get("at", ""),
                    "target_person_ids": tid,
                    "research_goal": t.get("warmWith") or t.get("title", ""),
                    "query": n.get("body", ""),
                    "language_locale": "en",
                    "source_or_domain": gps.get("cite") or gps.get("url") or "unspecified",
                    "filters": "",
                    "result_status": gps.get("result") or "logged",
                    "artifact_ids": "",
                    "blocker": gps.get("blocker", ""),
                    "next_step": t.get("warmWith", ""),
                })
                continue

            if kind in ("source", "evidence") or gps.get("cite") or gps.get("source_file"):
                aid = f"ART-{art_seq:04d}"
                art_seq += 1
                cid = f"C-{claim_seq:04d}"
                claim_seq += 1

                igroup = gps.get("igroup") or f"ig-{tid.lower()}-{art_seq:04d}"
                orig = (gps.get("originality") or "derivative").lower()
                direct = (gps.get("directness") or "direct").lower()
                info = (gps.get("info") or "secondary").lower()

                art_ids.append(aid)
                igroups.add(igroup)

                artifacts.append({
                    "artifact_id": aid,
                    "captured_at": n.get("at", ""),
                    "source_title": gps.get("cite") or n.get("body", "")[:120],
                    "source_url_or_path": gps.get("url") or gps.get("source_file") or "",
                    "source_type": kind,
                    "repository_or_archive": "",
                    "archival_reference": gps.get("locator", ""),
                    "record_date": gps.get("date", ""),
                    "place_as_written": gps.get("place", ""),
                    "language_script": "en",
                    "person_ids": tid,
                    "names_as_written": t.get("title", ""),
                    "summary": n.get("body", ""),
                    "provenance_level": info,
                    "directness": direct,
                    "originality": orig,
                    "independence_group": igroup,
                    "legibility": "clear",
                    "access_notes": "",
                    "sha256": "",
                    "related_claim_ids": cid,
                    "reliability_notes": "",
                    "status": "reviewed",
                })

                gps_status = STATUS_TO_GPS.get(t.get("status", "open"), "possible")
                if gps_status == "proven":
                    gps_status = "probable"
                claims.append({
                    "claim_id": cid,
                    "claim_text": n.get("body", ""),
                    "subject_person_ids": tid,
                    "claim_type": "biographical",
                    "artifact_ids": aid,
                    "supporting_independence_groups": igroup,
                    "contradicting_artifact_ids": "",
                    "status": gps_status,
                    "confidence": CONF_MAP.get(t.get("confidence", "low"), "low"),
                    "rationale": f"Synced from {tid} note ({n.get('from', 'agent')}); {orig}/{info}/{direct}.",
                    "next_action": t.get("warmWith", ""),
                })

                if gps.get("source_file") and gps.get("locator") and gps.get("quote"):
                    ledger_entries.append({
                        "claim": n.get("body", ""),
                        "source": gps["source_file"],
                        "locator": gps["locator"],
                        "quote": gps["quote"],
                    })

        ticket_artifacts[tid] = art_ids
        ticket_igroups[tid] = sorted(igroups)

        persons.append({
            "person_id": tid,
            "preferred_label": t.get("title", tid),
            "living_status": living,
            "names_as_written": t.get("title", tid),
            "normalized_name_variants": "",
            "birth_estimate": "",
            "death_estimate": "",
            "places": "",
            "historical_jurisdictions": "",
            "relatives_as_reported": t.get("relation", ""),
            "occupation_or_status": "",
            "confession_or_community_as_recorded": "",
            "source_artifact_ids": ";".join(art_ids),
            "candidate_status": t.get("status", "open"),
            "merge_or_split_rationale": "",
            "notes": t.get("summary", ""),
        })

    # Build parent-child relationships from Ahnentafel dependencies
    by_id = {t["id"]: t for t in tickets}
    for t in tickets:
        tid = t["id"]
        for child_id in t.get("dependsOn") or []:
            if child_id not in by_id:
                continue
            rid = f"R-{rel_seq:04d}"
            rel_seq += 1
            aids = ticket_artifacts.get(tid, [])
            igs = ticket_igroups.get(tid, [])
            rel_status = "probable" if (len(igs) >= 1 and t.get("status") in ("complete", "living")) else "possible"
            if not aids:
                rel_status = "unresolved"
            relationships.append({
                "relationship_id": rid,
                "person_a_id": tid,
                "relationship_type": "parent-of",
                "person_b_id": child_id,
                "biological_legal_household": "biological",
                "claim_ids": "",
                "supporting_artifact_ids": ";".join(aids),
                "contradicting_artifact_ids": "",
                "independence_groups": ";".join(igs),
                "status": rel_status,
                "confidence": CONF_MAP.get(t.get("confidence", "low"), "low"),
                "rationale": f"Synced from Ahnentafel link {tid} -> {child_id} ({t.get('relation', '')}).",
            })

    write_csv(
        reg_dir / "person-register.csv",
        ["person_id", "preferred_label", "living_status", "names_as_written", "normalized_name_variants",
         "birth_estimate", "death_estimate", "places", "historical_jurisdictions", "relatives_as_reported",
         "occupation_or_status", "confession_or_community_as_recorded", "source_artifact_ids",
         "candidate_status", "merge_or_split_rationale", "notes"],
        persons,
    )
    write_csv(
        reg_dir / "artifact-register.csv",
        ["artifact_id", "captured_at", "source_title", "source_url_or_path", "source_type",
         "repository_or_archive", "archival_reference", "record_date", "place_as_written",
         "language_script", "person_ids", "names_as_written", "summary", "provenance_level",
         "directness", "originality", "independence_group", "legibility", "access_notes",
         "sha256", "related_claim_ids", "reliability_notes", "status"],
        artifacts,
    )
    write_csv(
        reg_dir / "claims-register.csv",
        ["claim_id", "claim_text", "subject_person_ids", "claim_type", "artifact_ids",
         "supporting_independence_groups", "contradicting_artifact_ids", "status",
         "confidence", "rationale", "next_action"],
        claims,
    )
    write_csv(
        reg_dir / "relationship-register.csv",
        ["relationship_id", "person_a_id", "relationship_type", "person_b_id",
         "biological_legal_household", "claim_ids", "supporting_artifact_ids",
         "contradicting_artifact_ids", "independence_groups", "status", "confidence", "rationale"],
        relationships,
    )
    write_csv(
        reg_dir / "search-log.csv",
        ["search_id", "timestamp", "target_person_ids", "research_goal", "query",
         "language_locale", "source_or_domain", "filters", "result_status",
         "artifact_ids", "blocker", "next_step"],
        searches,
    )

    ledger_path = root / "ledger.json"
    if ledger_entries:
        ledger_path.write_text(
            json.dumps({"question": f"Synced evidence ledger for {root.name}", "entries": ledger_entries}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    return {
        "persons": len(persons),
        "artifacts": len(artifacts),
        "claims": len(claims),
        "relationships": len(relationships),
        "searches": len(searches),
        "ledger_entries": len(ledger_entries),
    }


def write_research_state(root: Path, tickets: list):
    today = datetime.date.today().isoformat()
    counts = {}
    for t in tickets:
        st = t.get("status", "open")
        counts[st] = counts.get(st, 0) + 1

    by_id = {t["id"]: t for t in tickets}
    ok_dep = {"complete", "partial", "living", "in_progress"}
    ready = [
        t for t in tickets
        if t.get("status") in ("open", "partial")
        and all(by_id.get(d, {}).get("status") in ok_dep for d in (t.get("dependsOn") or []))
    ]
    warming = [t for t in tickets if t.get("warmWith")]

    lines = [
        "# Research State (Auto-Synced)",
        f"Updated: {today} | Total Nodes: {len(tickets)} | " + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())),
        "",
        "## Ready Frontier (Next To Research)",
    ]
    if ready:
        for t in ready[:10]:
            lines.append(f"- {t['id']} [G{t.get('generation') or '?'} {t['status']}/{t['confidence']}] {t['title']} ({t.get('relation', '')})")
    else:
        lines.append("- None (all active branches resolved or cold).")

    lines.append("")
    lines.append("## Top Open Warming Leads")
    if warming:
        for t in warming[:10]:
            lines.append(f"- {t['id']} ({t['title']}): {t['warmWith']}")
    else:
        lines.append("- None recorded.")

    lines.append("")
    lines.append("## Canonical Source")
    lines.append("- Write only via `python3 <SKILL_DIR>/scripts/tk.py`; re-run `sync_workspace.py` to refresh `tree.html`, `registers/*.csv`, `ledger.json`, and this file.")

    (root / "research-state.md").write_text("\n".join(lines[:78]) + "\n", encoding="utf-8")


def main():
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(
            'Usage: python3 sync_workspace.py --root=<dir> [--title="Family Tree"] '
            "[--records-dir=evidence] [--audit] [--clean]"
        )
        return

    flags = parse_args(sys.argv[1:])
    root = Path(str(flags.get("root") or os.environ.get("GENEALOGY_ROOT") or os.getcwd())).resolve()
    title = str(flags.get("title") or "Interactive Family Tree")
    records_dir = str(flags.get("records-dir") or "")
    clean = bool(flags.get("clean"))
    run_audit = bool(flags.get("audit"))

    skill_root = SKILL_SCRIPTS.parent
    if root == skill_root or skill_root in root.parents:
        print(f"ERROR: Refusing to sync private family data inside skill directory ({skill_root}). Run from your project root or pass --root=<project_dir>.", file=sys.stderr)
        sys.exit(1)

    tickets = load_tickets(root / "tickets")
    if not tickets:
        print(f"ERROR: No tickets found in {root / 'tickets'}. Create tickets with tk.py first.", file=sys.stderr)
        sys.exit(1)

    # 1. Build interactive visual tree (tree.html, tree.json, ancestors.csv)
    site_cmd = [sys.executable, str(SKILL_SCRIPTS / "build_site.py"), f"--root={root}", f"--title={title}"]
    if records_dir:
        site_cmd.append(f"--records-dir={records_dir}")
    if clean:
        site_cmd.append("--clean")
    subprocess.run(site_cmd, check=True)

    # 2. Sync CSV registers + GRA ledger.json
    reg_stats = build_registers(root, tickets)

    # 3. Sync compact research-state.md
    write_research_state(root, tickets)

    print(f"Synced workspace {root}: {json.dumps(reg_stats)}")

    # 4. Optional evidence audit
    if run_audit:
        audit_cmd = [sys.executable, str(SKILL_SCRIPTS / "evidence_audit.py"), "--case-dir", str(root / "registers")]
        res = subprocess.run(audit_cmd)
        sys.exit(res.returncode)


if __name__ == "__main__":
    main()
