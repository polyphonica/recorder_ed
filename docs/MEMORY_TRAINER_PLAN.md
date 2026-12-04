# Memory Trainer: Build Plan (Phase 1)

**Status:** Agreed; milestones 1–4 done and on production; milestone 5 (stage suggestions + last section first) built on branch `memory-trainer-m5` · **Date:** 2026-12-02 · **App:** new `apps/memory_trainer`

Product brief (aims, stages, requirements R1–R32, decisions): https://claude.ai/artifact/FVGnGQnNzGNRWB8qaR8iFf
This plan covers *how* to build phase 1. Requirement numbers (R…) refer to the brief.

## Summary

A private-teaching tool that plays a piece from separate part files and silences the pupil's part in gaps. The pupil fills each gap from memory over the accompaniment. Nine stages move the pupil from short answers in a run-through from the start to cold starts from any landmark.

The teacher sets a piece up from four Sibelius exports. The app reads the structure (repeats, D.S., rehearsal marks, "P" phrase marks) from the MusicXML and the timings from the MIDI. All of this was tested on 2 December 2026 with the Handel Allegro and the "Memoriser Test" score.

### What it reuses

| Existing piece | Used for |
|---|---|
| `apps/audioplayer/storage.py` `ProtectedPlayalongStorage` (signed, expiring links; X-Accel on prod) | Serving part audio privately. Files go under `audioplayer/memory_trainer/` so the existing `PROTECTED_PREFIX` check and `protected_file` view work unchanged |
| `apps/audioplayer/fields.py` validator + `convert_aiff_to_mp3` | Accepting AIFF/WAV/MP3 uploads (45 MB per file) |
| Celery + ffmpeg processing pattern from `apps/practice/tasks.py` | Transcoding parts and running the import in the background |
| `apps/practice/clips.py` `teacher_has_active_relationship` | Only pupils with an accepted, non-deleted lesson can be assigned |
| `SightReadingAssignment` / `QuizAssignmentForm` pattern (`student` + `child_profile`, `user_<id>` / `child_<id>` selection) | Assigning pieces to pupils, including child profiles |
| `audioplayer.Composer` | Composer field on a piece (optional FK) |
| `templates/base.html` namespace list (line ~388), Teacher Resources dropdown (~421), student nav (~439) | Navigation |

### What it does not reuse

- **The play-along player** (`audio_player.js`, built on waveform-playlist). It can't silence one part at sample-exact times or schedule fades. The trainer gets its own small Web Audio player.
- **Play-along models.** Memory Trainer pieces are kept separate (R30) and belong to one teacher (R29).

---

## Data model

```
MemoryPiece          (UUID pk)
  teacher            FK User
  title, composer    (FK audioplayer.Composer, optional), notes
  midi_file          private storage, server-side only
  musicxml_file      private storage, server-side only
  last_section_first bool (R24)
  landmark_names     JSON  {"A": "Opening", "C": "Theme returns"}   teacher renames (R4)
  status             processing | ready | error
  structure          JSON  result of the import (below)
  import_report      JSON  counts, warnings, errors shown on the check page
  revision           int   bumped on every successful re-import
  created_at, updated_at

MemoryPart
  piece              FK
  name               "Alto Recorder", "Piano", "Wood Block"
  role               pupil | accompaniment | click      (exactly one pupil, at most one click: R2)
  audio_file         processed file, ProtectedPlayalongStorage
  order

MemoryAssignment     (UUID pk)
  piece, teacher, student (FK User), child_profile (nullable)
  stage              1–9
  custom_settings    JSON, nullable: teacher's free settings instead of a named stage (R16)
  metronome          throughout | gaps | off, pupil's choice (R12); default throughout
  is_active, created_at

MemoryRun            (practice log: R25–R27)
  assignment         FK
  started_at, finished_at
  stage, settings    snapshot of what was played
  mode               run_through | section_start | cold_start
  start_landmark     label, e.g. "C" (blank for run-throughs)
  plan_seed          so a run can be replayed for debugging
  rating             solid | shaky | lost | null (abandoned)

MemoryStageChange
  assignment, from_stage, to_stage, changed_by (pupil | teacher), reason (suggested_up | suggested_down | teacher), at
```

`structure` holds everything the player needs, computed once at import:

```json
{
  "bars":      [{"n": 1, "written": "1", "pass": 1, "start": 0.0, "dur": 2.4, "time": "4/4"}, ...],
  "beats":     [0.0, 0.6, 1.2, ...],
  "landmarks": [{"label": "A", "written": "2", "occurrences": [{"bar": 2, "time": 2.4, "pass": 1}, ...]}],
  "phrases":   [{"written": "13", "beat_q": 1.0, "times": [41.817, 51.138]}],
  "sections":  ["A", "C", ...],
  "click_first_onset": 0.0,
  "duration":  58.6
}
```

Bars are in **played order** (R22). The pupil only ever sees landmark names (R32).

**Re-uploading** (fixing a phrase mark, say) updates the same piece: the import runs again and `revision` goes up. Assignments, stages and the practice log are attached to the piece and the pupil, not to bars, so they survive. Runs store the landmark *label*, so old log entries still read correctly.

---

## Import pipeline (Celery task `import_piece`)

Ports the scripts used in the tests (pure Python: no music library needed).

1. **Audio:** each uploaded part is converted with ffmpeg to mono 44.1 kHz (format: see Risks, spike 1). Every part must be the same length to the millisecond, or the import fails with a clear message.
2. **MIDI** (`score_import/midi.py`): tempo map (several tempo events at one tick: the last one wins), time signatures, length, notes per track.
3. **MusicXML** (`score_import/musicxml.py`): written bars and their lengths, repeats, 1st/2nd-time bars, segno / coda / D.S. / D.C. / To Coda / Fine (`<sound>` attributes), rehearsal marks, and "P" staff text on any staff (best on the pupil's, attached to the first note of the phrase) at its musical position (ignoring visual `<offset>`).
4. **Playing order** (`score_import/order.py`): unfold the repeats and jumps. Repeats are *not* taken again after a D.S./D.C. (Sibelius's behaviour still to be confirmed with D.C. al Fine).
5. **Cross-checks**, each failing the import with a readable message:
   - MusicXML unfolded length = MIDI length (quarters), within 0.01;
   - the pupil part's notes match bar for bar (the `check2.py` test);
   - the MIDI's first click lines up with the click audio's first onset (within 30 ms).
6. **Warnings** (piece still usable): no rehearsal marks; no "P" marks (gaps then fall back to rehearsal marks and every 2 bars); a "P" not on a pupil note.
7. Save `structure`, `import_report` and `status=ready`, then email the teacher only if it failed.

Unit tests use the real exports as fixtures (`apps/memory_trainer/tests/fixtures/`: the Memoriser Test and Allegro `.mid` and `.musicxml` files, under 600 KB together). Expected results are the ones verified on 2 December 2026, such as 113 played bars, 32 bars matching note for note, and "P" heard at 41.817 s and 51.138 s.

---

## Run plans (server side)

When the pupil presses Play, the browser POSTs to `runs/start/`. The server creates a `MemoryRun` and returns a **run plan**. The gap logic lives in Python, where it can be unit-tested; the player only carries it out.

```json
{
  "run_id": "…",
  "play_from": 37.2, "play_to": 58.6,
  "count_in": {"from": 35.4, "to": 37.2},
  "pupil_gain": [[37.2, 0], [41.817, 1], [44.6, 0], [47.1, 1]],
  "click_gain": [[37.2, 1], [41.817, 0], ...],
  "landmark_timeline": [[37.2, "B"], [44.0, "B, second time"]],
  "gap_countdowns": [{"from": 37.2, "to": 41.817, "bars": 2}]
}
```

### Rules (from the brief)

- **Segment:** stages 1–3 play the whole piece, or with `last_section_first` the current span (final section first, growing backwards as each span is rated solid). Stages 4–9 start at a randomly chosen section start (4–7) or landmark (8–9) and stop at the next landmark.
- **Lead-in** before the landmark, with all parts playing: 4 bars (stage 4), 1 bar (5–6), or none (7–9). With no lead-in, a count-in plays: the click part alone for one bar. In stages 4–9 the first gap starts at the landmark.
- **Gaps:**

| Level | Length | Share silenced | Starts | Ends |
|---|---|---|---|---|
| G1 | 1–2 bars | ~25% | phrase start | next phrase start |
| G2 | 2–4 bars | ~40% | phrase start | next phrase start |
| G3 | 2–4 bars | ~40% | any beat in a phrase | next phrase start |
| G4 | 4–8 bars | ~65% | any beat | next phrase start |
| Full | the whole segment | 100% | | |

- The audio always rejoins at a true phrase start, upbeats included (R6, R10).
- G1 never silences bars 1–2 or the final bar (R9).
- New random gap positions on every run (R8).
- **Fades:** 15 ms gain ramps at every gap edge, so there are no clicks.
- **Click part (metronome):** plays throughout by default. The pupil can set it to only during gaps, or off. It never drops out otherwise, and always plays a count-in.

### Stage suggestions (R18)

These are worked out from the runs, with nothing extra stored:
- **Up:** the last 3 rated runs at the current stage are all *solid* and fall on at least 2 different days.
- **Down:** the last 3 rated runs are all *lost*.

The pupil can accept; that writes a `MemoryStageChange` and updates the stage. The teacher can set any stage at any time.

---

## Player (new `static/js/memoriser-player.js`, Alpine component)

- Fetch and `decodeAudioData` each part into an `AudioBuffer`. Each part gets one `AudioBufferSourceNode` → `GainNode` → destination. All sources start together at the same `AudioContext` time with the same offset, so parts can't drift apart.
- Carry out `pupil_gain` / `click_gain` with `setValueAtTime` and `linearRampToValueAtTime`, scheduled in advance on the audio clock rather than with JavaScript timers.
- **Calibration:** after decoding, find the first onset in the click buffer and compare it with `structure.click_first_onset`. Any encoder delay (see Risks) is then subtracted from every scheduled time, on that device and in that browser.
- **Display**, using `requestAnimationFrame` on `ctx.currentTime`:
  - the current landmark name (big);
  - a "Your turn" state during gaps, with a countdown of bars left in the gap;
  - in count-in, the beat count.
  - No bar numbers for pupils (R32). Teachers can switch bar numbers on.
- **Screen Wake Lock** while playing, so phones don't sleep mid-run.
- **After a run:** three large buttons, *Solid / Shaky / Lost*, POSTed to `runs/<id>/rate/`. Then show any stage suggestion with *Move up* / *Stay*.
- **Teacher preview mode:** the same player on the check page. It offers "Play from here" for each landmark and phrase, and a "Try stage N" picker that plays a run plan without logging it.

---

## Screens and URLs (`app_name = 'memory_trainer'`, mounted at `memory-trainer/`)

| URL | Who | Purpose |
|---|---|---|
| `pieces/` | teacher | My Memory Trainer pieces (status, pupils assigned) |
| `pieces/new/`, `pieces/<uuid>/edit/` | teacher | Title, composer, MIDI, MusicXML, part files with role, last-section-first |
| `pieces/<uuid>/` | teacher | **Check page:** import report, bars written/played, tempo changes, landmarks (rename) and phrases with "Play from here", stage preview, assignments |
| `pieces/<uuid>/assign/` | teacher | Pick pupil (incl. child profiles, active relationship only), starting stage |
| `assignments/<uuid>/` | teacher | Pupil progress: stage, stage history, practice log, set stage or free settings |
| `my/` | pupil | My pieces: stage name, last practised, any suggestion waiting |
| `my/<uuid>/` | pupil | The player (mode follows the stage), metronome switch, recent runs |
| `runs/start/`, `runs/<id>/rate/`, `assignments/<uuid>/accept-suggestion/` | pupil (JSON POST) | Run plans, ratings, stage changes |
| `parts/<id>/audio/` | piece teacher or assigned pupil | Redirects to the part's signed link after an access check |

**Access:**
- Teacher views use the existing teacher mixins and `piece.teacher == request.user`.
- Pupil views check `assignment.student == request.user` and `is_active`.
- Run endpoints check the assignment's pupil.
- Part audio is only handed out after those checks.

**Navigation:** add `memory_trainer` to the `base.html` namespace list, "Memory Trainer" to the Teacher Resources dropdown, and "Memory Trainer" to the student nav next to Sight Reading. Use the `section-private-teaching` wrapper class.

---

## Milestones

Each milestone is one commit to `main` (one commit per feature) and is tested on staging before production.

1. **Player spike (de-risk first). Done 2 December 2026, results below.** A throwaway page that plays the Allegro and Memoriser Test parts with hard-coded gaps. Test on iPhone Safari, Android Chrome and desktop: memory use, sync, the encoder-delay calibration and fades. Decide the audio format (Risks 1–2).
2. **Import pipeline + teacher pages. Done 3 December 2026, notes below.** Models, upload form, Celery import, check page with report and landmark renaming, and parser unit tests with the fixtures.
3. **Run plans + teacher preview. Done 4 December 2026, notes below.** Gap generator with property tests: every gap ends on a phrase start, shares within ±10%, G1 rules, lead-ins. Wire the player into the check page.
4. **Assignments + pupil player + practice log. Built 4 December 2026 on branch `memory-trainer-m4`, notes below.** Assign flow, pupil list and player, ratings, run log, teacher progress page, navigation.
5. **Stage suggestions + last-section-first.** Suggestion logic and tests, accept flow, stage history. **Built 4 December 2026 on branch `memory-trainer-m5`, notes below.**
6. **Release.** Staging test with real pieces (and the deferred checks: D.C. al Fine, an upbeat opening bar, "P" inside a simple repeat), then deploy: `migrate`, restart gunicorn + celery.

---

## Milestone 1 results (2 December 2026)

Test page: the written-out Handel Allegro (3 mono parts, 2 min 48 s) played with fixed 2-bar gaps every 4 bars, 15 ms fades, and a one-bar count-in when starting mid-piece. "Delay" is the click part's first onset after decoding, compared with the original AIFF. ffmpeg on the server decodes all three formats sample-exact.

| Browser | AAC delay / length | MP3 delay / length | FLAC delay / length | AAC decode per part |
|---|---|---|---|---|
| iPhone (Chrome, Apple engine) | 0 ms / exact | 13 ms / +32 ms | 0 ms / exact | 57–85 ms |
| Mac Safari | 0 ms / exact | 13 ms / +32 ms | not run | 1,034–1,465 ms |
| Mac Chrome | 0 ms / exact | 0 ms / exact | 0 ms / exact | 92–127 ms |
| Mac Firefox | not run | not run | 0 ms / exact | not run |

Download for the three parts: AAC 6 MB, MP3 8 MB, FLAC 17 MB. Decoded audio took 89–97 MB with no problems on the iPhone. All parts decoded to identical lengths in every browser.

Listening (iPhone, Mac Safari, Mac Chrome): no clicks at gap edges, parts stayed in sync to the end, count-in correct, iPhone played with the silent switch on (`navigator.audioSession.type = "playback"`).

Consequences for the build:
- **Format:** mono AAC at 96 kbps. MP3 is ruled out: Apple's decoders add 13 ms at the start and 32 ms at the end.
- **Decoding:** decode all parts in parallel (Safari on an Intel Mac took about 1.3 s per AAC part) and show "Preparing audio…" while it runs.
- **Silent switch:** set `navigator.audioSession.type = "playback"` before creating the AudioContext.
- **Calibration:** keep the click-onset check; it measured 0 ms for AAC everywhere tested, and it covers untested browsers such as Firefox's AAC decoder and Android.
- **Measuring sizes:** read an ArrayBuffer's size before `decodeAudioData`, because Firefox empties it.

## Milestone 2 notes (3 December 2026)

Built as planned (`apps/memory_trainer`: `score_import/`, `tasks.py`, teacher pages under `memory-trainer/pieces/`, 34 tests). Changes from the plan, and why:

- **Parts are uploaded one per request** on the check page, not all in one form: an uncompressed AIFF part is about 10 MB a minute and nginx allows 100 MB a request. The part name and role are worked out from Sibelius's file name ("… 01 Alto Recorder" → pupil's part) and can be changed.
- **Status "Needs part audio"** (`incomplete`) sits between processing and ready: the score has been read but there's no pupil part yet. Each successful import while parts arrive bumps `revision`.
- **Accompaniment is a warning, not required,** so test pieces with only recorder + click (the Memoriser Test) still work.
- **Note check is tolerant.** A bar passes if at least half its written notes sound at the right time (±0.03 crotchets) and pitch; extra MIDI notes are ignored. Exact matching failed 4 Allegro bars because MusicXML rounds triplets (42/43 divisions); trills would fail it too.
- **Click check lines up the whole pattern, not the first onset.** The Memoriser Test audio has Sibelius's one-bar count-in click rendered into *every* part (bar 1 is rests in the score). The import tries each early audio attack as the first MIDI click, keeps the offset that matches the most of the first 60 clicks (within 20 ms), and needs 80%. Real Memoriser Test audio: offset 0 ms, 100% matched. Clicks before the music give the teacher a warning to switch off the count-in click before exporting.
- **`structure.click_first_onset` is the audio time** of the first MIDI click as the server decodes the AAC, so the player (milestone 3) can compare its own decode with it, rather than with the MIDI time.
- **Landmarks = rehearsal marks + "P" phrase starts** (R4 "add landmarks"; stages 8–9 start from any landmark). Phrase landmarks are named after their section ("A, phrase 2") and can be renamed. Fallback phrases (no "P" marks) are not landmarks. A score with no rehearsal marks gets one "Start" section and a warning.
- **MIDI/MusicXML live in plain private storage** (`memory_trainer/<piece>/`); only converted part audio is under `audioplayer/memory_trainer/` for signed links. Originals are deleted after conversion.
- **Not in navigation yet** (milestone 4). Teachers reach it at `/memory-trainer/pieces/`.

## Milestone 3 notes (4 December 2026)

Built: `apps/memory_trainer/runplan.py` (stages, gap levels, `make_plan`), `GET pieces/<uuid>/preview-plan/?stage=&start=<key>|<pass>&metronome=&seed=` (teacher only, not logged), `static/js/memoriser-player.js` (`MemoriserEngine` + Alpine `memoriserPlayer`), and a "Try a stage" card on the check page. "Play from here" (landmarks and phrases) now uses the same player. 27 run-plan tests (rules checked over 40 seeds, on a made-up piece and both real exports) and 2 view tests. Checked in Mac Chrome with the Telemann Allegro: plans, display, gain automation rendered offline (fades end exactly on each gap edge; the rejoining note is at full volume), calibration 0 ms. **Not yet tried on an iPhone or in Safari:** do that on staging (playback works over HTTP).

Changes from the plan, and why:

- **The plan describes the run, not gain curves:** `play_from/play_to`, `start/end`, `lead_in`, `count_in`, `gaps` (with bar starts for the countdown), `metronome`, `landmarks`. The player works out each part's gain from these. That keeps one definition of who is heard when (accompaniment always, except in a count-in).
- **The audio rejoins at phrase starts *and* rehearsal marks** (R7), and at the end of the stretch being played.
- **Phrases that don't fit a gap level are snapped to the nearest span (R23) only where needed:** for the first gap of a landmark start, or when no phrase in the stretch fits at all (sparse "P" marks). Otherwise a 4-bar phrase would be silenced whole at G1.
- **At least 1 bar of the pupil's part between gaps.**
- **Stages 4–9 play from the landmark to the next one (a section for 4–7, any landmark for 8–9) at least 4 bars on (8 for G4), plus 1 bar after it,** so the pupil hears the audio rejoin. In stages 4–9 the first gap always starts at the landmark.
- **Lead-ins start on a bar line**: 4 (or 1) whole bars before the bar holding the landmark, more when the landmark is mid-bar.
- **Count-in:** the click part's own bar before the landmark (right tempo and metre, and it leads into an upbeat). At time 0 there's no bar before, so the player makes the clicks itself (`synthetic`).
- **Variety (R8):** the generator tries up to 40 random fills and takes the first within 5 points of the target share. Always taking the closest gave the same gaps every run. G1 shares come out at about 20–25% on real pieces (R9 and phrase sizes limit it).
- **Audio is unlocked inside the click** (`unlock()`, before any `await`), because Safari only lets audio start within the user's gesture.
- **Calibration ignores differences under 12 ms**: the server's detector works in 10 ms windows, and a first click at 0 s was otherwise read as a 4 ms delay.
- **Last section first:** `make_plan(start_at=…)` already starts a stage 1–3 run-through at a section. Choosing which section from the pupil's ratings is milestone 5.
- **Deploy:** the new static file needs `collectstatic`.

## Milestone 4 notes (4 December 2026)

Built on branch `memory-trainer-m4` (staging only until tested): migration `0002_assignments_and_runs` (`MemoryAssignment`, `MemoryRun`, `MemoryStageChange`), assign page, a "Pupils" card on the check page, the teacher's progress page (stage or own settings, practice log, stage history, stop/restore access), the pupil's "My pieces" list and player, run start/rate and metronome endpoints, and `parts/<id>/audio/`. 22 new tests (87 in the app).

Changes from the plan, and why:

- **Pupils you can assign** are those with an accepted, non-deleted lesson with you (as for practice clips). A guardian's lessons cover each of their children, who are listed by name.
- **One active assignment per pupil and piece.** "Stop access" keeps the practice log, and the piece can be assigned again later.
- **Free settings that match a named stage are saved as that stage**, so the history stays readable.
- **Runs are logged when Play is pressed** (`MemoryRun`, no `finished_at`): a run with no rating was stopped or abandoned. The rating buttons appear when a run ends or is stopped.
- **Audio links go through `parts/<id>/audio/`**: it checks access, then redirects to a fresh signed link, so a player page left open past the 6–12 hour link lifetime still plays. The teacher's check page uses it too.
- **The student menu shows "Memory Trainer" only to pupils with an active piece** (a lazy context processor, so other pages don't query).
- **Pupils see** the stage name and a one-line description (`runplan.STAGE_HELP`), the teacher's note, the landmark name, "Your turn" with bars left, a progress bar (not the gap positions), and their last 10 runs. Never bar numbers (R32).
- **Child profiles:** the guardian's login practises; each child's piece is listed "for <first name>".
- **Finding a piece:** a staging test pupil couldn't find their piece from the menu link alone, so pupils with a piece also get a Memory Trainer button in their dashboard's Quick Actions, and an email when a piece is assigned.

## Milestone 5 notes (4 December 2026)

Migration `0003_suggestions_and_spans` (`MemoryAssignment.span_sections`, `MemoryRun.span`, three new stage-change reasons). Rules live in `apps/memory_trainer/progress.py`; 24 new tests in `tests/test_progress.py` (115 in the app).

**Suggestions (R18), as agreed:** move up after the last 3 rated runs at the stage are solid and fall on at least 2 days; move back one stage after 3 lost. Decided while building:

- Only runs since the latest stage change count, so a stage the teacher has just set isn't judged on older runs. Saving the stage form without changing it no longer records a change.
- "Stay here" is recorded in the history, and the next suggestion needs 3 fresh runs.
- No suggestions on the teacher's own settings, no move back from stage 1, no move up from stage 9.
- The pupil sees the offer straight after rating a run, and as a banner on their player until they answer it. The teacher's progress page says what the pupil is being offered.

**Last section first (R24), agreed with the user 4 December 2026:**

- Stage 1 starts at the final section; after **2 solid runs in a row** the section before is added, automatically (no question to the pupil). A shaky or lost run breaks the pair.
- Stages 2 and 3 use the whole piece.
- Move-up is only suggested once the span covers the whole piece.
- **Repeats:** the span grows through each section's *last* playing (Telemann Allegro: E, D, C, B, A, then the whole piece: 6 steps, not 11). From a section's last playing the span still includes everything after it, and a first-time start would add nothing new. A section in the first bar (after a count-in) counts as the beginning.
- **Finding the way in** (fixed after the first staging test, where runs from E started with bass alone): each part-way run has a **4-bar lead-in** with all parts, recorder included (`progress.SPAN_LEAD_IN_BARS`), and G1 keeps the recorder for the first 2 bars of the run as well as of the piece. A short last section then has little to silence (Telemann E: about 12%).
- The teacher's progress page shows the span and has "Back to the last section"; the pupil sees "Learning the end first: play from E to the end" in place of the stage description.

## Risks

1. **Encoder delay.** Resolved by milestone 1: AAC decodes with no delay in every browser tested. Calibration stays as a safety net.
2. **Phone memory.** Confirmed fine on an iPhone: 97 MB decoded for a 2 min 48 s piece in three parts. Much longer pieces are untested.
3. **Sibelius behaviour not yet seen:** D.C. al Fine, and repeats after a jump. The import cross-check (MIDI length vs unfolded score) catches any disagreement and tells the teacher, rather than playing wrong.
4. **Staging is plain HTTP.** Playback works over HTTP. Screen Wake Lock needs HTTPS, so it can only be tested on production; it degrades silently.

---

## Decisions (2 December 2026)

- **Name in the app:** "Memory Trainer".
- **Teacher notifications:** none for stage changes. Moves up (and down) show on the pupil's progress page only. Emails: a failed import (to the teacher), and a new piece (to the pupil, or a child's guardian; added 4 December 2026 after a staging test pupil couldn't find their piece).
- **Metronome:** plays throughout unless the pupil sets it to only during gaps, or off (decided after the iPhone test).
- **Audio format:** mono AAC (.m4a) at 96 kbps, with the click calibration kept as a safety net (milestone 1 results below).
- **No "P" marks:** gaps fall back to rehearsal marks plus every 2 bars. The check page shows this as a warning, not an error.

## Open questions

None for phase 1 at present.
