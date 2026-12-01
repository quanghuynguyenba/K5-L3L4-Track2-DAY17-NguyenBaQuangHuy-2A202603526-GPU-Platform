"""Section 2 · autoscaling policies.  YOU EDIT THIS FILE (policy_queue).

A policy is called every DECIDE_EVERY seconds with an observation and a dict it may use
as memory. It returns the number of workers it wants (the controller clamps to [MIN, MAX]).

    Obs fields:
      t            seconds since start
      waiting      tasks in the queue, not started
      running      tasks being served right now
      ready        workers that finished cold start and take work
      starting     workers still in cold start (they cost money, serve nothing)
      cpu          mean CPU utilisation of ready workers, 0..1
      cold_s       cold start of one worker, seconds (from your Section 1 result)
      capacity     tasks/s one ready worker can serve
"""
from __future__ import annotations

import math
from dataclasses import dataclass

MIN_WORKERS, MAX_WORKERS = 1, 16
DECIDE_EVERY = 5


@dataclass
class Obs:
    t: float
    waiting: int
    running: int
    ready: int
    starting: int
    cpu: float
    cold_s: float
    capacity: float


def policy_cpu(obs: Obs, mem: dict) -> int:
    """Baseline, shaped like the Kubernetes HPA: desired = ceil(current * metric / target),
    tolerance 10 %, scale-down only after the recommendation has stayed lower for 30 s."""
    target, tol, window = 0.60, 0.10, 30
    current = obs.ready + obs.starting
    ratio = obs.cpu / target
    desired = current if abs(ratio - 1) <= tol else math.ceil(current * ratio)
    hist = mem.setdefault("recs", [])
    hist.append((obs.t, desired))
    mem["recs"] = hist = [(t, d) for t, d in hist if obs.t - t <= window]
    if desired < current:
        desired = max(d for _, d in hist)
    return desired


def policy_queue(obs: Obs, mem: dict) -> int:
    """Scale from queue depth + cold start, not from CPU (IO-bound workers look idle)."""
    cap = max(obs.capacity, 1e-9)
    current = obs.ready + obs.starting

    # Effective capacity already paid for: ready now + starters that will land.
    planned_cap = (obs.ready + obs.starting) * cap

    # Target: clear the visible queue within ~SLO (2 s). That maps backlog → workers.
    drain_s = 2.0
    need_for_queue = math.ceil(obs.waiting / (cap * drain_s)) if obs.waiting > 0 else 0

    # Sustained rate proxy: work in flight / decide interval (tasks/s-ish).
    in_flight = obs.waiting + obs.running
    rate = in_flight / max(DECIDE_EVERY, 1)
    need_for_rate = math.ceil(rate / cap) if rate > 0 else 0

    # If backlog already exceeds what planned workers clear during one cold start,
    # open more; otherwise avoid chasing a spike shorter than cold_s.
    clears_during_cold = planned_cap * max(obs.cold_s, 1e-9)
    if obs.waiting > clears_during_cold and obs.cold_s > 0:
        extra = math.ceil((obs.waiting - clears_during_cold) / (cap * max(obs.cold_s, drain_s)))
    else:
        extra = 0

    desired = max(need_for_queue, need_for_rate, current if extra else MIN_WORKERS)
    if extra:
        desired = max(desired, current + extra)
    desired = max(MIN_WORKERS, min(MAX_WORKERS, desired))

    # Scale-down only after a sustained lower recommendation (avoid re-paying cold start).
    # Shorter window when cold start is cheap so we do not keep extras forever.
    window = 30 if obs.cold_s >= 20 else 15
    hist = mem.setdefault("recs", [])
    hist.append((obs.t, desired))
    mem["recs"] = hist = [(t, d) for t, d in hist if obs.t - t <= window]
    if desired < current:
        desired = max(d for _, d in hist)
    return desired


POLICIES = {"cpu": policy_cpu, "queue": policy_queue}
