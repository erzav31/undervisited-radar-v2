# 12-for-12 on Practice: 10-Pick Roblox Breakout Ranker

Entry for [Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/c/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4) (make.fun, $500, 15 paid places).

- Competition (live): https://make.fun/c/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4
- Bounty page (live): https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4
- Rounds board (live): https://make.fun/api/competitions/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rounds

`main.py` (Python 3.13, stdlib only, offline, deterministic) reads one JSON
snapshot of Roblox game records from `/input/<id>.in` and writes a ranked
shortlist of at most 10 game ids to `/output/<id>.out` — the games under
25,000 visits it expects to pass 100,000 visits within the next 30 days,
likeliest first. It also accepts `main.py <input> <output>` or stdin/stdout.

## Formula (fitted on the kit's 12 public practice snapshots)

For each eligible game (visits < 25,000):

- **level** = the most recent day's visits. The forecast starts from where
  the game is today, not a week-old median; the median of the last 7
  post-release days is the robust reference for the spike gate and momentum.
- **slope** = log-linear daily growth, estimated robustly as
  `ln(median(last 7) / median(first 7)) / 7`. Games with fewer than 14
  post-release days use the log-linear slope over their available days,
  scaled by `n/14` (short histories are mostly noise). Clamped to
  `[-0.05, ln(1.15)]`, so the daily multiplier stays in `[0.95, 1.15]`.
- **staying power** `q` = `0.5·clip((fav_share − 0.03)/0.05)` +
  `0.5·clip((session − 10)/8)`, from favorites share and average session
  length. Growth lasts `D = 5 + 20q` days (5–25), then the game goes flat.
- **proj** = `Σ level·g^min(t, D)` for `t = 1..30` (grow, then flat) — the
  visits the game is expected to add in the next 30 days.
- **Week heat** = platform-wide drift: total daily visits of all games,
  last 7 days over first 7 days. Pick when `proj ≥ 60,000` in a hot week
  (`heat ≥ 1.10`) or `proj ≥ 130,000` in a cold week. Cold weeks are where
  nothing broke out, so the high bar usually leaves the answer empty —
  which is the correct answer there.
- **Gates:** age ≤ 90 days, spike = `max(daily) / median(last 7)` ≤ 10
  (one-day wonders fade), plus the physical bar `visits + proj ≥ 100,000`.
- **Ranking:** `proj × momentum`, momentum = `mean(last 3 days) /
  median(last 7 days)`, so games still accelerating in the last 3 days
  come first.

## Calibration (official kit checker, bar 0.4 per practice case)

| case | score | case | score |
|------|-------|------|-------|
| ex1  | 1.0000 (bar 1) | p07 | 0.5716 |
| p01  | 0.6131 | p08 | 0.9337 |
| p02  | 0.6131 | p09 | 0.6473 |
| p03  | 0.4693 | p10 | 1.0000 (empty) |
| p04  | 0.6548 | p11 | 1.0000 (empty) |
| p05  | 0.6367 | p12 | 1.0000 (empty) |
| p06  | 0.4483 | | |

13/13 pass; practice total 8.5879/12. (Scores above are the official kit
checker, `node examples/reference/checker/pack/main.ts`, run on this exact
code.)

## Official checker

Run from the unpacked kit, 2026-12-06:

```
for c in ex1 p01 p02 p03 p04 p05 p06 p07 p08 p09 p10 p11 p12; do
  python3 main.py kit/examples/input/$c.in /tmp/out/$c.out
  node examples/reference/checker/pack/main.ts \
    examples/input/$c.in examples/reference/$c.out /tmp/out/$c.out
done
```

Result: **13/13 pass** (ex1 1.0000, p01 0.6131, p02 0.6131, p03 0.4693,
p04 0.6548, p05 0.6367, p06 0.4483, p07 0.5716, p08 0.9337, p09 0.6473,
p10–p12 1.0000 each on empty lists). Each case runs in ~50–100 ms locally,
far inside the 2 s cap. Two runs of the same case write byte-identical
output (verified on p01 and p08). Edge cases verified: empty games list,
visits exactly 25,000 (excluded), missing fields, corrupt JSON (all answer
`{"ranked": []}` without crashing), stdin mode, and grader mode
(`/input/<id>.in` → `/output/<id>.out`, no args).

`makefun grade-local --driver process` (Python 3.13.18 on PATH) on the
submitted commit: **score 100/100, tests_passed 13/13, checks 100/100**,
compressed size 4167.551 bytes. (Docker driver unavailable in this VM, so
the process driver run is the advisory one.)

Note: the first grade-local run scored 0/13 — the process driver hands the
case over as `MAKEFUN_INPUT_DIR` / `MAKEFUN_OUTPUT_DIR` env vars, not as
literal `/input` / `/output`, and stdin is closed there, so the program
answered empty lists to stdout and wrote no output file. Fixed in commit
`baf20d9` (read the env vars, falling back to `/input` / `/output`); the
re-run then scored 100/100 with byte-identical picks.

## Run it

```sh
python3 main.py <snapshot.in> <answer.out>
# grader mode (no args): reads /input/<id>.in, writes /output/<id>.out
python3 main.py
# or: cat snapshot.in | python3 main.py
```
