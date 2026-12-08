# Interval Training: scored levels — plan

Agreed 8 December 2026.

**Progress:** step 1 (levels and data) done 8 Dec 2026: `apps/aural_training/interval_levels.py`
(levels, pass mark, re-test rule, `learner_level_rows`), migration 0013 (`SkillProgress.passed_at`,
`interval.level1-10`, existing pupils' levels), `IntervalCore.buildTestRound`, progress API returns
`levels` and `test_level`. Step 2 (pupil page) done 8 Dec 2026: level list, Practise / Test,
10-question test with no hints, result with Try again / Practise / Next level, "Ready? Take the test"
after 5 right in a row, one re-test nudge at a time; Restart Level became "Restart score"
(practice only); migration 0014 lets sessions record levels up to 10.
Step 3 (teacher and overview) done 8 Dec 2026: `summary.py` uses the level rows (level n of 10,
levels passed, re-tests due, "stuck" after 2 failed tests); the teacher's progress page has a
Levels table (result, best test, tests, last passed; "Before tests" for levels passed the old
way); the lesson-page line and the pupil overview show "level n of 10" and any re-test due. The old
8-level `LEVEL_INTERVALS` / `_calculate_level` are gone, and the progress API no longer returns
`current_level` (`test_level` replaces it).
Step 4 (help and release) done on staging 8 Dec 2026: interval and teacher help articles, the
trainer doc, demo level results in `seed_help_demo`, two new screenshots (level list, test) and
three retaken. Level tests show only the explanation after each answer, not the memory tune.
**Released to production 8 Dec 2026** (`b299dae`; migrations 0013 and 0014 applied, help articles
synced). Step 5 done the same day: aural results deleted on production for every learner who had
any, so everyone starts from the beginning; saved voice and interval settings kept.

## What changes, in one paragraph

Progressive Interval Training keeps its levels, but a pupil no longer moves up
mid-flow after 5 right in a row. Each level has two parts: **Practise**
(today's training, with hints, unscored, as long as they like) and **Test**
(10 questions, no hints, 8 to pass). Passing a level's test saves the score
and unlocks the next level. This is the same pattern as Cadences, so pupils
already know it. Levels 7 and 8 are split so every level adds one interval
(10 levels in all).

## Decisions (8 Dec 2026)

| Question | Decision |
|---|---|
| Hints in the test | Off. **Show hint** and **Hear the scale** are hidden during a test. Practise keeps both. |
| Round size and pass mark | 10 questions, 8 to pass (as Cadences). The existing `PASS_FRACTION = 0.75` already means 8/10. |
| New interval in the test | At least 3 of the 10 questions are the level's new interval. Level 1 has two (P5, P8): at least 3 of each. |
| Level list | 10 levels, one new interval each from Level 2 on (see below). |
| Pupils already part-way through | Not sent back: levels below their current level count as passed, without a score. |
| Teacher view | Each level's result (passed or not, best x/10) on the progress page and at-a-glance, as Cadences. The per-interval accuracy table stays. |
| Drill and Explore | Unchanged; still limited to unlocked intervals. |
| Teacher unlocking levels | No. Teachers never need to unlock or skip levels; pupils move on only by passing tests. |
| Re-test after a long gap | Yes: see "Re-tests" below. |

## The levels

| Level | New interval | Intervals in the level |
|---|---|---|
| 1 | Perfect 5th, Octave | P5 P8 |
| 2 | Perfect 4th | + P4 |
| 3 | Major 3rd | + M3 |
| 4 | Minor 3rd | + m3 |
| 5 | Major 6th | + M6 |
| 6 | Major 2nd | + M2 |
| 7 | Minor 6th | + m6 |
| 8 | Minor 2nd | + m2 |
| 9 | Major 7th | + M7 |
| 10 | Minor 7th | + m7 (all 11) |

Levels 1–6 are the same as today. Old Level 7 (m6 + m2) becomes 7 and 8;
old Level 8 (M7 + m7) becomes 9 and 10.

## How a pupil uses it

1. The level list shows all 10 levels like Cadences: passed levels with a
   tick and best score, the current level open, later levels locked. A pupil
   can go back to any passed level to practise or re-take its test.
2. **Practise** works as Training Mode does now (Show hint, Hear the scale,
   explanation after each answer), but never levels up. After 5 right in a
   row it suggests: "Ready? Take the test."
3. **Test**: "Question 3 of 10", no hint buttons, the explanation still shown
   after each answer (it teaches, and the answer is already given). At the end:
   "8 out of 10 — passed! Level 5 unlocked" or "6 out of 10 — practise a
   bit more and try again", with **Try again**, **Practise** and **Next level**.
4. A test left halfway isn't saved (as Cadences).
5. Directions (up / down / together) follow the pupil's interval settings, in
   both Practise and Test.

## Re-tests

- A passed level asks for a re-test once **30 days** have gone by since it
  was last passed (one constant, easy to change).
- It's a prompt, not a lock: the level shows "Re-test due" (amber) instead of
  the green tick, and nothing above it is locked again. The pupil can keep
  working on their current level.
- The overview and the level list nudge the pupil to the oldest re-test due,
  one at a time ("Level 2 is due a re-test: 10 questions").
- Passing the re-test (8/10) restarts the 30 days and updates the best score.
  Failing it leaves the level passed and still due, with "Practise" offered.
- Teachers see "Re-test due" on a level, and whether the last re-test passed.
- Levels counted as passed by the migration start their 30 days from the day
  of the release, so existing pupils aren't all asked to re-test at once on
  day one.
- Needs one new field, `SkillProgress.passed_at` (when it was last passed),
  set by the skill-attempt API on a pass; `last_practised_at` alone isn't
  enough because a failed re-test also updates it. Cadences and Sing the
  Scale get the field too but don't use re-tests (could later).

## Data

- **Level results** use the existing generic `SkillProgress` (as Sing the
  Scale and Cadences): new skills `interval.level1` … `interval.level10` in
  `SKILL_CHOICES`, recorded through the existing skill-attempt API
  (score/max, best score, passed at 75%). No new model.
- **Unlocks**: passing level n's test sets `unlocked` on level n+1's new
  interval in `StudentIntervalProgress`, so Drill/Explore and the
  per-interval table keep working.
- **Per-interval accuracy**: answers in both Practise and Test still count
  towards each interval's attempts/correct, as now.
- **The current level** becomes "the first level not passed", worked out from
  `SkillProgress`, not from unlocked intervals. `LEVEL_INTERVALS` (Python, in
  `api/views.py`) and the JS `levels` list move to 10 levels and are kept in
  one place each side; `_calculate_level` and `summary.py` use passed levels.
- **Migration** (one schema migration for the choices, one data migration):
  for each learner (student, or student + child) with interval progress,
  find their current level from unlocked intervals under the *old* 8 levels,
  map it to the new 10, and create `interval.levelN` rows with
  `passed=True, best_score=0, max_score=0` for every level below it. Shown as
  "Passed" without a score. Mapping: old levels 1–6 → new 1–6; a pupil on old
  Level 7 (m6, m2 unlocked) → new levels 1–7 passed, now on level 8 (m2);
  a pupil on old Level 8 → new 1–9 passed, now on level 10. The reverse
  migration deletes `interval.*` rows.
- **Reset All** also clears the `interval.*` skill rows (Sing the Scale and
  Cadences untouched, as now).

## Teacher side

- Student progress page: a "Levels" row like Cadences (Level 1 ✓ 9/10,
  Level 2 ✓ Passed, Level 3 —, …) above the existing interval table.
- At-a-glance and the aural overview: "Intervals: level 4 of 10" and the
  levels-passed count, using the new rule.
- Shared aural tests (teacher-set) are separate and unchanged.

## Work, in milestones

1. **Levels and data**: 10-level list (JS + Python), new skills, migrations
   (with tests for the old→new mapping, children included), current-level
   rule, Reset All, `passed_at` and the 30-day re-test rule. Tests for round building (10 questions, ≥3 of the new
   interval, only the level's intervals).
2. **Pupil page**: level list, Practise / Test, test round with progress and
   no hints, results and unlocking, "Ready? Take the test" nudge. Restart
   Level becomes part of Practise only.
3. **Teacher and overview**: progress page, at-a-glance, overview, `summary.py`.
4. **Help and release**: update `docs/help/practice-learning/interval-training.md`
   (8 → 10 levels, practise and test, remove "5 right in a row"), the teacher
   article if it mentions levels, `docs/AURAL_TRAINER.md`; retake the
   interval screenshots; deploy to staging for you to try; production when
   you say (migration runs in `deploy.sh`).
5. **Fresh start on production** (decided 8 Dec): once all steps are built
   and tried on staging, delete the aural results of the one pupil on
   production who has used aural training, so she starts from Level 1.
   Results means interval progress, practice sessions, skill scores and
   practice days; her voice and interval settings stay. Staging's aural
   results were all deleted on 8 Dec so testing there starts from scratch.

Each milestone is one commit, checked on staging before the next. Every
edited JS file gets `node --check`, and the pages are opened in a browser on
staging to confirm no script errors.

## Open for later (not in this plan)

- Re-tests for Cadences and Sing the Scale, using the same `passed_at` field.
