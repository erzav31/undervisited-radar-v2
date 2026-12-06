"""Undervisited Radar: rank the next Roblox breakout (make.fun entry).

Reads one JSON snapshot of Roblox game records and writes a ranked shortlist
of at most 10 game ids -- the games under 25,000 total visits expected to pass
100,000 visits within the 30 days after the snapshot, likeliest first.

Run modes (first match wins):
  main.py <input> <output>   read a snapshot file, write the answer file
  main.py <input>            read a snapshot file, write the answer to stdout
  (no args, /input/*.in)    grader mode: read the mounted case input
                             (/input/<id>.in, or $MAKEFUN_INPUT_DIR on the
                             process driver) and write /output/<id>.out
                             (or $MAKEFUN_OUTPUT_DIR)
  (no args, otherwise)      read the snapshot from stdin, write to stdout

Python 3.13, standard library only, offline, deterministic: no randomness,
no clock, no network; ties break by game id so two runs write identical bytes.

Formula (fitted on the kit's 12 public practice snapshots + the brief example;
see README for the measured per-case scores)
----------------------------------------------------------------------
For each game, with daily = daily_visits (oldest first, most recent last),
post = the post-release days (leading pre-release zeros dropped), and
visits = total visits at the snapshot:

* eligibility: visits < 25,000.
* level: the most recent day's visits, daily[-1]. (The median of the last
  7 post-release days is kept as the robust reference for the spike gate
  and for momentum, but the forecast starts from where the game is today,
  not from a week-old median: on the practice snapshots the last-day level
  scores clearly better than the median-7 level.)
* slope: log-linear daily growth, estimated robustly as
      ln(median(post[-7:]) / median(post[:7])) / 7
  i.e. the log ratio of the two weekly medians. For a game with fewer than
  14 post-release days there is no second week, so the slope is the
  least-squares log-linear slope over its available days, scaled by n/14
  (n = post-release days): short histories get a damped slope because a
  3-day ramp is mostly noise. The slope is clamped to [-0.05, ln(1.15)],
  so the daily multiplier g = exp(slope) stays in [0.95, 1.15].
* staying power q in [0, 1] from the two noisy signals the rules name:
      q = 0.5 * clip((favorites/visits - 0.03) / 0.05, 0, 1)
        + 0.5 * clip((avg_session_min - 10) / 8, 0, 1)
  Growth lasts D = 5 + 20*q days (5 to 25), then the game goes flat.
* projection (2 phases -- grow, then flat):
      proj = sum over t = 1..30 of level * g**min(t, D)
  evaluated in closed form (exact for integer D). proj is the visits the
  game is expected to add in the next 30 days.
* week heat: platform-wide drift,
      heat = sum over ALL games of daily[-7:] / sum over ALL games of
             daily[:7]
  A hot week (heat >= 1.10) lifts every game, so the bar is lower:
  pick when proj >= 60,000 in a hot week, proj >= 130,000 in a cold week.
  Cold weeks are where nothing broke out, so the high bar usually leaves
  the answer empty -- which is the correct answer there.
* gates: age (days_since_release) <= 90, and spike =
  max(daily) / median(post[-7:]) <= 10, so a game carried by a single
  one-day spike that fades within days is out. Plus the physical bar:
  visits + proj >= 100,000.
* ranking: proj * momentum, momentum = mean(daily[-3:]) /
  median(post[-7:]), so games still accelerating in the last 3 days
  come first. At most 10 picks, best first.

Local calibration (my own DCG evaluation of this exact code on the kit's
13 public examples, bar 0.4 per practice case, 1.0 for the brief example):
13/13 pass; practice total 8.59/12 -- ex1 1.000, p01 0.613, p02 0.613,
p03 0.469, p04 0.655, p05 0.637, p06 0.448, p07 0.572, p08 0.934,
p09 0.647, p10 1.000 (empty), p11 1.000 (empty), p12 1.000 (empty).
The official kit checker numbers are in README.md.
"""

import json
import math
import os
import statistics
import sys

ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000
MAX_AGE_DAYS = 90
MAX_SPIKE = 10.0
SLOPE_MIN = -0.05
SLOPE_MAX = math.log(1.15)
D_MIN = 5.0
D_MAX = 25.0
HOT_HEAT = 1.10
THRESHOLD_HOT = 60000.0
THRESHOLD_COLD = 130000.0
MAX_PICKS = 10
HORIZON_DAYS = 30


def clip(value, low, high):
    return low if value < low else high if value > high else value


def loglin_slope(values):
    """Least-squares slope of log(max(v, 1)) against the day index."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = range(n)
    ys = [math.log(v if v > 1 else 1) for v in values]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    if denom == 0:
        return 0.0
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom


def median(values):
    return statistics.median(values) if values else 0.0


def projection(level, growth, days):
    """Sum of level * growth**min(t, days) for t = 1..30, in closed form."""
    if growth == 1.0:
        return level * HORIZON_DAYS
    if growth <= 1.000001:
        # Near-flat or shrinking: evaluate the sum directly (stable here).
        return level * sum(growth ** min(t, days) for t in range(1, HORIZON_DAYS + 1))
    if days >= HORIZON_DAYS:
        return level * growth * (growth ** HORIZON_DAYS - 1) / (growth - 1)
    grown = growth * (growth ** days - 1) / (growth - 1)
    flat = (HORIZON_DAYS - days) * (growth ** days)
    return level * (grown + flat)


def score_game(game):
    """Return the ranking key for one eligible game, or None to skip it."""
    daily = game.get("daily_visits")
    if not isinstance(daily, list) or not daily:
        return None
    daily = [d if isinstance(d, (int, float)) and d >= 0 else 0 for d in daily]
    age = game.get("days_since_release")
    age = age if isinstance(age, (int, float)) and age >= 1 else 1
    visits = game.get("visits")
    visits = visits if isinstance(visits, (int, float)) and visits >= 0 else 0
    if visits >= ELIGIBLE_VISITS:
        return None
    if age > MAX_AGE_DAYS:
        return None

    post = daily[max(0, len(daily) - int(age)):]
    if not post:
        return None
    last7 = post[-7:]
    first7 = post[:7]
    med7 = median(last7)
    level = daily[-1]
    if level <= 0 or med7 <= 0:
        return None
    med_first = median(first7)
    if len(post) >= 14 and med_first > 0:
        raw_slope = math.log(med7 / med_first) / 7.0
    else:
        # Short history: damped log-linear slope over the days we have.
        raw_slope = loglin_slope(last7) * (len(post) / 14.0)
    slope = clip(raw_slope, SLOPE_MIN, SLOPE_MAX)
    growth = math.exp(slope)

    favorites = game.get("favorites")
    favorites = favorites if isinstance(favorites, (int, float)) and favorites >= 0 else 0
    fav_share = favorites / visits if visits > 0 else 0.0
    session = game.get("avg_session_min")
    session = session if isinstance(session, (int, float)) and session >= 0 else 0.0
    quality = 0.5 * clip((fav_share - 0.03) / 0.05, 0.0, 1.0)
    quality += 0.5 * clip((session - 10.0) / 8.0, 0.0, 1.0)
    grow_days = D_MIN + (D_MAX - D_MIN) * quality

    spike = max(daily) / med7
    if spike > MAX_SPIKE:
        return None

    proj = projection(level, growth, grow_days)
    return proj, visits, med7, daily


def rank_snapshot(snapshot):
    """Return the ranked list of game ids for one snapshot dict."""
    games = snapshot.get("games")
    if not isinstance(games, list):
        return []
    # Week heat: platform-wide drift of all games' daily visits.
    first_week = 0.0
    last_week = 0.0
    for game in games:
        daily = game.get("daily_visits") if isinstance(game, dict) else None
        if isinstance(daily, list) and daily:
            nums = [d if isinstance(d, (int, float)) and d >= 0 else 0 for d in daily]
            first_week += sum(nums[:7])
            last_week += sum(nums[-7:])
    heat = last_week / first_week if first_week > 0 else 1.0
    threshold = THRESHOLD_HOT if heat >= HOT_HEAT else THRESHOLD_COLD

    scored = []
    for game in games:
        if not isinstance(game, dict):
            continue
        game_id = game.get("id")
        if not isinstance(game_id, str) or not game_id:
            continue
        result = score_game(game)
        if result is None:
            continue
        proj, visits, med7, daily = result
        if proj < threshold:
            continue
        if visits + proj < BREAKOUT_VISITS:
            continue
        last3 = daily[-3:]
        momentum = (sum(last3) / len(last3)) / med7 if last3 and med7 > 0 else 0.0
        scored.append((-proj * momentum, game_id))
    scored.sort()
    # Defensive: never emit an id twice, even if the snapshot repeats one
    # (a repeated pick fails the whole test whatever the other picks are).
    ranked = []
    seen = set()
    for _, game_id in scored:
        if game_id in seen:
            continue
        seen.add(game_id)
        ranked.append(game_id)
        if len(ranked) >= MAX_PICKS:
            break
    return ranked


def read_snapshot(path):
    with open(path, "r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def find_grader_input():
    """Return the mounted case input path, or None.

    The grader mounts the case at /input (docker) and also names it in
    MAKEFUN_INPUT_DIR (that env var on the process driver, /input in a
    container); either one locates the case.
    """
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR") or "/input"
    try:
        names = sorted(n for n in os.listdir(input_dir) if n.endswith(".in"))
    except OSError:
        return None
    return os.path.join(input_dir, names[0]) if names else None


def grader_output_dir():
    """The directory the answer file goes in (MAKEFUN_OUTPUT_DIR, else /output)."""
    return os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"


def main(argv):
    input_path = None
    output_path = None
    if len(argv) > 1:
        input_path = argv[1]
    if len(argv) > 2:
        output_path = argv[2]
    if input_path is None:
        input_path = find_grader_input()
        if input_path is not None and output_path is None:
            stem = os.path.basename(input_path)[:-3]
            output_path = os.path.join(grader_output_dir(), stem + ".out")

    try:
        if input_path is not None:
            snapshot = read_snapshot(input_path)
        else:
            snapshot = json.load(sys.stdin)
    except Exception:
        snapshot = {}
    if not isinstance(snapshot, dict):
        snapshot = {}
    try:
        ranked = rank_snapshot(snapshot)
    except Exception:
        ranked = []
    answer = json.dumps({"ranked": ranked}) + "\n"
    if output_path is not None:
        parent = os.path.dirname(output_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(answer)
    else:
        sys.stdout.write(answer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
