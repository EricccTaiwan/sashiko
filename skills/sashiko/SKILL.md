---
name: sashiko
description: Review a Linux kernel commit, range, patch file or lore thread with sashiko's own review prompts, inside this session on the user's Claude subscription, without an API key. Use when the user asks for a sashiko review or wants to know what sashiko would say about a patch before sending it.
argument-hint: "[commit | range | patch file | message-id] [full] [report]"
effort: high
---

# Sashiko review

You do in this session what sashiko (github.com/sashiko-dev/sashiko) does with
many model calls. The default is one analysis pass over all domains, like
`sashiko review --cheap`. `full` runs every stage on its own with the complete
guides and costs several times more. Don't start subagents or the real sashiko.

## 1. Prepare

`$S` is the directory of this file. The default target is HEAD.

    python3 -I $S/sashiko_context.py context <repo> <commit or range> $(mktemp -d) [--full]

- Patch files or an mbox: first run
  `python3 -I $S/sashiko_context.py import <repo> <files> [--base <rev>]`
  and review the range it prints. It touches no branch or working tree. Also
  read the text below `---` and the cover letter in the files.
- A message-id or lore link: `b4 am -o <dir> <id>`, then import the `.mbx`.

The script lists what it wrote. In one turn, read `prompts.md` and, for each
commit, `commit.txt` (the change with whole functions) and `context.md`.

Where the reviewed repository's own CLAUDE.md or AGENTS.md disagrees with a
maintainer note, the repository's file wins. Code notes can be stale and are
never a reason to dismiss a concern.

## 2. Analyze

Go through every `<analysis_domain>` for every hunk and keep one numbered list
of candidates. The prompts name sashiko's tools and JSON output; use git and
plain text instead.

- Read code at the reviewed commit, not in the working tree, which may be
  somewhere else: `git show <sha>:<file> | sed -n '<a>,<b>p'`,
  `git grep -n -W <symbol> <sha> -- <dir>`.
- Search the whole tree for users of what changed, not just the kernel code:
  `tools/`, scripts, selftests and `Documentation/` break too. `context.md`
  lists the names the patch removes that something still uses.
- Batch lookups into one turn, read ranges rather than whole files, and don't
  reread what `commit.txt` already shows.
- For a range, review in order. If a later commit in the range fixes a problem,
  say so next to it.

## 3. Verify

Settle each candidate with code before reporting it:

1. Quote the lines at the commit. Check the arithmetic and the config they need.
2. Show the path: entry point, callers, and the state that makes it fail.
   "Unlikely" doesn't clear a candidate. Code that makes it impossible does.
3. Before clearing one because a caller prevents it, check all callers. Before
   reporting one that needs a bad argument, name an in-tree caller or untrusted
   input that passes it.
4. Locking: list the locks the callers hold, two or three levels up. For a
   race, write the interleaving and what should have prevented it. For a
   lifetime bug, say what pins the object on each side.
5. Read the implementation behind a comment or commit message before trusting it.
6. Take the author's side and make the best case against the finding. Keep it
   only if code answers that case.
7. If the bug is there at the parent commit too, list it as pre-existing.

Drop style, naming and "add a check to be safe" remarks. If a finding is still
open and a quick build or test can settle it, offer that. Rate what is left
with `severity.md` (path printed by the script), which isn't needed when
nothing is left.

## 4. Answer

- Findings by severity: file and function, what goes wrong, what triggers it.
- Candidates you cleared, one line each with the code that clears them.
- What was skipped or couldn't be checked, and which commit was reviewed.
- Say it was done in this session with sashiko's prompts, at `${CLAUDE_EFFORT}`
  effort. The public bot uses another model and can find other things. If this
  session wrote the patch, say that too.
- Only with `report`: write findings as a list reply following `report.md` to
  `sashiko-inline.txt` in the root of the reviewed repository. Never send it.

## full

Pass `--full` and use the numbered files instead of `prompts.md`: `00-rules.md`
first, then each stage right before you do it, finishing one before starting
the next. The verification and post-verification files replace section 3.
