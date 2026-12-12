# Aural Trainer — development notes

Last updated: 7 December 2026. Covers the work of 6–7 December 2026 (commits `3109787` to `9868794` on `main`).

This is the hand-over record for carrying on with the Aural Trainer from another machine. It covers what was built, why, how it's organised, how to test it, and what's still open.

---

## 1. What students see

`/aural-training/` has seven tabs (Overview and six parts, numbered 1–6 on the Overview cards; Melodies is part 3 since 12 Dec 2026). On a phone the tab bar scrolls sideways and starts scrolled to the open tab (9 Dec 2026). They come from the shared include `apps/aural_training/templates/aural_training/_tabs.html`:

| Tab | URL | Purpose |
|---|---|---|
| **Sing the Scale** | `/aural-training/scale/` | Learn to sing the major scale in a key that suits the student's voice |
| **Overview** | `/aural-training/` | Front page (`OverviewView`, `overview.html`): a card per part with the learner's progress (from `learner_aural_summary`), a **Carry on** button to the part practised last, "Start here" on Sing the Scale until a step is passed, and a count of test sets with tests (`visible_test_sets`). Added 7 Dec 2026 |
| **Intervals** | `/aural-training/intervals/` | Name intervals by ear. Not tied to the singing voice: random starting notes in the clef, starting notes and directions the learner chooses (Dec 2026 rework) |
| **Melodies** | `/aural-training/melodies/` | Hold a whole tune in your head: Which line?, Spot the change, Sing or play it back (added 12 Dec 2026, see §3c) |
| **Chords** | `/aural-training/chords/` | Name a chord by what it does in a major key: I, IV, V, then VI, II, V7 (added 9 Dec 2026, see §3a) |
| **Cadences** | `/aural-training/cadences/` | Recognise perfect, plagal, imperfect and interrupted cadences |
| **Aural Tests** | `/aural-training/tests/` | Teacher-uploaded audio tests (unchanged) |

The nav and the student dashboard link to the Overview (`aural_training:overview`). Intervals keeps the URL name `student_training`, now at `/aural-training/intervals/`. Nothing is locked. (Intervals used to show a "Start here: Sing the Scale" banner; removed in the 7 Dec 2026 rework.)

For guardians, every page has a **"Who is singing / practising?"** selector, `?child=<uuid>`. Progress and voice settings are kept separately for each child profile.

Each tab has its own reset, which clears only that tab:
- Sing the Scale: **Start again**, with an option to choose the voice and key again
- Intervals: **Reset All**
- Cadences: **Reset levels**, or **Reset this level** for one level (9 Dec 2026, user request: `progress/reset/` scope `cadences` with `level`; later levels stay open because a level is open if it's level 1, no higher than the highest passed + 1, or already tried). Chords got the same the same day (scope `chords` with `level`; `chord_levels.level_rows` and `recomputeOpen` in `chord-trainer.js` use the same open rule; hidden during a test)

---

## 2. Sing the Scale

**Why:** intervals are much easier once a student can sing up and down the major scale and count steps ("doh–re–mi–fa–soh is 5 notes, so a 5th"). The comfortable pitch depends on age and voice, so each student chooses their own key.

**Decisions agreed with the user:**
- the mic gives live feedback from the first release
- moveable-doh solfège (doh re mi fa soh la ti doh)
- Sing the Scale is recommended first, but nothing is locked

### Find your voice (one-off setup, can be changed any time)

| Voice card | Default doh |
|---|---|
| Child / unchanged voice | C4 (MIDI 60) |
| Higher voice | D4 (62) |
| Lower voice | A2 (45) |
| My voice is changing | G2 (43), with "first five notes" on |

- **Lower ▼ / Higher ▲** move the key a semitone at a time, between G2 and G4, and play the bottom and top doh.
- **Find my key with the mic:** the student sings a comfortable "ah" for 3 seconds. Doh is set to the median pitch minus 4 semitones.
- **"First five notes" mode** (doh to soh) is for narrow or changing voices.
- For a child profile under 12, Child is pre-selected. Otherwise the app asks.
- **Playing speed** (Slow / Steady / Quick = 1.2 / 0.9 / 0.6 s per note) is saved with the voice settings. Cadences uses the same setting.

### The steps (each unlocks the next)

1. **Listen and sing along:** the scale plays up and down and the note ladder lights up.
2. **Sing it going up:** the app plays doh, the student sings up, and each note turns green when held in tune.
3. **Sing it going down.**
4. **Doh and back, going up** (`scale.doh_up`): doh re doh mi … doh ti doh doh'. 6 scored notes: the final doh' is sung but not scored (decided 8 Dec 2026).
5. **Doh and back, going down** (`scale.doh_down`): doh doh' ti, doh la … doh re doh. 6 scored notes. The prompt plays doh then doh', and ti is stepped down to from doh' (a 7th up from the bottom doh was too hard to pitch; changed 8 Dec 2026). Five-note mode has no doh': doh soh doh fa … doh.
6. **From top doh** (`scale.top_doh`): doh' ti doh' la … doh' re doh. 7 scored notes. Not shown in five-note mode, where Jump becomes step 6.
7. **Jump to a note:** "Sing soh", 5 questions. The top doh is never asked, because singing the bottom doh would count for it. Jump does not ask notes from the top doh (decided 8 Dec 2026).

**Free sing (added 9 Dec 2026):** a button below the steps ("Any time", No score), never locked or saved. Plays doh, then lights the rung being sung until **Stop**. `AuralCore.placeSungNote(midi, tonic, fiveNote)` gives the nearest semitone (octave kept), solfa name or "between X and Y", and the rung; a doh above the bottom doh is doh' (a low voice an octave down stays on the bottom rung). `AuralCore.FreeSingTracker` adds a note to **Notes you've sung** (last 16) once held within 50 cents for 0.3 s; the same note counts again only after a 120 ms break or another note. In-between notes never count, and the pitch dot isn't shown green on them. Five-note mode: la and ti are named "(above the ladder)". Needs the mic; without it a message says so. Tested with a fake voice in Chromium (desktop and phone, five-note mode, mic refused).

**Doh and back (added 8 Dec 2026):** the patterns come from `AuralCore.anchorPattern(kind, fiveNote)`, which returns the scale degrees and which are scored. Only the notes leapt to count, not the anchor dohs. The mic folds octaves and can't tell doh from doh', so a doh' straight after a doh is never scored (doh up ends doh→doh' unscored; the others end re→doh). The learner sings unaided after the prompt note; **Listen first** plays the whole pattern with the ladder lit. Each note must be held in tune for 0.7 / 0.5 / 0.3 s (Slow / Steady / Quick; `ANCHOR_HOLD_MS`) before the next is asked for; the scale steps keep 0.3 s. An unscored doh lights soft green (`.rung.sung`) once sung, until the next note is sung. **The singer leads (8 Dec 2026):** after a note counts, `SequenceMatcher` listens for nothing more until the singer lets go of it (`awaitingRelease`): silence for 120 ms (`breakMs`), a move of more than 75 cents (`releaseCents`), or an octave jump. Only then does the page light the next note (amber `.rung.target`, with "Now sing mi!"); meanwhile it shows "Yes! re" and gives no tuning hints. So holding a note never counts the next one (this also covers doh doh'), and there's no pulse to keep up with. Skipping a forgotten doh needs the following note held for `skipHoldMs` (1 s in Doh and back, `SKIP_HOLD_MS`; the hold time elsewhere). Tested with a fake voice in Chromium: a legato scale with no breaths still scores 8/8. In five-note mode steps 4 and 5 run doh to soh (4 scored notes each).

**Existing learners:** anyone with a `scale.jump` record (passed or tried) has every step unlocked, so the new steps never block them (`reachedJumpBefore()` in `scale-trainer.js`). The teacher card and overview count steps from `learner_aural_summary()['scale_total']` (7, or 6 in five-note mode).

**Marking (mic):**
- within ±50 cents, held for 0.3 s (0.5 s in Jump)
- any octave counts
- singing the next note in tune marks a skipped note as missed, except when the next note is the one just sung (doh re **doh**): the singer must move off it first, or holding doh would skip the note in between
- 10 s with no progress ends the attempt
- a step passes at 75% (6/8, 6/7, 5/6, 3/4 or 4/5)

**Feedback:** "Nearly – try a little higher/lower" with an arrow.

**No mic** (refused, unsupported, or a page that isn't https): the app plays the right notes and the student taps **Yes, in tune / Not yet**.

**Privacy:** audio is analysed in the browser only (pitchy, McLeod pitch method). Only scores are saved, never recordings.

### Intervals (reworked 7 Dec 2026)

Exams (ABRSM, Trinity) play intervals in any key, written in treble or bass clef, and many pupils can't read bass clef, so Intervals is **not** tied to the singing voice any more.

- **Settings per learner** (`IntervalSettings`, GET/PUT `intervals/settings/`, migration `0010`): clef `treble` (default) / `bass` / `mixed`; starting notes `natural` (default) / `any`; `play_up`, `play_down`, `play_together` (at least one; defaults up + down). Shown on the page under the mode buttons, saved on change, applied from the next question. The teacher view shows them.
- **`static/js/aural/interval-core.js`** (`window.IntervalCore`, pure, Node-tested): `RANGES` treble C4–A5 (60–81), bass E2–C4 (40–60), both notes inside. Roots: naturals, or naturals plus C♯ D♭ E♭ F♯ G♭ A♭ B♭ (real major-key tonics, because the explanation names "X major"). Top note spelled by letter; candidates with a double accidental on top are dropped. `makeQuestion(key, settings, rand, direction?)`, `playOrder`, `scaleToTop` (major scale from the lower note up to the top letter, for minor intervals the real top note replaces the scale note, e.g. C D E♭, so the note count always equals the interval number; decided 8 Dec 2026), `explain` (letter-name counting: "C up to G. Count the letter names from the bottom: C D E F G = 5, so it's a 5th. G is the 5th in C major, so it's a perfect 5th.").
- The sound always matches the stave. "Together" is played and written as a chord.
- **Hear the scale** replaces "Sing it". Drill picks new notes every press; Explore keeps the same notes while comparing up/down/together. Restart Level no longer uses `confirm()`.
- Removed: `VOICE_TONIC`, the "Your key" chip, the Sing the Scale banner, solfège feedback, `AuralCore.spellInterval`/`clefForTonic`/`INTERVAL_DEGREES` use.
- Later (agreed, not built): a "Read it" mode (see the stave, name the interval).

### Interval levels (scored, 8 Dec 2026)

Plan and decisions: `docs/INTERVAL_LEVELS_PLAN.md`. Replaced "5 right in a row moves you up" (8 levels).

- **10 levels** (`apps/aural_training/interval_levels.py`, `NEW_INTERVALS`): P5+P8, P4, M3, m3, M6, M2, m6, m2, M7, m7. Old levels 7 and 8 were split.
- Each level: **Practise** (hints, never levels up; "Ready for the test?" after 5 right in a row) and a **test** of 10 questions, at least 3 of each new interval (`IntervalCore.buildTestRound`), no Show Hint / Hear the scale / memory tune (the explanation still shows after each answer), 8/10 to pass. A test left halfway isn't saved.
- Results are `SkillProgress` rows `interval.level1`–`interval.level10` via the skill-attempt API (`passed_at` set on each pass). Passing unlocks the next level's new interval in `StudentIntervalProgress`, so Drill and the per-interval table keep working. Teachers never unlock levels.
- **Current level** = first level not passed. A level also counts as passed if the next level's new interval is already unlocked (pupils from the old system); `learner_level_rows` records those with `passed_at = now`. Migration `0013` did the same for existing pupils; `0014` lets sessions store levels up to 10.
- **Re-tests:** a passed level is "Re-test due" 30 days (`RETEST_AFTER_DAYS`) after `passed_at`. A prompt, not a lock: one nudge at a time on the page (the level passed longest ago); passing restarts the clock.
- Progress API (`progress/`) returns `levels` (one row per level) and `test_level` (1–10); the old `current_level`, `LEVEL_INTERVALS` and `_calculate_level` are gone.
- Reset All also deletes the `interval.*` skill rows.

## 3. Cadences

**Decisions agreed with the user:**
- only the basic UK (ABRSM/Trinity) set
- notation shown **after** answering
- progressive levels
- minor keys repeat the same steps as major (changed after testing, because all four at once was overwhelming)

| Cadence | Major | Minor |
|---|---|---|
| Perfect | V–I | V–i |
| Plagal | IV–I | iv–i |
| Imperfect | I–V or IV–V | i–V or iv–V |
| Interrupted | V–VI | V–VI |

| Level | Major | Level | Minor |
|---|---|---|---|
| 1 | Perfect vs Imperfect | 5 | Perfect vs Imperfect |
| 2 | + Plagal | 6 | + Plagal |
| 3 | + Interrupted | 7 | + Interrupted |
| 4 | at the end of a short phrase (4–5 chords) | 8 | at the end of a phrase |

- **Rounds:** 10 questions; **8/10 unlocks the next level**. Passing 4 unlocks 5.
- **Keys:** major C G D A E F B♭ E♭ A♭; minor a e b f♯ c♯ d g c f. **Surprise me** changes key every question. The chosen key is remembered in the browser's localStorage.
- **Key chord:** plays at the start of a round and whenever the key changes, plus a **Hear the key chord** button.
- **Learn the cadences:** a panel that plays each cadence of the current level, with a one-line description (Roman numerals adjust for minor).
- **After answering:**
  - a right or wrong message naming the cadence, Roman numerals, chord names and key
  - a grand staff (VexFlow) with the cadence chords highlighted and Roman numerals underneath
  - **Hear the answer** / **Hear what you chose**
- **Voicings:** hand-written SATB templates in `cadence-core.js`. There are two per chord pair and one or two phrases per cadence. In minor, V uses the raised leading note. The Node tests check every template in all 18 keys for:
  - correct chord tones and root in the bass
  - no parallel 5ths or octaves
  - no crossed voices, and spacing of an octave or less between the upper voices
  - ranges
  - the leading note rising in perfect cadences
  - spelling (e.g. E♯ in F♯ minor)

---

## 3a. Chords (Hear it, 9 Dec 2026)

**Roman numerals are capitals throughout** (user, 9 Dec 2026, as in UK figured-bass and exam use): II and VI in Chords, I/IV/V/VI in minor-key cadences; chord IDs are `II`, `VI` (were `ii`, `vi`); `CadenceCore.MINOR_CHORD` says which chords are minor (for names like Am). Older notes below may still say vi/ii.

User decisions: chords by **function in a major key**, not chord type; levels I IV V → + vi → + ii → + V7 (iii left out); **Intervals-style** levels (unscored practice with a bass hint, then a 10-question test, 8 to pass, at least 3 of each new chord, re-test due 30 days after a pass); answer buttons show the Roman numeral **and** the term (V – Dominant); the tab is called **Chords** because V7 isn't a triad.

- Levels: `apps/aural_training/chord_levels.py` (`NEW_CHORDS`, `level_rows`, `learner_chord_rows`), skills `chord.level1`–`chord.level4` (migration `0015`). Levels open in order (no legacy rules, unlike Intervals). The page gets the rows in its `json_script` config; after a test the page updates the row from the skill-attempt reply.
- Practice isn't scored, but the first practice answer on a level each visit POSTs `skill/practised/` (chord skills only): it sets `last_practised_at` and the practice day without touching attempts, so Carry on, "last practised" and the teacher table see it.
- `static/js/aural/chord-core.js` (`window.ChordCore`, Node-tested, uses `CadenceCore` for keys and spelling): `CHORDS`, `ORDER`, `LEVELS`, `VOICINGS` (2–3 four-part voicings per chord, root in the bass), `makeQuestion` (key chord I, then the chord), `buildTestRound`, `practiceChord` (never three the same in a row), `explain`, `bassHint`. Keys are the Cadences major keys, plus Surprise me (localStorage `chord-key`).
- `static/js/aural/chord-trainer.js`: the page. Answer buttons are not `disabled` after answering (disabled buttons lose the green/red), they get `.answered` (pointer-events off).
- `static/js/aural/grand-staff.js` (`window.AuralStaff.draw`): the grand-staff drawing, moved out of `cadence-trainer.js` so Cadences and Chords share it.
- Summary: `chord_levels`, `chords_passed`, `chord_level`, `chord_retests_due`; Chords counts in steps-and-levels, Stuck and the lesson one-line (left out of the one-line until tried); teacher progress card has a Chords table.
- **Sing it** (practice only, 9 Dec 2026; home chord first, then IV and V, then vi and ii, then V7, all the same day): a card below the questions. Sung in the Sing the Scale key (`voice` in the page config; a suggested key, with a note, if no voice is saved). Chords (`ChordCore.singChord`): I doh mi soh doh', IV fa la doh', V soh ti re' (re' is one step above doh': chosen over a low V, s, t below doh, which is harder for children), vi low la doh mi (la below doh: l d' m' would reach mi', 4 semitones above doh'), ii re fa la, V7 low soh low ti re fa (soh below doh: s t r' f' would reach fa', 5 above doh', the highest note in the app; low notes only get quieter, high ones strain). Buttons in Hear it level order: I IV V vi ii V7. The piano plays each with its root an octave down. Up, Down, or Up and down (localStorage `chord-sing-chord`, `chord-sing-direction`). Five-note mode: chord I only, stopping at soh; the other buttons are disabled with a note. The matcher folds octaves, so a chord sung in another octave still counts. The piano plays the home chord (then IV or V), **stops it**, then plays the first note, and the mic is ignored until 400 ms after that, so it hears the voice and not the chord (tried on production with a real mic: fine). Uses `SequenceMatcher` (hold 400–700 ms by speed, skip a note by holding the next one 1 s, give up after 10 s silence). No mic: sing, then "I've finished" plays the notes to compare. **Hear the notes** shows at all times (user, 9 Dec: too hard for beginners otherwise): before, during and after singing; during a run the mic ignores it and the 10 s wait restarts after; it's disabled while the chord prompt plays. Nothing is scored; once a visit it POSTs `skill/practised/` with `chord.sing_home` (in `PRACTICE_ONLY`), which marks the practice day only, no `SkillProgress` row. Code: `chord-sing.js`.
- Not built yet: Sing it levels or scores, minor keys, inversions.

## 3b. Stage 1 and Stage 2 (9 Dec 2026)

User decisions (9 Dec 2026): everything built before is **Stage 1** (major keys, root position); **Stage 2** is minor keys and inversions. **La-based minor** solfa. **Roman numerals in capitals throughout** (see §3a). **Figures** (5/3, 6/3, 6/4) shown once figured bass is introduced, i.e. in Stage 2. Order in Stage 2: **inversions in major first**, then minor root position, then minor inversions. **Cadences levels 5–8 (minor) moved to Stage 2.** Changes go to **staging first** for the user's approval before production.

- **Switch:** `?stage=2`, read in `learner_context()` (`stage`, `stage1_query`, `stage2_query`; `child_query` carries the stage, so every tab link keeps it). The switch is in `_tabs.html`, with notes on Sing the Scale, Intervals and Aural Tests in Stage 2 ("the same in both stages" / minor scale coming). Stage 2 isn't locked ("Best after Stage 1").
- **Overview:** `_overview_stage2.html` for Stage 2 (Sing the Scale card "Coming soon"; Chords: inversions; Cadences: minor keys). Carry on looks only at the chosen stage.
- **Cadences:** `cadence.level5-8` are Stage 2's levels 1–4 (skill names and passes kept; choice labels say "stage 2, level N"). `cadence-trainer.js` shows `STAGE_LEVELS` only, numbers them from 1, opens each stage's first level; Reset levels sends `stage` (clears only that stage). Summary rows carry `stage` and `stage_n`.
- **Chords Stage 2:** `chord.s2.level1-4` (`chord_levels.STAGE2_LEVELS`, `ChordCore.LEVELS2`): 1 Ia/Ib; 2 adds Va, Vb; 3 adds IVa, IVb (user, 9 Dec: one chord at a time, V before IV, because IV and V together was daunting); 4 "before the cadence" (`context: 'cadence'`: key chord, then the chord, then V and I; answers Ia Ib Ic IVa IVb), which is where Ic (cadential 6/4) lives. Stage 2 levels list all their chords (not cumulative). Chord ids `Ia`…`Vb` carry `base`, `inversion`, `figure`; voicings with the right bass note (Node-tested in every key; basses up to D4 allowed for inversions); cadence questions use fixed `CADENCE_VOICINGS` with the same upper notes so only the bass gives it away. Test rounds use `ChordCore.minEachNew`. **Warm-up:** practice for a level with 2+ new chords and earlier ones to mix in starts with `ChordCore.WARMUP` (6) questions on the new chords only (fewer answer buttons, hint lists only those), then mixes in the rest; the intro says which. `grand-staff.js` writes `figure` stacked under the bass, numeral below. Sing it is Stage 1 only for now. Reset sends `stage` (Stage 1 clears `chord.level*`, Stage 2 `chord.s2.*`).
- **Teacher view / summary:** `chord2_levels`, `chords2_passed` etc.; a "Chords: Stage 2" table once tried; Stage 2 levels count in "steps and levels passed"; the lesson line adds "Chords Stage 2 n/3" once tried.
- **Minor chords in root position (agreed and built 10 Dec 2026):** ids `mI mIV mV mV7 mVI` (`CHORDS[id].mode === "minor"`, same numerals; `realise()`/`chordLetters()` raise degree 7 in chords on degree 5 via `alt()`; `solfaFor()` gives la-based solfa and si; `explainMinor()`). Levels carry `mode: "minor"`, so the trainer swaps the key list to minor keys (stored separately as `chord-key-minor`) and gives a la-based root hint. Single-chord levels 6–8 have no warm-up (the warm-up needs 2+ new chords, as for level 4). Migration 0018 adds the skill choices. Plan: Chords Stage 2 levels 5–8 (`chord.s2.level5-8`), after the four inversion levels, in the nine minor keys Cadences uses (a e b f♯ c♯ d g c f). The minor key chord plays first, then one chord. Chords come from natural minor except V and V7, which take the raised 7th (harmonic minor), as `cadence-core.js` already does. La-based solfa, the raised 7th sung **si** (user's choice). Levels: 5 **I and V only** (user's choice: gentlest, minor home against major V, la doh mi / mi si ti); 6 adds IV (re fa la, minor); 7 adds VI (fa la doh, major); 8 adds V7 (mi si ti re). Warm-up on the new chord as in levels 2–4. II (diminished) left for minor inversions as IIb; III left out (augmented in harmonic minor, rarely asked). Major and minor stay **separate** (no mixed level). Buttons show numeral, term and quality ("V – Dominant (major chord)"); "built on" wording says e.g. "built on mi, the 5th note of the minor scale (la is the 1st)". Teacher view: the **same "Chords: Stage 2" table** (levels 5–8). Practice, 10-question test (8 to pass), re-test after 30 days, Reset this level as usual.
- **Minor inversions (agreed and built 10 Dec 2026):** ids `mIa mIb mIc mIVa mIVb mVa mVb mIIb` (`isPositioned()`: has an `inversion`; `mIIb` is `dim`, named e.g. B°). Minor cadence questions use `mI`, `mVa`, `mIa` around the chord. Levels with `first: true` (5, 9) restart the level-button list. Migration 0019. Plan: Chords Stage 2 levels 9–13 (`chord.s2.level9-13`), nine minor keys, la-based solfa, same names and figures as major. 9 Ia/Ib (bass la or doh); 10 adds Va/Vb (mi or si; **V before IV**, user's choice, because si in the bass pulls to la); 11 adds IVa/IVb (re or fa); 12 before the cadence: Ic (mi in the bass), then V–I; 13 before the cadence: adds **IIb** (re in the bass; user: include it), then V–I. Warm-up of 6 on the new pair in levels 10 and 11; none in 12 and 13 (one new chord). Buttons show **figures only** ("Vb – Dominant · 6/3", user's choice), no major/minor. Hints name the shared basses: Ic and Va both mi, IVa and IIb both re (IIb has ti above, IVa la). Same "Chords: Stage 2" teacher table; practice, 10-question test (8 to pass), 30-day re-test, Reset this level as usual.
- **Singing the minor scale (DRAFT plan 10 Dec 2026, ON HOLD: the user is waiting for feedback from another teacher; nothing decided or built).** Replaces the Stage 2 "minor scale is coming" note on Sing the Scale. Reuses the singing engine (SequenceMatcher, ladder, Listen first, no-mic tap fallback, Free sing).
  - *Pitch (proposed):* la on the learner's own doh pitch (D major → D minor), so the range from Find your voice still fits. Alternative: relative minor, la a minor 3rd below doh (D major → B minor), which drops the range 3 semitones.
  - *Scales (proposed, la-based):* natural (la ti doh re mi fa soh la), then harmonic (… fa **si** la; the fa–si augmented 2nd is hardest, so Listen first), then melodic (up … mi **fi si** la, down natural).
  - *Steps (proposed, each opens the next, 75% to pass):* 1 Listen and sing along (natural); 2 Sing it going up; 3 Sing it going down; 4 La and back, going up; 5 La and back, going down; 6 Harmonic minor, up and down; 7 Melodic minor, up and down; 8 Jump to a note (natural). "From top la" left out (Stage 1 has From top doh).
  - *Also:* ladder with la-based names plus fi/si rungs where used; five-note mode la–mi (steps 1–5 and Jump only); Free sing names la-based; teacher view "Sing the Scale: Stage 2" table once tried; teacher preview opens all steps; new help article "Singing the minor scale"; fake-voice tests in Chromium, real voice on production.
  - *Open questions for the user:* (1) la on their doh, or relative minor? (2) all three scales, or natural and harmonic only? (3) 8 steps, or add From top la? (4) harmonic before melodic (ties in with si in chord V), or melodic first (avoids the fa–si leap going up)?
- **Next (agreed order):** minor root position chords, then minor inversions; singing the minor scale (la-based); Sing it inversions.

## 3c. Melodies (12 Dec 2026)

**User decisions (12 Dec 2026):** a tab after Intervals; **rhythm will be a separate part** later, so the early levels use plain rhythms only; first release has three activities; Sing it back accepts **singing or playing on any instrument** (teachers of other instruments may use it); the level ladder below.

- **Which line?** 3 lines (levels 1–3) or 4 (levels 4–7) are written out, one is played after a bar of clicks; tap it. Wrong lines always have the answer's rhythm, only pitches differ (user, 12 Dec 2026): a different tune (levels 1–3), two notes changed (4–5), one note changed (6–7).
- **Spot the change** (as in ABRSM): clicks + the line as written, two beats' rest, then the line again at the same tempo (no second count-in) with one note's **pitch** changed (never the first or last note). Tap the note (a real button over each note). **Pitch changes only, at every level** (user, 12 Dec 2026: rhythm belongs to the Rhythm part; the gap was shortened the same day, it was a bar's rest plus a second bar of clicks).
- **Sing or play it back:** clicks, the tune, another bar of clicks, then the mic marks the pitches (any octave, ±50 cents, held 0.18 s; `SequenceMatcher`), not the rhythm. A tune counts if every note is right, or all but one when it has 6 or more. Gives up after 7 s with nothing, or 5 s with no new note; "I've finished" ends it. No mic: the tune plays again and the learner says Yes / Not quite.
  - **Sing / Play** switch (localStorage). Sing: the key's tonic is within 3 semitones of the learner's doh from Sing the Scale and the sound is in their register. Play: the key picker (sound = written pitch); the mic range widens to 40–2500 Hz (`AuralPitch.start(onFrame, {minHz, maxHz})` / `setRange`; voices stay 70–1100 Hz). Transposing instruments need nothing special: marking is by sounding pitch in any octave.
- **Levels** (`MelodyCore.LEVELS`, titles also in `melody_levels.py`): 1 doh–mi steps (2 bars 4/4, crotchets and minims) · 2 doh–soh steps · 3 + leaps in doh–mi–soh · 4 + la and the low soh (a 6th) · 5 low soh to doh', leaps up to a 5th · 6 4 bars, 4/4 3/4 2/4, quavers · 7 dotted rhythms, endings on soh. Stage 2 = the same in minor keys (harmonic minor, la-based solfa: "La, ti and doh" ...).
- **Tests:** Which line? and Spot the change 10 questions, 8 to pass; Sing it back 5 tunes, 4 to pass. One extra hearing per question in a test. Re-test due 30 days after a pass. Skills `melody.<which|change|sing>.levelN` and `melody.s2.…` (migration 0020, choices only). Each activity opens its own levels.
- **Keys:** Cadences' major/minor keys; "Surprise me" uses only C G F (a e d) at levels 1–3.
- **Changing the key or Sing / Play mid-question** (agreed 12 Dec 2026): in practice an unanswered question is redrawn in the new key (the same tune) and played again (`applyNewChoice()`); once answered it starts with the next question. In a test it always starts with the next question, so a key change never gives a free extra hearing; a note under the settings says so during tests. Each question keeps its own Sing / Play choice (`q.answerWith`). A playing that's been restarted stops itself (`state.runGen`). Clef from the Intervals setting (treble, bass, mixed).
- **Tempo:** crotchet 60 / 76 / 92 / 112 for Slow / Steady / Quick / Fast. A **Speed** choice on the page (user, 12 Dec 2026: slow tempi make tunes harder to hold and tedious for experienced pupils); it starts at the Sing the Scale speed, then localStorage `melody-speed`. Each question keeps its tempo (`q.bpm`); a change mid-question follows the key rule (`applyNewChoice`).
- **Generator rules** (`melody-core.js`, Node-tested): start on doh, mi or soh (or the low soh); end on doh (or soh at level 7) by step or soh→doh; no tritone, no augmented 2nd in minor; at most 2 leaps running; a leap of a 4th or more is followed by a step back; at most one repeated note in a row; at least 3 different notes.
- **Files:** `static/js/aural/melody-core.js` (pure), `melody-staff.js` (`MelodyStaff.draw`: one stave with clef, key, time, bars, beams, dots, coloured notes, note buttons, solfa; on a narrow screen two bars to a row and scaled down to 60%), `melody-trainer.js` (page), `audio-engine.js` `playTimed()` (notes + metronome clicks, each scheduled just before it sounds so `stop()` silences the rest), `melody_levels.py`, `MelodyTrainingView`, `templates/aural_training/melody_training.html`, `tests/test_melodies.py`, `tests/js/melody-core.test.js`.
- **Summary / teacher:** `melody_activities` (per stage and activity), `melodies_passed`, `melodies2_passed`, `melody_levels_total` (21 per stage); counted in steps-and-levels, Stuck, Carry on and the lesson one-line (once tried); a table per activity tried on the teacher progress card; Overview cards in both stages.
- **Tested** (12 Dec 2026) in headless Chromium with a fake mic playing a WAV: a voice-range tune in Sing mode and a descant-range tune (C6–E6) in Play mode both marked 5/5; the descant tune in Sing mode heard only C6, as expected. **Not yet** with a real voice or instrument, or on iPad/Android.
- **Not built yet:** Write it down (note entry). (Help article done 12 Dec 2026; the Rhythm part is §3d.) Five-note-mode voices aren't limited to doh–soh in Sing mode (levels 4+ go beyond).

## 3d. Rhythm (12 Dec 2026)

**User decisions (12 Dec 2026):** its own tab after Melodies (Overview part 4; Chords, Cadences and Aural Tests renumbered 5–7); all four activities in the first release; **tap first, clap later** (an on-screen drum pad or the space bar; clapping into the mic comes after testing on real devices). The same in both stages (no `s2` skills), like Intervals.

- **Tap it back:** a bar of clicks, the rhythm on a drum sound, then the learner taps it back. No clicks while tapping (they keep the beat themselves, as in the exam). Tapping ends 1.5 beats (×1.2) after the last tap once every note has a tap, otherwise after the longest gap in the rhythm plus 1.5 beats (×1.2), after 7 s with no tap, or on **I've finished**. Marking (`RhythmCore.markTaps`, Node-tested):
  - the first tap is the anchor, which cancels screen/touch/Bluetooth latency (no calibration)
  - starting tempos 0.8–1.2 are tried, and the one with the cheapest edit-distance alignment of taps to notes wins
  - least-squares refit of tempo and offset
  - a note is right within max(90 ms, 15% of a beat)
  - a lone spare tap next to a missed note is reported as that note early or late
  - tempo is judged from the tap span when the tap count is within one of the notes ('fast' / 'slow' outside ±20%)
  - right only when every note is hit and there are no extra taps
  - Feedback names early, late and missed notes, extra taps and the tempo; the rhythm is drawn with notes green or red; **Hear the rhythm** / **Hear your taps**.
- **Which rhythm?** 3–4 rhythms (same meter and length), one played after a bar of clicks. Wrong lines: a different rhythm (levels 1–3), two beats different (4–5), one beat different (6–7).
- **Spot the change:** clicks, the rhythm as written, a 2-beat gap, then again with one change. A change replaces whole cells covering 1 or 2 beats (sometimes a whole bar), never the first or last note. Tapping any written note in the changed span is right; the feedback says where ("bar 2, beat 1", "beats 3 and 4", "the whole of bar 3").
- **Feel the beat:** a tune (`MelodyCore.generate` level 6, or a 6/8 RhythmCore rhythm with MelodyCore pitches) over an oom-pah accompaniment (I/IV/V per bar, accented first beat). The learner taps along (feedback only: "with the beat for 6 of the last 8 beats", or faster / slower / half / double speed) and answers **2 time / 3 time / 4 time** (answer buttons work during playback). 6/8 is answered as 2 time. **Hear it with the beats counted** afterwards.
- **Levels** (`RhythmCore.LEVELS`, titles in `rhythm_levels.py`): rhythms are built from cells that fill whole beats (semiquaver units). 1 crotchets and minims (4/4, 2 bars) · 2 + dotted minims, semibreves, 3/4 and 2/4 · 3 + rests · 4 + quavers · 5 + dotted crotchet–quaver · 6 semiquavers, 4 bars · 7 6/8 (compound cells only), 4 bars. **Tap it back has its own version of levels 6 and 7** (`levelFor(n, 'tap')`, the `tap` override in `LADDER`; user, 12 Dec 2026): two bars, since four are too long to tap back for younger pupils, and at level 7 a 6/8 beat splits only as crotchet–quaver or three quavers (no quaver–crotchet). Which rhythm?, Spot the change and Feel the beat keep four-bar phrases and every cell; the longer Feel the beat pieces give time to find the beat. 75% of questions use a cell new at that level. Feel the beat: 1 two or three time · 2 + four time · 3 lighter accents, wider tempos · 4 + 6/8.
- **Tests:** Tap it back 5 rhythms, 4 to pass; Which rhythm? and Spot the change 10, 8 to pass; Feel the beat 8, 6 to pass. Re-test due 30 days after a pass. Skills `rhythm.<tap|which|change|beat>.levelN` (migration 0021, choices only); 25 levels in all. Reset scope `rhythm` (+ `activity`, optional `level`).
- **Tempo:** crotchet 60 / 76 / 92 / 112 for Slow / Steady / Quick / Fast (compound beat × 0.7), from the page's own **Speed** choice (user, 12 Dec 2026), starting at the Sing the Scale speed, then localStorage `rhythm-speed`. Each question keeps its tempo (`q.bpm`, which also times the tap marking); a change mid-question replays an unanswered practice question (`applyNewSpeed`), otherwise starts with the next. Feel the beat ignores it (the Speed choice is hidden there) and sets its own range per level.
- **Notation:** `MelodyStaff.draw(..., {rhythm: true})`: a five-line stave with only the middle line showing (a real one-line stave misplaced the time signature and hid bar lines in VexFlow 3.0.9), notes on b/4 stems up, rests, dots, and beams done by hand per beat (`beamsFor`; VexFlow's own grouping lost the beat after a dotted note). On a phone, rhythm rows drop to one bar if two won't fit; each rhythm bar is at least 80 px wide.
- **Files:** `static/js/aural/rhythm-core.js` (pure), `rhythm-trainer.js` (page), `melody-staff.js` (rhythm drawing), `audio-engine.js` (`drum` MembraneSynth voice, `vel` and `drum: true` on `playTimed` notes, `tapSound()`), `rhythm_levels.py`, `RhythmTrainingView`, `templates/aural_training/rhythm_training.html`, `tests/test_rhythm.py`, `tests/js/rhythm-core.test.js`.
- **Summary / teacher:** `rhythm_activities`, `rhythm_passed`, `rhythm_tried`, `rhythm_levels_total` (25); counted in steps-and-levels, Stuck, Carry on (both stages) and the lesson one-line (once tried); a table per activity tried on the teacher progress card.
- **Tested** (12 Dec 2026) in headless Chromium: space-bar taps timed to playback (exact → all right; one note early → "Note 4 was early"), touch taps at phone width, Feel the beat tapping. **Not yet** on a real iPad or phone (touch latency, double-tap zoom).
- **Not built yet:** clapping into the mic; syncopation and triplets; writing a rhythm down.

## 3e. Expert help (12 Dec 2026)

**User decision (12 Dec 2026):** the Aural Trainer stays completely free; it nudges learners towards lessons when they struggle. `teacher_help_mode(user, child)` in `views.py` (in `learner_context`, so every page has `teacher_help`):
- `'find'`: the learner has no teacher yet
- `'ask'`: they have an accepted `TeacherStudentApplication`, or an accepted lesson, for that learner (`learner_has_teacher`)
- `None`: a teacher practising as themselves

`_teacher_help.html` sits under the test result in Intervals, Chords, Melodies and Rhythm, and under the round result in Cadences. It is hidden until the trainer calls `AuralTeacherHelp.show(!passed)`.
- Find: "This level is a tricky one…" with **Find a teacher** (`/private-teaching/teachers/?from=aural`, to measure the funnel).
- Ask: "your teacher can see how you're getting on".

`_teacher_help_overview.html` is on both Overview stages:
- Find: always, naming the first `stuck` item if there is one.
- Ask: only when stuck.

Sing the Scale (steps, not tests) has no prompt. Tests: `tests/test_teacher_help.py`.

## 4. Teacher view

My Students → View Progress → **Aural Training** shows one card per learner the teacher teaches (each child separately; the account holder too if they have their own lessons): voice and key, the Sing the Scale steps (seven, or six in five-note mode), Intervals levels 1–10 (result, best test, tests, last passed, re-test due) / unlocked / mastered / recent sessions, and Cadences levels 1–8. Built by `apps/aural_training/summary.py` (`learner_aural_summary`). The tab badge is "steps and levels passed": Sing the Scale steps + Intervals levels passed + Cadences levels.

**Added 7 Dec 2026 (teacher "at a glance"):**
- `AuralPracticeDay` (migration `0011`, backfilled from interval sessions with answers and each skill's `last_practised_at`): one row per learner per day, marked by `SkillAttemptAPIView` and `RecordAnswerAPIView`.
- `learner_aural_summary` adds `days_practised_14`, `hard_intervals` (≥5 tries and <75% right, worst 3) and `stuck` (first unpassed Sing the Scale step / Intervals level / Cadences level tried ≥2 times). It also gives `interval_levels`, `intervals_passed` and `interval_retests_due`. The progress tab shows them in an **At a glance** box at the top of each learner's card.
- `aural_one_line(summary)`: one line on the lesson detail and edit pages, teacher only (`lessons/_aural_line.html`, `lesson_aural_context` in `lessons/views.py`).
- `learner_last_practised()`: words ("Today", "Yesterday", "5 days ago") for the **Aural** column on My Students, per child.

## 4a. Code map

### Python (`apps/aural_training/`)

| File | What's there |
|---|---|
| `models.py` | `VoiceSettings` (voice_type, tonic_midi, five_note_mode, playback_speed; one per student/child). `SkillProgress` (generic: skill, attempts, best/last/max score, passed). `passed_at` (last pass). Skills: `scale.listen/up/down/doh_up/doh_down/top_doh/jump`, `cadence.level1`–`cadence.level8`, `interval.level1`–`interval.level10`. `suggest_voice_type()`, `DEFAULT_TONIC_MIDI`, min/max tonic. |
| `views.py` | `learner_context()` (child selection, voice, scale_passed), `StudentTrainingView` (Intervals), `ScaleTrainingView`, `CadenceTrainingView`. Each passes a `json_script` config to its page. |
| `api/views.py` | `get_child_profile()` (404 unless the child belongs to the user). `VoiceSettingsAPIView` (GET/PUT `voice/`; leaving `playback_speed` out keeps the stored value). `ScaleProgressAPIView` / `CadenceProgressAPIView`. `SkillAttemptAPIView` (POST `skill/attempt/`, passes at 75%). `ResetProgressAPIView` (POST `progress/reset/` with scope `intervals` / `scale` (+`include_voice`) / `cadences` / `chords` (each + `level` for one level)). `LoadProgressAPIView` returns the interval level rows. |
| `migrations/` | `0006` VoiceSettings + SkillProgress, `0007` playback_speed, `0008` cadence skill choices |
| `templates/aural_training/` | `_tabs.html`, `scale_training.html`, `cadence_training.html`, and `student_training.html` (Intervals, still mostly inline JS) |

### JavaScript (`static/js/aural/`, plain scripts, no build step)

| File | What's there |
|---|---|
| `aural-core.js` | Pure logic (`window.AuralCore`): scale maths, solfège, key names, octave folding, `SequenceMatcher` (hold-in-tune detection), tuning hints, interval→degree map |
| `audio-engine.js` | `window.AuralAudio`: Salamander piano via Tone.js with a fallback synth; `play`, `playSequence`, `playChords`, `stop` |
| `pitch-tracker.js` | `window.AuralPitch`: mic with echo cancellation, noise suppression and AGC off, then pitchy 4.1.0 (`+esm` from jsdelivr); clarity ≥ 0.9, 70–1100 Hz; `wake()` checks the mic from a tap and restarts it if the browser has paused it (sound context not running, track ended or muted, or its audio clock standing still for 1.5 s; silence alone never counts); `onStopped()` reports a mic that stops on its own |
| `scale-trainer.js` | Sing the Scale UI: voice setup, ladder SVG, stages, mic and self-marking, speed, reset |
| `cadence-core.js` | Pure logic (`window.CadenceCore`): keys, note spelling, SATB templates, phrases, levels, questions |
| `cadence-trainer.js` | Cadences UI: levels, rounds, feedback, learn panel, reset (all, or one level) |
| `grand-staff.js` | `window.AuralStaff.draw`: chords on a VexFlow grand staff with Roman numerals (Cadences and Chords) |
| `chord-core.js` | Pure logic (`window.ChordCore`): chords by function in a major key, voicings, levels, questions, test rounds, explanations |
| `chord-trainer.js` | Chords UI: levels, practice with bass hint, tests and re-tests, notation, learn panel, reset (all, or one level); Stage 1 or Stage 2 (inversions) from `cfg.stage` |
| `chord-sing.js` | Chords: Sing it, chords I, IV, V, VI, II and V7 (practice only): plays the chord, then listens with the mic |

CDN versions: Tone.js 14.8.49 (jsdelivr), VexFlow 4.2.2 (cdnjs), pitchy 4.1.0 (jsdelivr `+esm`).

---

## 5. Gotchas found along the way

- **DaisyUI 5:** the site's colour variables are `--color-primary`, `--color-base-100`, `--color-base-content` and so on, not the DaisyUI 4 `--p` / `--b1`. Use `var(--color-x)` and `color-mix(in oklab, var(--color-x) 20%, transparent)` for transparency.
- **VexFlow from cdnjs 4.2.2** takes `addModifier(index, modifier)`, not the documented `(modifier, index)`. `cadence-trainer.js` detects the order at runtime (`modifierAdder`). Annotations collided with low bass notes, so the Roman numerals are drawn with `ctx.fillText` in a row under the bass stave.
- **The mic needs a secure context** (https or localhost). Production is https. Staging (`http://82.165.193.247`) can only show the no-mic fallback.
- **The browser can pause the mic without saying so** (seen on production, 8 Dec 2026: Doh and back heard nothing until the page was reloaded). The mic light stays on but only silence arrives. Every Start, "Hear doh again" and "Listen first" tap now calls `AuralPitch.wake()`, which resumes or restarts the mic; if the page notices on its own, a "The microphone has stopped" bar offers a restart. A step won't start if the mic can't be restarted. Tested in Chromium with a fake mic: a paused context, an ended track and a refused restart.
- **Tests and static files:** pages using `{% static %}` for new files fail under the manifest storage in tests. The page tests override `STORAGES` with `StaticFilesStorage`.
- **Browser cache:** after changing JS locally, hard-refresh (Cmd+Shift+R).

---

## 6. Running the tests

Migrations must be turned off, because `courses/0025` is Postgres-only. Make a throwaway settings file **outside the repo**, e.g. `/tmp/nomig/nomig_settings.py`:

```python
from recordered.settings import *  # noqa
class _DisableMigrations:
    def __contains__(self, item): return True
    def __getitem__(self, item): return None
MIGRATION_MODULES = _DisableMigrations()
```

Then:

```bash
source virtenv/bin/activate
PYTHONPATH=/tmp/nomig python manage.py test \
  apps.aural_training.tests.test_scale_singing \
  apps.aural_training.tests.test_interval_levels \
  apps.aural_training.tests.test_cadences \
  apps.aural_training.tests.test_children_and_teacher_view \
  apps.aural_training.tests.test_interval_settings \
  apps.aural_training.tests.test_overview \
  apps.aural_training.tests.test_teacher_glance \
  apps.aural_training.tests.test_doh_and_back \
  apps.aural_training.tests.test_interval_scored_levels \
  apps.aural_training.tests.test_chords \
  apps.aural_training.tests.test_melodies \
  --settings=nomig_settings

node --test apps/aural_training/tests/js/aural-core.test.js     # 15 tests
node --test apps/aural_training/tests/js/interval-core.test.js  # 9 tests
node --test apps/aural_training/tests/js/cadence-core.test.js   # 8 tests
node --test apps/aural_training/tests/js/chord-core.test.js     # 21 tests
node --test apps/aural_training/tests/js/melody-core.test.js    # 9 tests
```

Pass module paths, not `apps.aural_training.tests`, because discovery on the package crashes.

---

## 7. Deploying

- Workflow: feature work → `staging` → test → fast-forward `main` → production.
- Staging: `git push origin staging`, then `ssh recordered-staging deploy` (gate script; also `status`, `pending-migrations`, `logs`).
- Production: on the server, `cd /var/www/recorder_ed && ./deploy.sh` (runs migrations, collectstatic, restarts).
- State on 7 Dec 2026: `main` = `staging` = `9868794` plus this document. Staging is deployed. **Production was last deployed before the Cadences tab.** It needs `./deploy.sh` to apply `aural_training.0008` and collect `cadence-core.js` / `cadence-trainer.js`.

### Setting up the Mac mini

```bash
git clone https://github.com/polyphonica/recorder_ed.git   # or: git pull origin main
cd recorder_ed && git checkout staging && git pull
python3 -m venv virtenv && source virtenv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # then fill in values
python manage.py migrate
python manage.py runserver
```

Claude Code's project memory is stored per machine, so it won't come across. This document replaces it; point Claude at `docs/AURAL_TRAINER.md` when you start a session on the Mac mini.

---

## 8. Still open / ideas

1. **Real-voice mic testing.** Sing the Scale steps 2–7 haven't been tried with a real voice (the Doh and back steps lean on the matcher's repeated-note rule, so check those especially). Test on production (https) on an iPad and an Android phone, ideally with a child. Tuning values are in `aural-core.js` (`SequenceMatcher` tolerance and hold times) and `pitch-tracker.js` (clarity and level thresholds). If pitchy struggles with children's voices or noisy rooms, consider CREPE.
2. ~~Interval notation in the student's key~~ **Done 7 Dec 2026, then superseded the same day by the Intervals rework (see §3 Intervals).** The stave writes the interval from the student's doh (`AuralCore.spellInterval`: doh spelled as in `keyName`, top note takes the interval's letter, so D–F for a minor 3rd), in bass clef when doh + 6 semitones is below middle C (`clefForTonic`), with a caption such as "D to F♯ (D major, starting on your doh)". The only double accidental possible is A♭ up a minor 2nd (B𝄫).
3. ~~Intervals and child profiles~~ **Done 7 Dec 2026.** The Intervals page has a "Who is practising?" selector and sends `child_profile` with every API call; the interval API checks the child belongs to the user (`get_child_profile`). Migration `0009` moved existing guardian interval progress to the child when the guardian has exactly one child (one family on production).
4. ~~Intervals "Restart Level" confirm()~~ **Removed in the rework** (it only resets the on-screen session).
5. **The Intervals page JS** (about 900 lines inline in `student_training.html`) could move into `static/js/aural/` like the others.
6. **Wider ABRSM-style redesign** (planned 19 Nov 2026, not started):
   - organise by exam test per grade, with syllabus as data
   - rhythm (tap, then clap)
   - sight-singing
   - mock exam out of 18
   - teacher views of weak areas

   Wording must always be "prepares for ABRSM/Trinity", never official or endorsed. Generate exercises rather than copying exam material.
7. **Cadence extras (not wanted yet):** ii–V and Ic–V imperfect cadences, V–IV interrupted.
8. **Chords section (agreed 9 Dec 2026; Hear it BUILT 9 Dec, see §3a; Sing it: I, IV, V, vi, ii and V7 BUILT 9 Dec as practice only).** A new part between Intervals and Cadences, so the order is: 1 Sing the Scale (with Free sing), 2 Intervals, 3 **Chords**, 4 Cadences, 5 Aural Tests. Called "Chords", not "Triads", because it includes V7. Two halves with separate level ladders (singing needs a mic and a voice key, hearing doesn't, so neither blocks the other):
   - **Hear it** (build first): chords *in a key*, by function, not chord type. The key chord plays, then one chord; the pupil answers I / IV / V … Grand staff after the answer, Hear the answer / Hear what you chose, keys and "Surprise me" as in Cadences (not the Intervals clef settings). Levels: I IV V → add the minor chords *within the major key* (user's meaning of "add minor": vi, ii, iii) → add V7 → and so on (minor keys, inversions later). Reuse `cadence-core.js` voicings; V7, ii, iii need new voicings with the same Node checks.
   - **Sing it** (build last): uses the Sing the Scale voice and ladder. The home chord (doh mi soh doh') is its first level (moved here from the idea of a Sing the Scale step 8). Watch out for the mic hearing the piano chord while it dies away; chord V goes above doh' (range).
   - Still to decide: order of vi/ii/iii, Intervals-style levels (practise + test + re-test) or Cadences-style rounds, button wording (Roman numerals, friendly names?), six tabs on a phone.
9. **Sight-sing it: a fourth Melodies activity (agreed 12 Dec 2026, to build later).** Sing or play it back stays as it is: memory only, with the music shown only after answering (that matches ABRSM's sing-back test, and its passes stay comparable). Sight-singing is a separate skill, so it gets its own activity with its own levels and tests:
   - Show the tune with its key from the start. Play only the key chord and the starting note, as in the exam, never the tune first.
   - The pupil sings from the page; the mic marks the notes as in Sing or play it back (any octave, solfa underneath).
   - After answering, play the tune, with the notes green or red.
   - Its own, gentler ladder: short stepwise tunes first, since reading is harder than echoing. Reuse `MelodyCore.generate`, `MelodyStaff.draw` and the Sing it back mic marking.
   - Not wanted (user, 12 Dec 2026): a "show the music while I answer" switch on Sing or play it back.
