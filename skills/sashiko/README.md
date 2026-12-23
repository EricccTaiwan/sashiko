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
checkout, so merging upstream into this branch updates the skill:

    git pull https://github.com/sashiko-dev/sashiko.git main

If upstream moves the prompts, the script stops with "cannot parse".
