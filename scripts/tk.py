#!/usr/bin/env python3
"""
tk.py - Concurrency-safe local ticket tracker (with dependencies), structured GPS
note logger, and agent-to-agent message bus for backward-only Ahnentafel research.

Single Source of Truth (SSOT) for the unified Antigravity genealogy skill.
Run scripts/sync_workspace.py after updates to auto-sync tree.html, research-state.md,
sliday CSV registers, and GRA ledger.json without double-logging.

Root resolution order: --root=<dir> | $GENEALOGY_ROOT | cwd
"""

import datetime
import json
import math
import os
import re
import secrets
import sys
import time
from pathlib import Path


def parse_args(argv):
    pos = []
    flags = {}
    for a in argv:
        if a.startswith("--"):
            eq = a.find("=")
            if eq == -1:
                flags[a[2:]] = True
            else:
                flags[a[2:eq]] = a[eq + 1 :]
        else:
            pos.append(a)
    return pos, flags


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def uid():
    return f"{int(time.time() * 1000)}-{secrets.token_hex(3)}"


def safe_slug(val):
    return re.sub(r"[^a-zA-Z0-9_-]", "_", str(val))


POS, FLAGS = parse_args(sys.argv[1:])
ROOT = Path(str(FLAGS.get("root") or os.environ.get("GENEALOGY_ROOT") or os.getcwd())).resolve()
TICKETS_DIR = ROOT / "tickets"
LOCKS_DIR = TICKETS_DIR / ".locks"
COMMS_DIR = ROOT / "comms"

SKILL_ROOT = Path(__file__).resolve().parent.parent
if ROOT == SKILL_ROOT or SKILL_ROOT in ROOT.parents:
    print(f"ERROR: Refusing to write private family data inside skill directory ({SKILL_ROOT}). Run from your project root or pass --root=<project_dir>.", file=sys.stderr)
    sys.exit(1)

LOCKS_DIR.mkdir(parents=True, exist_ok=True)
COMMS_DIR.mkdir(parents=True, exist_ok=True)


def ticket_path(tid):
    return TICKETS_DIR / f"{tid}.json"


def notes_dir(tid):
    return TICKETS_DIR / f"{tid}.notes"


def read_ticket(tid):
    p = ticket_path(tid)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def write_ticket_atomic(t):
    t["updatedAt"] = now_iso()
    p = ticket_path(t["id"])
    tmp = TICKETS_DIR / f"{t['id']}.json.tmp.{os.getpid()}.{secrets.token_hex(3)}"
    tmp.write_text(json.dumps(t, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def all_tickets():
    items = []
    if TICKETS_DIR.exists():
        for p in TICKETS_DIR.iterdir():
            if p.is_file() and p.suffix == ".json":
                items.append(json.loads(p.read_text(encoding="utf-8")))
    items.sort(key=lambda t: (t.get("ahnentafel") if t.get("ahnentafel") is not None else 10**9, str(t.get("id", ""))))
    return items


def read_body(rest):
    if FLAGS.get("file"):
        return Path(str(FLAGS["file"])).read_text(encoding="utf-8").strip()
    if rest:
        return " ".join(rest).strip()
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    return ""


def cmd_create():
    if len(POS) < 2:
        raise ValueError("Usage: tk.py create <ID> --title=... [--rel=...] [--gen=N] [--deps=A-1]")
    tid = POS[1]
    if read_ticket(tid) and not FLAGS.get("force"):
        raise ValueError(f"Ticket {tid} already exists (use --force or update)")
    m = re.match(r"^A-(\d+)$", tid)
    ahn = int(FLAGS["ahn"]) if "ahn" in FLAGS else (int(m.group(1)) if m else None)
    gen = int(FLAGS["gen"]) if "gen" in FLAGS else (int(math.floor(math.log2(ahn))) + 1 if ahn and ahn >= 1 else None)
    deps = [s.strip() for s in str(FLAGS.get("deps", "")).split(",") if s.strip()]
    now = now_iso()
    t = {
        "id": tid,
        "ahnentafel": ahn,
        "generation": gen,
        "relation": str(FLAGS.get("rel", "")),
        "title": str(FLAGS.get("title", tid)),
        "status": str(FLAGS.get("status", "open")),
        "confidence": str(FLAGS.get("conf", "unverified")),
        "dependsOn": deps,
        "blocks": [],
        "assignee": str(FLAGS["assignee"]) if "assignee" in FLAGS else None,
        "summary": str(FLAGS.get("summary", "")),
        "warmWith": str(FLAGS.get("warm", "")),
        "nodeFile": str(FLAGS.get("node", "")),
        "createdAt": now,
        "updatedAt": now,
    }
    write_ticket_atomic(t)
    for d in deps:
        dt = read_ticket(d)
        if dt and tid not in dt.get("blocks", []):
            dt.setdefault("blocks", []).append(tid)
            write_ticket_atomic(dt)
    print(f"Created {tid}: {t['title']} [{t['status']}/{t['confidence']}] deps={','.join(deps) or 'none'}")


def cmd_update():
    if len(POS) < 2:
        raise ValueError("Usage: tk.py update <ID> [--status=...] [--conf=...] [--summary=...]")
    tid = POS[1]
    t = read_ticket(tid)
    if not t:
        raise ValueError(f"Ticket {tid} not found")
    mapping = [
        ("title", "title"),
        ("rel", "relation"),
        ("status", "status"),
        ("conf", "confidence"),
        ("summary", "summary"),
        ("warm", "warmWith"),
        ("node", "nodeFile"),
    ]
    for k, field in mapping:
        if k in FLAGS:
            t[field] = str(FLAGS[k])
    if "assignee" in FLAGS:
        t["assignee"] = None if FLAGS["assignee"] == "none" else str(FLAGS["assignee"])
    if "deps" in FLAGS:
        t["dependsOn"] = [s.strip() for s in str(FLAGS["deps"]).split(",") if s.strip()]
    write_ticket_atomic(t)
    print(f"Updated {tid}: {t['title']} [{t['status']}/{t['confidence']}]")


def cmd_dep():
    if len(POS) < 3:
        raise ValueError("Usage: tk.py dep <CHILD_ID> <DEP_ID>")
    child, dep = POS[1], POS[2]
    ct, dt = read_ticket(child), read_ticket(dep)
    if not ct:
        raise ValueError(f"Ticket {child} not found")
    if not dt:
        raise ValueError(f"Ticket {dep} not found")
    if dep not in ct.setdefault("dependsOn", []):
        ct["dependsOn"].append(dep)
        write_ticket_atomic(ct)
    if child not in dt.setdefault("blocks", []):
        dt["blocks"].append(child)
        write_ticket_atomic(dt)
    print(f"Linked: {child} depends on {dep}")


def cmd_note():
    """
    Append an evidence, source, search, or general note to a ticket.
    Optional structured GPS flags auto-populate CSV registers and ledger.json via sync_workspace.py:
      --kind=source|search|conflict|note
      --cite="Full source citation" --url="..." --igroup="census-1930-cook"
      --originality=original|image-of-original|derivative|authored
      --directness=direct|indirect|negative --info=primary|secondary|indeterminate
      --date="1930" --place="Chicago, IL" --source-file="local.md" --locator="L10-L12" --quote="exact text"
    """
    if len(POS) < 2 or not read_ticket(POS[1]):
        raise ValueError(f"Ticket {POS[1] if len(POS) > 1 else ''} not found")
    tid = POS[1]
    sender = str(FLAGS.get("from", "agent"))
    kind = str(FLAGS.get("kind", "note"))
    body = read_body(POS[2:])
    if not body:
        raise ValueError("Note body is required")
    nd = notes_dir(tid)
    nd.mkdir(parents=True, exist_ok=True)
    fname = f"{uid()}-{safe_slug(sender)}.json"
    payload = {"id": fname, "ticket": tid, "from": sender, "kind": kind, "at": now_iso(), "body": body}
    gps_fields = {}
    for k in ("cite", "url", "igroup", "originality", "directness", "info", "date", "place", "source-file", "locator", "quote", "result", "blocker"):
        if k in FLAGS:
            gps_fields[k.replace("-", "_")] = str(FLAGS[k])
    if gps_fields:
        payload["gps"] = gps_fields
    (nd / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Added [{kind}] note to {tid} from {sender}")


def cmd_show():
    if len(POS) < 2:
        raise ValueError("Usage: tk.py show <ID>")
    tid = POS[1]
    t = read_ticket(tid)
    if not t:
        raise ValueError(f"Ticket {tid} not found")
    print(f"=== {t['id']}: {t['title']} ===")
    print(f"Gen: {t.get('generation') or '-'} | Relation: {t.get('relation') or '-'} | Status: {t['status']} | Conf: {t['confidence']}")
    print(f"Depends on: {', '.join(t.get('dependsOn', [])) or 'none'} | Blocks: {', '.join(t.get('blocks', [])) or 'none'} | Assignee: {t.get('assignee') or '-'}")
    if t.get("summary"):
        print(f"Summary: {t['summary']}")
    if t.get("warmWith"):
        print(f"Warm with: {t['warmWith']}")
    print(f"Updated: {t.get('updatedAt', '')}")
    nd = notes_dir(tid)
    if nd.exists():
        files = sorted(p for p in nd.iterdir() if p.is_file() and p.suffix == ".json")
        if files:
            print(f"\n--- Notes ({len(files)}) ---")
            for p in files:
                n = json.loads(p.read_text(encoding="utf-8"))
                print(f"[{n['at']}] ({n['kind']}) {n['from']}:\n{n['body']}\n")


def cmd_list():
    items = all_tickets()
    if "status" in FLAGS:
        wanted = set(str(FLAGS["status"]).split(","))
        items = [t for t in items if t.get("status") in wanted]
    if "gen" in FLAGS:
        items = [t for t in items if str(t.get("generation")) == str(FLAGS["gen"])]
    print("ID     Gen  Status          Conf        Deps        Title")
    print("-----  ---  --------------  ----------  ----------  -----")
    for t in items:
        deps = ",".join(t.get("dependsOn", [])) or "-"
        print(
            f"{str(t['id']):<5}  {str(t.get('generation') if t.get('generation') is not None else '-'):<3}  "
            f"{str(t.get('status', '')):<14}  {str(t.get('confidence', '')):<10}  {deps:<10}  {t.get('title', '')}"
        )
    print(f"\nTotal: {len(items)}")


def cmd_ready():
    items = all_tickets()
    by_id = {t["id"]: t for t in items}
    ok_dep = {"complete", "partial", "living", "in_progress"}
    ready = [
        t for t in items
        if t.get("status") in {"open", "partial"}
        and all(by_id.get(d, {}).get("status") in ok_dep for d in t.get("dependsOn", []))
    ]
    print(f"=== Ready tickets ({len(ready)}) ===")
    for t in ready:
        print(f"- {t['id']} [G{t.get('generation') or '?'} {t['status']}/{t['confidence']}] {t['title']} ({t.get('relation', '')})")


def cmd_tree():
    by_ahn = {t["ahnentafel"]: t for t in all_tickets() if t.get("ahnentafel")}
    icons = {"complete": "✓", "partial": "◐", "in_progress": "⟳", "open": "○", "cold": "❄", "low_confidence": "?", "living": "●"}

    def walk(n, prefix="", is_last=True):
        t = by_ahn.get(n)
        if not t:
            return
        conn = "" if n == 1 else ("└── " if is_last else "├── ")
        print(f"{prefix}{conn}{icons.get(t['status'], '·')} {t['id']} {t['title']} [{t['status']}/{t['confidence']}]")
        nxt = "" if n == 1 else prefix + ("    " if is_last else "│   ")
        has_f, has_m = (n * 2) in by_ahn, (n * 2 + 1) in by_ahn
        if has_f:
            walk(n * 2, nxt, not has_m)
        if has_m:
            walk(n * 2 + 1, nxt, True)

    walk(1)


def cmd_post():
    ch = safe_slug(FLAGS.get("ch", "general"))
    sender = str(FLAGS.get("from", "unknown"))
    to = str(FLAGS.get("to", "all"))
    ref = str(FLAGS.get("ref", ""))
    body = read_body(POS[1:])
    if not body:
        raise ValueError("Message body required")
    d = COMMS_DIR / ch
    d.mkdir(parents=True, exist_ok=True)
    fname = f"{uid()}-{safe_slug(sender)}.json"
    payload = {"id": fname, "channel": ch, "from": sender, "to": to, "ref": ref, "at": now_iso(), "body": body}
    (d / fname).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    ref_s = f", ref={ref}" if ref else ""
    print(f"Posted to #{ch} from {sender} (to={to}{ref_s})")


def cmd_inbox():
    ch_filter = str(FLAGS.get("ch", "all"))
    to_filter = str(FLAGS["to"]) if "to" in FLAGS else None
    since = str(FLAGS.get("since", ""))
    limit = int(FLAGS.get("limit", 40))
    if ch_filter == "all":
        channels = [p.name for p in COMMS_DIR.iterdir() if p.is_dir()]
    else:
        channels = [ch_filter]
    msgs = []
    for ch in channels:
        d = COMMS_DIR / ch
        if not d.exists():
            continue
        for p in d.iterdir():
            if p.is_file() and p.suffix == ".json":
                try:
                    m = json.loads(p.read_text(encoding="utf-8"))
                    if since and m.get("at", "") < since:
                        continue
                    if to_filter and m.get("to") not in ("all", to_filter):
                        continue
                    msgs.append(m)
                except Exception:
                    pass
    msgs.sort(key=lambda m: m.get("at", ""))
    sl = msgs[-limit:]
    print(f"=== Inbox ({len(sl)}/{len(msgs)} messages) ===")
    for m in sl:
        ref_s = f" [{m['ref']}]" if m.get("ref") else ""
        indented = str(m.get("body", "")).replace("\n", "\n  ")
        print(f"[{m['at']}] #{m['channel']} {m['from']} -> {m['to']}{ref_s}:\n  {indented}")


def cmd_claim():
    if len(POS) < 2 or not read_ticket(POS[1]):
        raise ValueError(f"Ticket {POS[1] if len(POS) > 1 else ''} not found")
    tid = POS[1]
    by = str(FLAGS.get("by", "unknown"))
    lock = LOCKS_DIR / f"{tid}.lock"
    try:
        fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"by": by, "at": now_iso()}))
    except FileExistsError:
        existing = lock.read_text(encoding="utf-8") if lock.exists() else ""
        print(f"ALREADY CLAIMED: {tid} -> {existing}", file=sys.stderr)
        sys.exit(2)
    t = read_ticket(tid)
    t["assignee"] = by
    if t.get("status") == "open":
        t["status"] = "in_progress"
    write_ticket_atomic(t)
    print(f"Claimed {tid} by {by}")


def cmd_release():
    if len(POS) < 2:
        raise ValueError("Usage: tk.py release <ID>")
    tid = POS[1]
    lock = LOCKS_DIR / f"{tid}.lock"
    try:
        lock.unlink()
    except FileNotFoundError:
        pass
    t = read_ticket(tid)
    if t:
        t["assignee"] = None
        write_ticket_atomic(t)
    print(f"Released {tid}")


CMDS = {
    "create": cmd_create,
    "update": cmd_update,
    "dep": cmd_dep,
    "note": cmd_note,
    "show": cmd_show,
    "list": cmd_list,
    "ready": cmd_ready,
    "tree": cmd_tree,
    "post": cmd_post,
    "inbox": cmd_inbox,
    "claim": cmd_claim,
    "release": cmd_release,
}


def main():
    if not POS or POS[0] in ("-h", "--help") or FLAGS.get("help"):
        print("Usage: python3 tk.py [--root=<dir>] <command> [args...]")
        print(f"Commands: {', '.join(CMDS.keys())} (root: {ROOT})")
        return
    fn = CMDS.get(POS[0])
    if not fn:
        print(f"Unknown command '{POS[0]}'. Commands: {', '.join(CMDS.keys())}", file=sys.stderr)
        sys.exit(1)
    try:
        fn()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
