/*
 * Melodies: Which line?, Spot the change, and Sing or play it back.
 * Each activity has its own levels: practise, then a test (and a re-test 30
 * days after a pass), as in Chords.
 * Needs aural-core.js, audio-engine.js, cadence-core.js, melody-core.js,
 * melody-staff.js, pitch-tracker.js and VexFlow loaded first.
 *
 * Levels come from the server (apps/aural_training/melody_levels.py):
 * cfg.levels = {which: [rows], change: [rows], sing: [rows]}, one row per level:
 * {n, skill, label, passed, best_score, max_score, attempts, passed_at, retest_due, open, current}.
 */
(function () {
    'use strict';

    const CC = window.CadenceCore;
    const M = window.MelodyCore;
    const Core = window.AuralCore;
    const Audio = window.AuralAudio;
    const Pitch = window.AuralPitch;
    const Staff = window.MelodyStaff;
    const cfg = JSON.parse(document.getElementById('melody-config').textContent);
    const $ = (id) => document.getElementById(id);
    const wait = (ms) => new Promise(r => setTimeout(r, ms));

    const STAGE = cfg.stage === 2 ? 2 : 1;
    const MODE = STAGE === 2 ? 'minor' : 'major';
    const HOME = STAGE === 2 ? 'la' : 'doh';
    const ACTIVITIES = ['which', 'change', 'sing'];
    const ACTIVITY_NAMES = { which: 'Which line?', change: 'Spot the change', sing: 'Sing or play it back' };
    const NUDGE_AFTER = 5;
    // Crotchet beats a minute. Each page has its own Speed choice (user, 12 Dec
    // 2026); it starts at the Sing the Scale speed. Fast is for experienced pupils.
    const BPM = { slow: 60, steady: 76, quick: 92, fast: 112 };
    const TEST_REPLAYS = 1;
    const CHANGE_GAP_BEATS = 2;      // Spot the change: rest between the two playings          // in a test each melody can be heard once more (as in the exams)
    const RANDOM = 'random';
    const EASY_KEYS = { major: ['C', 'G', 'F'], minor: ['A', 'E', 'D'] };   // Surprise me, levels 1-3
    const LINE_LETTERS = 'ABCDE';
    const PLAY_RANGE = { minHz: 40, maxHz: 2500 };   // cello or bass guitar up to descant recorder and flute
    const FIRST_NOTE_WAIT_MS = 7000;  // Sing it back: give up if nothing is sung for this long
    const NEXT_NOTE_WAIT_MS = 5000;   // ... or no new note for this long
    const STORE = {
        activity: 'melody-activity',
        answerWith: 'melody-answer-with',
        key: STAGE === 2 ? 'melody-key-minor' : 'melody-key',
        speed: 'melody-speed',
    };
    const COLOURS = { right: '#15803d', wrong: '#b91c1c', played: '#4338ca' };

    const DESCRIPTIONS = {
        major: [
            'Short tunes on doh, re and mi, moving by step: two bars of 4/4 in crotchets and minims.',
            'Tunes from doh up to soh, moving by step.',
            'Doh, mi and soh can now leap to each other.',
            'Adds la above and the soh below doh: a range of a 6th.',
            'Any note from the soh below doh up to the doh above, with leaps of up to a 5th.',
            'Four-bar tunes in 4/4, 3/4 or 2/4, now with quavers.',
            'Adds dotted rhythms, and some tunes end on soh instead of doh.',
        ],
        minor: [
            'Short tunes on la, ti and doh (la is the key note), moving by step: two bars of 4/4 in crotchets and minims.',
            'Tunes from la up to mi, moving by step.',
            'La, doh and mi can now leap to each other.',
            'Adds fa above and the mi below la: a range of a 6th.',
            'Any note from the mi below la up to the la above, with leaps of up to a 5th. Si is the raised 7th.',
            'Four-bar tunes in 4/4, 3/4 or 2/4, now with quavers.',
            'Adds dotted rhythms, and some tunes end on mi instead of la.',
        ],
    };

    const state = {
        activity: stored(STORE.activity, 'which'),
        answerWith: stored(STORE.answerWith, 'sing'),
        levels: cfg.levels || {},
        level: 1,
        part: 'practise',
        q: null,
        answered: false,
        streak: 0,
        nudged: false,
        test: null,
        playing: false,
        run: null,           // Sing it back: the current listening run
        mic: null,           // null, 'on' or 'unavailable'
        ignoreUntil: Infinity,
        practised: new Set(),
        runGen: 0,          // each playing of a question gets a number, so a restarted one stops the old
    };
    if (!ACTIVITIES.includes(state.activity)) state.activity = 'which';
    if (!['sing', 'play'].includes(state.answerWith)) state.answerWith = 'sing';
    state.speed = stored(STORE.speed, cfg.playbackSpeed);
    if (!BPM[state.speed]) state.speed = 'steady';

    // ------------------------------------------------------------------ Helpers

    function stored(name, fallback) {
        try { return window.localStorage.getItem(name) || fallback; } catch (e) { return fallback; }
    }

    function store(name, value) {
        try { window.localStorage.setItem(name, value); } catch (e) { /* private mode etc. */ }
    }

    async function api(path, body) {
        const res = await fetch(cfg.apiBase + path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': cfg.csrfToken },
            body: JSON.stringify(Object.assign({ child_profile: cfg.childProfile }, body)),
        });
        if (!res.ok) throw new Error('Request failed: ' + res.status);
        return res.json();
    }

    const rows = () => state.levels[state.activity] || [];
    const row = (n) => rows().find(r => r.n === n);
    const level = () => M.levelFor(state.level, STAGE);
    const testInfo = () => (cfg.tests && cfg.tests[state.activity]) || { length: 10, pass: 8 };
    const skill = (n) => (STAGE === 2 ? 'melody.s2.' : 'melody.') + state.activity + '.level' + n;
    // A question keeps the speed it was asked at (a test question never changes speed).
    const bpm = () => (state.q && state.q.bpm) || BPM[state.speed];
    const singing = () => state.activity === 'sing' && state.answerWith === 'sing';

    function show(id, on = true) { $(id).classList.toggle('hidden', !on); }
    function setStatus(text) { $('status').textContent = text || ''; }

    function clefFor() {
        if (cfg.clef === 'bass') return 'bass';
        if (cfg.clef === 'mixed') return Math.random() < 0.5 ? 'bass' : 'treble';
        return 'treble';
    }

    // ------------------------------------------------------------------ Levels

    function recomputeOpen() {
        const list = rows();
        const first = list.find(r => !r.passed);
        const current = first ? first.n : list.length;
        const highestPassed = Math.max(0, ...list.filter(r => r.passed).map(r => r.n));
        list.forEach(r => {
            r.open = !!cfg.openAll || r.passed || r.n <= Math.max(current, highestPassed + 1) || r.attempts > 0;
            r.current = r.n === current;
        });
    }

    function renderActivity() {
        document.querySelectorAll('#activity-switch [data-activity]').forEach(b => {
            const on = b.dataset.activity === state.activity;
            b.className = 'btn ' + (on ? 'btn-primary' : 'btn-outline');
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        $('activity-title').textContent = ACTIVITY_NAMES[state.activity] + (STAGE === 2 ? ': minor keys' : '');
        $('activity-intro').textContent = {
            which: 'A few short lines are written out and one of them is played. Which one did you hear?',
            change: 'A line is played as written, then again with one note changed. Which note changed?',
            sing: 'Hear a short tune, then sing it back, or play it on your instrument. The microphone listens for the notes (any octave counts).',
        }[state.activity];
        renderSettings();
    }

    function renderLevels() {
        const list = $('level-list');
        list.innerHTML = '';
        rows().forEach(r => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn level-btn ' + (r.n === state.level ? 'btn-primary' : 'btn-outline');
            btn.disabled = !r.open;
            let badge = '';
            if (!r.open) badge = '<i class="fas fa-lock ml-1"></i>';
            else if (r.retest_due) badge = '<span class="badge badge-warning badge-sm ml-1">Re-test due</span>';
            else if (r.passed) badge = '<span class="badge badge-success badge-sm ml-1"><i class="fas fa-check mr-1"></i>' + r.best_score + '/' + r.max_score + '</span>';
            else if (r.max_score) badge = '<span class="badge badge-ghost badge-sm ml-1">Best ' + r.best_score + '/' + r.max_score + '</span>';
            btn.innerHTML = '<span class="font-bold">Level ' + r.n + badge + '</span><span class="text-xs font-normal opacity-80">' +
                M.levelFor(r.n, STAGE).short + '</span>';
            btn.addEventListener('click', () => selectLevel(r.n));
            list.appendChild(btn);
        });

        const r = row(state.level);
        if (!r) return;
        const t = testInfo();
        $('level-title').textContent = 'Level ' + r.n + ': ' + level().title;
        $('level-description').textContent = DESCRIPTIONS[MODE][r.n - 1];
        let status;
        if (r.retest_due) status = "Passed, but it's been a while: take the test again to keep it fresh.";
        else if (r.passed) status = 'Passed. Your best score: ' + r.best_score + ' out of ' + r.max_score + '.';
        else status = 'Practise as much as you like, then take the test: ' + t.length + (state.activity === 'sing' ? ' tunes' : ' questions') +
            ', ' + t.pass + ' to pass.' + (r.max_score ? ' Your best so far: ' + r.best_score + ' out of ' + r.max_score + '.' : '');
        $('level-progress-text').textContent = status;
        show('reset-level', !!r.attempts && state.part !== 'test');
        $('test-btn').innerHTML = '<i class="fas fa-clipboard-check mr-2"></i>' +
            (r.retest_due ? 'Take the re-test' : r.passed ? 'Take the test again' : 'Take the test');

        const due = rows().filter(x => x.retest_due).sort((a, b) => new Date(a.passed_at) - new Date(b.passed_at))[0];
        const nudge = $('retest-nudge');
        nudge.classList.toggle('hidden', !due || state.part === 'test');
        if (due) {
            nudge.innerHTML = '<i class="fas fa-clock"></i><span class="flex-1">It\'s a while since you passed <strong>Level ' + due.n + '</strong>. ' +
                'Take its re-test to keep it fresh.</span><button type="button" class="btn btn-sm" id="retest-go">Take the re-test</button>';
            $('retest-go').addEventListener('click', () => { state.level = due.n; startTest(); });
        }
    }

    // Stops whatever is playing or listening; an unfinished test isn't saved.
    function halt() {
        Audio.stop();
        endRun();
        state.playing = false;
        setPlayButtons(false);
        clearBeats();
    }

    function selectLevel(n) {
        const r = row(n);
        if (!r || !r.open) return;
        halt();
        state.level = n;
        state.part = 'practise';
        state.test = null;
        state.q = null;
        resetQuestionUi();
        showPart();
        $('start-btn').innerHTML = '<i class="fas fa-play mr-2"></i>Start practising';
        show('start-btn');
        show('play-btn', false);
        renderLevels();
    }

    function selectActivity(activity) {
        if (!ACTIVITIES.includes(activity)) return;
        state.activity = activity;
        store(STORE.activity, activity);
        renderActivity();
        const current = rows().find(r => r.current);
        selectLevel(current ? current.n : 1);
    }

    // ------------------------------------------------------------------ Settings and keys

    function renderSettings() {
        show('sing-play-box', state.activity === 'sing');
        document.querySelectorAll('#sing-play [data-answer-with]').forEach(b => {
            const on = b.dataset.answerWith === state.answerWith;
            b.className = 'btn join-item ' + (on ? 'btn-primary' : 'btn-outline');
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        show('key-box', !singing());
        let note;
        if (state.activity !== 'sing') note = 'Lines are written in this key. "Surprise me" changes the key each time.';
        else if (singing()) {
            const voice = cfg.voice || {};
            note = 'Tunes are in keys close to your own ' + HOME + ' from Sing the Scale, so they suit your voice. Sing in any octave.' +
                (voice.saved ? '' : ' You haven\'t chosen your voice in Sing the Scale yet, so this uses a key that suits most voices.');
        } else {
            note = 'Play on any instrument. Choose a key that suits it: the microphone listens for the notes that sound, in any octave, ' +
                'so it works for transposing instruments too. Play one note at a time.';
        }
        $('settings-note').textContent = note;
        document.querySelectorAll('#speed [data-speed]').forEach(b => {
            const on = b.dataset.speed === state.speed;
            b.className = 'btn join-item ' + (on ? 'btn-primary' : 'btn-outline');
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
    }

    function renderKeySelect() {
        const sel = $('key-select');
        sel.innerHTML = '';
        CC.KEYS[MODE].forEach(k => {
            const opt = document.createElement('option');
            opt.value = k.id;
            opt.textContent = CC.keyLabel(CC.keyFor(k.id, MODE));
            sel.appendChild(opt);
        });
        const rnd = document.createElement('option');
        rnd.value = RANDOM;
        rnd.textContent = 'Surprise me (a different key each time)';
        sel.appendChild(rnd);
        const saved = stored(STORE.key, CC.KEYS[MODE][0].id);
        sel.value = [...sel.options].some(o => o.value === saved) ? saved : CC.KEYS[MODE][0].id;
    }

    function pickKey(previousId) {
        if ($('key-select').value !== RANDOM) return CC.keyFor($('key-select').value, MODE);
        let pool = state.level <= 3 ? EASY_KEYS[MODE] : CC.KEYS[MODE].map(k => k.id);
        if (pool.length > 1) pool = pool.filter(id => id !== previousId);
        return CC.keyFor(pool[Math.floor(Math.random() * pool.length)], MODE);
    }

    // ------------------------------------------------------------------ Playing

    /*
     * A timeline of clicks, notes and rests. Parts:
     *   {clicks: true}        a bar of clicks (count-in)
     *   {melody, midis}       a melody
     *   {rest: beats}         silence
     * Returns {notes, clicks, starts: [start time of each part], end}.
     */
    function timeline(meter, parts) {
        const beat = 60 / bpm();
        const beats = M.METERS[meter].beats;
        const notes = [], clicks = [], starts = [];
        let t = 0;
        parts.forEach(p => {
            starts.push(t);
            if (p.clicks) {
                for (let i = 0; i < beats; i++) clicks.push({ time: t + i * beat, accent: i === 0, beat: i });
                t += beats * beat;
            } else if (p.melody) {
                p.melody.notes.forEach((n, i) => {
                    const dur = M.durSeconds(n.dur, bpm());
                    notes.push({ midi: p.midis[i], start: t, dur, part: starts.length - 1, index: i });
                    t += dur;
                });
            } else if (p.rest) {
                t += p.rest * beat;
            }
        });
        return { notes, clicks, starts, end: t };
    }

    function renderBeats(meter) {
        const box = $('beats');
        box.innerHTML = '';
        for (let i = 0; i < M.METERS[meter].beats; i++) {
            const d = document.createElement('span');
            d.className = 'beat' + (i === 0 ? ' accent' : '');
            box.appendChild(d);
        }
    }

    function lightBeat(i) {
        Array.from($('beats').children).forEach((d, k) => d.classList.toggle('on', k === i));
    }

    function clearBeats() {
        Array.from($('beats').children).forEach(d => d.classList.remove('on'));
    }

    async function playTimeline(tl, meter, onNote) {
        state.playing = true;
        setPlayButtons(true);
        renderBeats(meter);
        try {
            await Audio.playTimed({
                notes: tl.notes,
                clicks: tl.clicks,
                onClick: (i) => { lightBeat(tl.clicks[i].beat); setTimeout(clearBeats, 250); },
                onNote,
            });
        } finally {
            state.playing = false;
            setPlayButtons(false);
            clearBeats();
        }
    }

    function setPlayButtons(disabled) {
        ['play-btn', 'start-btn', 'key-select', 'practise-btn', 'test-btn'].forEach(id => { $(id).disabled = disabled; });
        document.querySelectorAll('#speed .btn').forEach(b => { b.disabled = disabled; });
        document.querySelectorAll('#compare-buttons .btn').forEach(b => { b.disabled = disabled; });
    }

    // The sound of a melody: as written, or in Sing mode from the singer's own tonic.
    function midisFor(q, melody) {
        if (q.soundTonic != null) return M.soundMidis(melody, MODE, q.soundTonic);
        return M.realise(melody, q.key, q.clef).map(n => n.midi);
    }

    // ------------------------------------------------------------------ Practice and tests

    function showPart() {
        const testing = state.part === 'test';
        show('test-progress', testing);
        show('practice-head', !testing);
        show('test-result', false);
        show('test-nudge', false);
        show('practice-score', false);
        $('part-intro').textContent = {
            which: "You'll hear a bar of clicks, then one of the lines. Tap the line you heard.",
            change: "You'll hear a bar of clicks and the line as written, then straight after it the line again with one note changed. Tap the note that changed.",
            sing: "You'll hear a bar of clicks and the tune, then another bar of clicks. Then it's your turn: " +
                (state.answerWith === 'sing' ? 'sing it back (on "la", or any sound you like).' : 'play it back on your instrument.'),
        }[state.activity] + (testing ? ' You can hear each one once more.' : '');
        $('practise-btn').classList.toggle('btn-active', !testing);
        show('test-choice-note', testing);
    }

    function startPractice() {
        halt();
        state.part = 'practise';
        state.test = null;
        state.streak = 0;
        state.nudged = false;
        showPart();
        renderLevels();
        nextQuestion();
    }

    function startTest() {
        const r = row(state.level);
        if (!r || !r.open) return;
        halt();
        const t = testInfo();
        state.part = 'test';
        state.test = { activity: state.activity, level: r.n, index: 0, score: 0, retest: r.passed, length: t.length, pass: t.pass };
        $('test-title').textContent = 'Level ' + r.n + (r.passed ? ' re-test' : ' test');
        $('test-rules').textContent = (state.activity === 'sing' ? t.length + ' tunes' : t.length + ' questions') + ', ' + t.pass + ' to pass.';
        $('test-bar').max = t.length;
        showPart();
        renderLevels();
        nextQuestion();
        $('training-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function resetQuestionUi() {
        ['feedback', 'notation-section', 'compare-buttons', 'next-btn', 'test-result', 'lines', 'change-box',
            'sing-box', 'self-mark', 'stop-btn'].forEach(id => show(id, false));
        $('lines').innerHTML = '';
        $('lines').classList.remove('answered');
        $('change-staff').innerHTML = '';
        $('change-box').classList.remove('answered');
        $('sing-notes').innerHTML = '';
        $('compare-buttons').innerHTML = '';
        setStatus('');
    }

    // The question's key (and, in Sing mode, the pitch of its tonic).
    // Each question keeps its own Sing / Play choice, so a change in a test
    // waits for the next question.
    function chooseKey(q, previousKeyId) {
        if (q.activity === 'sing' && q.answerWith === 'sing') {
            const voiceTonic = (cfg.voice && cfg.voice.tonic_midi) || 60;
            const near = M.singKeyNear(voiceTonic, MODE, Math.random, previousKeyId);
            q.key = CC.keyFor(near.keyId, MODE);
            q.soundTonic = near.tonicMidi;
        } else {
            q.key = pickKey(previousKeyId);
            q.soundTonic = null;
        }
    }

    /*
     * A new key, speed, or Sing / Play, chosen mid-question (agreed 12 Dec 2026):
     * in practice an unanswered question is redrawn in the new key (the same
     * tune) and played again; once answered, or in a test, it starts with the
     * next question (a test question is never played again for free).
     */
    function applyNewChoice() {
        const q = state.q;
        if (!q || state.answered || state.part === 'test') return;
        halt();
        q.answerWith = state.answerWith;
        q.bpm = BPM[state.speed];
        chooseKey(q, q.key.id);
        if (q.activity === 'which') {
            renderLines();
            playQuestion();
        } else if (q.activity === 'change') {
            renderChange();
            playQuestion();
        } else {
            startSing(true);
        }
    }

    function makeQuestion() {
        const lv = level();
        const previousKeyId = state.q ? state.q.key.id : null;
        const q = { activity: state.activity, replays: 0, clef: clefFor(), answerWith: state.answerWith, bpm: BPM[state.speed] };
        chooseKey(q, previousKeyId);
        if (state.activity === 'which') {
            Object.assign(q, M.whichLineQuestion(lv));
            q.meter = q.lines[0].meter;
        } else if (state.activity === 'change') {
            Object.assign(q, M.spotChangeQuestion(lv));
            q.meter = q.written.meter;
        } else {
            q.melody = M.generate(lv);
            q.meter = q.melody.meter;
        }
        return q;
    }

    async function nextQuestion() {
        halt();
        state.q = makeQuestion();
        state.answered = false;
        resetQuestionUi();
        show('start-btn', false);
        show('play-btn');
        if (state.part === 'test') {
            $('test-count').textContent = (state.activity === 'sing' ? 'Tune ' : 'Question ') + (state.test.index + 1) + ' of ' + state.test.length;
            $('test-bar').value = state.test.index;
        }
        renderPlayButton();
        if (state.activity === 'which') renderLines();
        else if (state.activity === 'change') renderChange();
        else return startSing();
        await playQuestion();
    }

    function renderPlayButton() {
        const q = state.q;
        const left = state.part === 'test' ? TEST_REPLAYS - q.replays : null;
        $('play-btn').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Hear it again' + (left !== null ? ' (' + left + ' left)' : '');
        show('play-btn', !state.answered && (left === null || left > 0));
    }

    async function playQuestion() {
        const q = state.q;
        if (!q) return;
        const gen = ++state.runGen;
        const current = () => state.q === q && !state.answered && gen === state.runGen;
        if (state.activity === 'which') {
            const line = q.lines[q.answer];
            setStatus('Listen...');
            await playTimeline(timeline(q.meter, [{ clicks: true }, { melody: line, midis: midisFor(q, line) }]), q.meter);
            if (current()) setStatus('Which line was it?');
        } else if (state.activity === 'change') {
            await playChange(q, current);
            if (current()) setStatus('Which note changed?');
        }
    }

    // The line as written, two beats' rest, then the changed line at the same tempo.
    async function playChange(q, current) {
        const tl = timeline(q.meter, [
            { clicks: true }, { melody: q.written, midis: midisFor(q, q.written) },
            { rest: CHANGE_GAP_BEATS },
            { melody: q.played, midis: midisFor(q, q.played) },
        ]);
        const secondStart = tl.starts[3];
        setStatus('First, as written...');
        const timer = setTimeout(() => { if (current()) setStatus('Now listen for the change...'); }, (secondStart * 1000) + 150);
        try {
            await playTimeline(tl, q.meter);
        } finally {
            clearTimeout(timer);
        }
    }

    async function replay() {
        const q = state.q;
        if (!q || state.playing || state.answered) return;
        if (state.part === 'test') {
            if (q.replays >= TEST_REPLAYS) return;
            q.replays++;
        }
        renderPlayButton();
        if (state.activity === 'sing') return startSing(true);
        await playQuestion();
    }

    // ------------------------------------------------------------------ Which line?

    function renderLines() {
        const q = state.q;
        const box = $('lines');
        box.innerHTML = '';
        show('lines');   // before measuring, so the lines can fit the screen
        // Less the padding and border, and the letter unless it sits above (phones).
        const fit = box.clientWidth - (window.matchMedia('(max-width: 480px)').matches ? 30 : 70);
        q.lines.forEach((line, i) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'line-choice';
            btn.dataset.index = i;
            btn.setAttribute('aria-label', 'Line ' + LINE_LETTERS[i]);
            btn.innerHTML = '<span class="line-letter">' + LINE_LETTERS[i] + '</span><span class="line-staff"></span>';
            box.appendChild(btn);
            Staff.draw(btn.querySelector('.line-staff'), q.key, M.realise(line, q.key, q.clef), line.meter, { clef: q.clef, maxWidth: fit });
            btn.addEventListener('click', () => answerWhich(i));
        });
    }

    function answerWhich(i) {
        const q = state.q;
        if (!q || state.answered || q.activity !== 'which') return;
        halt();
        const correct = i === q.answer;
        $('lines').classList.add('answered');
        document.querySelectorAll('#lines .line-choice').forEach((b, k) => {
            if (k === q.answer) b.classList.add('right');
            else if (k === i) b.classList.add('wrong');
        });
        const right = LINE_LETTERS[q.answer], chose = LINE_LETTERS[i];
        feedback(correct,
            correct ? '<strong>Yes! It was line ' + right + '.</strong>'
                : '<strong>Not quite. It was line ' + right + '.</strong> You chose line ' + chose + '. Listen to both and follow the music to hear where they differ.');
        compareButtons(q.lines.map((line, k) => ({
            label: 'Hear line ' + LINE_LETTERS[k], melody: line,
        })));
        finishAnswer(correct);
    }

    // ------------------------------------------------------------------ Spot the change

    function renderChange() {
        const q = state.q;
        show('change-box');
        $('change-box').classList.remove('answered');
        const notes = M.realise(q.written, q.key, q.clef);
        q.writtenNotes = notes;
        Staff.draw($('change-staff'), q.key, notes, q.meter, {
            clef: q.clef,
            onTap: (i) => tapNote(i),
            tapLabel: (i) => 'Note ' + (i + 1) + ' of ' + notes.length,
        });
    }

    function tapNote(i) {
        const q = state.q;
        if (!q || state.answered || q.activity !== 'change' || state.playing) return;
        answerChange(i);
    }

    function answerChange(i) {
        const q = state.q;
        if (!q || state.answered) return;
        halt();
        const placeRight = q.indices.includes(i);
        const correct = placeRight;
        $('change-box').classList.add('answered');

        // The line as written, with the changed note(s) in green and a wrong choice in red.
        const colours = {};
        q.indices.forEach(k => { colours[k] = COLOURS.right; });
        if (!placeRight) colours[i] = COLOURS.wrong;
        Staff.draw($('change-staff'), q.key, q.writtenNotes, q.meter, { clef: q.clef, colours });

        const n = q.indices[0];
        const was = q.writtenNotes[n], now = M.realise(q.played, q.key, q.clef)[n];
        const what = 'Note ' + (n + 1) + ' changed: written ' + was.solfa + ', played ' + now.solfa + ' (' + (now.midi > was.midi ? 'higher' : 'lower') + ').';
        const text = correct
            ? '<strong>Yes!</strong> ' + what
            : '<strong>Not quite.</strong> ' + what + ' You chose note ' + (i + 1) + '.';
        feedback(correct, text);

        // What was played the second time.
        const played = M.realise(q.played, q.key, q.clef);
        const playedColours = {};
        q.indices.forEach(k => { playedColours[k] = COLOURS.played; });
        show('notation-section');
        Staff.draw($('notation-output'), q.key, played, q.meter, { clef: q.clef, colours: playedColours });
        $('notation-caption').textContent = 'What was played the second time, with the change in blue.';
        compareButtons([
            { label: 'Hear it as written', melody: q.written },
            { label: 'Hear the changed version', melody: q.played },
        ]);
        finishAnswer(correct);
    }

    // ------------------------------------------------------------------ Sing or play it back

    async function ensureMic() {
        const range = state.q && state.q.answerWith === 'play' ? PLAY_RANGE : null;
        if (state.mic === 'on') {
            Pitch.setRange(range);
            return Pitch.wake();
        }
        if (state.mic === 'unavailable' || !Pitch.isSupported()) { state.mic = 'unavailable'; return false; }
        try {
            await Pitch.start(onFrame, range || {});
            state.mic = 'on';
        } catch (e) {
            console.error(e);
            state.mic = 'unavailable';
        }
        return state.mic === 'on';
    }

    function micMissingText() {
        if (!Pitch.isSupported()) {
            return window.isSecureContext
                ? "This browser can't use the microphone here, so you'll check yourself."
                : "The microphone only works on a secure (https) page, so you'll check yourself.";
        }
        return "The microphone isn't on, so you'll check yourself. You can allow the microphone in your browser's settings for this site.";
    }

    function onFrame(f) {
        const run = state.run;
        if (run && run.onFrame && f.time >= state.ignoreUntil) run.onFrame(f);
    }

    Pitch.onStopped(() => {
        if (state.run && state.run.useMic) {
            endRun();
            setStatus('');
            feedbackNeutral('<i class="fas fa-microphone-slash"></i><span>The microphone has stopped. Press <b>Hear it again</b> to try again.</span>');
        }
    });

    function endRun() {
        const run = state.run;
        if (!run) return;
        if (run.cleanup) run.cleanup();
        state.run = null;
        state.ignoreUntil = Infinity;
        show('stop-btn', false);
    }

    function renderSingNotes(q) {
        const box = $('sing-notes');
        box.innerHTML = '';
        q.melody.notes.forEach((n, i) => {
            const el = document.createElement('span');
            el.className = 'sing-note';
            el.textContent = i + 1;
            box.appendChild(el);
        });
        show('sing-box');
    }

    function markSing(i, cls, on = true) {
        const el = $('sing-notes').children[i];
        if (el) el.classList.toggle(cls, on);
    }

    // Count-in, the tune, a bar of clicks, then listen (or, without a mic, check yourself).
    async function startSing(again = false) {
        const q = state.q;
        if (!q || state.answered) return;
        const gen = ++state.runGen;
        endRun();
        renderSingNotes(q);
        show('self-mark', false);
        hideFeedback();
        const useMic = await ensureMic();
        if (state.q !== q || gen !== state.runGen) return;
        const midis = midisFor(q, q.melody);
        const tl = timeline(q.meter, [{ clicks: true }, { melody: q.melody, midis }, { clicks: true }]);
        const answerAt = tl.starts[2];
        setStatus(again ? 'Listen again...' : 'Listen...');
        state.ignoreUntil = Infinity;
        const timer = setTimeout(() => {
            if (state.q === q && !state.answered) setStatus('Get ready: your turn after the clicks...');
        }, answerAt * 1000 + 150);
        await playTimeline(tl, q.meter, (i) => {
            const k = tl.notes[i].index;
            Array.from($('sing-notes').children).forEach(el => el.classList.remove('playing'));
            if (tl.notes[i].part === 1) markSing(k, 'playing', true);
        });
        clearTimeout(timer);
        if (gen !== state.runGen) return;   // started again (new key, or Sing / Play)
        Array.from($('sing-notes').children).forEach(el => el.classList.remove('playing'));
        if (state.q !== q || state.answered) return;
        Audio.stop();
        if (useMic) listen(q, midis);
        else selfCheck(q, midis);
    }

    function listen(q, midis) {
        const matcher = new Core.SequenceMatcher(midis, { holdMs: 180, skipHoldMs: 250, toleranceCents: 50 });
        let lastProgress = performance.now();
        let started = false;
        const verb = q.answerWith === 'sing' ? 'Sing' : 'Play';
        const markResults = () => {
            matcher.results.forEach((r, k) => {
                if (!r) return;
                markSing(k, r === 'hit' ? 'hit' : 'missed', true);
            });
        };
        const done = () => {
            if (state.run !== run) return;
            matcher.finish();
            markResults();
            endRun();
            answerSing(matcher.results.map(r => r === 'hit'));
        };
        const run = {
            useMic: true,
            onFrame: (f) => {
                const { event } = matcher.update(f.midi, f.time);
                if (f.midi !== null && !started) { started = true; lastProgress = f.time; }
                if (event) {
                    lastProgress = f.time;
                    markResults();
                    setStatus(matcher.index + ' of ' + midis.length + ' notes');
                    if (matcher.done) done();
                }
            },
            cleanup: () => clearInterval(timer),
        };
        state.run = run;
        state.ignoreUntil = performance.now() + 50;
        setStatus('Your turn! ' + verb + ' it back.');
        $('stop-btn').innerHTML = '<i class="fas fa-stop mr-2"></i>I\'ve finished';
        $('stop-btn').onclick = done;
        show('stop-btn');
        const timer = setInterval(() => {
            const limit = started ? NEXT_NOTE_WAIT_MS : FIRST_NOTE_WAIT_MS;
            if (performance.now() - lastProgress > limit) done();
        }, 300);
    }

    // No mic: answer, then hear the tune again and say whether yours matched.
    function selfCheck(q, midis) {
        const verb = q.answerWith === 'sing' ? 'Sing' : 'Play';
        feedbackNeutral('<i class="fas fa-microphone-slash"></i><span>' + micMissingText() + '</span>');
        setStatus(verb + ' it now, then press "I\'ve finished".');
        $('stop-btn').innerHTML = '<i class="fas fa-check mr-2"></i>I\'ve finished';
        show('stop-btn');
        $('stop-btn').onclick = async () => {
            show('stop-btn', false);
            show('play-btn', false);
            setStatus('Listen: did yours sound the same?');
            await playTimeline(timeline(q.meter, [{ melody: q.melody, midis }]), q.meter);
            if (state.q !== q) return;
            setStatus('');
            show('self-mark');
            $('self-yes').onclick = () => { show('self-mark', false); answerSing(null, true); };
            $('self-no').onclick = () => { show('self-mark', false); answerSing(null, false); };
        };
    }

    // hits: one true/false per note (mic), or null when the learner checked themselves.
    function answerSing(hits, selfCorrect) {
        const q = state.q;
        if (!q || state.answered) return;
        halt();
        const n = q.melody.notes.length;
        let correct, text;
        if (hits) {
            const got = hits.filter(Boolean).length;
            // Every note, or all but one in a longer tune.
            correct = got >= (n >= 6 ? n - 1 : n);
            text = correct
                ? '<strong>' + (got === n ? 'All ' + n + ' notes!' : got + ' of ' + n + ' notes: well done!') + '</strong>'
                : '<strong>' + got + ' of ' + n + ' notes.</strong> Listen again and follow the music below.';
        } else {
            correct = !!selfCorrect;
            text = correct ? '<strong>Well done!</strong>' : '<strong>Keep at it.</strong> Listen again and follow the music below.';
        }
        feedback(correct, text);
        const notes = M.realise(q.melody, q.key, q.clef);
        const colours = {};
        if (hits) hits.forEach((h, i) => { colours[i] = h ? COLOURS.right : COLOURS.wrong; });
        show('notation-section');
        Staff.draw($('notation-output'), q.key, notes, q.meter, { clef: q.clef, colours, showSolfa: true });
        $('notation-caption').textContent = 'The tune' + (q.answerWith === 'sing' ? '' : ' in ' + CC.keyLabel(q.key)) +
            (hits ? ': notes in green were in tune, red ones were missed.' : '.');
        compareButtons([{ label: 'Hear the tune', melody: q.melody }]);
        finishAnswer(correct);
    }

    // ------------------------------------------------------------------ Answering

    function hideFeedback() {
        $('feedback').className = 'alert mb-4 hidden';
    }

    function feedback(correct, html) {
        const fb = $('feedback');
        fb.className = 'alert mb-4 ' + (correct ? 'alert-success' : 'alert-error');
        fb.innerHTML = '<i class="fas ' + (correct ? 'fa-check-circle' : 'fa-times-circle') + '"></i><div>' + html + '</div>';
    }

    function feedbackNeutral(html) {
        const fb = $('feedback');
        fb.className = 'alert alert-warning mb-4';
        fb.innerHTML = html;
    }

    function compareButtons(items) {
        const q = state.q;
        const box = $('compare-buttons');
        box.innerHTML = '';
        items.forEach(it => {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'btn btn-outline btn-sm';
            b.innerHTML = '<i class="fas fa-volume-high mr-1"></i>' + it.label;
            b.addEventListener('click', () => {
                if (state.playing) return;
                playTimeline(timeline(q.meter, [{ clicks: true }, { melody: it.melody, midis: midisFor(q, it.melody) }]), q.meter);
            });
            box.appendChild(b);
        });
        show('compare-buttons');
    }

    function finishAnswer(correct) {
        state.answered = true;
        show('play-btn', false);
        show('stop-btn', false);
        setStatus('');
        if (state.part === 'test') {
            const t = state.test;
            if (correct) t.score += 1;
            t.index += 1;
            $('test-bar').value = t.index;
            if (t.index >= t.length) return finishTest();
            show('next-btn');
            return;
        }
        notePractised();
        state.streak = correct ? state.streak + 1 : 0;
        $('practice-score').textContent = state.streak + ' right in a row';
        show('practice-score');
        const r = row(state.level);
        if (state.streak >= NUDGE_AFTER && !state.nudged && !r.passed) {
            state.nudged = true;
            const nudge = $('test-nudge');
            nudge.innerHTML = '<i class="fas fa-star"></i><span class="flex-1"><strong>' + state.streak + ' right in a row!</strong> Ready for the test?</span>' +
                '<button type="button" class="btn btn-sm btn-secondary" id="nudge-test">Take the test</button>';
            show('test-nudge');
            $('nudge-test').addEventListener('click', startTest);
        }
        show('next-btn');
    }

    // Practice isn't scored, but it counts as practising (once per level per visit).
    function notePractised() {
        const id = state.activity + state.level;
        if (state.practised.has(id)) return;
        state.practised.add(id);
        api('skill/practised/', { skill: skill(state.level) }).catch(e => console.error(e));
    }

    async function finishTest() {
        const t = state.test;
        const passed = t.score >= t.pass;
        let saved = false;
        const list = state.levels[t.activity];
        try {
            const p = await api('skill/attempt/', { skill: (STAGE === 2 ? 'melody.s2.' : 'melody.') + t.activity + '.level' + t.level, score: t.score, max_score: t.length });
            saved = !!(p && p.skill);
            const r = list.find(x => x.n === t.level);
            Object.assign(r, { passed: p.passed, best_score: p.best_score, max_score: p.max_score, attempts: p.attempts, passed_at: p.passed_at });
            if (passed) r.retest_due = false;
            recomputeOpen();
        } catch (e) {
            console.error(e);
        }
        const next = list.find(x => x.n === t.level + 1);
        let text;
        if (passed && t.retest) text = '<strong>' + t.score + ' out of ' + t.length + ': re-test passed!</strong> Level ' + t.level + ' is fresh again.';
        else if (passed) text = '<strong>' + t.score + ' out of ' + t.length + ': passed!</strong> ' + (next
            ? 'Level ' + next.n + ' is unlocked: ' + M.levelFor(next.n, STAGE).title.toLowerCase() + '.'
            : 'You have passed every level. Well done!');
        else text = '<strong>' + t.score + ' out of ' + t.length + '.</strong> You need ' + t.pass + ' to pass. Practise a bit more, then try again.';
        if (!saved) text += "<br>Sorry, your score couldn't be saved. Please check your connection and take the test again.";
        const el = $('test-result-text');
        el.className = 'alert mb-3 ' + (passed && saved ? 'alert-success' : 'alert-info');
        el.innerHTML = '<i class="fas ' + (passed ? 'fa-star' : 'fa-music') + '"></i><span>' + text + '</span>';
        if (window.AuralTeacherHelp) AuralTeacherHelp.show(!passed);
        show('test-next-level-btn', passed && saved && !!next && next.open);
        show('test-result');
        show('test-progress', false);
        show('next-btn', false);
        state.test = null;
        state.part = 'practise';
        show('test-choice-note', false);
        renderLevels();
    }

    // ------------------------------------------------------------------ Events

    document.querySelectorAll('#activity-switch [data-activity]').forEach(b =>
        b.addEventListener('click', () => selectActivity(b.dataset.activity)));
    document.querySelectorAll('#sing-play [data-answer-with]').forEach(b => b.addEventListener('click', () => {
        if (state.answerWith === b.dataset.answerWith) return;
        state.answerWith = b.dataset.answerWith;
        store(STORE.answerWith, state.answerWith);
        renderSettings();
        if (state.activity === 'sing') {
            showPart();
            applyNewChoice();
        }
    }));
    $('practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('start-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('play-btn').addEventListener('click', replay);
    $('next-btn').addEventListener('click', () => { if (!state.playing) nextQuestion(); });
    $('test-again-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('test-practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-next-level-btn').addEventListener('click', () => selectLevel(state.level + 1));
    document.querySelectorAll('#speed [data-speed]').forEach(b => b.addEventListener('click', () => {
        if (state.speed === b.dataset.speed || state.playing) return;
        state.speed = b.dataset.speed;
        store(STORE.speed, state.speed);
        renderSettings();
        applyNewChoice();
    }));
    $('key-select').addEventListener('change', () => {
        store(STORE.key, $('key-select').value);
        applyNewChoice();
    });

    let resetLevel = null;
    function openReset(n) {
        resetLevel = n;
        const name = ACTIVITY_NAMES[state.activity];
        $('start-again-title').textContent = n ? 'Reset level ' + n + '?' : 'Reset your ' + name + ' levels?';
        $('start-again-text').textContent = n
            ? 'Your level ' + n + ' test scores for ' + name + ' will be cleared, so you can do it again from the start. Your other levels aren\'t affected.'
            : 'Your Stage ' + STAGE + ' ' + name + ' levels and test scores will be cleared and you\'ll start again at level 1. The other Melodies activities and the other parts aren\'t affected.';
        $('start-again-confirm').textContent = n ? 'Reset level ' + n : 'Reset levels';
        show('start-again-error', false);
        $('start-again-dialog').showModal();
    }
    $('start-again').addEventListener('click', () => openReset(null));
    $('reset-level').addEventListener('click', () => { if (!state.playing && state.part !== 'test') openReset(state.level); });
    $('start-again-confirm').addEventListener('click', async () => {
        const btn = $('start-again-confirm');
        btn.disabled = true;
        const cleared = { passed: false, best_score: null, max_score: null, attempts: 0, passed_at: null, retest_due: false };
        try {
            if (resetLevel) {
                await api('progress/reset/', { scope: 'melodies', activity: state.activity, stage: STAGE, level: resetLevel });
                Object.assign(row(resetLevel), cleared);
                recomputeOpen();
                $('start-again-dialog').close();
                selectLevel(resetLevel);
                return;
            }
            await api('progress/reset/', { scope: 'melodies', activity: state.activity, stage: STAGE });
            rows().forEach(r => Object.assign(r, cleared));
            recomputeOpen();
            $('start-again-dialog').close();
            selectLevel(1);
        } catch (e) {
            console.error(e);
            show('start-again-error');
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
    renderActivity();
    const current = rows().find(r => r.current);
    selectLevel(current ? current.n : 1);
})();
