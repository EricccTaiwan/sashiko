#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Prepare a sashiko review of Linux commits without calling a model.

  sashiko_context.py import REPO FILE... [--base REV]
      Turn patch files or an mbox into commits on top of REV (default: the
      base-commit trailer, else HEAD) and print the resulting range. Only
      objects are written: no branch, index or working tree is touched.

  sashiko_context.py context REPO REV|RANGE OUT [--full]
      Write what the review needs into OUT and print what to read.

Prompts, guides and notes are read from the sashiko checkout this script is in.
"""
import argparse
import fnmatch
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
PROMPTS = ROOT + "/projects/linux/prompts"
NOTES = os.path.dirname(os.path.realpath(__file__)) + "/notes"  # this skill's own
WORKFLOW = ROOT + "/src/workflows/linux_patch_review.rs"

# Stage name -> guide, in the order sashiko lists them.
ANALYSIS = {"goal": None, "implementation": None, "execution-flow": "callstack.md",
            "resources": None, "locking": "locking.md", "security": None,
            "performance": "performance.md", "hardware": None}
CONSOLIDATION = {"verification": ["false-positive-guide.md", "severity.md"],
                 "post-verification": [], "report": ["inline-template.md"]}
NOT_KERNEL = ("tools/", "Documentation/", "samples/", "scripts/")
HARDWARE = ("drivers/", "sound/", "arch/", "Documentation/devicetree/")

COMMON_WORDS = set("""const static struct return unsigned signed sizeof while
    break continue switch default inline extern union typedef volatile false
    true NULL void char short long self Self impl match where async await error
    value index count flags data size len ret err the and THIS_MODULE
    EXPORT_SYMBOL EXPORT_SYMBOL_GPL""".split())
MAX_UNITS_PER_SYMBOL = 3
MAX_LEFTOVERS = 12


def git(repo, *args, check=True, **kw):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                       errors="replace", **kw)
    if r.returncode and check:
        sys.exit(f"git {args[0]}: {r.stderr.strip()}")
    return None if r.returncode else r.stdout


def write(path, text):
    with open(path, "w") as f:
        f.write(text.strip() + "\n")


def read(path):
    with open(path) as f:
        return f.read()


# --- prompts ---------------------------------------------------------------

def rust_prompts():
    """The stage instructions, read out of the workflow's string constants."""
    text = read(WORKFLOW)
    raw = r'r#"(.*?)"#'
    macros = dict(re.findall(r"macro_rules! (\w+) \{\s*\(\) => \{\s*" + raw, text, re.S))
    token = re.compile(r"\s*(?:concat!\(|,|" + raw + r"|(\w+)!\(\))", re.S)
    out = {}
    names = [*ANALYSIS, *CONSOLIDATION, "json-schema"]
    for name in names:
        const = "STAGE_JSON_SCHEMA_EXAMPLE" if name == "json-schema" else \
            f"STAGE_{name.upper().replace('-', '_')}_INSTRUCTION"
        m = re.search(rf"const {const}: &str = ", text)
        parts, pos = [], m.end() if m else 0
        while m and (t := token.match(text, pos)):
            if t[1] is not None:
                parts.append(t[1])
            elif t[2]:
                parts.append(macros[t[2]])
            pos = t.end()
        if not parts or not re.match(r"\s*\)?;", text[pos:pos + 80]):
            sys.exit(f"cannot parse {const}: sashiko changed {WORKFLOW}")
        out[name] = "".join(parts).strip()
    return out


def pick_stages(files):
    """The deterministic part of what sashiko's coordinator decides."""
    if all(f.startswith("Documentation/") for f in files):
        return ["goal", "implementation"]
    stages = ["goal", "implementation", "execution-flow", "resources", "locking"]
    if any(not f.startswith(NOT_KERNEL) for f in files):
        stages += ["security", "performance"]
    if any(f.startswith(HARDWARE) for f in files):
        stages.append("hardware")
    return stages


def write_prompts(out, files, full):
    p, stages = rust_prompts(), pick_stages(files)
    guide = lambda name: read(f"{PROMPTS}/{name}")
    if full:
        write(f"{out}/00-rules.md", p["json-schema"])
        n = 1
        for s in stages:
            write(f"{out}/{n:02}-{s}.md", p[s] + ("\n\n" + guide(ANALYSIS[s]) if ANALYSIS[s] else ""))
            n += 1
        for s, guides in CONSOLIDATION.items():
            write(f"{out}/{n:02}-{s}.md", "\n\n".join([p[s], *map(guide, guides)]))
            n += 1
        return stages
    # The JSON format is for sashiko's parser, the rules around it are not.
    rules = p["json-schema"].split("Example Output:")[0]
    kernel = any(not f.startswith(NOT_KERNEL) for f in files)
    body = [f'<analysis_domain name="{s}">\n{p[s]}\n</analysis_domain>' for s in stages]
    body.append(f"<rules>\n{rules.strip()}\n</rules>")
    body += [f'<guide name="{ANALYSIS[s]}">\n{guide(ANALYSIS[s]).strip()}\n</guide>'
             for s in stages if ANALYSIS[s] and (kernel or s != "locking")]
    write(f"{out}/prompts.md", "\n\n".join(body))
    write(f"{out}/report.md", p["report"] + "\n\n" + guide("inline-template.md"))
    return stages


# --- notes -----------------------------------------------------------------

def specific(word):
    return ("_" in word or len(word) >= 5) and word not in COMMON_WORDS


def diff_identifiers(diff):
    """Identifiers in the hunks, and those on added or removed lines alone."""
    ids, changed, in_hunk = set(), set(), False
    for line in diff.splitlines():
        if line.startswith(("diff --git ", "+++", "---")):
            in_hunk = False
            continue
        if line.startswith("@@"):
            in_hunk, line = True, line.split("@@", 2)[-1]
        elif not (line[:1] in ("+", "-") or in_hunk and line[:1] == " "):
            continue
        words = re.findall(r"[A-Za-z_]\w*", line)
        ids.update(words)
        if line[:1] in ("+", "-"):
            changed.update(words)
    return ids, changed


def rule_symbols(line, subject=False):
    spans = re.findall(r"`([^`]+)`", line)
    return {w for span in (spans[:1] if subject else spans)
            for w in re.findall(r"[A-Za-z_]\w*", span)}


def focus(note, wanted, subject=False):
    """The rules of a note that name a wanted identifier, under their headings."""
    out, heading = [], None
    for line in note.splitlines():
        if line.startswith("## "):
            heading = line
        elif line.startswith("- ") and rule_symbols(line, subject) & wanted:
            if heading:
                out.append("\n" + heading)
                heading = None
            out.append(line)
    return "\n".join(out)


def choose_set(repo, base):
    """The newest notes set that is an ancestor of the baseline, else the oldest."""
    sets = []
    for path in glob.glob(PROMPTS + "/notes/*/manifest.json"):
        man = json.loads(read(path))
        t = git(repo, "log", "-1", "--format=%ct", man["revision"], "--", check=False)
        ver = [int(x) for x in man["set"].split(".")]
        sets.append((int(t) if t else None, ver, man, os.path.dirname(path)))
    known = sorted((s for s in sets if s[0]), key=lambda s: s[0])
    for s in reversed(known):
        if git(repo, "merge-base", "--is-ancestor", s[2]["revision"], base,
               check=False) is not None:
            return s[2], s[3], "ancestor of the baseline"
    if known:
        return known[0][2], known[0][3], "not an ancestor of the baseline"
    s = max(sets, key=lambda s: s[1])
    return s[2], s[3], "its revision is not in this tree, may be stale"


def code_notes(repo, base, files, ids, changed, full):
    man, d, why = choose_set(repo, base)
    units = man["units"]
    cover = {f["path"]: slug for slug, u in units.items() for f in u["files"]}
    # Sashiko gives a file no unit covers the notes of the nearest directory.
    # For whole uncovered areas that means unrelated notes, so say so instead.
    touched = list(dict.fromkeys(cover[f] for f in files if f in cover))
    missing = [f for f in files if f not in cover]
    text = {slug: re.sub(r" ?\[F\d+(?:\s*,\s*F\d+)*\]", "", read(f"{d}/{u['note']}"))
            for slug, u in units.items()}
    wanted = {w for w in ids if specific(w)}

    # A foreign unit counts only through a symbol it owns, on a changed line,
    # that few units own and that the rule is about.
    owners = {}
    for slug, u in units.items():
        for w in changed.intersection(u["symbols"]):
            if specific(w) and "_" in w.strip("_"):
                owners.setdefault(w, set()).add(slug.split("--")[0])
    rare = {w for w, g in owners.items() if len(g) <= MAX_UNITS_PER_SYMBOL}

    out = [f"Notes set {man['set']} at {man['revision'][:12]} ({why})."]
    if missing:
        out.append("No code notes cover: " + ", ".join(missing))
    for slug in touched:
        body = text[slug] if full else focus(text[slug], wanted)
        if body:
            out.append(f"### {units[slug]['name']} (touched files)\n{body}")
    for slug in units:
        own = rare.intersection(units[slug]["symbols"])
        if slug not in touched and own and (body := focus(text[slug], own, subject=True)):
            out.append(f"### {units[slug]['name']} (used symbols)\n{body}")
    return "\n\n".join(out)


def maintainer_notes(files, ids):
    names, out = [], []
    for path in sorted(glob.glob(PROMPTS + "/maintainers/*.md") + glob.glob(NOTES + "/*.md")):
        head, body = read(path).split("+++", 2)[1:]

        def field(key):
            m = re.search(rf"^{key} = (\[.*?\])", head, re.M | re.S)
            return re.findall(r'"([^"]*)"', m[1]) if m else []
        if any(f.startswith(g) if g.endswith("/") else fnmatch.fnmatchcase(f, g)
               for g in field("paths") for f in files) or \
           any(i.startswith(g[:-1]) if g.endswith("*") else i == g
               for g in field("symbols") for i in ids):
            names.append(os.path.basename(path))
            out.append(body.strip())
    return names, "\n\n".join(out)


def fixes_check(repo, message):
    out = []
    for sha, subject in re.findall(r'^Fixes: *(\w+) *\(?"?(.*?)"?\)?$', message, re.M):
        real = git(repo, "log", "-1", "--abbrev=12", "--format=%h%n%s", sha, "--", check=False)
        if not real:
            out.append(f"{sha}: not in this repository")
            continue
        h, s = real.rstrip("\n").split("\n", 1)
        ok = s == subject and len(sha) >= 12
        out.append(f"{sha}: ok" if ok else f'{sha}: should be Fixes: {h} ("{s}")')
    return "\n".join(out) or "no Fixes: tag"


def leftovers(repo, sha, diff):
    """Names whose definition the patch removes but the tree still uses."""
    removed, added = set(), set()
    for line in diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            added.update(re.findall(r"\w+", line))
        # file scope, a macro, or a struct member
        elif re.match(r"-(?:[A-Za-z_#]|\s+[\w\s*]+[\s*]\w+(?:\[.*\])?;)", line):
            removed.update(w for w in re.findall(r"[A-Za-z_]\w*", line)
                           if "_" in w.strip("_") and specific(w))
    names = sorted(removed - added)
    if not names:
        return "none"
    hits = git(repo, "grep", "-n", "-w", "-F", *(x for w in names for x in ("-e", w)), sha,
               check=False) or ""
    found = {w: [h.split(":", 1)[1].strip()[:160] for h in hits.splitlines()
                 if re.search(rf"\b{w}\b", h.split(":", 3)[3])] for w in names}
    # A name with many users left was only used here, not defined here.
    return "\n".join(f"{w}:\n  " + "\n  ".join(h) for w, h in found.items()
                     if 0 < len(h) <= MAX_LEFTOVERS) or "none"


def unlisted(repo, sha, diff, files):
    """Functions and tables that name most neighbours of a new enum or struct
    member but not the member itself."""
    member = re.compile(r"\s+(?:[\w\s*]*[\s*])?([A-Za-z_]\w*)(?:\[.*\])?(?:\s*=[^,;]*)?[,;]")
    indent = lambda line: len(line) - len(line.lstrip())
    families, path, text, n = {}, None, [], 0
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.endswith((".c", ".h")) else None
            text = (git(repo, "show", f"{sha}:{path}") or "").split("\n") if path else []
        elif line.startswith("@@"):
            n = int(re.search(r"\+(\d+)", line)[1]) - 1
        elif path and line[:1] in ("+", " "):
            n += 1
            m = line[0] == "+" and member.match(line[1:])
            if not m or n > len(text):
                continue
            depth, top, end = indent(text[n - 1]), n - 1, n
            while top > 0 and not (text[top - 1].strip() and indent(text[top - 1]) < depth):
                top -= 1
            if not top or not re.search(r"\b(enum|struct|union)\b.*\{", text[top - 1]):
                continue
            while end < len(text) and not (text[end].strip() and indent(text[end]) < depth):
                end += 1
            names = {x[1] for t in text[top:end] if indent(t) == depth and (x := member.match(t))}
            families.setdefault((path, top), (names, set()))[1].add(m[1])
    out, dirs = [], sorted({"/".join(f.split("/")[:2]) for f in files} | {"tools/"})
    for names, fresh in families.values():
        old = {x for x in names - fresh if "_" in x}
        fresh = {x for x in fresh if "_" in x and not re.search(rf"^-.*\b{x}\b", diff, re.M)}
        if len(old) < 2 or not fresh:
            continue
        hits = git(repo, "grep", "-n", "-p", "-w", "-F", *(y for x in old | fresh for y in ("-e", x)),
                   sha, "--", *dirs, check=False) or ""
        groups, where = {}, None
        for hit in hits.splitlines():
            m = re.match(r"[0-9a-f]+:([^:=]+)([:=])(\d+)[:=](.*)", hit)
            if not m:
                continue
            if m[2] == "=" or where is None or where[0] != m[1]:
                where = (m[1], m[3], m[4].strip()[:70])
            if m[2] == ":":
                groups.setdefault(where, set()).update(re.findall(r"\w+", m[4]))
        for (f, no, head), words in sorted(groups.items()):
            named = old & words
            if len(named) >= max(2, len(old) / 2):
                out += [f"{x}: not in {f}:{no} `{head}`, which has {len(named)} of its "
                        f"{len(old)} neighbours" for x in sorted(fresh - words)]
    return "\n".join(out[:MAX_LEFTOVERS]) or "none"


# --- commands --------------------------------------------------------------

def context(a):
    os.makedirs(a.out, exist_ok=True)
    is_range = ".." in a.rev
    revs = git(a.repo, "rev-list", "--reverse", "--no-merges",
               *([a.rev] if is_range else ["-1", a.rev])).split()
    if not revs:
        sys.exit(f"no commits in {a.rev}")
    base = git(a.repo, "rev-parse", revs[0] + "^").strip()
    every, sizes = [], {}
    for n, sha in enumerate(revs, 1):
        out = f"{a.out}/{n:02}-{sha[:12]}"
        os.makedirs(out, exist_ok=True)
        files = git(a.repo, "diff-tree", "-r", "--no-commit-id", "--name-only", sha).split("\n")[:-1]
        every += files
        diff = git(a.repo, "show", "--format=", sha)
        ids, changed = diff_identifiers(diff)
        write(out + "/commit.txt", git(a.repo, "show", "--stat", "-p", "-W", sha))
        names, notes = maintainer_notes(files, ids)
        write(out + "/context.md", "\n\n".join([
            f"commit {sha}\nbaseline {base}",
            "## Fixes: check\n" + fixes_check(a.repo, git(a.repo, "log", "-1", "--format=%B", sha)),
            "## Removed names still in the tree\n" + leftovers(a.repo, sha, diff),
            "## Lists that may lack a new member\n" + unlisted(a.repo, sha, diff, files),
            "## Maintainer notes\n" + notes,
            "## Code notes\n" + code_notes(a.repo, base, files, ids, changed, a.full)]))
        print(git(a.repo, "log", "-1", "--format=%h %s", sha).strip())
        print("  maintainer notes:", ", ".join(names))
    stages = write_prompts(a.out, every, a.full)
    print("stages:", ", ".join(stages))
    print("skipped:", ", ".join(s for s in ANALYSIS if s not in stages) or "none")
    print("sashiko:", git(ROOT, "log", "-1", "--format=%h %cs").strip())
    for path in sorted(glob.glob(a.out + "/**/*.*", recursive=True)):
        print(f"{os.path.getsize(path):7} {path}")
    print(f"{PROMPTS}/severity.md")


def import_patches(a):
    with tempfile.TemporaryDirectory() as tmp:
        mails = []
        for n, path in enumerate(a.file):
            os.mkdir(f"{tmp}/{n}")
            git(a.repo, "mailsplit", f"-o{tmp}/{n}", "--", os.path.abspath(path))
            mails += sorted(glob.glob(f"{tmp}/{n}/*"))
        base = a.base
        if not base:
            m = re.search(r"^base-commit: (\w{12,40})$", "\n".join(open(p, errors="replace").read()
                                                                  for p in mails), re.M)
            known = m and git(a.repo, "cat-file", "-e", m[1] + "^{commit}", check=False) is not None
            base = m[1] if known else "HEAD"
        base = git(a.repo, "rev-parse", base + "^{commit}").strip()
        env = {**os.environ, "GIT_INDEX_FILE": tmp + "/index"}
        git(a.repo, "read-tree", base, env=env)
        parent = base
        for mail in mails:
            with open(mail) as f:
                info = git(a.repo, "mailinfo", tmp + "/msg", tmp + "/patch", stdin=f)
            if "\ndiff --git " not in "\n" + open(tmp + "/patch", errors="replace").read():
                continue        # a cover letter
            head = dict(line.split(": ", 1) for line in info.splitlines() if ": " in line)
            r = subprocess.run(["git", "-C", a.repo, "apply", "--cached", tmp + "/patch"],
                               capture_output=True, text=True, env=env)
            if r.returncode:
                sys.exit(f"{head['Subject']}: does not apply to {base[:12]}, "
                         f"try another --base\n{r.stderr.strip()}")
            tree = git(a.repo, "write-tree", env=env).strip()
            who = {"GIT_AUTHOR_NAME": head["Author"], "GIT_AUTHOR_EMAIL": head["Email"],
                   "GIT_AUTHOR_DATE": head["Date"]}
            message = head["Subject"] + "\n\n" + open(tmp + "/msg", errors="replace").read()
            parent = git(a.repo, "commit-tree", tree, "-p", parent, input=message,
                         env={**env, **who}).strip()
    if parent == base:
        sys.exit("no patch found")
    print(f"{base[:12]}..{parent[:12]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    c = sub.add_parser("context")
    c.add_argument("repo")
    c.add_argument("rev")
    c.add_argument("out")
    c.add_argument("--full", action="store_true")
    c.set_defaults(run=context)
    i = sub.add_parser("import")
    i.add_argument("repo")
    i.add_argument("file", nargs="+")
    i.add_argument("--base")
    i.set_defaults(run=import_patches)
    a = ap.parse_args()
    a.run(a)


if __name__ == "__main__":
    main()
