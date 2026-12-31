# 07. Live Prediction Fix Plan

How each problem found in the December 2026 review of the live predictions will be fixed, in what order, and how
each fix will be proven.

- **Written:** 2026-12-16, against `main` at `bc51e94`.
- **Status:** done. PRs #17 to #27 (PRs A to J below) were merged into `main` on 2026-12-18 (`2586131`). Their
  branches were deleted after the merge; the names below are kept for the record.
  - Item 1: PR #17 (branch `fix/live-stoppage-clock`), steps 1, 2, 3, 5 and 6. Step 4 in PR F, confirmed on a live
    ESPN halftime on 2026-12-18 (see item 1, "As implemented").
  - Items 2, 9 and 10: PR #18 (branch `fix/live-feed-sources`), stacked on item 1. Item 9's "never go backwards"
    guard is also the guard of item 1, step 4.
  - PR B, items 6, 7 and 8: PR #19 (branch `fix/live-feed-history`), stacked on PR #18.
  - PR C, items 5, 11 and 4a: PR #20 (branch `fix/live-holdouts-ledger`), stacked on PR #19. Item 11's fix 2
    (where the ledger runs): the owner chose the hosted service with an external Postgres (2026-12-18); the code
    for it is on branch `fix/ledger-postgres` (see item 11).
  - PR D, item 3 and the stoppage table of item 12: PR #21 (branch `fix/live-inplay-refit`), stacked on PR #20.
    Items 4b and 4c were measured and not built: they gain nothing after the refit (see item 4).
  - PR E, the rest of item 12: PR #22 (branch `fix/live-lower-priority`), stacked on PR #21. The owner then chose
    to drop the coach lab's postures: PR H.
  - PR F, item 1 step 4 and item 13: PR #23 (branch `fix/live-game-state-recent`), stacked on PR #22. Item 13 was
    measured and not built: its test failed one of the criteria set before it ran. The owner chose not to ship it
    anyway (2026-12-18).
  - Item 14 (scoring rose in 2026/27 and the priors lag behind): measured in PR F and not built; its test failed
    the first criterion set before it ran. The owner chose to leave it: the ratings catch up as the season goes
    (2026-12-18).
  - Item 15 (the live scorecard is below the league average at 75'–90'): investigated on 2026-12-30. No model change
    is recommended, and none was made.
  - PR G, item 6 fix 8 (live matches refreshed from league scoreboards between summaries): PR #24 (branch
    `fix/live-scoreboard-poll`), stacked on PR #23.
  - PR H, the coach lab's postures dropped (item 12): PR #25 (branch `fix/live-drop-postures`), stacked on PR #24.
  - PR I, the ledger on a hosted Postgres (item 11, fix 2): PR #26 (branch `fix/ledger-postgres`), stacked on PR #25.
  - PR J, the hosted ledger's database retried and the instance kept awake (item 11, fix 2): PR #27 (branch
    `fix/ledger-keep-awake`), stacked on PR #26.
  - Still open: football-data.org's extra-time, shoot-out and suspended statuses (item 10) have not been checked
    against a real payload, because there is no token here. The hosted service has none either: its
    `/api/v1/live-feed/status` lists football-data.org and API-Football as not configured (2026-12-18). So it runs
    on ESPN alone, and neither item 2's order nor these statuses come into play there until a token is added.
- **Evidence:** every problem below was reproduced on the code and on the cached StatsBomb data before this plan was
  written. The numbers quoted come from those checks. The full test suite (225 tests) passes today and catches none of
  them.
- **Second review (2026-12-16, same commit):** items 1–7 were re-checked against the code, and every number was
  re-run; all of them still hold. Three statements were corrected:
  - ESPN does not block this machine. Only `site.api.espn.com` refuses; `site.web.api.espn.com` answers.
  - The stoppage table's "chance there is more" column was mislabelled.
  - The API-Football clock was described too vaguely.
  
  Items 8–11 are new problems found in that review. The old item 8 (lower priority) is now item 12.

---

## Summary

| # | Problem | Effect on users | Effort | PR |
|---|---|---|---|---|
| 1 | The app shows 100% while stoppage time is still being played | A result is shown as certain before the final whistle | Small | A |
| 2 | football-data.org is preferred over ESPN and has no red cards or shots | A team down to ten men is priced as eleven | Small | A |
| 3 | Late goals by the leading team are underestimated | Scorelines and total goals are off late in matches | Medium | D |
| 4 | The reported accuracy uses data the live feeds don't have | The headline accuracy is better than what users get | Medium | C, D |
| 5 | The tests don't match how the app is used | Bugs like 1 go unnoticed | Medium | C |
| 6 | ESPN matches are refreshed one at a time | Updates lag on busy match days | Small | B |
| 7 | The probability chart redraws its last point | The chart moves after the fact (by 0.5 points typically, 3 at most) | Small | B |
| 8 | Score-only matches draw every past minute at 0-0 | The chart for football-data.org and API-Football matches is wrong, and its last point jumps by the whole effect of a goal (46 points in the check) | Small | B |
| 9 | The 60-second sync overwrites newer or more detailed poll data | Red cards and goals briefly disappear, and false "VAR overturn" notices appear and stay | Small | A |
| 10 | football-data.org extra time, shoot-outs and suspensions are dropped | The match freezes at its last poll (often 100%) until it is finished | Small | A |
| 11 | The prospective ledger barely samples live matches and is off on the hosted service | The "only leak-proof measure" (items 1 and 5) collects almost nothing | Small | C |
| 12 | Lower-priority items (no EDA, values set by hand, 13 shoot-outs, prior changing mid-match) | Small or unmeasured | Varies | E |

### Order of work

```mermaid
flowchart LR
    A["PR A\nBugs 1 + 2 + 9 + 10\n(+ halftime clock check,\nledger logs 90'+)"] --> B["PR B\nItems 6 + 7 + 8\n(parallel refresh,\nper-match history)"]
    B --> C["PR C\nItems 5 + 11 + 4a\n(new holdouts, ledger,\nreport only)"]
    C --> D["PR D\nItems 3 + 4b/4c\n(refit the in-play model)"]
    D --> E["PR E\nItem 12\n(lower priority)"]
```

- **PR A comes first** because its bugs are small, visible to users today, and need no refit. Items 9 and 10 belong
  there because they touch the same clock and fixture code, and share item 1's "the minute never goes backwards"
  guard.
- **PR B** puts items 7 and 8 together, because both are fixed by a per-match history carried from one poll to the
  next. It is independent of C and D and could run in parallel with them.
- **PR C comes before PR D** so that the refit is judged on a test that matches real use, not on the reused holdout.
  PR C includes item 11 because the ledger needs time to collect data before it can judge the refit, so it should
  start as early as possible.

---

## Rules for every PR

These come from earlier leakage and calibration work in this repo. Breaking any of them has cost time before.

1. **Write the failing test first.** Each bug gets a regression test that fails on `main` and passes with the fix.
2. **Stay leak-free.** The model may only use what is known at the minute being predicted. That covers clock length,
   stoppage, live stats and penalty takers. `tests/test_leakage_canaries.py` must stay green, and predictions that
   should not change must stay bit-identical.
3. **Keep tuning and test periods apart.** Settings are chosen only inside the tuning windows: clubs 2010-07 to
   2015-07, internationals 2016-07 to 2023-01. The fresh-test windows are for reporting only.
4. **Compare paired, with clustered standard errors.** Model versions are compared on the same matches. Standard
   errors are clustered by match, because each match contributes several correlated snapshots.
5. **The fit and the app compute the same thing.** Any change to `inplay_model.py` or to the clock rules is also made
   in the offline TypeScript engine (`frontend/src/lib/offline/engine.ts`). Then run
   `scripts/sync_offline_engine.py` and `npx vitest run`, which includes the parity tests. If a schema changes, run
   `npm run gen:types`.
6. **Refits regenerate everything they feed.** That means `calibrated_params.json`, the offline parameter copy and
   fixtures, and the README tables. With the StatsBomb and results caches in place the full fit takes about 35
   minutes (measured 2026-12-17); run it with `python -u`.

---

## 1. 100% shown during stoppage time

### What happens

With the home team leading 1-0, the served path (`managed_from_external` then `EvaluatedSnapshot`) shows:

| ESPN clock | Home win shown |
|---|---|
| 90' | 95.6% |
| 90'+3' | 98.9% |
| 90'+4' | **100%** |
| 90'+6' | **100%** |

The football-data.org path does the same thing. Its estimated clock stops at 94.01', so from about 111 minutes after
kick-off it shows 100% until the feed marks the match as finished.

### Root cause

- **`app/services/live_feed/espn.py:120` (`_parse_clock_minute`).** For "90'+N'" it returns minute 90+N and expected
  stoppage max(4, N). The N shown is stoppage already played, not the stoppage announced. So as soon as N reaches the
  expected value, the model's match end equals the current minute.
- **`app/services/live_feed_ingestor.py:409` (`ManagedMatch.clock_at`).** For a feed match at its current minute, it
  returns the feed's (length, stoppage) unchanged. Replays use a safer rule (`floor(t - total) + 1`, so at least one
  more minute), but feed matches skip it.
- **`app/engine/inplay_model.py:151` (`remaining_share`).** It returns 0 once the minute reaches length + stoppage, so
  no goals can come and the current score becomes certain.
- **`app/services/live_feed/football_data.py:62` (`estimate_minute`).** The estimated clock is capped at
  90 + 4.01 and the stoppage defaults to 4, so the cap lands exactly on the match end.
- **`app/services/live_feed/api_football.py:75`.** This path has a different clock bug.
  - It uses `elapsed` as the minute and `extra` as the stoppage, and never adds `extra` to the minute.
  - If `elapsed` stops at 45 and 90 during stoppage (the reason the API has `extra`), the model's clock stands still
    at 90' through the whole stoppage. If `extra` is also the stoppage played so far, the expected end moves later as
    stoppage is played. So this path never reaches 100%, but its stoppage-time probabilities barely move.
  - During first-half stoppage, the first half's `extra` is also used as the second half's stoppage.
  - The API's documentation refuses automated access (HTTP 403), so the meaning of `extra` is unconfirmed. Capture
    one live payload in stoppage time before fixing this. The fix belongs in the adapter, matching the ESPN path:
    - at the end of the second half or of extra time (`elapsed` 90 or 120), minute = `elapsed + extra`, and `extra`
      is the stoppage already played;
    - in first-half stoppage, minute 45 and the default second-half stoppage.
    
    Then the central fix below applies to it as well.

### Fix

**Step 1: one clock rule for every live match.**
Add a single function, for example `live_clock(minute, total_minutes, feed_added, status)`, in
`app/engine/match_timeline.py` next to `effective_minute`. `ManagedMatch.clock_at` calls it for feed matches and for
replays alike, so the two rules can no longer drift apart. The invariant: **while a match is live, its end is always
after the current minute.**
- Only a finished status (ESPN `post`, football-data.org `FINISHED`/`AWARDED`, API-Football `FT`/`AET`/`PEN`) ends a
  match. These already go through `final_whistle`.
- The same rule applies to extra time (120'+N) and, for safety, to first-half stoppage. First-half stoppage is
  currently pinned to 45', so it can't trigger this bug.

**Step 2: take the remaining stoppage from data instead of "+1 minute".**
The fit already measures second-half stoppage on every training match, but only ships the mean. On the 1,730
`train_full` matches:

| Stoppage already played | Matches whose stoppage lasted longer than this | Expected stoppage still to come, if the match is still being played |
|---|---|---|
| 0' | 99.9% | 4.02' |
| 2' | 95.9% | 2.13' |
| 3' | 82.5% | 1.38' |
| 4' | 49.3% | 1.08' |
| 5' | 20.2% | 1.17' |
| 6' | 8.3% | 1.37' |

- The middle column is a share of all matches, not a probability for a live match. A match that is still being
  played at 90'+4' has, by definition, not ended yet. What the model needs is the last column. (The table was
  re-run on 2026-12-16 with the same result: mean 4.01', 99th percentile 9.74', maximum 13.8'.)
- The fit will ship this table (stoppage still to come, given what has been played) in `calibrated_params.json`.
  `live_clock` sets the stoppage to the stoppage already played plus the expected remainder.
- This replaces the hand-set "+1" in `clock_at`, in line with the v3.9 rule that every setting is fitted.
- A later refinement could average the remaining-goal share over the whole stoppage distribution instead of using its
  expected value.
- **Caveat on the data's age:** these matches are mostly from 2015/16 to 2022, when the mean was 4.0'. Stoppage has
  been longer since 2022/23. Item 12 refits the table on recent matches (done in PR D: mean 6.1'). Until then, the
  table is still far better than ending the match early. Recent ESPN matches point the same way. The 27 Champions League and Europa League
  matches of 9–10 December 2026 ended between 90'+2' and 90'+13', with a mean of 90'+4.5'. The shown minute is
  rounded down, so the true mean is about half a minute longer.

**Step 3: the football-data.org estimated clock.**
Let the estimate keep running past 94.01' until the feed reports the match finished. Step 1 keeps the probabilities
below 100% meanwhile. Optionally cap the estimate at 90 + the 99th-percentile stoppage (9.7') so a stale feed doesn't
push the clock indefinitely. The headline already says "minute estimated from kick-off time". The statuses this
path does not handle at all (extra time, shoot-outs, suspensions, the break before extra time) are item 10.

**Step 4: halftime and other clocks with no number (needs checking first).**
- `_parse_clock_minute("HT", "in")` returns minute **0.0**.
- `_upsert_external_fixture` (`live_feed_ingestor.py:1464`) replaces the match without checking that the minute did
  not go backwards.
- So if ESPN ever sends a clock with no number while the match is live, the model re-prices the match as if at
  kick-off with the current score. With a 1-0 lead, the home win shown drops from 71.3% at 45'+2' to 64.1% at "HT".
- **This is not confirmed.** No live halftime payload has been seen yet. ESPN does not block this machine: only
  `site.api.espn.com` answers 403, and `espn_get` falls back to `site.web.api.espn.com`, which answers (checked
  2026-12-16). So capture a payload locally during any live match's halftime. ESPN's finished matches show where the
  `status` fields can help and where they can't:
  - `status.clock` stops at 5400 s (90:00) while the shown clock reads 90'+7'. So it can stand in for the minute only
    when the clock shows no number; it cannot replace the stoppage shown in "90'+N'".
  - A summary of a finished match has only `status.type`: no clock and no period.

  Then:
  - parse ESPN's `status.clock` (seconds) and `status.type.name` (`STATUS_HALFTIME` means 45') when the clock shows
    no number;
  - never let a live match's minute decrease between polls. The same guard fixes the rollbacks in item 9.

**Step 5: let the prospective ledger see stoppage time.**
`build_inplay_row` (`app/services/prospective_ledger.py:272`) drops every prediction at 90' or later, so the only
leak-proof measure never sees the minutes where this bug happens. Log those minutes in a "90+" bucket. The target is
unchanged: the 90-minute result, which includes stoppage. With today's 30-minute sweep, only about one match in six
would ever be sampled during stoppage, so this step needs item 11 to be useful.

**Step 6: mirror the change in the offline engine.**
`frontend/src/lib/offline/engine.ts:45` copies `clock_at`, and `:139` copies `remaining_share`. Apply the same rule
there, add the new parameter to the offline parameter copy, and regenerate the parity fixtures.

### As implemented (branch `fix/live-stoppage-clock`)

- **The rule** is `match_timeline.expected_stoppage(minute, regulation_minutes, at_least)`:
  - before the period's end, the calibrated mean (4');
  - once stoppage is under way, the stoppage played plus the fitted time still to come (linear between whole
    minutes), rounded, never ending at or before the current minute;
  - never less than `at_least`.
  `ManagedMatch.clock_at` uses it for feed matches (the feed's figure is `at_least`; a finished status keeps the
  feed's own figures) and for replays, until their real final whistle.
- **The fitted table** is `stoppage_2h_remaining` in `calibrated_params.json` (schema 3.5.0), from
  `fit_stoppage_remaining` in the fit script. The raw means rise again after 4' played (1.08' at 4', 1.37' at 6',
  2.07' at 8', on ever fewer matches: 853, 144, 31), which would make the leader's win fall late in stoppage. The
  fit therefore makes them non-increasing by weighted isotonic regression: 4.02, 3.07, 2.13, 1.38, then 1.18' from
  4' played on. The table was written into today's parameters from the same 1,730 matches, without a full refit;
  every other parameter is unchanged.
- **football-data.org's estimated clock** now runs to 90 + 9.74' (the 99th percentile) instead of 94.01'.
- **Refitted on recent matches in PR D (item 12).** The mean and the table now come from 7,786 finished ESPN matches
  of 2024/25 (final clocks): mean 6.1', and 6.10, 5.14, 4.18, 3.33, 2.70, 2.30, then 2.16' still to come after 0
  to 6' played. The estimated football-data.org clock now runs to 90 + 14.5'.
- **The ledger** logs the second half's stoppage as bucket 6, labelled "90+".
- **What changed outside live stoppage:** nothing. Parity fixtures and leakage canaries are unchanged except a
  replay scrubbed into stoppage, where the table replaces "+1 minute" (e.g. 90'+5.5' expects 7' of stoppage, not 6').
- **Known limit:** stoppage is a whole number of minutes, so on a clock that runs in fractions (football-data.org's
  estimate, a scrubbed replay) the expected end moves a minute at a time. Late in stoppage the leader's win ripples
  by about ±0.4 pp around its plateau (a 1-0 lead: 98.5% to 99.3%) instead of rising smoothly to a false 100%.
  Whole-minute clocks (ESPN, API-Football) are monotone. Removing the ripple needs fractional stoppage in the API
  schemas.
- **Step 4 (PR F, branch `fix/live-game-state-recent`).**
  - The guard came with item 9 (PR #18): a tracked match whose clock reads "HT" as 0' keeps its last minute.
  - That left a match first seen during the break, such as after a backend cold start, priced at 0' with the
    current score until the second half began. A 1-0 lead read 68.7% instead of 72.7%.
  - `espn._parse_clock_minute` now reads a live clock that shows no number from the status: `STATUS_HALFTIME` is
    45', otherwise `status.clock` in seconds (it counts regular time only), and 0' only when neither is there.
  - A number on the clock still wins. The scoreboard path's default clock was "0'", which has a digit and so
    bypassed this; it is now empty.
  - Tests are in `test_live_clock.py`.
  - **Confirmed on a live halftime (2026-12-18).** A read-only capture polled a Saudi Pro League match (ESPN event
    401900849) every 30 s through the break, 13:50 to 14:07 UTC:
    - ESPN never sent "HT". The scoreboard said `STATUS_HALFTIME` with `displayClock` "45'+4'" and `status.clock`
      2700 throughout. The summary's header still said `STATUS_FIRST_HALF`, with the same clock and no
      `status.clock`.
    - The app's own parsers, run on the saved payloads, read 45' through the break from both the summary and the
      scoreboard, then 46' when the second half began. The minute never went back.
    - So no code change was needed. The status fallback stays for a live clock with no number.

### Tests

- **ESPN:** parametrised over "90'", "90'+3'", "90'+4'", "90'+9'", "45'+2'" and "120'+2'" (extra time), with state
  `in`. Through `EvaluatedSnapshot`, every outcome that can still happen has 0 < p < 1, and the leader's win
  probability never falls as stoppage goes on. With state `post`, the result is decided.
- **football-data.org:** kick-off plus 100, 111, 120 and 130 minutes with status `IN_PLAY` is never 100%. `FINISHED`
  is decided.
- **API-Football:** `elapsed` 90 with `extra` 5, live, is not 100%.
- **Invariant test:** a grid of minutes (0–130) × scores × statuses through the served path. Phi > 0 whenever the
  status is live.
- **Clock regression (Step 4):** a poll with clock "HT" after one at 44' keeps the minute at 45' or more.
- **TypeScript:** a parity fixture case at 90'+4' and 90'+6'.

### Done when

- No live match shows 0% or 100% for an outcome that can still happen.
- Replays and finished matches give bit-identical results, and the leakage canaries pass. (Exception by design: a
  replay scrubbed into stoppage before its final whistle uses the fitted table instead of "+1 minute".)
- The ledger reports a "90+" bucket.

---

## 2. football-data.org preferred over ESPN

### What happens

When `FOOTBALL_DATA_API_TOKEN` is set:
- football-data.org lists the Premier League, La Liga, Serie A, Bundesliga, Ligue 1 and Champions League first.
- ESPN is never asked about those competitions. A sync that names competitions loses ESPN for every competition
  football-data.org carries, which also takes in the Championship, Eredivisie, Primeira Liga, Brasileirão,
  Libertadores, World Cup and Euros.
- The free tier has scores and status only. Red cards are always 0, there are no shot statistics, and the clock is
  estimated.

The token is empty in `.env.example`. The Render service does not set it either: on 2026-12-18 its
`/api/v1/live-feed/status` listed football-data.org as not configured.

### Root cause

- **`app/services/live_feed/feed.py:28` (`LiveFeed`).** The default order is football-data.org, then API-Football,
  then ESPN.
- **`feed.py:79`.** `covered |= caps.competitions` marks every competition a provider *could* list as done once its
  call succeeds, not the competitions it actually listed.
- **`feed.py:65`.** football-data.org has `default_competitions = None`, so `pool is None` makes it list *everything
  it carries*, ignoring `covered`. Simply moving ESPN first would therefore create duplicates.
- **Duplicates are matched by exact lower-case names** (`(home, away)`). Providers spell clubs differently
  ("Manchester United FC" vs "Manchester United"), so cross-provider duplicates slip through.
- **`_espn_scoreboard_fixtures` raises only if every league fails.** If some leagues fail, they are still treated as
  covered.

### Fix

1. **Order providers by detail:** ESPN (full detail), then football-data.org, then API-Football (both score and clock
   only).
2. **Track what actually succeeded.**
   - `_espn_scoreboard_fixtures` returns the leagues that answered HTTP 200 alongside the fixtures.
   - `LiveFeed.sync` adds only those leagues to `covered`, so a league ESPN failed on falls through to the next
     provider.
3. **Respect `covered` when a provider has no default list:**
   `wanted = [s for s in caps.competitions if s not in covered]` instead of `None`.
4. **Find duplicates by team identity, not spelling.** Resolve both teams with the same name resolution the
   pre-match prior uses (`prematch_prior`'s `TeamRef` and the learned `club_name_aliases.json`), plus the kick-off
   date ±1 day. Only if a name can't be resolved, fall back to the lower-cased name.
5. **Switch a match to ESPN when ESPN comes back.**
   - On each sync, if ESPN returns a fixture already tracked from a score-only provider, switch that match to ESPN.
   - Keep `match_id` stable so WebSocket subscribers and the ribbon carry over.
   - Then the next poll picks up the red cards and stats.
6. **Score-only matches stay clearly labelled.** The "score & clock only" headline already exists. Add a note in the
   match screen that red cards are not tracked for this source.


### As implemented (branch `fix/live-feed-sources`)

- **Order:** ESPN, then football-data.org, then API-Football (`LiveFeed`).
- **What answered:** `list_fixtures` returns a `FixtureListing`: the fixtures, and the competitions the provider
  answered for (ESPN: the scoreboards that answered HTTP 200). Only those are marked covered. A provider with no
  default list is asked for the competitions it carries that nobody answered for.
- **Duplicates:**
  - Each fixture carries its feed's second spelling of each team and its kick-off time.
  - `PreMatchPrior.team_keys` gives every spelling's club id (from a ratings index already loaded, so it never
    downloads) and its normalised name.
  - Two fixtures are one match when their team keys meet and their kick-offs are at most a day apart. On the real
    index, every full name and most short names in the five big leagues resolve to one id ("Manchester United FC",
    "Man United", "Man Utd").
- **Switch to ESPN:** when the sync brings an ESPN fixture of a match followed from a score-only feed, the match
  switches to ESPN and keeps its id (an alias from ESPN's id to it). A less detailed feed takes a match back only
  while it is live and ESPN has stopped updating it.
- **Label:** the score-only headline now says "score & clock only, no red cards".

### Tests

Using fake providers in `tests/test_live_feed_providers.py`:
- ESPN succeeds: football-data.org is not asked for those leagues, and no fixture is duplicated.
- ESPN refuses (403): football-data.org covers the leagues.
- ESPN fails for one league only: only that league falls through.
- The same match under two spellings: listed once, from ESPN.
- A match first seen from football-data.org, then from ESPN: same `match_id`, provider now `espn`, and a red card in
  the ESPN payload reaches the model.

### Done when

With the token set and ESPN reachable, every live Big-5 and Champions League match comes from ESPN, including its red
cards.

---

## 3. Late goals by the leading team underestimated

### What happens

Goals per team from a checkpoint to the end of the match, shipped model:

| From | Team is | Predicted | Actual |
|---|---|---|---|
| 75' (training) | Leading | 0.258 | 0.356 ± 0.017 |
| 75' (training) | Level | 0.306 | 0.271 ± 0.017 |
| 75' (training) | Trailing | 0.260 | 0.268 ± 0.015 |
| 60' (training) | Leading | 0.473 | 0.594 ± 0.024 |
| 75' (holdout) | Leading | 0.232 | 0.357 |

The shipped late-lead effect (`lead1_counter_late = -0.908`) cuts a team's scoring rate to 40% once it leads by one
late in the match. The data says leaders score at about their normal rate.

### Root cause

- **The fit only scores win/draw/loss.** `_obj_joint` (`scripts/fit_and_backtest.py:2692`) minimises `_vec_dc_ll`
  (`:2609`), which scores only the probability of the actual outcome class.
- A leader's extra goal rarely changes the outcome (2-0 is still a win), so that objective barely constrains the
  leader's scoring rate. The estimate is then free to absorb other misfit.
- **Training snapshots stop at 85'** (`:2597`), so the minutes where game state matters most are thinly covered.

**A naive fix doesn't help.** Refitting only the 6 game-state settings on goals improved exact-score log-loss on the
holdout (2.129 → 2.106) but made win/draw/loss worse (0.848 → 0.853).

### Fix

1. **Fit on the whole final score.**
   - Replace `_vec_dc_ll` with the log-likelihood of the actual final score, −log P(final_h, final_a | state), taken
     from `inplay_model.score_matrices`. That is the same matrix the app serves, so the fit and the app stay the same.
   - The final score contains the win/draw/loss outcome and the goal counts, so both are fitted at once.
   - Keep the 5-fold cross-validation grouped by match.
2. **Refit the temperature scaling.** Fit it on the same final-score likelihood, then check the win/draw/loss
   calibration (ECE, reliability bins). If win/draw/loss calibration worsens beyond noise, keep a separate
   win/draw/loss temperature step after the scoreline fit and report both.
3. **Add late training snapshots** at 80', 88' and 90'+1 to 90'+5. At stoppage snapshots, use the known-at-the-time
   clock from item 1, never the stoppage actually played (that would leak the outcome).
4. **Revisit the game-state settings only if needed.** If the late-lead effect still lands on a bound or keeps a
   large standard error after steps 1–3, test a simpler form: one leading and one trailing effect per time band (0–65'
   and 65'–end), keeping the effect for a two-goal lead. Choose by cross-validation on the training matches only.
5. **New diagnostics in the fit output and `calibrated_params.json`:**
   - late-goal calibration (predicted vs actual by game state at 60', 75' and 85'), on the cross-validation folds and
     each holdout;
   - exact-score log-loss;
   - over/under 2.5 goals log-loss.

### Tests

- A unit test that the fit objective uses the served `score_matrices`, so the fit and the app can't drift apart.
- The existing parity and leakage tests after the refit.

### Done when

Judged mainly on the cross-validation folds and the new club holdout from item 5, since the old holdout has been
reused:
- win/draw/loss log-loss is no worse than shipped by more than one clustered standard error;
- exact-score and over/under log-loss are better;
- predicted late goals for each game state are within about one standard error of the actual.

### As implemented (branch `fix/live-inplay-refit`)

- **Step 1, the objective.** `final_score_log_lik` in the fit script is −log P(final score | state). It is computed
  in closed form from the same Poisson and Dixon-Coles terms as `inplay_model.score_matrices`; a test checks it equals
  the served matrix cell (to 1e-12).
  - Fitted with it: the 6 game-state effects, `kappa`, the 5 momentum weights and the possession coefficient.
  - 5-fold cross-validation grouped by match; the served settings are the fold means. The 0' checkpoint is left out
    of this step (nothing has happened yet) and used only for the temperatures.
- **Step 2, temperatures.** Fitted on the same likelihood: 0.967 at 15', 0.967 at 45', 0.992 at 75' (shipped 0.92,
  0.93, 0.96).
  - The served scaling treats |T − 1| < 1e-4 as 1, which is flat for an optimiser. The fit therefore scales in log
    space (`log_scaled`); a test checks it matches the served scaling.
  - The win/draw/loss calibration did not get worse (holdout ECE 0.037 → 0.035), so there is no separate
    win/draw/loss step.
- **Step 3, late checkpoints.** 0' to 75' every 15', then 80', 85', 88', and 90'+1 to 90'+5 for the matches still
  being played: 21,564 checkpoints from 1,730 matches.
  - Each checkpoint uses the stoppage known at that minute in the training matches' own era (StatsBomb 2015/16–2022,
    mean 4.0': `expected_stoppage(..., era=...)`). The app serves the 2024/25 table (item 12).
  - Training timelines are now built from the two halves only, on the 90-minute clock. In extra-time matches the
    parser used to fold second-half stoppage into 90'.
- **Step 4 was not needed.** No game-state effect is at a bound and their fold standard deviations are 0.015–0.035.
  All six are now close to 0 (−0.06 to +0.08). The late one-goal lead went from −0.908 to +0.084: leaders score at
  about their normal rate, as the data said.
- **Step 5, diagnostics.** `calibrated_params.json` has a new `inplay_fit` block: out-of-fold and holdout scores
  (win/draw/loss, exact score, over/under 2.5) for 0'–75', 80'–90' and the stoppage checkpoints, and the late-goal
  table. The holdout report adds the same scores and late goals for the club holdout and the ESPN feed replay.

**Results.** Log-loss differences, new minus old (clustered by match; negative is better):

| Test | Matches | Win/draw/loss | Exact score | Over/under 2.5 |
|---|---|---|---|---|
| Cross-validation, out of fold, 0'–75' | 1,730 | −0.0007 ± 0.0008 | −0.040 ± 0.005 | −0.015 ± 0.003 |
| Cross-validation, out of fold, 80'–90' | 1,730 | −0.0009 ± 0.0008 | −0.028 ± 0.006 | −0.004 ± 0.002 |
| Cross-validation, out of fold, 90'+1 to +5 | 1,704 | −0.0000 ± 0.0005 | −0.012 ± 0.004 | −0.000 ± 0.001 |
| Club holdout, 0'–75' | 351 | −0.0010 ± 0.0020 | −0.044 ± 0.012 | −0.010 ± 0.006 |
| ESPN feed replay, 0'–75' | 15,256 | −0.0008 ± 0.0003 | −0.028 ± 0.002 | −0.011 ± 0.001 |
| ESPN feed replay, 80'–90' | 15,256 | −0.0096 ± 0.0009 | −0.036 ± 0.003 | −0.006 ± 0.001 |
| ESPN feed replay, 90'+1 to +5 (2025/26) | 7,343 | −0.033 ± 0.003 | −0.061 ± 0.005 | −0.010 ± 0.002 |
| Old holdout (reused), 0'–75' | 138 | +0.0055 ± 0.0029 | −0.023 ± 0.014 | −0.008 ± 0.010 |
| Old holdout (reused), 80'–90' | 138 | −0.026 ± 0.011 | −0.077 ± 0.027 | −0.000 ± 0.009 |
| Old holdout (reused), 90'+1 to +5 | 138 | −0.058 ± 0.023 | −0.091 ± 0.035 | +0.007 ± 0.006 |

- The cross-validation rows compare the two objectives on the same folds, checkpoints and stoppage: the old one
  refitted on each fold. They measure the objective alone.
- The holdout rows compare what ships: the refit with the 2024/25 stoppage table against the shipped settings with
  the old table. Nothing in this table chose a setting.
- Predictions of at least 99% in stoppage that were wrong: 6 of 246 → 0 of 157 on the old holdout, 139 of 12,849 →
  25 of 10,198 on the feed replay.

**Done when, checked:**
- **Win/draw/loss no worse than shipped by more than one standard error:** met on the cross-validation folds, the club
  holdout and the feed replay, all better. The reused old holdout is worse at 0'–75' (+0.0055 ± 0.0029, its headline
  goes from 0.8479 to 0.8534) and better from 80' on.
- **Exact score and over/under better:** met at 0'–75' everywhere. Late, better or within noise.
- **Late goals within about one standard error:**
  - Out of fold: all nine cells within 1.5 standard errors (largest: level at 75', −0.024 ± 0.016). The old
    objective under-predicted leaders by 0.123 ± 0.023 at 60' and 0.091 ± 0.017 at 75'.
  - Feed replay (2024–26): not met. Every cell is within 0.045 goals (shipped: leaders under-predicted by 0.152 at
    60'). But the refit now predicts too many late goals, by 0.02 to 0.04 per team from 60' (3 to 6 standard
    errors). From kick-off it predicts slightly too few (+0.039 ± 0.013 goals per match), so the gap is in goal
    timing, not the goal level. The likely cause is the goal-timing shares, which still come from the 2015/16–2022
    training matches: in 2024/25 the 40'–45' share (first-half stoppage included) is 9.2%, against 7.6%. Refitting
    the shares is the rest of item 12's stoppage row. **Done in PR E (item 12):** with the 2024/25 shares, the
    mean error of the nine cells on 2025/26 matches drops from 0.023 to 0.015. Leaders from 75' are still
    over-predicted, a game-state effect (see item 12).
  - Club holdout: within 2.5 standard errors (largest: level at 75', −0.10 ± 0.04).

---

## 4. Reported accuracy uses data the live feeds don't have

### What happens

Holdout log-loss, snapshots 0'–75', shipped model:

| Inputs available | Log-loss | Gap to full data |
|---|---|---|
| Full StatsBomb data (what the README reports) | 0.8479 | — |
| Full StatsBomb data without the five momentum inputs | 0.8504 | +0.0024 ± 0.0012 |
| ESPN-like: shot counts and possession only | 0.8507 | +0.0027 ± 0.0017 |
| Score, clock and red cards only (football-data.org, API-Football) | 0.8515 | +0.0035 ± 0.0021 |

- The "without momentum" row was added in the second review. Nearly all of ESPN's gap (0.0024 of 0.0027) comes from
  the missing momentum inputs. Replacing real xG with the shot-count estimate costs very little. So for ESPN, fix (c)
  below matters more than (b).

- The ESPN path never fills the five momentum fields (`espn.py:478`), so all five momentum inputs are exactly 0 there.
  With StatsBomb data, 83% of snapshots have non-zero momentum.
- xG on ESPN comes from the shot-count estimate (R² 0.55).

### Root cause

The in-play settings are fitted on StatsBomb snapshots, which have full shot data and per-minute pass counts. The live
feeds have much less. The data-weight setting (`kappa`) and the possession coefficient were fitted alongside momentum
inputs that are always 0 when served from ESPN. That is a training/serving mismatch, though a small one.

### Fix

- **(a) Report what users actually get (PR C).** Add the table above to the fit's backtest output, to
  `calibrated_params.json` (`backtest_metrics.by_input_profile`) and to the README, so the headline accuracy matches
  the feed in use.
- **(b) Fit one parameter set per input level (PR D, with item 3).**
  - Build training snapshots in three versions from the same StatsBomb timelines:
    - `full`: StatsBomb data, or a custom match with logged shots;
    - `counts`: ESPN-like, with the shot-count xG estimate and momentum 0;
    - `score_only`.
  - Fit the in-play settings for each version.
  - At serve time, pick the version from what the match actually has (`ProviderCapabilities.full_detail` and which
    stats are present).
  - The parameter schema gains a `profiles` section, so the offline TypeScript engine and the parity fixtures must
    follow (see the rules above).
- **(c) Recover some momentum from the polls (PR B prepares it, PR D fits it).**
  - Item 7's stats history stores ESPN's running shot totals at every poll.
  - That gives shots in the last 10 minutes, and decayed xG from the shot-count estimate. Shots in the box and field
    tilt stay unavailable.
  - Fit the `counts` version with exactly these derived inputs, simulated from StatsBomb timelines sampled once a
    minute.

**Expected gain is small:** live stats are worth at most about 0.0035 log-loss on this holdout. (a) matters most; (b)
and (c) remove the mismatch but won't move accuracy much.

### As implemented (branch `fix/live-holdouts-ledger`)

- **(a) done.** `scripts/holdout_report.py` scores the holdout with each feed's inputs:
  - The ESPN-like level keeps exactly what the ESPN path fills: shots, shots on target, corners, possession.
  - The table above is reproduced exactly: 0.8479 / 0.8504 / 0.8507 / 0.8515.
  - Results go to `backtest_metrics.by_input_profile` and to a new README section.
  - The fit runs the report after writing its parameters, in a fresh process.
- **(b) measured, not built (PR D).** Each input level's own fit, with item 3's objective, against the one shared
  fit:
  - ESPN-like inputs: out of fold −0.0001 ± 0.0002; on the old and the club holdouts +0.0013 ± 0.0007 and
    +0.0014 ± 0.0006 (worse).
  - Score only: out of fold +0.0001 ± 0.0001; on the holdouts +0.0003 ± 0.0005 and −0.0000 ± 0.0003.
  - So all feeds keep one set of settings, and the parameter schema has no `profiles` section.
- **(c) not built.** After the refit the full data scores no better than ESPN's inputs at 0'–75' on the old holdout:
  0.8534 against 0.8529 (−0.0005 ± 0.0018); without the five momentum inputs, 0.8532. There is no momentum gap left
  for the polls to recover.
- **A model without momentum** (weights fixed at 0) was also fitted.
  - Out of fold it ties at 0'–75' (+0.0001 ± 0.0004) and is better after 75' (win/draw/loss by 0.0038 ± 0.0014,
    exact score by 0.0089 ± 0.0029).
  - But its late goals are off again by 2 to 4 standard errors (leaders at 75': +0.067 ± 0.016), failing item 3's
    late-goal test. The momentum weights stay; their fold standard deviations are large (0.11 to 0.25, for weights of
    0.13 to 0.35).
  - The holdouts were looked at too (mixed), but not used for the choice.

### Done when

- The fit output and the README report accuracy per input level.
- Each version's settings score no worse on their own inputs than the shipped settings.

---

## 5. Tests don't match how the app is used

### What happens

- 1,551 of the 1,730 in-play training matches (89.7%) are 2015/16 club games.
- 135 of the 138 holdout matches are internationals, and the holdout is 37% draws vs 26% in training.
- The holdout has been reused across versions, so it is no longer clean.
- Holdout snapshots stop at 75' (`fit_and_backtest.py:2792`). Nothing tests 80', 85' or stoppage, which is exactly
  where bug 1 happens.
- The prospective ledger drops every prediction at 90' or later (see item 1, Step 5).

### Fix

1. **Extend the StatsBomb holdout snapshots** to 80', 85', 88' and 90'+1 to 90'+5, using the known-at-the-time clock
   from item 1, never the stoppage actually played.
2. **Add a recent club holdout.** The candidates in StatsBomb open data, with their limits:

   | Season | Matches | Limit |
   |---|---|---|
   | Indian Super League 2021/22 | 115 (full season) | Not in football-data.co.uk, so the prior is the in-season fallback |
   | La Liga 2016/17–2020/21 | about 170 | Barcelona's matches only |
   | Ligue 1 2021/22–2022/23 | 58 | PSG's matches only |
   | MLS 2023 | 6 | Too few |

   None of these is a clean, representative recent club sample. Add them as a labelled, report-only holdout, broken
   down by competition. They are never used for tuning.
3. **Add a large holdout replayed from feed data** (the one that matches real use best):
   - Finished ESPN matches 2024–26 have goal and red-card minutes, including stoppage. Replay each one minute by minute
     with score, clock and red cards only. That is exactly the `score_only` path, over thousands of recent club
     matches.
   - ESPN answers this machine through `site.web.api.espn.com` (the main host refuses), so the payloads can be
     collected locally and cached. In a check on 69 finished league and European-cup matches, the goals in each
     summary's key events matched the final score every time. Own goals are credited to the team that benefits, and
     a second yellow arrives as a single "Red Card". So the key events are a sound replay source.
   - Alternative for internationals: martj42's `goalscorers.csv`, which has goal minutes. Check that it exists at the
     pinned commit.
4. **Let the prospective ledger log stoppage time** (item 1, Step 5). It is the only fully leak-proof measure: as it
   collects data, it becomes the main yardstick. Today it can't play that role: it is off on the hosted service and
   samples live matches only every 30 minutes (item 11).
5. **Add regression tests for the live path:** item 1's invariant test, item 2's provider tests, item 6's timing test,
   the ribbon-stability tests of items 7 and 8, item 9's sync-versus-poll tests and item 10's status tests. They run in
   the existing `backend-tests.yml` workflow.

### As implemented (branch `fix/live-holdouts-ledger`)

All of these are report only, in `scripts/holdout_report.py`; [`LIVE_MODEL.md`](../LIVE_MODEL.md) has the tables.

- **Fix 1:** the holdout is also scored at 80', 85', 88' and 90'+1 to 90'+5 (`late_checkpoints`).
  - A 90'+k checkpoint exists only for matches still being played then. It uses the stoppage known at that moment
    (`expected_stoppage`).
  - Extra-time matches are read on the 90-minute clock: the fit's timeline puts extra time right after 90'.
  - **Finding:** predictions of at least 99% at 90'+3 to 90'+5 were wrong 6 times out of 166, from three matches
    with 6 to 13 minutes of stoppage, each equalised after 90'+3. The app expected about one minute left at 90'+3:
    feeds give the stoppage played, not the stoppage announced, and the table came from 2015/16–2022 matches.
  - **Fixed in PR D:** with the 2024/25 table (about 3.3 minutes left at 90'+3), 0 of 157 such predictions are
    wrong.
- **Fix 2:** `report_holdouts.club_statsbomb`, 351 matches. ISL 2021/22, Barcelona 2016–21, PSG 2021–23, MLS 2023.
  0'–75' log-loss 0.6989 ± 0.0299, broken down by competition.
- **Fix 3:** `report_holdouts.feed_replay`.
  - Data: 15,256 finished ESPN matches, August 2024 – June 2026, from the 32 followed competitions. One scoreboard
    request per competition and month, cached in `backend/.espn_replay_cache/`.
  - Goal and red-card minutes come from each scoreboard event's `details`, timed by the app's own parser
    (`espn._event_clock`). Own goals are credited to the benefiting team: 1,229 of 1,230 own-goal matches match
    their score. 237 matches whose listed goals don't give their score are left out.
  - Replay: score, clock and red cards only, with the served prior (`PreMatchPrior.resolve`, results before kick-off).
  - Results: 0'–75' log-loss 0.8241 ± 0.0039; −0.0362 ± 0.0019 against league-average rates.
  - 4,094 matches get the league-average fallback prior: clubs not in the ratings data. (Item 12 found that about
    half were clubs whose ESPN names were not learned; 2,045 after its fix.)
  - Predictions of at least 99% at 85', 88' and 90' were wrong 0.25–0.46% of the time.
  - Stoppage checkpoints, added in PR D. PR C wrongly said the scoreboards don't give the stoppage played.
    - A finished match's final clock "90'+k'" gives it to within a minute: more than k − 1 and at most k. Checked on
      Euro and Copa América 2024 against StatsBomb: 72 of 73 matches.
    - Only matches from August 2025 on get them, after the 2024/25 matches that the served table is fitted on.
  - Martj42's `goalscorers.csv` was not needed: ESPN covers the international competitions the app follows.
- **Fix 4:** item 1 (the "90+" bucket) and item 11 (the poller logs every bucket).
- **Fix 5:** the regression tests of items 1, 2 and 6–10 run in `backend-tests.yml`.
  - `tests/test_holdout_report.py` checks which checkpoints exist, the ESPN-like inputs, the scoreboard parsing
    and the clustered standard error.
  - It also checks that a replayed checkpoint gets the same 1X2 as a score-only feed match in the app (no skew).

### Done when

The fit report includes the stoppage-time snapshots, the club holdout and (once collected) the feed-replay holdout,
each with clustered standard errors, and none of them was used to choose a setting.

---

## 6. ESPN refresh can lag on busy days

### What happens

- `EspnProvider.refresh` (`espn.py:721`) fetches live matches one after another.
- Each fetch can take up to 6 s, or 12 s when `espn_get` (`espn.py:52`) falls back to the second ESPN host.
- The poll loop (`live_feed_ingestor.py:1529`) sleeps 20 s *then* polls. So the real gap between updates is 20 s plus
  the time all fetches take: up to about two minutes with 10 slow matches.
- Found in the second review:
  - **Every refresh also asks for standings.** After each summary, `fetch_espn_match_by_id_or_url` asks for the
    league's standings, which are cached for an hour, but only when the answer is non-empty (`espn.py:232`). ESPN
    returns no standings for friendlies (`fifa.friendly`, checked 2026-12-16), nor for some cups. So every refresh
    of such a match makes a second request, which can also take 6–12 s.
  - **The 60-second auto-sync fetches every live match's summary again, one after another.** `_espn_scoreboard_fixtures`
    runs the leagues in parallel, but within a league it awaits each live match in turn (`espn.py:590`). On a busy
    day ESPN gets about four summary requests per live match per minute (three polls plus one sync), and the sync
    itself can take tens of seconds (see item 9).
  - **A match goes live only at the next sync.** The poller refreshes only matches already marked live, so a fixture
    listed before kick-off goes live at the next auto-sync: up to 60 s plus the sync's own duration.
  - **A match that stops updating is never flagged.** If a match's refresh keeps failing (no answer, a parse error, or
    a status the adapter drops, as in item 10), the app keeps showing its last poll under the "auto-refresh 20s"
    headline. Nothing tells the user it is stale.

### Fix

1. **Fetch in parallel, with a limit.** Use `asyncio.gather` with a semaphore of 6, the same pattern
   `_espn_scoreboard_fixtures` already uses, and one shared `httpx.AsyncClient` so connections are reused.
2. **Give each poll an overall deadline of about 15 s.** A match that hasn't answered is skipped this cycle and retried
   on the next, so one slow match can't hold up the others.
3. **Schedule by start time:** next poll = start of this poll + 20 s. If a poll overruns, start the next one
   immediately instead of sleeping another 20 s.
4. **Measure it.** Record each poll's duration and count late polls in `live_feed_status`, so the hosted service shows
   when it is falling behind.
5. **Show staleness per match.** Store the time of each match's last successful refresh. After two missed polls,
   show "not updated for N min" instead of the auto-refresh headline.
6. **Cache empty standings too** (for an hour, like non-empty ones), or skip standings on refresh: the pre-match prior
   is already known by then (item 12).
7. **Let the poller pick up kick-offs.** Also refresh fixtures marked `pre_match` whose kick-off time has passed, so a
   match goes live at the next poll instead of the next sync.
8. **Possible later step:** one scoreboard request per league returns the clock and score of all its matches. The
   per-match summary would then only be needed when the score or cards change. First check whether the scoreboard's
   `details` field lists red cards.


### As implemented (branch `fix/live-feed-history`)

- **Fixes 1 and 2:** `EspnProvider.refresh` fetches six summaries at a time over one connection pool. A match that
  has not answered within 15 s is skipped until the next poll. `LiveFeed.refresh` asks the providers at the same
  time. A sync fetches a league's live summaries in parallel too.
- **Fix 3:** polls are scheduled start to start; a poll that overruns is followed at once.
- **Fix 4:** `live_feed_status` reports `last_poll_seconds`, `polls` and `late_polls`.
- **Fix 5:**
  - A live feed match its feed has not answered for three polls (60 s) is flagged. `MatchSummary.feed_stale_seconds`
    is set, and the header's "AUTO 20s" becomes "NOT UPDATED", with "not updated for N min" in the feed note.
  - An answer the match ignores as older (ESPN's "HT" read as 0') still counts as the feed answering.
  - The match page gets its updates only by WebSocket push, and a stale match never changes. So each poll pushes
    a stale match's state to its subscribers anyway; the lobby refetches every 4.5 s.
  - The same 60 s is when a sync may update the match (item 9).
- **Fix 6:** standings are cached for an hour even when empty, and for five minutes after a failure.
- **Fix 7:** the poller also refreshes a fixture still listed as not started up to three hours after its kick-off.
- **Fix 8 (PR G, branch `fix/live-scoreboard-poll`).** Live matches are now refreshed from league scoreboards between
  summaries.
  - **The check the plan asked for first.** It used live payloads captured on 2026-12-16 and 2024/25 scoreboards. A
    live scoreboard entry carries:
    - the clock and the score;
    - possession, shots, shots on target and corners;
    - goals and cards with their players in `details`. Red cards are flagged `redCard`, and second yellows show as
      red cards.

    It lacks substitutions and line-ups. The app ignores yellow cards, so only goals and red cards must agree with
    the summary.
  - **The rule.** A live match's summary is remembered when it is fetched. While it is under 50 s old, a poll asks
    the league's scoreboard (one request for all its matches). If the scoreboard shows the same score, the same red
    cards, the same extra-time state and a clock:
    - the clock and statistics come from the scoreboard;
    - the events, substitutions, line-ups and prior come from the summary;
    - minutes played move on with the clock for players on the pitch.

    Otherwise the summary is fetched as before: after a goal, a red card or the final whistle, with no clock, when
    the match is missing from the scoreboard, or when the scoreboard fails or takes over 5 s. The summary is fetched
    again every third poll, so substitutions arrive at most about a minute late. Only matches with a recent summary
    wait for the scoreboards; the others' summaries are fetched at once.
  - **The sync.** The 60-second sync uses the same rule, so it no longer fetches again the summary of a live match
    the poller has just fetched.
  - **Requests.** A live match used to cost about four summaries a minute (three polls and the sync). Now it costs
    about one, plus three scoreboard requests a minute for each league with live matches. A summary is about 340
    KB; a scoreboard entry is about 14 KB.
  - **Tests.** 11 new tests in `test_live_feed_history.py`. Each part of the rule was broken in turn (reuse, score,
    red cards, age, minutes played, which matches wait) and a test failed each time.
  - **On the captured payloads:**
    - a summary and a scoreboard from the same moment give 55' with the scoreboard's statistics;
    - 34 s later, with nothing changed, 58';
    - 36 minutes later the scoreboard shows a goal, so the summary is fetched.
- **Also:** the frontend did not show the match `headline`, so item 2's "score & clock only" label was invisible.
  The summary now carries `feed_note_vi/en`: score & clock only with no red cards, minute estimated, play
  suspended, shoot-out, not updated. The match header shows it like the VAR notice.

### Tests

- 10 fake matches that each take 3 s refresh in under 6 s.
- One match that never answers doesn't delay the rest beyond the deadline.
- An overrunning poll starts the next one without the extra 20 s sleep.
- A friendly's standings are requested at most once an hour, not on every refresh.
- A `pre_match` fixture whose kick-off has passed is refreshed by the next poll.
- A match whose refresh fails twice in a row is marked stale.

### Done when

With 10 live matches, 95% of polls finish within about 20 s plus one request time.

---

## 7. Probability chart redraws its last point

### What happens

- For ESPN matches, every past minute on the chart is computed without stats, while the current minute uses ESPN's
  box score (`ManagedMatch.live_stats_at`, `live_feed_ingestor.py:391`).
- When the next poll arrives, the previous "current" point becomes a past point and is redrawn without stats.
- On the holdout the shift is a median of 0.5 percentage points, 1.2 at the 90th percentile and 3.0 at most.

### Root cause

ESPN matches record neither shots nor per-minute counts, so `live_stats_at(t)` for an earlier t returns `None`. That
is deliberate: it avoids leaking the current box score into the past. But it means the past and present are computed
differently.

### Fix

1. **Keep a stats history per feed match.**
   - On every poll, store (minute, ESPN's running stats) on the `ManagedMatch`.
   - `live_stats_at(t)` returns the latest stats recorded at or before t. That is exactly what was known at t, so it
     doesn't leak, and every point is computed the same way, now and later.
   - This history is also what item 4(c) uses to recover momentum.
2. **Carry the history across updates.** `_upsert_external_fixture` currently builds a fresh `ManagedMatch` on every
   poll, so the history must be copied over from `existing`, as the VAR notices already are.
3. **After a restart, tolerate a missing history.** Minutes before the first poll after a restart have no history.
   Draw them without stats, as today. Persisting the history in the cache or database is optional.
4. **Not chosen: storing the served probabilities.** Recording each served prediction and drawing past points from
   that record would also stop the jump. But it would mix model versions after a redeploy, and it bypasses the
   `view_at` design that the leakage fixes rely on. Use it only if the history approach proves too heavy.


### As implemented (branch `fix/live-feed-history`)

- `ManagedMatch.stats_history` holds each poll's (minute, running statistics), carried from one version of the
  match to the next.
- `live_stats_at(t)` before the current minute returns the last entry at or before t, or None before the first
  poll (after a restart, too). A feed that takes over with an earlier clock drops the later entries.
- The 20' point is identical after the 30' poll. The scrubber at 25' uses the 20' poll's statistics. Nothing was
  persisted; option 4 was not needed.

### Tests

- Polls at 10', 20' and 30' with changing box scores: the chart point at 20' is identical before and after the 30'
  poll.
- **Leakage canary:** stats used at 20' never include anything from a later poll. It must fail if the old behaviour
  is restored.

### Done when

Past chart points of a live ESPN match never change after they are drawn, and the canaries pass.

---

## 8. Score-only matches draw every past minute at 0-0

### What happens

- football-data.org and API-Football send the score but no goal events, so `ExternalFixtureData.events` is empty.
  ESPN's scoreboard fallback (item 9) has the same gap.
- The chart replays the events to know the score at each past minute (`build_ribbon_and_markers`,
  `app/engine/momentum.py:84`). Only the current point gets the feed's score.
- So every past point is drawn at 0-0, and at the next poll the previous current point is redrawn at 0-0 too.
- **Check (served path, football-data.org, home 1-0 up after a 20' goal):** at the 60' poll, the 60' point shows home
  win 76.2%. At the 61' poll, the same point is redrawn at 29.8%. Every point from 0' to 59' shows 0-0.
- **The same cause reaches the chart scrubber.** `ManagedMatch.state_at` (`live_feed_ingestor.py:473`) returns the
  feed's current score at any minute of a match with no events. So the scrubber (`GET /matches/{id}/query`, through
  `query_match_minute`) prices an earlier minute with the current score. It disagrees with the chart, and it uses a
  score from the future.

### Fix

1. **Derive events from the polls.** When a poll shows a higher score or more red cards than the previous one, add a
   goal or red-card event for that side at that poll's minute, the first minute the app knew of it. That is what was
   known at the time, so nothing leaks, and past points stay as they were drawn.
2. **Carry them across polls.** Copy these events from `existing` in `managed_from_external`, in the same per-match
   history as item 7's stats. If a later poll from the same source shows a lower score (a VAR reversal), drop the
   latest derived event.
3. **Real events win.** When ESPN takes over the match (item 2, fix 5), its key events replace the derived ones.
4. **After a restart,** a match already in progress gets its derived events at the first poll's minute, and the
   points before that are drawn as today.


### As implemented (branch `fix/live-feed-history`)

- **Derived events:** `events_from_polls` gives a fixture without events (`events_known` False) the previous
  version's events, plus a goal or red card for each one its score shows more of. The new event goes at the poll's
  minute, floored to the ribbon's 0.01'.
- **Reversals:** a lower score removes the latest derived events (and raises the VAR notice, item 9).
- **Real events win:** a fixture with events replaces them all. Derived ids start with `poll-`.
- **Known limit:** a derived goal in second-half stoppage is stored at its minute (e.g. 93.4). If the match then
  goes to extra time, it is drawn at 93.4' of extra time instead of at 90'.

### Tests

- Score-only match, polls at 60' (1-0) and 61': the 60' point is identical after both.
- The scrubber at 10' of that match uses 0-0, not 1-0.
- A reversal (1-0, then 0-0) removes the derived goal.

### Done when

For every provider, past chart points never change after they are drawn, and no earlier minute uses a later score.

---

## 9. The 60-second sync overwrites newer or more detailed poll data

### What happens

Two background loops write the same live matches:
- the poller refreshes live matches every 20 s;
- the auto-sync (`_auto_sync_loop`, `live_feed_ingestor.py:1538`) lists every fixture every 60 s, including live ones.
  It replaces each tracked match with what it got (`sync_external_matches`, then `_upsert_external_fixture`,
  `:1469`), without checking which data is newer or more detailed.

This goes wrong in two ways. Both were reproduced through `managed_from_external`, with the home side 1-0 up and the
away side down to ten men:
- **Fallback without cards.** If ESPN's summary fails during a sync, `_espn_scoreboard_event` (`espn.py:629`) falls
  back to the scoreboard entry, which has no red cards, key events or roster.
  - The red card disappears until the next poll: home win 87.6% → 77.2%.
  - A false notice appears: "VAR Overturn (62'): disallowed red card".
  - The team names switch from ESPN's full names to its short names.
- **Stale result.** A sync fetches every live summary first and updates the matches only at the end, which can take
  many seconds (item 6). If a poll brings newer data in between, the sync rolls the match back:
  - the minute goes backwards;
  - a goal scored in between disappears: 87.6% → 50.4%;
  - a false "VAR Overturn: disallowed goal" notice appears. It stays after the next poll restores the goal, because
    notices are carried over from the previous version.

### Fix

1. **The poller owns the matches it follows.** For a match already tracked as live, the sync only changes the status
   (for example, live to finished when a poll missed it). It doesn't replace the match's data.
2. **Never replace detailed data with less.** Mark the scoreboard fallback as such on `ExternalFixtureData`. A
   fallback fixture updates the score and clock only; events, cards and roster are kept from the previous version.
3. **Never go backwards.** Ignore a fixture whose minute is earlier than the tracked one, unless its status changed.
   This is the guard from item 1, Step 4.
4. **Raise a VAR notice only for a real reversal:** the same source, at the same or a later minute, reporting a lower
   score or fewer cards.


### As implemented (branch `fix/live-feed-sources`)

- **The poller owns the matches it follows:** a sync's fixture from the match's own feed leaves a live match alone
  if the poller updated it in the last 60 s (three polls).
- **Never less detail:** fixtures without the match's events are marked (`events_known` False: ESPN's scoreboard
  entry, football-data.org and API-Football). They update only the score, clock and status; the events, red cards,
  roster, team names and pre-match rates stay.
- **Never backwards:** from one feed, an earlier status or, at the same status and match length, an earlier minute
  is ignored. That covers ESPN's "HT" reading as 0'. The one move back is when extra time becomes known: the clock
  is re-read for 120 minutes, so 90'+1' becomes 90'.
- **VAR notices:** only from the same feed, at the same minute or later; red cards only from a fixture that has
  them.
- **Reproduced again through the manager:**
  - The scoreboard fallback now keeps the home win at 87.6% (was 77.2%), with no notice.
  - The stale 60' sync is ignored (was 50.4%, plus a lasting false notice).

### Tests

- A live match with a red card, then a sync whose summary fails: the red card stays and no notice appears.
- A poll at 62' (1-0), then a sync result from 60' (0-0): the match stays at 62' and 1-0, with no notice.
- A real reversal (a later poll with a lower score) still shows the notice.

### Done when

Only a later poll from the same source can lower a live match's score, cards or minute.

---

## 10. football-data.org extra time, shoot-outs and suspensions are dropped

### What happens

- `_STATUS_MAP` (`football_data.py:37`) knows `SCHEDULED`, `TIMED`, `IN_PLAY`, `PAUSED`, `FINISHED` and `AWARDED`.
  The v4 status list also has `EXTRA_TIME`, `PENALTY_SHOOTOUT` and `SUSPENDED`. (`POSTPONED` and `CANCELLED` are
  rightly skipped.)
- For those three statuses `parse_football_data_match` returns None (checked), so the match drops out of every
  refresh and sync.
- The app keeps showing its last poll as live until the feed reports the match finished. That is usually at the
  capped 94.01' clock, so it shows 100% for the leader, or for the draw.
- `PAUSED` is always read as half-time (45'). If football-data.org also uses it for the break before extra time, the
  match is re-priced as if at 45'.
- No football-data.org fixture is ever given a 120-minute length.
- Once item 2 puts ESPN first, this only affects the fallback, but Champions League knockout ties do go to extra time.

### Fix

- **`EXTRA_TIME`:** live, 120 minutes, with the estimated clock continuing past 90' from the kick-off time. Cap it as
  in item 1, Step 3.
- **`PENALTY_SHOOTOUT`:** live at the end of extra time. The 120-minute score is settled, and the knockout shoot-out
  model takes over.
- **`SUSPENDED`:** kept live but frozen, and labelled as suspended (item 6's staleness note).
- **`PAUSED`** more than about 100 minutes after kick-off: the break before extra time (90', 120-minute match), not
  half-time.
- Check each status against a recorded payload before relying on it.


### As implemented (branch `fix/live-feed-sources`)

- **A 120-minute match:** `EXTRA_TIME`, `PENALTY_SHOOTOUT`, `PAUSED` more than 100 minutes after kick-off, and
  `FINISHED` after extra time. Its score is `regularTime` + `extraTime` (else `fullTime` less `penalties`), as
  ESPN's matches are scored.
- **Extra-time clock:** estimated from kick-off, less both halves' mean stoppage, the 15-minute half-time interval
  and the 5-minute interval before extra time. It is capped at 120 + the table's 99th percentile (9.74'; 14.5' since
  PR D).
- **`PENALTY_SHOOTOUT`:** live with `shootout` set. Play is over, so the clock takes the feed's figures and the
  120-minute score is settled.
- **`SUSPENDED`:** live with `suspended` set. The clock stands still at the last minute shown, and the headline
  says "play suspended".
- **Not checked against real payloads:** there is no football-data.org token here, so these follow the v4 status
  list. Check them with a token before relying on them.

### Tests

- `parse_football_data_match` for each status at several times after kick-off.
- A match going `IN_PLAY` → `PAUSED` (before extra time) → `EXTRA_TIME` → `FINISHED` keeps updating, and its minute
  never goes backwards.

### Done when

No football-data.org match that is still being played stops updating.

---

## 11. The prospective ledger barely samples live matches and is off on the hosted service

### What happens

- **It samples rarely.** The ledger sweeps every 30 minutes (`prospective_ledger_interval_seconds = 1800`,
  `config.py:58`) and logs the in-play prediction of whatever is live at that moment, at most one row per 15-minute
  bucket. So each match gets about three in-play rows, half the buckets stay empty, and only about one match in six
  would be sampled during stoppage.
- **It is off where the app is hosted.** The hosted service is on Render Free (`render.yaml` on the
  `deploy/hosted-backend` branch), which sets `ENABLE_PROSPECTIVE_LEDGER=false`. Its disk, and with it the SQLite
  database, is wiped at every restart and spin-down.
- So the ledger runs only while a developer's machine runs the backend. Items 1 (Step 5) and 5 (fix 4) rely on it as
  the clean yardstick, but today it has no steady source of data.

### Fix

1. **Sample live matches from the poller, not the sweep.** The poller already evaluates every followed live match
   every 20 s. Log an in-play row from there, at most one per 5-minute bucket, plus the "90+" bucket. Rows stay
   append-only. Keep the 30-minute sweep for pre-match predictions, results, and the competitions the app does not
   follow.
2. **Give the ledger a home that survives restarts.** Options:
   - the developer machine, which reaches ESPN through the second host;
   - a scheduled job, for example a GitHub Actions cron job every 10 minutes, that runs `sweep_once` and appends to a
     file kept in the repository or in a release;
   - an external database for the hosted service.
   
   Choose one in PR C: the refit in PR D needs months of rows.
3. **Make its coverage visible.** Report the number of in-play rows per bucket next to the scorecard.

### As implemented (branch `fix/live-holdouts-ledger`)

- **Fix 1:**
  - Each poll logs every followed ESPN match it answered for (`ProspectiveLedger.log_polled`), at most once per
    5-minute bucket, plus "90+". The rows are exactly what the app shows.
  - A match without an ESPN event id is skipped: its result comes from the ESPN scoreboards.
  - The 30-minute sweep still logs pre-match predictions, results, and live matches the app does not follow. The
    database keeps one row per (match, bucket), so the two never double-log.
  - Buckets are now 5 minutes (0-18, 18 = "90+"). The scorecard groups rows by 15 minutes from the stored minute,
    so rows logged under the old 15-minute buckets still score correctly.
- **Fix 2:** not chosen in PR C. The note here said a `postgres://` `DATABASE_URL` would work as is: it did not for
  the connection strings hosts hand out (see below).
- **Fix 3:** the scorecard's ledger status reports matches with in-play rows, in-play rows per 5-minute bucket and
  rows added by the poller. `/scorecard` draws the per-bucket coverage, with empty buckets marked.

### Fix 2 as implemented (branch `fix/ledger-postgres`)

The owner chose the hosted service (Render) with an external Postgres on 2026-12-18.

- **Connection strings as hosts hand them out.** SQLAlchemy passes the URL's query string to `asyncpg.connect` as
  keyword arguments, and asyncpg takes neither `sslmode` nor `channel_binding`. Neon's string ends in
  `?sslmode=require&channel_binding=require`, so the connection failed. The app then ran on with no database (no
  ledger, alerts or custom matches) and logged nothing. Now `_normalize_async_db_url` turns `sslmode` into
  asyncpg's `ssl` (same mode names) and drops `channel_binding`.
- **A failed connection is logged**, with the password masked.
- **No connection pool on Postgres:** a new connection per session. The app writes rarely, and a kept connection
  goes stale whenever the host suspends an idle database (Neon: after 5 minutes).
- **Scoring reads every row instead of an IN list of the finished fixtures.** The list takes one bind parameter per
  fixture: past 32,766 (SQLite) or 32,767 (asyncpg), a few seasons of results, the scorecard would have failed.
  Row counts use `COUNT` instead of loading every id.
- **Tests.**
  - Connection strings: Neon's, `postgres://`, an explicit `ssl` and SQLite.
  - A database that cannot be reached is logged without its password.
  - Scoring a ledger of 33,000 finished fixtures.
  - The ledger tests run on Postgres when `TEST_POSTGRES_URL` is set. CI runs them on a Postgres 16 service.
- **Checked on Postgres 16 with TLS** (a local container), through a Neon-style URL: the 22 database and ledger
  tests pass, and the connection uses TLS 1.3. Each change was undone in turn and a test failed:
  - without the `sslmode` rewrite, no connection;
  - with the IN list back, the 33,000-fixture test, on both databases;
  - with pooled connections, five ledger tests on Postgres;
  - without the log line, its test.
- **Cost on the hosted service**, measured on this PC with live ESPN data and the Postgres above:
  - a sweep takes 1.0 to 1.2 CPU-seconds the first time (89 fixtures: 68 predictions, 20 results, 1 in-play row)
    and 0.6 to 0.7 after that;
  - the prior's warm-up (3.7 CPU-seconds) is shared with the live poller;
  - the sweeps added about 7 MiB (working set 234 to 242 MiB).
  
  At Render's 0.1 CPU that is roughly 10 to 20 seconds of work every 30 minutes.
- **How long the database is awake.** Over the 28 days to 2026-12-18, the 32 ESPN competitions the app follows had
  791 fixtures. The poller writes once per followed match and 5-minute bucket, and the sweep runs every 30 minutes.
  A database that suspends after 5 idle minutes is therefore awake about 15 hours a day (the sweeps alone: about
  4).
  - Neon's free plan allows 100 CU-hours a month, about 13 hours a day at its smallest size (0.25 CU). This ledger
    would use about 114, so Neon would suspend the database for the last days of each month.
  - Supabase's free plan does not meter compute hours (500 MB of storage; a project pauses after 7 days without
    activity).
- **The owner's choices (2026-12-18):** Supabase's free plan, and a pinger to keep the Render instance awake.

### Fix 2, part 2 (branch `fix/ledger-keep-awake`)

- **The instance stays awake.**
  - Render Free stops an instance after 15 minutes without a request, and the live poller and the ledger stop with
    it.
  - With `KEEP_AWAKE=true`, the app requests its own `/api/v1/health` every 5 minutes (`keep_awake.py`), through the
    `RENDER_EXTERNAL_URL` that Render sets, or `KEEP_AWAKE_URL`. The request goes through Render's front door like a
    visitor's.
  - Three pings fit in the 15 minutes, so one failed ping does not let the instance stop.
  - A failure is logged once per outage. `/api/v1/health` reports the target, the last answer and the failures in a
    row under `keep_awake`.
  - Inside the app rather than an outside service: no other account is needed, and a GitHub scheduled workflow
    would have to live on main and often runs late.
  - Render's staff discourage keeping free instances awake. An always-awake instance uses about 744 of the
    workspace's 750 free hours in a 31-day month.
- **A database down at start-up is tried again** every minute (`database_retry_seconds`) until it answers. Before,
  the app ran without it until the next restart. A Supabase project may be paused or restarting.
- **A malformed `DATABASE_URL` no longer stops the app** (it was parsed outside the `try`, so a bad port crashed the
  start-up and Render would have restarted it in a loop). It is logged as a URL that does not parse.
- **Supabase's connection string:** the "Session pooler" one (port 5432). It works over IPv4, and it keeps the
  prepared statements asyncpg uses. The direct connection is IPv6 only, and the transaction pooler (6543) has no
  prepared statements. `backend/.env.example` says so.
- **Tests:**
  - when the pinger runs, and Render's variable;
  - it pings until stopped;
  - one log line per outage;
  - the health check's report;
  - a malformed URL;
  - a database that answers only later, and the retry stopping with the app.

  Each change was undone in turn, and a test failed each time.
- **Checked:** a local server with the pinger aimed at itself every 2 seconds requested its own health check 10
  times and reported the last answer. Backend: 354 passed.
- **Checked as Render would run it.**
  - The code: this branch merged into `deploy/hosted-backend` (no conflicts; 347 tests passed on the merge before
    this branch's own changes were added).
  - The container: Docker image with `--cpus 0.1 --memory 512m`, the ledger and the pinger on, the live poller as
    on Render, and a TLS Postgres reached through a Neon-style URL.
  - The database was started only 2 minutes after the app.
  - Results over 14 minutes, polled every 20 s with a 30 s timeout:
    - every health check answered once the server was up (37 of 38; the first was sent before it listened), the
      slowest in 1.4 s, and no restart;
    - peak memory 235 MiB;
    - the app logged the missing database twice, then connected within about 20 s of the database starting;
    - the first sweep logged 68 predictions and 21 results;
    - the pinger reached its health check every 5 minutes with no failure.
- **Deployed (2026-12-18).** The owner created the Supabase project and set `DATABASE_URL` on the Render service.
  This plan's PRs were merged into `deploy/hosted-backend`, whose `render.yaml` switches on
  `ENABLE_PROSPECTIVE_LEDGER` and `KEEP_AWAKE`. The hosted `/api/v1/health` reports the Postgres database connected
  and the pinger running. The first sweep logged 89 fixtures (67 predictions, 1 in play, 21 results).
- **PRs #15 and #16 merged into `main` (2026-12-18).** `main` now has `render.yaml`, and its phone builds bake in
  the hosted backend's address (repository variable `BACKEND_URL`).
- **Still to do, by the owner:** link the Render Blueprint to `main`. Until then Render keeps deploying
  `deploy/hosted-backend`, so that branch stays.

### Done when

Every followed live match is logged in every 5-minute bucket, including "90+", and the rows survive a restart.

---

## 12. Lower-priority items

These matter much less than items 1–11 for live predictions.

| Item | Plan |
|---|---|
| **No EDA** | Build a report from the cached data: goal timing, stoppage and goals per match, by competition and season; missing values per field (shot locations, shot counts in football-data.co.uk, unresolved team names); and the training vs holdout mix (club/international, draw share, priors used). Save it under `backend/reports/`. |
| **Values set by hand** | Fit them or justify them: the xG model's regularisation (0.20) by cross-validation on training shots; the default location for shots with no coordinates (count them first, and drop the rows if there are few); the formation-to-posture and position lookup tables (or drop postures, since their effects are within about 1 standard error of balanced); and the snapshot minutes (covered by items 3 and 5). |
| **13 shoot-outs** | martj42's international results repo has a `shootouts.csv` (winner and first shooter). Check it at the pinned commit and use it to fit the first-kicker advantage on hundreds of shoot-outs. Kick conversion can stay on StatsBomb kicks plus the in-match penalty rate. |
| **Single-team seasons in training** | Leverkusen 2023/24 and Arsenal 2003/04 (both unbeaten title seasons) feed the xG model, the shot-count xG estimate and the penalty rate. Refit without them and report the difference; drop them if it is beyond noise. |
| **Stoppage data is old** | The stoppage figures (mean 4.0') come mostly from 2015/16–2022 matches. Stoppage has been longer since 2022/23. Refit the stoppage table and goal-timing shares on recent matches: finished ESPN matches (final clocks) or the prospective ledger. **Stoppage table done in PR D:** 7,786 ESPN matches of 2024/25, mean 6.1' (`espn_scoreboards.final_stoppage`). One table for all competitions: per-competition tables gained almost nothing (error 2.40 → 2.38 minutes). On 2025/26 matches the old table was 2.0 minutes short on average, the new one is unbiased. |
| **The pre-match prior can change mid-match** | A feed match's pre-match rates are worked out again on every poll: `managed_from_external` takes `lambda_*_pre` from the new fixture. They change without any match event when the rating index finishes loading after a cold start (fallback to rated). They also change when the hourly standings cache refreshes with other results from the same day (standings tier only), and when the match ends: a finished match never uses standings, so it drops from standings to the fallback. Each time, the live probability moves and the whole chart is redrawn. Fix: once a match has kicked off, keep the prior from `existing`. Allow only an upgrade from the fallback, and say so in the headline. |

### As implemented (branch `fix/live-lower-priority`)

- **The prior is kept once a match has kicked off.** `live_feed_ingestor._pre_match_rates`: before kick-off the prior
  follows each poll. After it, the match keeps its rates, with one exception: a fallback prior is replaced by a rated
  one (the index finished loading). The headline then says "updated at 25' (was the league average)".
  `ManagedMatch.prior_upgraded_at` keeps that minute. A switch from football-data.org to ESPN keeps the rates too.
  Three tests in `test_live_feed_history.py`; two fail on the old code.
- **Goal-timing shares from recent matches.** `espn_scoreboards.goal_timing` bins the goals of the 2024/25 ESPN
  matches the way the fit bins StatsBomb goals: "67'" is the 66th minute; a goal at "45'+k'" counts in 40'–45',
  and one at "90'+k'" in second-half stoppage. It counts only matches with a recorded final clock whose listed goals
  give the score: 7,776 matches, 21,168 goals.
  - The app serves these shares. As with the stoppage table, training rows keep their own era's shares
    (`inplay_fit.training_era`), so the game-state effects are fitted on the shares their matches were played with.
  - Goals per stoppage minute stay at the training value: 0.0131 ± 0.0003 in 2024/25 against 0.0137 ± 0.0009, which
    is within noise, as PR D found. The fit now applies that as a rule (`served_stoppage_weight`): the recent value
    is served only when it differs by more than 2 standard errors. A first version of this PR served 0.0131 anyway.
    On the feed replay, that alone made win/draw/loss worse at 80'–90' (+0.0003 ± 0.0001) and in stoppage
    (+0.0006 ± 0.0001). The replay was seen before the rule was written down, so this decision is not blind to it.
  - Why: on 2025/26 matches (not used), the share of goals still to come at 60' is 0.388 ± 0.003. The shipped
    shares said 0.410; the 2024/25 shares say 0.390. At 45': 0.555 actual, 0.574 shipped, 0.553 new. 40'–45' is
    9.0% of goals in 2024/25 (9.4% in 2025/26), against 7.6%; 80'–85' is 5.5–5.7%, against 6.6%.
  - Results, against PR D on the same matches and priors (log-loss, new minus old, clustered by match; negative is
    better). The stoppage checkpoints do not change, since the shares end at 90'.

    | Test | Matches | Win/draw/loss | Exact score | Over/under 2.5 |
    |---|---|---|---|---|
    | Old holdout (reused), 0'–75' | 138 | −0.0007 ± 0.0008 | −0.0006 ± 0.0019 | −0.0005 ± 0.0015 |
    | Old holdout (reused), 80'–90' | 138 | +0.0005 ± 0.0007 | +0.0003 ± 0.0011 | −0.0004 ± 0.0006 |
    | Club holdout, 0'–75' | 351 | −0.0005 ± 0.0004 | −0.0022 ± 0.0014 | −0.0014 ± 0.0009 |
    | Club holdout, 80'–90' | 351 | −0.0002 ± 0.0003 | −0.0016 ± 0.0007 | −0.0007 ± 0.0004 |
    | ESPN feed replay, 0'–75' | 15,256 | +0.0001 ± 0.0001 | −0.0006 ± 0.0002 | −0.0002 ± 0.0001 |
    | ESPN feed replay, 80'–90' | 15,256 | +0.0001 ± 0.0000 | −0.0005 ± 0.0001 | −0.0002 ± 0.0000 |

    Late goals per team on the feed replay's 2025/26 matches (actual minus predicted; the 2024/25 matches set the
    shares). The mean absolute error of the nine cells drops from 0.023 to 0.015:

    | From | Leading: PR D → PR E | Level | Trailing |
    |---|---|---|---|
    | 60' | −0.047 → −0.021 (± 0.010) | −0.027 → −0.003 (± 0.010) | −0.005 → +0.018 (± 0.010) |
    | 75' | −0.053 → −0.029 (± 0.008) | −0.012 → +0.008 (± 0.008) | −0.012 → +0.007 (± 0.007) |
    | 85' | −0.038 → −0.038 (± 0.006) | +0.009 → +0.010 (± 0.007) | +0.005 → +0.006 (± 0.006) |

  - What is left is the game state, not the timing. Leaders from 75' still score less than predicted (−0.029 and
    −0.038, 4 and 7 standard errors), while level and trailing teams are within 2. The 2015/16–2022 training matches
    don't show this. From kick-off the model predicts slightly too few goals (+0.035 ± 0.010 per match), and from 45'
    every state is now within 1.6 standard errors. A next step would be to fit the game-state effects on recent feed
    matches: score, clock and red cards are enough for them.
- **Values set by hand.**
  - The xG model's regularisation is chosen by 5-fold cross-validation on the training shots, folds grouped by
    match (`choose_xg_l2`, grid 0 to 100). Out of fold the log-loss per shot is flat from 0 to 1 (0.267255) and
    worse from 10 on (+0.00003 at 10, +0.0012 at 100). The fit takes the smallest strength that ties the best:
    0, no regularisation. The xG test scores did not change (3,304 holdout shots: ROC-AUC 0.7417, Brier 0.0705). The table is stored as `shot_xg_logistic.l2_cross_validation`.
  - Shots with no coordinates: none in any corpus season. Such a shot is now left out of the xG rows (counted as
    `shots_without_location`) instead of being put at (108, 40).
  - Postures: each posture's fitted scoring and conceding rates, against balanced formations: low block
    0.985 ± 0.034 and 1.000 ± 0.032, high press 1.034 ± 0.021 and 1.015 ± 0.020. All within noise. The postures
    are only used in the coach lab, and nothing was changed in PR E: dropping them was the owner's decision.
  - **Postures dropped (PR H, branch `fix/live-drop-postures`).** The owner chose this on 2026-12-18.
    - **Removed from the coach lab:** the three posture cards, the recommended posture, and the "optimal pivot"
      curve with its lockdown minute. They were all built on the posture multipliers.
    - **Removed from the fit and the parameters:** the formation-to-posture table and the posture fit, and
      `formation_postures` from `calibrated_params.json` (both copies) and from the calibration report.
    - **The coach call now names the best substitution** and what it does to the win chance (the chance to
      qualify in a knockout tie). It says so when no substitution helps, or when the feed gives no line-up. The
      broadcast desk's coach card shows that change in place of the posture's name.
    - **The panel** shows the baseline win / draw / loss (or the chance to qualify) next to the call, since the
      posture cards no longer show it.
    - **Offline engine:** the same changes, so the dashboard reads the same when the backend is down.
  - The position tables (`normalize_pos`, `_normalize_espn_pos`) only map each feed's position names onto the
    app's roles. Nothing in them is fitted, so there is nothing to fit.
- **Shoot-outs.** `shootouts.csv` at the pinned commit has 734 shoot-outs, 268 with a first shooter. The fit counts
  those whose first shooter and winner are one of the two teams, before 2023 (the international validation's end):
  the first-kicking team won 0.543 ± 0.036 of 197. From 2023: 0.479 ± 0.059 of 71. Stored as `shootout_fit.first_kicker`. The 13
  StatsBomb shoot-outs gave 0.46. The app does not use the figure: its shoot-out model is symmetric.
- **Single-team seasons.** Kept: leaving them out changes nothing beyond noise. Their 1,826 shots: the xG model's holdout log-loss without them minus with them is
  −0.00008 ± 0.00005. The penalty rate is 0.751 with them (374 of 498) and 0.743 without; they scored 18 of 19.
  The shot-count xG estimate does not change (0.193 per shot on target, 0.053 per other shot). Stored as
  `shot_xg_logistic.single_team_seasons`.
- **EDA.** `scripts/eda_report.py` writes `backend/reports/eda.md`: results, goals, stoppage and goal timing by
  StatsBomb competition and by ESPN competition and season; the training vs holdout mix; missing shot counts per
  football-data.co.uk division; and the feed team names the ratings data don't resolve. Nothing in it chose a
  setting.
- **Found by the EDA: ESPN club names the ratings did not resolve.** Flamengo, Botafogo, Braga, Sheffield Wednesday,
  Oxford United, LAFC, LA Galaxy, Estudiantes, Charleroi and many more got the league-average prior. The
  fixture-matching alias learner (`club_ratings.learn_aliases_from_fixtures`) found the right club for them, then
  dropped it, for two reasons:
  - It divided the winning club's votes by all candidate votes. On a busy matchday several results share the date
    and score, so a club with a full season of matches (Sheffield Wednesday: 46 of 46) fell below the 60% purity.
    It now divides by the name's fixtures that match any result.
  - It assigned ids one-to-one, which dropped a club's second spelling ("Tottenham Hotspur FC" once "Tottenham
    Hotspur" had the id). Every id that had several names was the same club, so several names may now share an id.
  - The fit also learns from ESPN's own names: the 2024/25 league scoreboards, short and full names (not 2025/26,
    whose matches are the feed replay's test).
  - Aliases: 461 → 952 (138 StatsBomb, 567 openfootball and 477 ESPN names). No existing alias was lost or changed.
    The European cups still have no unmatched club name; the fit's club tests did not move.
  - On the feed replay, 2,045 matches moved from the league average to club ratings (fallback priors: 4,094 →
    2,045). With the same in-play model, on the 2,059 matches whose prior changed:

    | Matches | Win/draw/loss, 0'–75' | Exact score, 0'–75' |
    |---|---|---|
    | All (2,059) | 0.879 → 0.852 (−0.027 ± 0.005) | −0.057 ± 0.007 |
    | 2025/26, not used to learn the names (945) | 0.862 → 0.833 (−0.029 ± 0.007) | −0.064 ± 0.010 |
    | 2024/25 (1,114) | 0.893 → 0.868 (−0.026 ± 0.006) | −0.051 ± 0.009 |

    At 0' the gain is −0.043 ± 0.007. On the whole replay, 0'–75' improves by 0.004.

## 13. Late leaders score less than the game-state effects say

Found by item 12's refit (PR E).

### What happens

On the feed replay's 2025/26 matches, a team leading by one goal scores fewer late goals than predicted: −0.029 ±
0.008 goals from 75', −0.038 ± 0.006 from 85'. Level and trailing teams are within 2 standard errors. The six
game-state effects (`inplay_model._game_state_factors`) are fitted on the 2015/16–2022 StatsBomb matches, where a
late one-goal leader scores at about its normal rate (`lead1_counter_late` +0.08). The goal timing is no longer the
cause: item 12 fitted it on 2024/25.

### What was measured (before writing this item)

The feed replay's rows carry score, clock and red cards only, so κ, momentum and possession do not act on them; the
game-state effects do. Scratch experiment: the six effects refitted on the 2024/25 matches (7,813, final-score
likelihood, temperature 1, the rest as served), then the temperatures.

- **Fitted values:** late one-goal leader −0.10 (served +0.08), late one-goal trailer +0.11 (+0.02), two-goal
  leader −0.09 (−0.06), two-goal trailer +0.05 (+0.08). The fold standard deviations are 0.006–0.022.
- **Cross-validation on 2024/25, out of fold:** mixed.
  - From 80': win/draw/loss −0.0001 ± 0.0002, exact score −0.0007 ± 0.0004.
  - 0'–75': win/draw/loss +0.0001 ± 0.0001, exact score +0.0004 ± 0.0002.
  - In 2024/25 the served effects already fit the leaders better (−0.021 from 85').
  - Refitting the temperatures alone gains nothing.
- **2025/26 (fitted on 2024/25, served to the next season):** better everywhere.
  - 80'–90': win/draw/loss −0.0007 ± 0.0002, exact score −0.0022 ± 0.0004.
  - Stoppage: win/draw/loss −0.0005 ± 0.0002.
  - 0'–75': win/draw/loss −0.0001 ± 0.0001.
  - Leaders from 85': −0.038 → −0.018.
- These matches have now been seen, so neither season can decide. The matches played since July 2026 are not in
  the replay and have not been looked at; they decide.

### The test, fixed before looking at it

- **Candidate:** the six game-state effects by maximum final-score likelihood on the feed-replay rows after
  kick-off of all 15,256 matches (August 2024 – June 2026), at temperature 1, the rest as served. Then the three
  temperatures by the same likelihood on all those rows (the in-play fit's two steps, item 3).
- **Test matches:** the finished matches of the followed competitions from 2026-07-01 to 2026-12-17, replayed as the
  feed replay does (served prior from results before kick-off, score, clock and red cards, stoppage checkpoints
  from the final clocks). Downloaded only after this section was written.
- **Ship it if,** against the served model on the same rows (clustered by match):
  - win/draw/loss is no worse by more than one standard error at 0'–75', 80'–90' and in stoppage;
  - exact score is better by more than one standard error at 80'–90';
  - the leading team's late goals from 75' and 85' are closer to the actual.
- **Report only:** the StatsBomb holdouts with full data and with ESPN-like inputs. The effects would also apply to
  ESPN matches with live counts, whose shot evidence already lowers a leader that stops shooting.
- If it fails, the item is closed as measured and not built.

### Result: not built (one criterion failed)

The candidate: late one-goal leader −0.137, late trailer +0.146, two-goal leader −0.116, two-goal trailer +0.037,
early leader −0.037, trailer +0.062; temperatures 1.003, 0.997, 0.993. Test: 3,616 matches, 16 July to 17 December
2026, run once.

| Checkpoints | Win/draw/loss | Exact score | Over/under 2.5 |
|---|---|---|---|
| 0'–75' | −0.0003 ± 0.0001 | −0.0017 ± 0.0003 | −0.0010 ± 0.0002 |
| 80'–90' | −0.0006 ± 0.0005 | −0.0016 ± 0.0008 | −0.0001 ± 0.0002 |
| Stoppage (3,585 matches) | −0.0001 ± 0.0004 | −0.0011 ± 0.0007 | −0.0002 ± 0.0001 |

- **Win/draw/loss no worse by more than one standard error:** met (all better or level).
- **Exact score better by more than one standard error at 80'–90':** met (2 standard errors).
- **The leading team's late goals closer to the actual:** met from 85' (−0.023 → −0.000 ± 0.008), **failed from
  75'** (+0.004 → +0.030 ± 0.011). This season every state scores more than predicted from 60' (+0.06 to +0.07
  goals per team), so lowering the leader's late rate leaves leaders further under at 75'.
- **Report only, StatsBomb holdouts:**
  - Old holdout: 0'–75' +0.0007 ± 0.0007; 80'–90' −0.0047 ± 0.0027; stoppage −0.0048 ± 0.0024.
  - Club holdout: +0.0004 ± 0.0004, +0.0004 ± 0.0013 and +0.0012 ± 0.0009.
  - ESPN-like inputs move exactly as full data does, so there is no sign that the live counts double the effect.

**A second run, and why.** The run above used the fit's cached club results, which end with 2025/26
(`FD_LAST_SEASON`). The app downloads results up to the day before (`load_club_ratings_index`), so that run's priors
were not the served ones the test called for. The test was run again with the app's own loaders, which gave
results to 2026-12-16 and the latest internationals, still using only results before each kick-off. Same
candidate, same matches:
- 0'–75': win/draw/loss −0.0002 ± 0.0001, exact score −0.0013 ± 0.0003;
- 80'–90': win/draw/loss −0.0006 ± 0.0005, exact score −0.0019 ± 0.0008;
- stoppage: win/draw/loss −0.0001 ± 0.0004, exact score −0.0012 ± 0.0007;
- leaders' late goals: from 85', −0.027 → −0.004; from 75', −0.002 → +0.025 ± 0.011, still failing.

The verdict is the same.

By the rule above the item is closed as measured and not built. Every log-loss in the test improved, so shipping
it anyway is the owner's call; this section does not make it. The candidate is reproducible from the scratch
experiment described above (fit on the August 2024 – June 2026 feed replay). **The owner chose not to ship it
(2026-12-18).**

Both runs found the same thing behind the 75' miss: in 2026/27 every state scores more than predicted. That is
item 14.

---

## 14. Scoring rose in 2026/27 and the priors lag behind

Found while testing item 13. Measured and not built (see the result below).

### What happens

- **More goals in July – December 2026, in almost every league,** in two independent sources:
  - football-data.co.uk (29 divisions): 2.94 goals per match, against 2.72 and 2.68 in the same months of 2025 and
    2024 (4,534, 4,574 and 4,625 matches);
  - ESPN's scoreboards (the followed competitions): 2.96 against 2.72.
  - For example: Serie A 2.33 → 3.07, La Liga 2.56 → 3.06, Eredivisie 3.28 → 3.73, Belgium 2.51 → 3.15, Turkey
    2.56 → 3.05, Europa League 2.69 → 3.16. The cause is not in the data; a change that hits every league at once,
    such as a law change, would look like this.
- **The served prior lags.** With results up to the day before (the app's own loaders), it predicts 0.24 ± 0.03
  goals per match too few on the 2026/27 feed matches: 2.69 against 2.96. It was +0.04 in 2024/25 and +0.07 in
  2025/26.
  - The club ratings weight results with a 270-day half-life, so a change at the start of a season takes most of
    the season to show.
  - Draws are over-predicted: 25.4% against 24.1%.

### What it costs

An illustration only, which chooses nothing: the served priors scaled by the season's own ratio of actual to
predicted goals (1.089) on the 2026/27 feed matches.

| Checkpoints | Win/draw/loss | Exact score | Over/under 2.5 |
|---|---|---|---|
| 0' | −0.0005 ± 0.0006 | −0.0107 ± 0.0025 | −0.0080 ± 0.0019 |
| 0'–75' | −0.0010 ± 0.0005 | −0.0062 ± 0.0017 | −0.0043 ± 0.0013 |
| 80'–90' | −0.0007 ± 0.0004 | +0.0025 ± 0.0007 | +0.0002 ± 0.0004 |

That is several times item 13's gain on the score markets. Late, the exact score gets worse, so a fix has to be
judged at every minute, not only at kick-off.

### Fix (proposed)

- Add a current-season goal level per division, from results before kick-off, shrunk towards the ratings' own
  level.
- Choose its weight on the club validation seasons (2010–2015) like the other club settings.
- Test it on 2016–2026 and on the 2026/27 matches, at every checkpoint.
- National teams and the fallback would need the same check.
- The fit's cached club results end with 2025/26 (`FD_LAST_SEASON`). The fit would have to fetch the current season
  too, as the app does.

### The test, fixed before looking at it

Written on 2026-12-18, before any of the runs below.

**The candidate.** Both rates of a club fixture are multiplied by its division's level factor m (with two
divisions, the mean of their log m, as for the bases):

    m = (S_goals + κ) / (S_expected + κ)

- S_goals: goals in the division's matches before kick-off, each weighted 0.5^(age / h).
- S_expected: the goals the club ratings fit for that kick-off expects in the same matches (its own fitted rates).
  The ratings weight results with a 270-day half-life, so the two sums agree while the level is steady. A shorter
  h sees a change sooner.
- κ, in goals, pulls m towards 1 where a division has few recent matches.
- Settings tried: h of 30, 60, 120 or 240 days; κ of 30, 100, 300 or 1,000 goals.
- European cups get a factor from their own matches the same way. They are reported, not tested, as in the fit's
  other club tests.

**The data.** All rated as the app rates them, with the served club settings (refitted weekly, as the fit's club
checks do):
- validation: league matches from 2010-07-01 to 2015-06-30;
- test 1: league matches from 2016-07-01 to 2026-06-30;
- test 2: league matches from 2026-07-01 to 2026-12-17, downloaded for this test (the fit's cache stops in June
  2026);
- test 3, the feed matches of 2026/27 at every checkpoint, only if tests 1 and 2 pass.

**Scores.** Exact score, win/draw/loss and over/under 2.5 log-loss, from Dixon–Coles with the served ρ. Errors
are clustered by division and season, since a level is shared within one.

**The choice.** The (h, κ) with the lowest exact-score log-loss in validation.

**Ship criteria, all required:**
1. Validation: the exact-score gain is more than 2 SE.
2. Test 1: the exact-score and over/under gains are above 0, and win/draw/loss is not worse by more than 2 SE.
3. Test 2: the exact-score gain is above 0.
4. Test 3, after refitting the in-play model on the 2024/25–2025/26 feed replay with the corrected priors (as the
   fit would): at 0'–75', exact score and win/draw/loss gain; at 80'–90' and in stoppage time, neither is worse by
   more than 2 SE. Both runs are compared with the served model and served priors.

**Already seen:** the July–December goals per match by division for 2024 to 2026 (above), which is part of test 2,
and the ×1.089 illustration on test 3's matches. No division levels from 2010 to 2026 had been looked at.

### Result: not built (criterion 1 failed)

Run on 2026-12-18 as a scratch experiment: the served club prior walked forward with weekly refits over 41,171
validation, 95,469 test 1 and 4,515 test 2 league matches.

- **Validation.** Every setting predicted exact scores worse than no factor, by 0.00001 (h 240 days, κ 1,000) to
  0.0026 (h 30 days, κ 30). The choice, h 240 days with κ 1,000, is close to no factor at all. Criterion 1
  failed, so tests 3 and 4 were not run.
- **The tests, with that choice.** Exact score gained +0.00002 ± 0.00001 on test 1 and +0.00015 ± 0.00005 on
  test 2: too little to matter.
- **Check.** At the ratings' own 270-day half-life the two sums agreed, to within 7·10⁻⁵ at worst, as they
  should.

Information only, looked at after the verdict:
- **This season is unusual.** From 2010/11 to 2025/26, the served club prior's goal bias per season, all leagues
  pooled, stayed between −0.03 and +0.07 goals per match. 2026/27 so far is +0.15 ± 0.04 (2.94 against 2.79),
  the largest of the 16 seasons.
- **Short half-lives would have helped this season only.** On test 2, h of 30–60 days with κ of 30–100 gains
  about +0.003 in exact score. In normal seasons the same settings cost 0.001–0.0026, because a division's recent
  goals are mostly noise.

So a factor per division costs in normal seasons and helps only in a rare shift like this one. A factor pooled
over all leagues would carry less noise, since this shift hit almost every league at once. But it has no clean
test left: what suggested it, and test 2, have both been seen. Only matches from 2026-12-19 on could test it.

The options, for the owner:
- leave it: the ratings catch up as the season goes (on these matches the served level already rose from 2.70
  to 2.79 goals per match);
- fix a pooled factor's test now and run it on matches from 2026-12-19 on;
- ship a short per-division factor anyway, accepting its cost in normal seasons.

**The owner chose to leave it (2026-12-18).**

---

## 15. The live scorecard is below the league average at 75'–90'

Investigated on 2026-12-30. Nothing in the model, its features, its settings or its scores was changed.

### What the scorecard showed

On 2026-12-30, for kick-offs from 18 to 29 December (1,454 in-play predictions, 177 matches), the app was better than
the league-average baseline up to 75' and worse at 75'–90': a Brier gain of −0.0115 ± 0.0044 (236 predictions,
132 matches). In stoppage it was level within the noise (−0.0022 ± 0.0018). The baseline is the same engine with the
same score, clock and red cards. It differs in two things: it uses league-average pre-match rates, and no live
statistics.

### How it was checked

- **Live matches rebuilt.** The 178 finished matches of those days, and the 3,616 from July to 17 December 2026, were
  rebuilt from ESPN: goals and red cards from the scoreboards, shots from the timed commentary, one forecast every
  five minutes.
- **Same pre-match rates as the server.** With the app's own loaders, the rates equal the server's on 56 of the 57
  matches that could be compared; the other one differs by 0.02 goals.
- **Longer comparison.** The feed replay (item 5) with score, clock and red cards only, plus the 2026 matches: 18,872
  matches from August 2024 to 17 December 2026, with the results known before each kick-off. The settings of the
  club ratings were chosen on matches before July 2016.

### What was measured

Brier gain over the league average at 75'–90' (positive: the app is better; standard errors clustered by match):

| Part | 18–29 December, 178 matches | July – 17 December, 2,868 matches with every shot timed |
|---|---|---|
| App in total | −0.0061 ± 0.0028 | +0.0053 ± 0.0010 |
| Team ratings | −0.0053 ± 0.0025 | +0.0048 ± 0.0009 |
| Shot counts | +0.0004 ± 0.0008 | +0.0003 ± 0.0002 |
| Possession | −0.0013 ± 0.0007 | +0.0002 ± 0.0002 |

- **It comes from the results, not from the live data.** Most of the dip is there with the score, clock and red cards
  alone. A team led at 77.5' in 130 of the 178 matches; 21 of them did not win, against 13.4 expected.
- **Over the 28 months the team ratings help at 75'–90':** +0.0028 ± 0.0004.
- **A stretch like this is uncommon, not extraordinary.** Of all stretches of 178 consecutive matches in the 28 months,
  25% are below zero and 2% are as low as this one. Cut into 106 separate blocks, one is lower. That at least one of
  the six 15-minute groups falls this far below its own average happens in 4% of random sets of 178 matches.
- **There is no Christmas effect.** 18–29 December gave +0.0026 ± 0.0037 in 2024 and +0.0040 ± 0.0027 in 2025.
- **The model does not trust the ratings too much late on.** With weights from 0 to 1.5 on the team ratings at
  75'–90', the served weight of 1 has the lowest Brier score (the 28 months, 16,245 matches without a red card).

### What is not settled

- **This season alone.** Against July – 17 December 2026 only, whose average gain is higher, a random set of 178
  matches is this low about 4 times in 10,000. Something new in late December can't be ruled out.
- **The size.** The scorecard shows about twice the dip of the rebuild. Which moments it happened to record explains
  part of that: simulated, it gives −0.007, with a 95% range of −0.012 to −0.002. The rest was not explained; the
  single predictions are only in the hosted database.
- **Approximations.** ESPN times no shots, or not all of them, for 53 of the 178 matches (Belgium, Japan, Scotland,
  Turkey, Saudi Arabia); their final totals were spread evenly over the match. Possession is the final figure, since
  ESPN gives no history. Neither affects the team-ratings row.
- **Leaders are rated slightly too high.** From August 2024 to June 2026, teams leading at 77.5' won 87.5% ± 0.3 of the
  time; the app says 88.7% and the league-average forecast 87.9%. This is the late-leader effect of item 13, whose fix
  failed its test.

### Conclusion

Leave the model as it is, and don't tune the late minutes on these 12 days. The long-run gain at 75'–90' is small next
to the spread between matches: at +0.0028, about 1,200 matches are needed before it stands two standard errors above
zero. Three in four matches played get a prediction in this group, so that is about 1,600 matches, or three and a half
months at the pace of late December. Look again in April 2027.

---

## How the problems were verified

The check scripts are throwaway files in the session scratchpad and may be cleaned up. They are easy to rebuild:

- **Extracting snapshots (20 s):** `extract_compact_match` from `scripts/fit_and_backtest.py` over the `train_full`
  and `test_full` seasons in the local StatsBomb cache.
- **Pre-match priors:** built the way the fit builds them. Club priors are read from `["priors"]` in
  `app/data/statsbomb_club_priors.json`. National teams use `InternationalPriorConfig.from_fitted` over the pinned
  results CSV. The resulting holdout log-loss of 0.8479 matches `calibrated_params.json` exactly, which confirms the
  check runs the same model as the fit.
- **Input levels (item 4):** each snapshot's live stats were stripped to what each feed provides, then run through
  `live_evidence`.
- **Bug 1:** reproduced through `managed_from_external` and `EvaluatedSnapshot`, which is the path the app serves.

Second review (2026-12-16):
- **Numbers:** the earlier check scripts were re-run on the saved snapshots (`train_full` and `test_full`). Every
  figure in items 1 and 3–7 came out the same. The full test suite still passes (225 tests).
- **Items 8–10:** reproduced through `managed_from_external` and `EvaluatedSnapshot` with hand-built fixtures, the same
  way as bug 1. For item 10, `parse_football_data_match` was also run once for each status.
- **ESPN payloads:** read live from `site.web.api.espn.com`:
  - the scoreboards of the default competitions (final clocks, and `status.clock` stopping at 5400 s);
  - 69 finished match summaries (key-event types, own-goal teams, event goals against the final score);
  - the standings of every default competition (empty for friendlies).
- **Not yet confirmed:**
  - ESPN's clock text at halftime (no match was live during the check);
  - what API-Football puts in `extra` (its documentation refuses automated access);
  - whether football-data.org uses `PAUSED` before extra time.
