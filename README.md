# Unified Genealogy Research Skill (Antigravity Edition)

A single, credit-efficient, **Python 3-standardized** Agent Skill for **Google Antigravity** (and any `agentskills.io`-compatible client), merging the verbatim reference libraries, scripts, and methodologies of three genealogy skills into one fluent **Single-Source-of-Truth (SSOT)** workflow:

1. **`sliday/genealogy-research`** (MIT): Light vs. Case mode, CAPTCHA browser-handoff protocol, 15 regional database guides, paleography/scan workflows, GEDCOM validation, CSV evidence auditing, HTML/PDF report templates, and 9 Python 3 scripts.
2. **`DigitalArchivst/Open-Genealogy` (`skills/gra` v10.0.0-beta.1)** by Steve Little (CC-BY-NC-SA-4.0): Strict GPS / *Evidence Explained* three-layer terminology, negative-evidence predicates, prompt-injection defense, "Start Here" plan blocks, living-person ethics, companion reference guides, and `verify_evidence.py`.
3. **`steveruizok` `genealogy-research` gist**: Backward-only Ahnentafel numbering (`A-1`, `A-2`, ...), concurrency-safe local ticket/dependency tracker & message bus, direct archival API gotchas, Salvage-Resume subagent templates, and the interactive dark-graphite visual pedigree tree (`tree.html`) with click-to-zoom evidence lightbox and `--clean` sharing export.

## Single Source of Truth (Zero Double-Logging)

Instead of juggling three separate trackers (`tickets/A-*.json`, `registers/*.csv`, and `checkpoint.md`/`ledger.json`), the agent writes **only** to `scripts/tk.py` and runs **one** zero-token sync command:

```bash
python3 <SKILL_DIR>/scripts/sync_workspace.py --root=<PROJECT_DIR> --title="My Family Tree" --records-dir=evidence --audit
```

That single command automatically compiles and keeps in sync:
- `tree.html`, `tree.json`, and `ancestors.csv` (interactive visual pedigree + spreadsheets)
- `research-state.md` (compact `<80-line` rolling state for cheap session resumes)
- `registers/*.csv` (`person-register.csv`, `artifact-register.csv`, `claims-register.csv`, `relationship-register.csv`, `search-log.csv` — ready for `evidence_audit.py`)
- `ledger.json` (ready for `verify_evidence.py` whenever local file quotes are attached)

## Credit-Saving & CAPTCHA Protections

- **Large-File Credit Gate (> 20 KB or > 300 lines):** Before reading any large reference file (such as `gra-methodology-full.md` at 100 KB) or large user-supplied dump in full, the agent uses targeted searches or pauses to prompt you for confirmation before burning credits.
- **Lean `SKILL.md` (~78 lines)** loads fast on every turn; all 32 reference files cost zero tokens until needed.
- **Light Mode by default**, **opt-in 2-3 subagent cap** with Salvage-Resume, and **100% Python 3 stdlib** local scripts (no Node.js, npm, or Playwright required).
- **CAPTCHA never-turn-away rule:** Pauses immediately on any CAPTCHA, Cloudflare check, or sign-in wall, hands you the exact URL and item/page to verify, and resumes afterward.

## Installing in Google Antigravity

1. Unzip `genealogy-research-antigravity.zip`.
2. Copy the `genealogy-research/` folder into your Antigravity skills folder:
   - Project-scoped: `<your-genealogy-project>/.agents/skills/genealogy-research/`
   - Global: `~/.agents/skills/genealogy-research/`
3. Keep all private family files (`tickets/`, `evidence/`, `registers/`, `research-state.md`, scans, GEDCOMs) in your separate family project folder, outside the skill directory.

## Attribution & License

Combines original materials from `sliday/genealogy-research` (MIT), `DigitalArchivst/Open-Genealogy` (`skills/gra`, CC-BY-NC-SA-4.0, by Steve Little), and `steveruizok`'s `genealogy-research` gist. Because `skills/gra` is licensed under **CC-BY-NC-SA-4.0**, this merged package is intended for personal, non-commercial family history research and carries CC-BY-NC-SA-4.0 attribution terms if shared.
