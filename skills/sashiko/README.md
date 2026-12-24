# Sashiko as a Claude Code skill

Reviews Linux kernel patches with sashiko's prompts inside a Claude Code
session. It runs on a Claude subscription and needs no API key, daemon or build
of sashiko. It isn't the sashiko pipeline: one model plays all the stages in
one conversation, so results differ from sashiko.dev.

## Install

    git clone -b claude-skill https://github.com/EricccTaiwan/sashiko.git ~/sashiko
    ln -s ~/sashiko/skills/sashiko ~/.claude/skills/sashiko

Needs git and Python 3.9 or later, and b4 for message-ids.

## Use

From a kernel tree, in Claude Code:

    /sashiko                      review HEAD
    /sashiko HEAD~3..HEAD         review a range
    /sashiko 0001-foo.patch       review patch files or an mbox
    /sashiko <message-id>         review a thread from lore
    /sashiko HEAD full            every stage on its own, costs much more
    /sashiko HEAD report          also write sashiko-inline.txt

## What it adds to sashiko

- Before looking for bugs, the model writes down which states each object can be
  in, what can happen between two steps and what the code relies on.
- Clearing a concern takes the same proof as reporting it, and a second pass
  tries to break each clearance.
- The script lists names that the patch removes but something still uses, and
  functions that name a new enum or struct member's neighbours but not the
  member itself.
- `notes/sched_ext.md` is a checklist for kernel/sched/ext/, which sashiko has no
  notes for. It is distilled from about 200 bug fixes. To cover another
  subsystem, add a file with the same header: `paths` and `symbols` decide when
  it is loaded.

## How well it finds bugs

Ten sched_ext commits from 2026 with a bug that was fixed later, one run each at
`high` effort:

| version                             | known bug found | usage per review |
|-------------------------------------|-----------------|------------------|
| sashiko's prompts alone             | 6 of 10         | 0.20M to 0.36M   |
| with the additions, one pass        | 6 of 10         | 0.19M to 0.41M   |

So the additions didn't raise the hit rate on these commits. Both versions found
the same six. What did change:

- The fork race in bf9dee58ab56, which the skill used to miss at `high`, is now
  found. The state question was written because of that miss.
- The second pass found one of the four bugs that one pass missed. It was
  written after looking at them, so this isn't independent evidence. Reviews
  with it cost about the same: 0.16M to 0.44M in five runs.
- The list check finds the missing SCX_EV_SUB_BYPASS_DISPATCH line in
  025b1bd41965.

A clean result doesn't mean that the patch has no bug. sashiko.dev uses another
model and more passes.

## Effort

The skill runs at `high` effort, whatever the session is set to. This is how
the levels did on three kernel commits with a bug that was fixed later
(1f737e46ca6a, 7706d6e4f2e3 and bf9dee58ab56), one run each:

| effort | known bug found | usage per review |
|--------|-----------------|------------------|
| max    | 3 of 3          | 1.3M to 2.0M     |
| high   | 2 of 3          | 0.4M to 0.6M     |

Usage is in input tokens, with output counted 5 times, cache writes 1.25 times
and cache reads 0.1 times. Three runs are too few to compare the levels
closely, but expect `high` to miss some bugs. For a patch that matters, start
Claude Code with a level that takes precedence over the skill's:

    CLAUDE_CODE_EFFORT_LEVEL=max claude

## Update

`sashiko_context.py` reads the stage prompts, guides and notes from this
checkout. This branch is always rebased on upstream's main, never merged with it.
To get the latest version from this fork:

    git pull --rebase

To move it to a newer upstream yourself:

    git pull --rebase https://github.com/sashiko-dev/sashiko.git main

If upstream moves the prompts, the script stops with "cannot parse".
