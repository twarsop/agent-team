#!/usr/bin/env python3
"""Validate an agent-team plan (format agent-team-plan/1).

Usage: python3 validate_plan.py <plan.md> [--ready] [--write-diagram]

--ready          also requires `Status: ready` and an up-to-date Execution diagram.
--write-diagram  (re)generates the plan's Execution diagram from its Units, writes
                 it into the file, then validates.
Exit code 0 = valid, 1 = errors, 2 = usage.
Standard library only; Python 3.8+.
"""
import os
import re
import sys

FORMAT = "agent-team-plan/1"
UNIT_KINDS = {"run", "test", "check"}
FINAL_KINDS = {"run", "test", "check", "e2e"}
REQUIRED_SECTIONS = ["Goal", "Acceptance criteria", "Verification approach", "Units", "Final verification"]
UNIT_FIELDS = ["Wave", "Owns", "Depends on", "Covers", "Brief", "Verify"]

AC_LINE = re.compile(r"^-\s+(AC-\d+)\s*:\s*(.+)$")
UNIT_HEAD = re.compile(r"^###\s+(U\d+)\s*:\s*(.+)$")
FIELD = re.compile(r"^-\s+([A-Za-z ]+?)\s*:\s*(.*)$")
ITEM = re.compile(r"^\s*-\s+([a-z0-9]+)\s*:\s*(.*)$")
TAGS = re.compile(r"^\[([^\]]*)\]\s*")
RUN_ITEM = re.compile(r"`[^`]+`\s*(→|->)\s*\S")
DIAGRAM_SECTION = "Execution diagram"
DIAGRAM_NOTE = "<!-- Generated from the Units section by validate_plan.py --write-diagram. Don't edit by hand. -->"
DIAGRAM_HINT = "run validate_plan.py <plan> --write-diagram"
PLAN_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-\d{4}-[a-z0-9]+(-[a-z0-9]+)*\.md$")


def split_sections(text):
    sections, current = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return sections


def parse_tags(text):
    m = TAGS.match(text)
    if not m:
        return [], text
    return [t.strip() for t in m.group(1).split(",") if t.strip()], text[m.end():]


def parse_paths(value):
    paths = re.findall(r"`([^`]+)`", value)
    if not paths:
        paths = [p.strip() for p in value.split(",") if p.strip()]
    return [p.strip().lstrip("./") for p in paths if p.strip().lower() != "none"]


def overlaps(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def parse_units(lines, errors):
    units, unit, in_verify = [], None, False
    for raw in lines:
        if not raw.strip():
            continue
        head = UNIT_HEAD.match(raw)
        if head:
            unit = {"id": head.group(1), "name": head.group(2).strip(), "fields": {}, "items": []}
            units.append(unit)
            in_verify = False
            continue
        if raw.startswith("### "):
            errors.append(f"bad unit heading {raw.strip()!r}: use '### U<n>: <name>'")
            unit = None
            continue
        if unit is None:
            continue
        if raw.startswith("- "):
            m = FIELD.match(raw)
            if not m:
                errors.append(f"{unit['id']}: can't parse line {raw.strip()!r}")
                continue
            key, value = m.group(1).strip(), m.group(2).strip()
            unit["fields"][key] = value
            in_verify = key == "Verify"
        elif raw.startswith((" ", "\t")) and in_verify:
            m = ITEM.match(raw)
            if m:
                unit["items"].append((m.group(1), m.group(2).strip()))
            else:
                errors.append(f"{unit['id']}: can't parse verify item {raw.strip()!r}")
    return units


def validate(text, require_ready=False):
    errors, warnings = [], []

    fm = re.search(r"^Format:\s*(\S+)", text, re.M)
    if not fm or fm.group(1) != FORMAT:
        errors.append(f"missing or wrong 'Format: {FORMAT}' line")
    st = re.search(r"^Status:\s*(\S+)", text, re.M)
    status = st.group(1) if st else None
    if status not in ("draft", "ready"):
        errors.append("missing 'Status: draft' or 'Status: ready' line")
    elif require_ready and status != "ready":
        errors.append("Status is not 'ready'")

    sections = split_sections(text)
    for name in REQUIRED_SECTIONS:
        if name not in sections:
            errors.append(f"missing section '## {name}'")
    if "Verification approach" in sections and not any(
            l.strip().startswith("- ") for l in sections["Verification approach"]):
        errors.append("Verification approach has no '- topic: decision' lines")
    if "Risks and open questions" not in sections:
        warnings.append("no '## Risks and open questions' section")

    acs = {}
    for line in sections.get("Acceptance criteria", []):
        if not line.strip():
            continue
        m = AC_LINE.match(line.strip())
        if not m:
            errors.append(f"bad acceptance criterion line {line.strip()!r}: use '- AC-n: text'")
        elif m.group(1) in acs:
            errors.append(f"duplicate {m.group(1)}")
        else:
            acs[m.group(1)] = m.group(2)
    if "Acceptance criteria" in sections and not acs:
        errors.append("no acceptance criteria")

    covered, tagged = set(), set()

    units = parse_units(sections.get("Units", []), errors)
    if "Units" in sections and not units:
        errors.append("no units")
    by_id = {}
    for u in units:
        uid = u["id"]
        if uid in by_id:
            errors.append(f"duplicate unit id {uid}")
            continue
        by_id[uid] = u
        f = u["fields"]
        for key in UNIT_FIELDS:
            if key not in f:
                errors.append(f"{uid}: missing '- {key}:'")
        try:
            u["wave"] = int(f.get("Wave", ""))
            if u["wave"] < 1:
                raise ValueError
        except ValueError:
            u["wave"] = None
            if "Wave" in f:
                errors.append(f"{uid}: Wave must be a whole number ≥ 1")
        u["owns"] = parse_paths(f.get("Owns", ""))
        if "Owns" in f and not u["owns"]:
            errors.append(f"{uid}: Owns lists no paths")
        if "Brief" in f and not f["Brief"]:
            errors.append(f"{uid}: Brief is empty")
        u["covers"] = [c.strip() for c in f.get("Covers", "").split(",") if c.strip()]
        for c in u["covers"]:
            if c not in acs:
                errors.append(f"{uid}: Covers unknown {c}")
            covered.add(c)
        dep = f.get("Depends on", "").strip()
        u["deps"] = [] if dep.lower() in ("", "none", "-", "—") else [d.strip() for d in dep.split(",") if d.strip()]

        kinds = [k for k, _ in u["items"]]
        if "Verify" in f and not u["items"]:
            errors.append(f"{uid}: Verify has no items")
        if u["items"] and "run" not in kinds:
            errors.append(f"{uid}: needs at least one 'run' verification item")
        if u["items"] and "test" not in kinds:
            warnings.append(f"{uid}: no 'test' items")
        for kind, body in u["items"]:
            if kind not in UNIT_KINDS:
                errors.append(f"{uid}: unknown verify item type '{kind}' (use run, test or check)")
                continue
            tags, rest = parse_tags(body)
            if kind == "run" and not RUN_ITEM.search(rest):
                errors.append(f"{uid}: run item needs a `command` → expected result: {body!r}")
            for t in tags:
                if t not in acs:
                    errors.append(f"{uid}: verify item tags unknown {t}")
                elif t not in u["covers"]:
                    errors.append(f"{uid}: verify item tags {t}, which this unit doesn't Cover")
                else:
                    tagged.add(t)

    for u in by_id.values():
        for d in u["deps"]:
            if d not in by_id:
                errors.append(f"{u['id']}: depends on unknown unit {d}")
            elif u["wave"] is not None and by_id[d]["wave"] is not None and by_id[d]["wave"] >= u["wave"]:
                errors.append(f"{u['id']} (wave {u['wave']}) depends on {d} (wave {by_id[d]['wave']}); dependencies must be in an earlier wave")

    ulist = list(by_id.values())
    for i, a in enumerate(ulist):
        for b in ulist[i + 1:]:
            if a["wave"] is None or a["wave"] != b["wave"]:
                continue
            for pa in a["owns"]:
                for pb in b["owns"]:
                    if overlaps(pa, pb):
                        errors.append(f"{a['id']} and {b['id']} are both in wave {a['wave']} and both own {pa if len(pa) <= len(pb) else pb}")

    final_items = []
    for line in sections.get("Final verification", []):
        if not line.strip():
            continue
        m = ITEM.match(line)
        if not m:
            errors.append(f"Final verification: can't parse {line.strip()!r}")
            continue
        final_items.append((m.group(1), m.group(2).strip()))
    if "Final verification" in sections and not any(k == "run" for k, _ in final_items):
        errors.append("Final verification needs at least one 'run' item")
    for kind, body in final_items:
        if kind not in FINAL_KINDS:
            errors.append(f"Final verification: unknown item type '{kind}' (use run, test, check or e2e)")
            continue
        tags, rest = parse_tags(body)
        if kind == "run" and not RUN_ITEM.search(rest):
            errors.append(f"Final verification: run item needs a `command` → expected result: {body!r}")
        for t in tags:
            if t not in acs:
                errors.append(f"Final verification: tags unknown {t}")
            else:
                tagged.add(t)

    for ac in acs:
        if ac not in covered:
            errors.append(f"{ac} isn't covered by any unit")
        if ac not in tagged:
            errors.append(f"{ac} has no verification item tagged [{ac}]")

    diagram = build_diagram(by_id.values())
    if DIAGRAM_SECTION in sections:
        m = re.search(r"```mermaid\n(.*?)\n```", "\n".join(sections[DIAGRAM_SECTION]), re.S)
        if not m or m.group(1).strip() != diagram.strip():
            errors.append(f"Execution diagram is out of date with the Units: {DIAGRAM_HINT}")
    elif require_ready:
        errors.append(f"missing section '## {DIAGRAM_SECTION}': {DIAGRAM_HINT}")

    waves = sorted({u["wave"] for u in by_id.values() if u["wave"] is not None})
    summary = {
        "status": status,
        "acceptance_criteria": len(acs),
        "units": len(by_id),
        "waves": {w: [u["id"] for u in by_id.values() if u["wave"] == w] for w in waves},
        "verification_items": sum(len(u["items"]) for u in by_id.values()) + len(final_items),
        "diagram": diagram,
        "unit_details": [
            {"id": u["id"], "name": u["name"], "wave": u["wave"], "deps": u["deps"], "covers": u["covers"]}
            for u in sorted(by_id.values(), key=_unit_order)
        ],
    }
    return errors, warnings, summary


def _label(text):
    return text.replace('"', "#quot;").replace("<", "#lt;").replace(">", "#gt;")


def _unit_order(u):
    return int(u["id"][1:])


def build_diagram(units):
    """Mermaid flowchart of the plan: a box per wave, its units inside, and an
    arrow for each dependency, ending in the final review."""
    units = sorted((u for u in units if u.get("wave") is not None), key=_unit_order)
    ids = {u["id"] for u in units}
    waves = sorted({u["wave"] for u in units})
    lines = ["flowchart LR"]
    for w in waves:
        lines.append(f'    subgraph W{w}["Wave {w}"]')
        for u in units:
            if u["wave"] == w:
                covers = ", ".join(u.get("covers") or []) or "no criteria"
                lines.append(f'        {u["id"]}["<b>{u["id"]}</b> {_label(u["name"])}<br/>{covers}"]')
        lines.append("    end")
    lines.append('    FINAL(["Final review"])')
    linked = set()
    for u in units:
        for d in u.get("deps") or []:
            if d in ids:
                lines.append(f"    {d} --> {u['id']}")
                linked.add((next(x["wave"] for x in units if x["id"] == d), u["wave"]))
    for a, b in zip(waves, waves[1:]):
        if (a, b) not in linked:
            lines.append(f"    W{a} ~~~ W{b}")
    if waves:
        lines.append(f"    W{waves[-1]} --> FINAL")
    lines.append("    classDef unit fill:#E1F5EE,stroke:#0F6E56,color:#04342C")
    lines.append("    classDef final fill:#EEEDFE,stroke:#534AB7,color:#26215C")
    if units:
        lines.append("    class " + ",".join(u["id"] for u in units) + " unit")
    lines.append("    class FINAL final")
    return "\n".join(lines)


def write_diagram(text, diagram):
    """Insert or replace the Execution diagram section (before ## Units)."""
    block = f"## {DIAGRAM_SECTION}\n{DIAGRAM_NOTE}\n\n```mermaid\n{diagram}\n```\n\n"
    m = re.search(rf"^## {DIAGRAM_SECTION}\n.*?(?=^## |\Z)", text, re.S | re.M)
    if m:
        return text[:m.start()] + block + text[m.end():]
    m = re.search(r"^## Units\n", text, re.M)
    if not m:
        return text.rstrip("\n") + "\n\n" + block
    return text[:m.start()] + block + text[m.start():]


def check_name(path):
    """Plans are named YYYY-MM-DD-HHMM-<slug>.md so they list in creation order."""
    name = os.path.basename(path)
    if PLAN_NAME.match(name):
        return []
    return [f"file name {name!r} doesn't follow YYYY-MM-DD-HHMM-<slug>.md"]


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__.strip())
        return 2
    try:
        text = open(args[0], encoding="utf-8").read()
    except OSError as e:
        print(f"can't read plan: {e}")
        return 2
    if "--write-diagram" in argv:
        _, _, s = validate(text)
        new = write_diagram(text, s["diagram"])
        if new != text:
            with open(args[0], "w", encoding="utf-8") as f:
                f.write(new)
            print("Execution diagram written.")
        text = new
    errors, warnings, s = validate(text, require_ready="--ready" in argv)
    warnings += check_name(args[0])
    for w in warnings:
        print(f"warning: {w}")
    if errors:
        for e in errors:
            print(f"error: {e}")
        print(f"\nINVALID: {len(errors)} error(s)")
        return 1
    waves = "; ".join(f"wave {w}: {', '.join(ids)}" for w, ids in s["waves"].items())
    print(f"VALID ({s['status']}): {s['acceptance_criteria']} acceptance criteria, "
          f"{s['units']} units, {s['verification_items']} verification items")
    print(waves)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
