/*
 * Chords (Hear it): levels, practice with hints, and a 10-question test per level.
 * Needs aural-core.js, audio-engine.js, cadence-core.js, chord-core.js,
 * grand-staff.js and VexFlow loaded first.
 *
 * Levels come from the server (apps/aural_training/chord_levels.py), one row per level:
 * {n, new_chords, chords, passed, best_score, max_score, attempts, passed_at, retest_due, open, current}.
 */
(function () {
    'use strict';

    const CC = window.CadenceCore;
    const CH = window.ChordCore;
    const Audio = window.AuralAudio;
    const cfg = JSON.parse(document.getElementById('chord-config').textContent);
    const $ = (id) => document.getElementById(id);

    const TEST_LENGTH = cfg.testLength || 10;
    const TEST_PASS = cfg.testPass || 8;
    const MIN_EACH_NEW = cfg.minEachNew || 3;
    const NUDGE_AFTER = 5;           // right in a row in practice before suggesting the test
    const SPEED_SECONDS = { slow: 1.6, steady: 1.2, quick: 0.9 };   // per chord
    const RANDOM = 'random';
    const KEY_STORE = 'chord-key';
    // Stage 1: chords by function. Stage 2: inversions, with figured bass.
    const STAGE = cfg.stage === 2 ? 2 : 1;
    const LV = STAGE === 2 ? CH.LEVELS2 : CH.LEVELS;
    const ORDER = STAGE === 2 ? CH.ORDER2 : CH.ORDER;
    const SKILL = STAGE === 2 ? 'chord.s2.level' : 'chord.level';
    // The kind of question for the level: plain, or 'cadence' (the chord, then V and I).
    const context = () => (LV[state.level - 1] && LV[state.level - 1].context) || null;
    // Major, or minor (Stage 2 levels 5-8, minor keys in root position).
    const mode = () => (LV[state.level - 1] && LV[state.level - 1].mode) || 'major';
    const keyStore = () => mode() === 'minor' ? KEY_STORE + '-minor' : KEY_STORE;
    // The numeral to show for a chord id, e.g. mV -> V.
    const roman = (id) => CH.CHORDS[id].roman;
    // Inversion levels (a, b, c with figures): the bass note gives the answer.
    const positioned = () => CH.levelIsPositioned(STAGE, state.level);

    const state = {
        levels: cfg.levels || [],
        level: 1,
        part: 'practise',            // 'practise' or 'test'
        q: null,                     // the current question
        answered: false,
        chosen: null,
        recent: [],
        streak: 0,
        nudged: false,
        warmup: 0,                   // practice questions left using only the level's new chords
        test: null,                  // {level, round, index, score, retest}
        playing: false,
        practised: new Set(),        // levels whose practice has been noted today (this page)
    };

    function gap() {
        return SPEED_SECONDS[cfg.playbackSpeed] || SPEED_SECONDS.steady;
    }

    function row(n) {
        return state.levels.find(r => r.n === n);
    }

    // Figured bass the proper way: 6 over 3, stacked, no line. Turns "6/3" in
    // (our own) text into HTML; scores like 8/10 are left alone. Matches the
    // aural_figures template filter.
    const FIGURE_STYLE = 'display:inline-flex;flex-direction:column;line-height:.9;font-size:1em;' +
        'vertical-align:middle;text-align:center;margin:0 .1em';
    function figuresHtml(text) {
        return String(text).replace(/\b(\d)\/(\d)\b/g,
            '<span class="fig" style="' + FIGURE_STYLE + '"><span>$1</span><span>$2</span></span>');
    }

    function andList(items) {
        return items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items[items.length - 1];
    }

    // ------------------------------------------------------------------ API

    async function api(path, body) {
        const res = await fetch(cfg.apiBase + path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': cfg.csrfToken },
            body: JSON.stringify(Object.assign({ child_profile: cfg.childProfile }, body)),
        });
        if (!res.ok) throw new Error('Request failed: ' + res.status);
        return res.json();
    }

    function stored(fallback) {
        try { return window.localStorage.getItem(keyStore()) || fallback; } catch (e) { return fallback; }
    }

    function store(value) {
        try { window.localStorage.setItem(keyStore(), value); } catch (e) { /* private mode etc. */ }
    }

    // ------------------------------------------------------------------ Levels

    // Open: as chord_levels.py does. Level 1, passed levels, any level up to the
    // one after the highest passed (resetting one level doesn't lock those after
    // it), and any level already tested. Current: the first level not passed.
    function recomputeOpen() {
        const first = state.levels.find(r => !r.passed);
        const current = first ? first.n : state.levels.length;
        const highestPassed = Math.max(0, ...state.levels.filter(r => r.passed).map(r => r.n));
        state.levels.forEach(r => {
            r.open = !!cfg.openAll || r.passed || r.n <= Math.max(current, highestPassed + 1) || r.attempts > 0;
            r.current = r.n === current;
        });
    }

    function renderLevels() {
        const list = $('level-list');
        list.innerHTML = '';
        state.levels.forEach(r => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn level-btn ' + (r.n === state.level ? 'btn-primary' : 'btn-outline');
            btn.disabled = !r.open;
            let badge = '';
            if (!r.open) badge = '<i class="fas fa-lock ml-1"></i>';
            else if (r.retest_due) badge = '<span class="badge badge-warning badge-sm ml-1">Re-test due</span>';
            else if (r.passed) badge = '<span class="badge badge-success badge-sm ml-1"><i class="fas fa-check mr-1"></i>' + r.best_score + '/' + r.max_score + '</span>';
            else if (r.max_score) badge = '<span class="badge badge-ghost badge-sm ml-1">Best ' + r.best_score + '/' + r.max_score + '</span>';
            const names = r.new_chords.map(roman).join(', ');
            const minorLevel = LV[r.n - 1] && LV[r.n - 1].mode === 'minor';
            const first = r.n === 1 || !!(LV[r.n - 1] && LV[r.n - 1].first);
            btn.innerHTML = '<span class="font-bold">Level ' + r.n + badge + '</span><span class="text-xs font-normal opacity-80">' +
                (minorLevel ? 'Minor: ' : '') + (first ? names : '+ ' + names) + '</span>';
            btn.addEventListener('click', () => selectLevel(r.n));
            list.appendChild(btn);
        });

        const r = row(state.level);
        if (!r) return;
        const lv = LV[r.n - 1];
        $('level-title').innerHTML = figuresHtml('Level ' + r.n + ': ' + (lv.title || andList(r.new_chords.map(CH.label))));
        $('level-description').innerHTML = figuresHtml(lv.description +
            (r.n > 1 ? (STAGE === 2 ? ' That makes ' : ' With the chords you know, that makes ') + r.chords.length + ' to choose from.' : ''));
        let status;
        if (r.retest_due) status = "Passed, but it's been a while: take the test again to keep it fresh.";
        else if (r.passed) status = 'Passed. Your best score: ' + r.best_score + ' out of ' + r.max_score + '.';
        else status = 'Practise as much as you like, then take the test: ' + TEST_LENGTH + ' questions, no hints, ' + TEST_PASS + ' to pass.' +
            (r.max_score ? ' Your best so far: ' + r.best_score + ' out of ' + r.max_score + '.' : '');
        $('level-progress-text').textContent = status;
        $('reset-level').classList.toggle('hidden', !r.attempts || state.part === 'test');
        $('test-btn').innerHTML = '<i class="fas fa-clipboard-check mr-2"></i>' +
            (r.retest_due ? 'Take the re-test' : r.passed ? 'Take the test again' : 'Take the test');

        // One re-test nudge at a time: the level passed longest ago.
        const due = state.levels.filter(x => x.retest_due).sort((a, b) => new Date(a.passed_at) - new Date(b.passed_at))[0];
        const nudge = $('retest-nudge');
        nudge.classList.toggle('hidden', !due || state.part === 'test');
        if (due) {
            nudge.innerHTML = '<i class="fas fa-clock"></i><span class="flex-1">It\'s a while since you passed <strong>Level ' + due.n + '</strong>. ' +
                'Take its re-test to keep it fresh: ' + TEST_LENGTH + ' questions, ' + TEST_PASS + ' to pass.</span>' +
                '<button type="button" class="btn btn-sm" id="retest-go">Take the re-test</button>';
            $('retest-go').addEventListener('click', () => { state.level = due.n; startTest(); });
        }
    }

    // Choosing a level leaves any test unfinished: it isn't saved.
    function selectLevel(n) {
        const r = row(n);
        if (!r || !r.open) return;
        Audio.stop();
        const modeBefore = mode();
        state.level = n;
        if (mode() !== modeBefore) renderKeySelect();
        state.part = 'practise';
        state.test = null;
        state.q = null;
        resetQuestionUi();
        showPart();
        $('start-btn').innerHTML = '<i class="fas fa-play mr-2"></i>Start practising';
        $('start-btn').classList.remove('hidden');
        ['play-btn', 'hint-btn'].forEach(id => $(id).classList.add('hidden'));
        renderLevels();
        renderLearnList();
    }

    // ------------------------------------------------------------------ Keys

    function renderKeySelect() {
        const sel = $('key-select');
        sel.innerHTML = '';
        const m = mode();
        CC.KEYS[m].forEach(k => {
            const opt = document.createElement('option');
            opt.value = k.id;
            opt.textContent = CC.keyLabel(CC.keyFor(k.id, m));
            sel.appendChild(opt);
        });
        const rnd = document.createElement('option');
        rnd.value = RANDOM;
        rnd.textContent = 'Surprise me (a different key each time)';
        sel.appendChild(rnd);
        const first = CC.KEYS[m][0].id;
        const saved = stored(first);
        sel.value = [...sel.options].some(o => o.value === saved) ? saved : first;
    }

    function pickKey(previousId) {
        const m = mode();
        const id = $('key-select').value === RANDOM ? CH.randomKeyId(previousId, Math.random, m) : $('key-select').value;
        return CC.keyFor(id, m);
    }

    // ------------------------------------------------------------------ Playback

    async function playChords(chords) {
        state.playing = true;
        setPlayButtons(true);
        try {
            await Audio.playChords(chords.map(c => c.notes.map(n => n.midi)), gap());
        } finally {
            state.playing = false;
            setPlayButtons(false);
        }
    }

    function setPlayButtons(disabled) {
        ['play-btn', 'hint-btn', 'key-chord-btn', 'hear-answer', 'hear-chosen', 'key-select', 'start-btn'].forEach(id => { $(id).disabled = disabled; });
        document.querySelectorAll('#learn-list .btn').forEach(b => { b.disabled = disabled; });
    }

    // ------------------------------------------------------------------ Learn panel

    function renderLearnList() {
        const list = $('learn-list');
        list.innerHTML = '';
        const r = row(state.level);
        ORDER.filter(id => r.chords.includes(id)).forEach(id => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-outline h-auto py-2 justify-start text-left';
            const c = CH.CHORDS[id];
            const built = c.mode === 'minor' && !CH.isPositioned(id)
                ? (c.seventh ? 'Chord V with re added on top'
                    : 'Built on ' + CH.rootSolfa(id) + ', a ' + (c.minor ? 'minor' : 'major') + ' chord' + (c.base === 'V' ? ' (si is the raised 7th)' : ''))
                : c.base
                ? 'Chord ' + c.base + ' with ' + CH.bassSolfa(id) + ' in the bass: ' + CH.POSITIONS[c.inversion].name + ' (' + c.figure + ')' +
                  (context() === 'cadence' ? ', then V and I' : '')
                : id === 'V7' ? 'Chord V with fa added on top' : 'Built on ' + CH.rootSolfa(id) + (c.minor ? ', a minor chord' : '');
            btn.innerHTML = '<span><i class="fas fa-play mr-2"></i><strong>' + figuresHtml(CH.label(id)) + '</strong><br>' +
                '<span class="text-xs font-normal opacity-80">' + figuresHtml(built) + '</span></span>';
            btn.addEventListener('click', () => {
                if (state.playing) return;
                playChords(CH.makeQuestion(id, pickKey(), Math.random, context()).chords);
            });
            list.appendChild(btn);
        });
    }

    // ------------------------------------------------------------------ Practice and tests

    function showPart() {
        const testing = state.part === 'test';
        $('test-progress').classList.toggle('hidden', !testing);
        $('practice-head').classList.toggle('hidden', testing);
        $('test-result').classList.add('hidden');
        $('test-nudge').classList.add('hidden');
        $('practice-score').classList.add('hidden');
        const what = context() === 'cadence'
            ? "You'll hear the key chord, then a chord, then V and I. Which chord comes before V–I?"
            : "You'll hear the key chord, then another chord. Which chord is it" + (positioned() ? ', and which note is in the bass?' : '?');
        $('part-intro').textContent = testing ? what : what + " Use the hint if you're not sure.";
        delete $('part-intro').dataset.what;
        $('practise-btn').classList.toggle('btn-active', !testing);
    }

    function startPractice() {
        state.part = 'practise';
        state.test = null;
        state.streak = 0;
        state.nudged = false;
        state.recent = [];
        const r = row(state.level);
        state.warmup = r ? CH.warmupLength(r.new_chords, r.chords) : 0;
        showPart();
        renderLevels();
        nextQuestion();
    }

    // The chords to choose from now: just the new ones during the warm-up.
    function currentChords(r) {
        return state.part === 'practise' && state.warmup > 0 ? r.new_chords : r.chords;
    }

    function startTest() {
        const r = row(state.level);
        if (!r || !r.open) return;
        Audio.stop();
        state.part = 'test';
        state.test = {
            level: r.n,
            round: CH.buildTestRound(r.new_chords, r.chords, Math.random, TEST_LENGTH, CH.minEachNew(r.new_chords, TEST_LENGTH, MIN_EACH_NEW)),
            index: 0,
            score: 0,
            retest: r.passed,
        };
        $('test-title').textContent = 'Level ' + r.n + (r.passed ? ' re-test' : ' test');
        $('test-rules').textContent = 'No hints in the test. Answer all ' + TEST_LENGTH + '; you need ' + TEST_PASS + ' to pass.';
        $('test-bar').max = TEST_LENGTH;
        showPart();
        renderLevels();
        nextQuestion();
        $('training-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    async function nextQuestion() {
        const previousKeyId = state.q ? state.q.key.id : null;
        const r = row(state.level);
        const chords = currentChords(r);
        const id = state.part === 'test'
            ? state.test.round[state.test.index]
            : CH.practiceChord(chords, state.recent);
        const q = CH.makeQuestion(id, pickKey(previousKeyId), Math.random, context());
        state.q = q;
        state.answered = false;
        state.chosen = null;

        resetQuestionUi();
        renderAnswerButtons(chords);
        showWarmup(r);
        $('start-btn').classList.add('hidden');
        $('play-btn').classList.remove('hidden');
        $('hint-btn').classList.toggle('hidden', state.part === 'test');
        if (state.part === 'test') {
            $('test-count').textContent = 'Question ' + (state.test.index + 1) + ' of ' + TEST_LENGTH;
            $('test-bar').value = state.test.index;
        }
        await playChords(q.chords);
    }

    function resetQuestionUi() {
        ['feedback', 'notation-section', 'compare-buttons', 'hear-chosen', 'next-btn', 'hint-text', 'test-result'].forEach(id => $(id).classList.add('hidden'));
        $('answer-buttons').classList.add('hidden');
        $('answer-buttons').innerHTML = '';
    }

    function showWarmup(r) {
        if (state.part !== 'practise' || !CH.warmupLength(r.new_chords, r.chords)) return;
        const what = $('part-intro').dataset.what || $('part-intro').textContent;
        $('part-intro').dataset.what = what;
        $('part-intro').innerHTML = figuresHtml(state.warmup > 0
            ? '<strong>Warm-up: just ' + andList(r.new_chords.map(roman)) + '</strong> (' + state.warmup + ' to go). Then the chords from earlier levels join in. ' + what
            : '<strong>Now all ' + r.chords.length + ' chords, mixed.</strong> ' + what);
    }

    function renderAnswerButtons(chords) {
        const box = $('answer-buttons');
        box.innerHTML = '';
        box.classList.remove('answered');
        ORDER.filter(id => chords.includes(id)).forEach(id => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-outline btn-lg';
            btn.dataset.chord = id;
            btn.innerHTML = '<span class="numeral">' + CH.CHORDS[id].roman + '</span><span class="term">' + figuresHtml(CH.CHORDS[id].term) + '</span>';
            btn.addEventListener('click', () => answer(id));
            box.appendChild(btn);
        });
        box.classList.remove('hidden');
    }

    function showHint() {
        const q = state.q;
        if (!q || state.part === 'test') return;
        const el = $('hint-text');
        el.className = 'alert mb-4';
        if (positioned()) {
            // Stage 2: the bass note tells you the chord and its position.
            const options = ORDER.filter(id => currentChords(row(state.level)).includes(id));
            const home = mode() === 'minor' ? 'la' : 'doh';
            el.innerHTML = '<i class="fas fa-lightbulb"></i><span>Listen to the lowest notes: first ' + home + ', then the bass of the chord. Sing up from ' + home + ' to find it: ' +
                andList(options.map(id => CH.bassSolfa(id) + ' is ' + roman(id))) + '.' +
                (options.some(id => roman(id) === 'Ic') ? ' Both Ic and V have ' + CH.bassSolfa(options.find(id => roman(id) === 'Ic')) +
                    ' in the bass, but in Ic the upper notes are still chord I, waiting to move.' : '') +
                (options.includes('mIIb') ? ' IIb and IVa both have re in the bass: listen above it for ti (IIb) or la (IVa).' : '') +
                '</span>';
            state.playing = true;
            setPlayButtons(true);
            Audio.playSequence(CH.bassHint(q), gap()).finally(() => {
                state.playing = false;
                setPlayButtons(false);
            });
            return;
        }
        // Root position: the bass is the chord's root. Minor keys are la-based.
        const minor = mode() === 'minor';
        const home = minor ? 'la' : 'doh';
        const levelChords = currentChords(row(state.level));
        const chords = ORDER.filter(id => levelChords.includes(id) && !CH.CHORDS[id].seventh);
        const roots = chords.map(CH.rootSolfa);
        el.innerHTML = '<i class="fas fa-lightbulb"></i><span>Listen to the lowest notes: first ' + home + (minor ? ' (the key note)' : '') +
            ', then the bass of the chord. ' +
            'Is the bass ' + andList(roots).replace(/ and ([^ ]+)$/, ' or $1') + '? Sing up from ' + home + ' to find it. ' +
            'The chord is named after its bass note: ' + andList(chords.map(id => CH.rootSolfa(id) + ' is ' + roman(id))) + '.' +
            (levelChords.some(id => CH.CHORDS[id].seventh)
                ? ' V7 has ' + (minor ? 'mi' : 'soh') + ' in the bass too, like V, but it sounds as if it wants to move on.' : '') +
            '</span>';
        state.playing = true;
        setPlayButtons(true);
        Audio.playSequence(CH.bassHint(q), gap()).finally(() => {
            state.playing = false;
            setPlayButtons(false);
        });
    }

    async function answer(chosen) {
        const q = state.q;
        if (!q || state.answered) return;
        state.answered = true;
        state.chosen = chosen;
        const correct = chosen === q.chord;
        if (state.part === 'practise' && state.warmup > 0) state.warmup--;
        state.recent.push(q.chord);

        // Not disabled: disabled buttons lose their colour, and the right answer should show green.
        $('answer-buttons').classList.add('answered');
        document.querySelectorAll('#answer-buttons .btn').forEach(b => {
            b.setAttribute('aria-disabled', 'true');
            if (b.dataset.chord === q.chord) b.classList.add('btn-success');
            else if (b.dataset.chord === chosen) b.classList.add('btn-error');
            else b.classList.add('opacity-50');
        });
        $('hint-text').classList.add('hidden');

        const fb = $('feedback');
        fb.className = 'alert mb-4 ' + (correct ? 'alert-success' : 'alert-error');
        fb.innerHTML = figuresHtml(correct
            ? '<i class="fas fa-check-circle"></i><div><strong>Yes! ' + CH.label(q.chord) + '.</strong> ' + CH.explain(q) + '</div>'
            : '<i class="fas fa-times-circle"></i><div><strong>Not quite. That was ' + CH.label(q.chord) + '.</strong> ' + CH.explain(q) +
              ' You chose ' + CH.label(chosen) + '.</div>');

        $('notation-section').classList.remove('hidden');
        $('notation-caption').innerHTML = figuresHtml('The key chord (I), then ' + q.chords[1].roman + ' (' + q.chords[1].name + ')' +
            (q.chords[1].figure ? ', figured ' + q.chords[1].figure : '') + (q.context === 'cadence' ? ', then V and I' : ''));
        window.AuralStaff.draw($('notation-output'), q.key, q.chords, 1);
        $('compare-buttons').classList.remove('hidden');
        $('hear-chosen').classList.toggle('hidden', correct);

        if (state.part === 'test') {
            const t = state.test;
            if (correct) t.score += 1;
            t.index += 1;
            $('test-bar').value = t.index;
            if (t.index >= TEST_LENGTH) return finishTest();
            $('next-btn').classList.remove('hidden');
            return;
        }

        notePractised();
        state.streak = correct ? state.streak + 1 : 0;
        const score = $('practice-score');
        score.textContent = state.streak + ' right in a row';
        score.classList.remove('hidden');
        const r = row(state.level);
        if (state.streak >= NUDGE_AFTER && !state.nudged && !r.passed) {
            state.nudged = true;
            const nudge = $('test-nudge');
            nudge.innerHTML = '<i class="fas fa-star"></i><span class="flex-1"><strong>' + state.streak + ' right in a row!</strong> Ready for the test?</span>' +
                '<button type="button" class="btn btn-sm btn-secondary" id="nudge-test">Take the test</button>';
            nudge.classList.remove('hidden');
            $('nudge-test').addEventListener('click', startTest);
        }
        $('next-btn').classList.remove('hidden');
    }

    // Practice isn't scored, but it counts as practising (once per level per visit).
    function notePractised() {
        if (state.practised.has(state.level)) return;
        state.practised.add(state.level);
        api('skill/practised/', { skill: SKILL + state.level }).catch(e => console.error(e));
    }

    async function finishTest() {
        const t = state.test;
        const passed = t.score >= TEST_PASS;
        let saved = false;
        try {
            const p = await api('skill/attempt/', { skill: SKILL + t.level, score: t.score, max_score: TEST_LENGTH });
            saved = !!(p && p.skill);
            const r = row(t.level);
            r.passed = p.passed;
            r.best_score = p.best_score;
            r.max_score = p.max_score;
            r.attempts = p.attempts;
            r.passed_at = p.passed_at;
            if (passed) r.retest_due = false;
            recomputeOpen();
        } catch (e) {
            console.error(e);
        }
        const next = row(t.level + 1);
        let text;
        if (passed && t.retest) text = '<strong>' + t.score + ' out of ' + TEST_LENGTH + ': re-test passed!</strong> Level ' + t.level + ' is fresh again.';
        else if (passed) text = '<strong>' + t.score + ' out of ' + TEST_LENGTH + ': passed!</strong> ' + (next
            ? 'Level ' + next.n + ' is unlocked: it adds ' + andList(next.new_chords.map(CH.label)) + '.'
            : 'You have passed every level. Well done!');
        else text = '<strong>' + t.score + ' out of ' + TEST_LENGTH + '.</strong> You need ' + TEST_PASS + ' to pass. Practise a bit more, then try again.';
        if (!saved) text += "<br>Sorry, your score couldn't be saved. Please check your connection and take the test again.";
        const el = $('test-result-text');
        el.className = 'alert mb-3 ' + (passed && saved ? 'alert-success' : 'alert-info');
        el.innerHTML = '<i class="fas ' + (passed ? 'fa-star' : 'fa-music') + '"></i><span>' + text + '</span>';
        $('test-next-level-btn').classList.toggle('hidden', !(passed && saved && next && next.open));
        if (window.AuralTeacherHelp) AuralTeacherHelp.show(!passed);
        $('test-result').classList.remove('hidden');
        $('test-progress').classList.add('hidden');
        ['play-btn'].forEach(id => $(id).classList.add('hidden'));
        state.test = null;
        state.part = 'practise';
        renderLevels();
    }

    // ------------------------------------------------------------------ Events

    $('practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('start-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('play-btn').addEventListener('click', () => { if (!state.playing && state.q) playChords(state.q.chords); });
    $('hint-btn').addEventListener('click', () => { if (!state.playing) showHint(); });
    $('next-btn').addEventListener('click', () => { if (!state.playing) nextQuestion(); });
    $('test-again-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('test-practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-next-level-btn').addEventListener('click', () => selectLevel(state.level + 1));
    $('hear-answer').addEventListener('click', () => { if (!state.playing && state.q) playChords(state.q.chords); });
    $('hear-chosen').addEventListener('click', () => {
        if (state.playing || !state.q || !state.chosen) return;
        playChords(CH.makeQuestion(state.chosen, state.q.key, Math.random, state.q.context).chords);
    });
    $('key-chord-btn').addEventListener('click', () => {
        if (state.playing) return;
        const key = state.q && !state.answered ? state.q.key : pickKey();
        playChords([CH.keyChord(key)]);
    });
    // A new key applies straight away: an unanswered question is played again in the new key.
    $('key-select').addEventListener('change', async () => {
        store($('key-select').value);
        const q = state.q;
        if (state.playing || !q || state.answered) return;
        state.q = CH.makeQuestion(q.chord, pickKey(q.key.id), Math.random, q.context);
        await playChords(state.q.chords);
    });

    // One dialog for both resets: all levels, or just the level chosen.
    let resetLevel = null;
    function openReset(n) {
        resetLevel = n;
        $('start-again-title').textContent = n ? 'Reset level ' + n + '?' : 'Reset your Stage ' + STAGE + ' Chords levels?';
        $('start-again-text').textContent = n
            ? 'Your level ' + n + ' test scores will be cleared, so you can do it again from the start. Your other levels aren\'t affected.'
            : 'Your Stage ' + STAGE + ' Chords levels and test scores will be cleared and you\'ll start again at its level 1. Stage ' + (3 - STAGE) +
              ' Chords and the other parts aren\'t affected.';
        $('start-again-confirm').textContent = n ? 'Reset level ' + n : 'Reset levels';
        $('start-again-error').classList.add('hidden');
        $('start-again-dialog').showModal();
    }
    $('start-again').addEventListener('click', () => openReset(null));
    $('reset-level').addEventListener('click', () => { if (!state.playing && state.part !== 'test') openReset(state.level); });
    $('start-again-confirm').addEventListener('click', async () => {
        const btn = $('start-again-confirm');
        btn.disabled = true;
        try {
            if (resetLevel) {
                await api('progress/reset/', { scope: 'chords', level: resetLevel, stage: STAGE });
                Object.assign(row(resetLevel), {
                    passed: false, best_score: null, max_score: null, attempts: 0, passed_at: null, retest_due: false, last_practised: null,
                });
                recomputeOpen();
                $('start-again-dialog').close();
                selectLevel(resetLevel);
                return;
            }
            await api('progress/reset/', { scope: 'chords', stage: STAGE });
            state.levels.forEach(r => Object.assign(r, {
                passed: false, best_score: null, max_score: null, attempts: 0, passed_at: null, retest_due: false,
            }));
            recomputeOpen();
            $('start-again-dialog').close();
            selectLevel(1);
        } catch (e) {
            console.error(e);
            $('start-again-error').classList.remove('hidden');
        } finally {
            btn.disabled = false;
        }
    });

    const learner = $('learner-select');
    if (learner) learner.addEventListener('change', () => {
        const url = new URL(window.location.href);
        if (learner.value) url.searchParams.set('child', learner.value);
        else url.searchParams.delete('child');
        window.location.href = url.toString();
    });

    // ------------------------------------------------------------------ Start

    renderKeySelect();
    const current = state.levels.find(r => r.current);
    selectLevel(current ? current.n : 1);
})();
