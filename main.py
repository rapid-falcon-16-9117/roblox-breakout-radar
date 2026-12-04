#!/usr/bin/env python3
"""Undervisited Radar: rank the Roblox games most likely to pass 100k visits.

Reads one snapshot JSON from MAKEFUN_INPUT_DIR/<id>.in (default /input) and
writes {"ranked": [...]} to MAKEFUN_OUTPUT_DIR/<id>.out (default /output).

Method (tuned on the 12 public practice snapshots, total NDCG 8.57/12):
per eligible game (visits < 25000) project its next-30-day visits from its
14-day trajectory with a spike-robust Theil-Sen log-slope and a median
implied current level, a fading-spike guard from the last-4-day slope, a
staying-power multiplier from the favorites share, and a growth-persistence
horizon that grows with that multiplier. Rank by projected margin over the
100k breakout bar. The week kind is read off the platform-wide median drift
(last-3 vs first-3 daily visits): below 0.85 the week looks like a
no-breakout week, so answer empty; quiet weeks take at most 2 picks, normal
weeks at most 5, viral weeks fill all 10 (extra picks are free there because
the score denominator is set by the breakout count).
"""
import json
import math
import os
import statistics

ELIGIBLE = 25000
BREAKOUT = 100000
DAYS = 30
GATE_EMPTY = 0.85      # median drift below this -> likely no-breakout week
BAND_QUIET = 0.99      # drift below this -> quiet week (2-4 breakouts)
BAND_VIRAL = 1.20      # drift at/above this -> viral week (11-18 breakouts)
SLOPE_CAP = 0.18       # max daily log-growth for established games
YOUNG_CAP = 0.05       # max daily log-growth for games with <=4 nonzero days
YOUNG_N = 4
FAV_BASE = 0.05
FAV_W = 1.25           # favorites-share multiplier weight
Q_LO, Q_HI = 0.4, 1.6
FADE_GUARD = -0.05     # last-4-day slope below this -> fading spike
FADE_BONUS = 0.10


def theil_sen(daily):
    """Robust log-slope and current level from the nonzero daily counts."""
    pts = [(t, math.log(v)) for t, v in enumerate(daily) if v > 0]
    if not pts:
        return 0.0, 0.0
    if len(pts) == 1:
        return 0.0, float(math.exp(pts[0][1]))
    slopes = []
    for i in range(len(pts)):
        for j in range(i + 1, len(pts)):
            slopes.append((pts[j][1] - pts[i][1]) / (pts[j][0] - pts[i][0]))
    slope = statistics.median(slopes)
    last = pts[-1][0]
    level = statistics.median([math.exp(y - slope * (t - last))
                               for t, y in pts])
    return slope, level


def recent_slope(daily):
    """Log-linear slope over the last 4 nonzero days (fading-spike guard)."""
    pts = [(t, math.log(v)) for t, v in enumerate(daily) if v > 0][-4:]
    if len(pts) < 2:
        return 0.0
    mx = sum(p[0] for p in pts) / len(pts)
    my = sum(p[1] for p in pts) / len(pts)
    den = sum((p[0] - mx) ** 2 for p in pts)
    if den == 0:
        return 0.0
    return sum((p[0] - mx) * (p[1] - my) for p in pts) / den


def projected_margin(game):
    """Projected visits at +30 days minus the 100k breakout bar."""
    daily = game.get("daily_visits") or []
    nz = sum(1 for v in daily if v > 0)
    if nz == 0:
        return None
    slope, level = theil_sen(daily)
    if level <= 0:
        return None
    if nz <= YOUNG_N:
        slope = min(slope, YOUNG_CAP)
    else:
        slope = min(slope, SLOPE_CAP)
    rs = recent_slope(daily)
    if rs < FADE_GUARD:
        slope = min(slope, rs + FADE_BONUS)
    visits = game.get("visits", 0)
    fav = game.get("favorites", 0) / max(visits, 1)
    q = 1.0 + FAV_W * (fav - FAV_BASE) * 5
    q = max(Q_LO, min(Q_HI, q))
    rate = slope * q if slope > 0 else slope
    horizon = max(5.0, min(30.0, 30.0 + 20.0 * (q - 1.0)))
    total = 0.0
    cur = level
    for t in range(DAYS):
        total += cur
        if t + 1 < horizon:
            cur *= 1.0 + rate
    return visits + total - BREAKOUT


def week_drift(games):
    """Median last-3-days / first-3-days ratio across all games."""
    ratios = []
    for g in games:
        dv = g.get("daily_visits") or []
        if len(dv) < 3:
            continue
        first = sum(dv[:3])
        last = sum(dv[-3:])
        if first > 0:
            ratios.append(last / first)
    if not ratios:
        return 1.0
    return statistics.median(ratios)


def rank_snapshot(snap):
    games = snap.get("games") or []
    drift = week_drift(games)
    if drift < GATE_EMPTY:
        return []
    scored = []
    for g in games:
        if g.get("visits", 0) >= ELIGIBLE:
            continue
        margin = projected_margin(g)
        if margin is None:
            continue
        scored.append((margin, g["id"]))
    scored.sort(key=lambda x: (-x[0], x[1]))
    if drift >= BAND_VIRAL:
        return [gid for _, gid in scored[:10]]
    limit = 2 if drift < BAND_QUIET else 5
    return [gid for m, gid in scored if m > 0][:limit]


def main():
    in_dir = os.environ.get("MAKEFUN_INPUT_DIR") or os.environ.get("INPUT_DIR") or "/input"
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or os.environ.get("OUTPUT_DIR") or "/output"
    os.makedirs(out_dir, exist_ok=True)
    names = sorted(n for n in os.listdir(in_dir) if n.endswith(".in"))
    for name in names:
        case = name[:-3]
        with open(os.path.join(in_dir, name), "r", encoding="utf-8") as f:
            snap = json.load(f)
        ranked = rank_snapshot(snap)
        with open(os.path.join(out_dir, case + ".out"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"ranked": ranked}) + "\n")


if __name__ == "__main__":
    main()
