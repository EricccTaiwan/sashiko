+++
title = "sched_ext"
paths = ["kernel/sched/ext/", "kernel/sched/ext*", "include/linux/sched/ext.h"]
symbols = ["scx_enabled", "scx_switched_all", "task_should_scx", "scx_fork", "scx_post_fork", "scx_cancel_fork", "sched_ext_dead", "scx_cgroup_*", "scx_tg_*", "scx_group_*"]
+++
# sched_ext: what breaks here

Distilled from about 200 bug fixes to kernel/sched/ext/. Not written by its maintainers. Ask each question of the change; the first five cover most of the bugs.

- **Task states.** A task can be reached in every state, not only ENABLED. NONE: never initialized, or punted to a failed scheduler. INIT_BEGIN and INIT: still being forked, yet already visible by PID and in its cgroup before scx_post_fork(). READY: initialized, but on fair, RT or DL, which is normal under a partial switch. DEAD: sched_ext_dead() has run while others still hold the task. For every new hook, loop or op call, take each state through the code: who can reach the task at that moment by PID, setscheduler, cgroup migration or a task iterator? ops.init_task()/exit_task() and ops.enable()/disable() must pair on every path, also when a fork, migration or enable fails halfway.
- **Which scheduler.** scx_root, the calling program's scheduler, p->scx.sched, a DSQ's owner, the parent, and the ancestor that hosts a bypassing scheduler can all differ. Check every op call, ops flag, cap test, bypass test, DSQ lookup and event count for the right one. Two calls that pair up, such as bypass and unbypass, must hit the same instance even if the root was replaced in between.
- **Dropped rq lock.** Dispatch can release the rq lock: moving a task from another rq, some kfuncs, a nested ops.dispatch(). What was read before (prev, rq->donor, rq->curr, rq flags, next_class, core_pick) can be stale after. Balance callbacks must not stay queued across a release. Under core scheduling one pick covers all siblings, so the target rq isn't this_rq() and a returned task isn't final. Under proxy execution rq->donor isn't rq->curr.
- **Who runs the task next.** Every runnable task must sit on a queue that some CPU will look at, and that CPU must be told. Look for a task put on a local DSQ after the pick settled on idle, a kick or deferred action skipped because a flag says one is pending, a queue on a CPU that is offline or lacks the caps to consume it, and tasks left behind when bypass or caps change.
- **kfunc reach.** Kfuncs in scx_kfunc_ids_any can also be called from tracing and syscall programs: with any lock already held and without a scheduler. They must not take rq or DSQ locks or call ops there, and must handle a NULL scx_prog_sched(). scx_kfunc_context_filter() must know every set. A non-sleepable program doesn't imply rcu_read_lock(): BPF timers run without it. A task argument can be any task, not the op's. An iterator must keep returning NULL at its end and survive a failed new(). Struct sizes come from the program's own headers.
- **Op context.** The rq given to SCX_CALL_OP*() must be the one that is locked, or NULL if none is, since kfuncs use it to decide whether to lock. It must survive nested op calls and a switch to another rq.
- **Enable, disable and failure paths.** Compare each error path with the full teardown: locks, bypass depth, cgroup and kobject references, half-initialized tasks. An enable failure that only returns an errno must also record an error, or disable never runs. Forks and setscheduler() keep running between setting scx_switching_all, patching the static keys one site at a time, and switching the tasks. Nothing may preempt between claiming the exit and queueing its work.
- **Lifetime.** A scheduler is freed from RCU work. Its irq_work, kthread work and timers must be stopped or synced first. Pointers to it (ops->priv, p->scx.sched, cgrp->scx_sched) are published only once it is complete and cleared before it is freed. Pinning one object doesn't pin its neighbor.
- **ops_state and DSQs.** A task found on a DSQ can still be DISPATCHING on another CPU. Its state, custody flag and DSQ link don't change atomically. dsq->list also holds iterator cursors, so list_empty() isn't "no tasks". A task on a bypass DSQ can have a task_rq() other than the DSQ's CPU.
- **Op contracts.** Compare with the kerneldoc in internal.h: argument order, "exactly once", no notification for an unchanged value, the initial values passed at init, no calls for disabled tasks or before ops.cpu_online().
- **Flags and lists.** SCX_ENQ_* and SCX_DEQ_* above bit 31 are lost in an int. A filter flag needs a meaning for 0. A new event, flag, state or op usually has several lists to join: aggregation, sysfs, dump, and the headers in tools/sched_ext.
- **CPU selection.** prev_cpu is a hint. Recheck it against p->cpus_ptr, the narrowed mask and the online mask. Think of migration-disabled tasks and of node ids with gaps.
- **Configs.** EXT_GROUP_SCHED needs CGROUP_SCHED, EXT_SUB_SCHED only CGROUPS, so either can be off alone. Also CGROUPS=n, SMT=n, 32-bit (no arena, other struct padding), PREEMPT_RT (irq_work and timers run in threads), !PREEMPT_RCU, core scheduling, proxy execution, nohz_full.

Not worth reporting:

- A BPF scheduler that makes poor decisions or stalls its own tasks. The watchdog and the abort exist for that. Report it when a correct scheduler hits it, or when the kernel itself is harmed.
- Idle masks that are stale for a moment. They are hints.
- Changed ops, kfuncs or constants. They have no stable ABI.
- A missing Fixes: tag. The maintainer leaves it off on purpose for features that aren't finished.
