/*
 * Rhythm: Tap it back, Which rhythm?, Spot the change and Feel the beat.
 * Each activity has its own levels: practise, then a test (and a re-test 30
 * days after a pass), as in Melodies.
 * Needs aural-core.js, audio-engine.js, cadence-core.js, melody-core.js,
 * melody-staff.js, rhythm-core.js and VexFlow loaded first.
 *
 * Levels come from the server (apps/aural_training/rhythm_levels.py):
 * cfg.levels = {tap: [rows], which: [rows], change: [rows], beat: [rows]}, one row per level:
 * {n, skill, label, passed, best_score, max_score, attempts, passed_at, retest_due, open, current}.
 *
 * Taps come from the tap pad (pointerdown, so a tap counts as the finger
 * lands) or the space bar, stamped with the event's own time.
 */
(function () {
    'use strict';

    const R = window.RhythmCore;
    const M = window.MelodyCore;
    const Audio = window.AuralAudio;
    const Staff = window.MelodyStaff;
    const cfg = JSON.parse(document.getElementById('rhythm-config').textContent);
    const $ = (id) => document.getElementById(id);

    const ACTIVITIES = ['tap', 'which', 'change', 'beat'];
    const ACTIVITY_NAMES = { tap: 'Tap it back', which: 'Which rhythm?', change: 'Spot the change', beat: 'Feel the beat' };
    const NUDGE_AFTER = 5;
    // Crotchet beats a minute. Each page has its own Speed choice (user, 12 Dec
    // 2026); it starts at the Sing the Scale speed. Fast is for experienced pupils.
    // Feel the beat ignores it: each level picks its own tempos.
    const BPM = { slow: 60, steady: 76, quick: 92, fast: 112 };
    const TEST_REPLAYS = 1;           // in a test each one can be heard once more (as in the exams)
    const CHANGE_GAP_BEATS = 2;       // Spot the change: rest between the two playings
    const FIRST_TAP_WAIT_MS = 7000;   // Tap it back: give up if nothing is tapped for this long
    const LINE_LETTERS = 'ABCDE';
    const STORE = { activity: 'rhythm-activity', speed: 'rhythm-speed' };
    const COLOURS = { right: '#15803d', wrong: '#b91c1c', played: '#4338ca' };

    const DESCRIPTIONS = {
        rhythm: [
            'Crotchets and minims in two bars of 4/4.',
            'Two bars of 3/4 or 2/4 as well as 4/4, with dotted minims and semibreves.',
            'Adds crotchet and minim rests: a silent beat still counts.',
            'Adds pairs of quavers: two notes in one beat.',
            'Adds the dotted crotchet and quaver: long, short.',
            'Adds semiquavers: four notes in one beat. Four bars.',
            'Six-eight time: two beats in a bar, each split into three quavers. Four bars.',
        ],
        // Tap it back's own versions (two bars; simpler 6/8 beats).
        tap: {
            6: 'Adds semiquavers: four notes in one beat.',
            7: 'Six-eight time: two beats in a bar, each a dotted crotchet, a crotchet and quaver, or three quavers.',
        },
        beat: [
            'A short piece plays. Tap along with the beat, then say whether it has two or three beats in a bar. The first beat of each bar is clearly the strongest.',
            'Two, three or four beats in a bar.',
            'The first beat is less obvious, and the pieces are slower or quicker.',
            'Some pieces are in 6/8: two beats in a bar, each split into three. That counts as two time.',
        ],
    };

    const state = {
        activity: stored(STORE.activity, 'tap'),
        levels: cfg.levels || {},
        level: 1,
        part: 'practise',
        q: null,
        answered: false,
        streak: 0,
        nudged: false,
        test: null,
        playing: false,
        listening: null,     // the tap pad's current run (Tap it back or Feel the beat)
        practised: new Set(),
        runGen: 0,           // each playing of a question gets a number, so a restarted one stops the old
    };
    if (!ACTIVITIES.includes(state.activity)) state.activity = 'tap';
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
    const levelOf = (activity, n) => activity === 'beat'
        ? R.BEAT_LEVELS[Math.min(Math.max(n, 1), R.BEAT_LEVELS.length) - 1]
        : R.levelFor(n, activity);
    const level = () => levelOf(state.activity, state.level);
    const testInfo = () => (cfg.tests && cfg.tests[state.activity]) || { length: 10, pass: 8 };
    const skill = (activity, n) => 'rhythm.' + activity + '.level' + n;
    // A question keeps the speed it was asked at (a test question never changes speed).
    const bpm = () => (state.q && state.q.bpm) || BPM[state.speed];
    const itemWord = () => state.activity === 'tap' ? 'rhythms' : state.activity === 'beat' ? 'pieces' : 'questions';
    const randInt = (lo, hi) => lo + Math.floor(Math.random() * (hi - lo + 1));
    const pick = (list) => list[Math.floor(Math.random() * list.length)];

    function show(id, on = true) { $(id).classList.toggle('hidden', !on); }
    function setStatus(text) { $('status').textContent = text || ''; }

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
        $('activity-title').textContent = ACTIVITY_NAMES[state.activity];
        renderSpeed();
        $('activity-intro').textContent = {
            tap: 'Hear a rhythm, then tap it back: on the pad below, or with the space bar. Each tap is one note.',
            which: 'A few rhythms are written out and one of them is played. Which one did you hear?',
            change: 'A rhythm is played as written, then again with one change. Where did it change?',
            beat: 'A short piece plays. Tap along with its beat, then say how many beats there are in a bar.',
        }[state.activity];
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
                levelOf(state.activity, r.n).short + '</span>';
            btn.addEventListener('click', () => selectLevel(r.n));
            list.appendChild(btn);
        });

        const r = row(state.level);
        if (!r) return;
        const t = testInfo();
        $('level-title').textContent = 'Level ' + r.n + ': ' + level().title;
        $('level-description').textContent = (state.activity === 'tap' && DESCRIPTIONS.tap[r.n])
            || DESCRIPTIONS[state.activity === 'beat' ? 'beat' : 'rhythm'][r.n - 1];
        let status;
        if (r.retest_due) status = "Passed, but it's been a while: take the test again to keep it fresh.";
        else if (r.passed) status = 'Passed. Your best score: ' + r.best_score + ' out of ' + r.max_score + '.';
        else status = 'Practise as much as you like, then take the test: ' + t.length + ' ' + itemWord() +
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
        endListen();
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

    // ------------------------------------------------------------------ Playing

    /*
     * A timeline of clicks, rhythms and rests. Parts:
     *   {clicks: true}   a bar of clicks (count-in)
     *   {rhythm}         a rhythm, on the drum
     *   {rest: beats}    silence
     * Returns {notes, clicks, starts: [start time of each part], end}.
     */
    function timeline(meter, parts) {
        const sps = R.secPerSemi(meter, bpm());
        const m = R.METERS[meter];
        const beat = sps * m.beatLen;
        const notes = [], clicks = [], starts = [];
        let t = 0;
        parts.forEach(p => {
            starts.push(t);
            if (p.clicks) {
                for (let i = 0; i < m.beats; i++) clicks.push({ time: t + i * beat, accent: i === 0, beat: i });
                t += m.beats * beat;
            } else if (p.rhythm) {
                p.rhythm.notes.forEach((n, i) => {
                    if (!n.rest) notes.push({ drum: true, start: t, dur: n.dur * sps, part: starts.length - 1, index: i });
                    t += n.dur * sps;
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
        for (let i = 0; i < R.METERS[meter].beats; i++) {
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
        ['play-btn', 'start-btn', 'practise-btn', 'test-btn'].forEach(id => { $(id).disabled = disabled; });
        document.querySelectorAll('#speed .btn').forEach(b => { b.disabled = disabled; });
        document.querySelectorAll('#compare-buttons .btn').forEach(b => { b.disabled = disabled; });
    }

    // ------------------------------------------------------------------ The tap pad

    function padOn(on) {
        $('tap-pad').disabled = !on;
        if (on && document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
    }

    function clearDots() { $('tap-dots').innerHTML = ''; }

    function addDot() {
        const d = document.createElement('span');
        d.className = 'tap-dot';
        $('tap-dots').appendChild(d);
    }

    function handleTap(time) {
        const run = state.listening;
        if (!run) return;
        Audio.tapSound();
        const pad = $('tap-pad');
        pad.classList.add('hit');
        setTimeout(() => pad.classList.remove('hit'), 90);
        run.onTap(time);
    }

    function endListen() {
        const run = state.listening;
        if (!run) return;
        if (run.cleanup) run.cleanup();
        state.listening = null;
        padOn(false);
        show('stop-btn', false);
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
            tap: "You'll hear a bar of clicks, then the rhythm. Then it's your turn: tap it back at the same speed, one tap for each note. Rests are silent.",
            which: "You'll hear a bar of clicks, then one of the rhythms. Tap the rhythm you heard.",
            change: "You'll hear a bar of clicks and the rhythm as written, then straight after it the rhythm again with one change. Tap a note where it changed.",
            beat: 'Tap along with the beat as the piece plays (on the pad or with the space bar). Then choose how many beats there are in a bar.',
        }[state.activity] + (testing ? ' You can hear each one once more.' : '');
        $('practise-btn').classList.toggle('btn-active', !testing);
        show('test-choice-note', testing && state.activity !== 'beat');
    }

    function renderSpeed() {
        const beat = state.activity === 'beat';
        show('speed-box', !beat);
        show('beat-speed-note', beat);
        document.querySelectorAll('#speed [data-speed]').forEach(b => {
            const on = b.dataset.speed === state.speed;
            b.className = 'btn join-item ' + (on ? 'btn-primary' : 'btn-outline');
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
    }

    /*
     * A new speed chosen mid-question: as with a new key in Melodies, an
     * unanswered practice question plays again at the new speed; once answered,
     * or in a test, it starts with the next question.
     */
    function applyNewSpeed() {
        const q = state.q;
        if (!q || state.answered || state.part === 'test' || q.activity === 'beat') return;
        halt();
        q.bpm = BPM[state.speed];
        if (q.activity === 'tap') startTap(true);
        else playQuestion();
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
        $('test-rules').textContent = t.length + ' ' + itemWord() + ', ' + t.pass + ' to pass.';
        $('test-bar').max = t.length;
        showPart();
        renderLevels();
        nextQuestion();
        $('training-section').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }

    function resetQuestionUi() {
        ['feedback', 'notation-section', 'compare-buttons', 'next-btn', 'test-result', 'lines', 'change-box',
            'pad-box', 'beat-answers', 'stop-btn'].forEach(id => show(id, false));
        $('lines').innerHTML = '';
        $('lines').classList.remove('answered');
        $('change-staff').innerHTML = '';
        $('change-box').classList.remove('answered');
        $('beat-buttons').innerHTML = '';
        $('compare-buttons').innerHTML = '';
        $('beats').innerHTML = '';
        clearDots();
        setStatus('');
    }

    function makeQuestion() {
        const lv = level();
        const q = { activity: state.activity, replays: 0, bpm: BPM[state.speed] };
        if (state.activity === 'which') {
            Object.assign(q, R.whichQuestion(lv));
            q.meter = q.lines[0].meter;
        } else if (state.activity === 'change') {
            Object.assign(q, R.changeQuestion(lv));
            q.meter = q.written.meter;
        } else if (state.activity === 'tap') {
            q.rhythm = R.generate(lv);
            q.meter = q.rhythm.meter;
        } else {
            q.music = beatMusic(lv);
            q.meter = q.music.meter;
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
            const word = { tap: 'Rhythm ', beat: 'Piece ' }[state.activity] || 'Question ';
            $('test-count').textContent = word + (state.test.index + 1) + ' of ' + state.test.length;
            $('test-bar').value = state.test.index;
        }
        renderPlayButton();
        if (state.activity === 'tap') return startTap();
        if (state.activity === 'beat') return startBeat();
        if (state.activity === 'which') renderLines();
        else renderChange();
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
        if (q.activity === 'which') {
            const line = q.lines[q.answer];
            setStatus('Listen...');
            await playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: line }]), q.meter);
            if (current()) setStatus('Which rhythm was it?');
        } else if (q.activity === 'change') {
            const tl = timeline(q.meter, [{ clicks: true }, { rhythm: q.written }, { rest: CHANGE_GAP_BEATS }, { rhythm: q.played }]);
            setStatus('First, as written...');
            const timer = setTimeout(() => { if (current()) setStatus('Now listen for the change...'); }, tl.starts[3] * 1000 + 150);
            try {
                await playTimeline(tl, q.meter);
            } finally {
                clearTimeout(timer);
            }
            if (current()) setStatus('Where did it change?');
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
        if (q.activity === 'tap') return startTap(true);
        if (q.activity === 'beat') return startBeat(true);
        await playQuestion();
    }

    // ------------------------------------------------------------------ Which rhythm?

    function renderLines() {
        const q = state.q;
        const box = $('lines');
        box.innerHTML = '';
        show('lines');   // before measuring, so the lines can fit the screen
        const fit = box.clientWidth - (window.matchMedia('(max-width: 480px)').matches ? 30 : 70);
        q.lines.forEach((line, i) => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'line-choice';
            btn.setAttribute('aria-label', 'Rhythm ' + LINE_LETTERS[i]);
            btn.innerHTML = '<span class="line-letter">' + LINE_LETTERS[i] + '</span><span class="line-staff"></span>';
            box.appendChild(btn);
            Staff.draw(btn.querySelector('.line-staff'), null, line.notes, line.meter, { rhythm: true, maxWidth: fit });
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
            correct ? '<strong>Yes! It was rhythm ' + right + '.</strong>'
                : '<strong>Not quite. It was rhythm ' + right + '.</strong> You chose rhythm ' + chose + '. Listen to both and follow the music to hear where they differ.');
        compareButtons(q.lines.map((line, k) => ({
            label: 'Hear rhythm ' + LINE_LETTERS[k],
            play: () => playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: line }]), q.meter),
        })));
        finishAnswer(correct);
    }

    // ------------------------------------------------------------------ Spot the change

    function renderChange() {
        const q = state.q;
        show('change-box');
        $('change-box').classList.remove('answered');
        const notes = q.written.notes;
        Staff.draw($('change-staff'), null, notes, q.meter, {
            rhythm: true,
            onTap: (i) => tapNote(i),
            tapLabel: (i) => (notes[i].rest ? 'Rest ' : 'Note ') + (i + 1) + ' of ' + notes.length,
        });
    }

    function tapNote(i) {
        const q = state.q;
        if (!q || state.answered || q.activity !== 'change' || state.playing) return;
        answerChange(i);
    }

    // "bar 2, beat 3", "bar 2, beats 3 and 4" or "the whole of bar 2".
    function whereChanged(rhythm, indices) {
        let t = 0;
        const starts = rhythm.notes.map(n => { const s = t; t += n.dur; return s; });
        const from = starts[indices[0]];
        const to = starts[indices[indices.length - 1]] + rhythm.notes[indices[indices.length - 1]].dur;
        const bar = Math.floor(from / rhythm.barLen) + 1;
        if (to - from === rhythm.barLen && from % rhythm.barLen === 0) return 'the whole of bar ' + bar;
        const b1 = Math.floor((from % rhythm.barLen) / rhythm.beatLen) + 1;
        const b2 = Math.floor(((to - 1) % rhythm.barLen) / rhythm.beatLen) + 1;
        return 'bar ' + bar + ', ' + (b1 === b2 ? 'beat ' + b1 : 'beats ' + b1 + ' and ' + b2);
    }

    function answerChange(i) {
        const q = state.q;
        if (!q || state.answered) return;
        halt();
        const correct = q.indices.includes(i);
        $('change-box').classList.add('answered');
        const colours = {};
        q.indices.forEach(k => { colours[k] = COLOURS.right; });
        if (!correct) colours[i] = COLOURS.wrong;
        Staff.draw($('change-staff'), null, q.written.notes, q.meter, { rhythm: true, colours });

        const what = 'The rhythm changed in ' + whereChanged(q.written, q.indices) + '.';
        feedback(correct, correct ? '<strong>Yes!</strong> ' + what : '<strong>Not quite.</strong> ' + what);

        const playedColours = {};
        q.playedIndices.forEach(k => { playedColours[k] = COLOURS.played; });
        show('notation-section');
        Staff.draw($('notation-output'), null, q.played.notes, q.meter, { rhythm: true, colours: playedColours });
        $('notation-caption').textContent = 'What was played the second time, with the change in blue.';
        compareButtons([
            { label: 'Hear it as written', play: () => playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: q.written }]), q.meter) },
            { label: 'Hear the changed version', play: () => playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: q.played }]), q.meter) },
        ]);
        finishAnswer(correct);
    }

    // ------------------------------------------------------------------ Tap it back

    // Count-in and the rhythm, then the learner taps it back (no clicks: they keep the beat).
    async function startTap(again = false) {
        const q = state.q;
        if (!q || state.answered) return;
        const gen = ++state.runGen;
        endListen();
        hideFeedback();
        clearDots();
        show('pad-box');
        padOn(false);
        setStatus(again ? 'Listen again...' : 'Listen...');
        await playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: q.rhythm }]), q.meter);
        if (gen !== state.runGen || state.q !== q || state.answered) return;
        listenTaps(q);
    }

    function listenTaps(q) {
        const sps = R.secPerSemi(q.meter, bpm());
        const msPerSemi = sps * 1000;
        const beatMs = msPerSemi * q.rhythm.beatLen;
        const on = R.onsets(q.rhythm);
        const n = on.length;
        let maxGap = q.rhythm.beatLen;
        for (let k = 1; k < n; k++) maxGap = Math.max(maxGap, on[k].at - on[k - 1].at);
        const taps = [];
        const startedAt = performance.now();
        let lastTap = 0;
        const done = () => {
            if (state.listening !== run) return;
            endListen();
            answerTap(taps, msPerSemi);
        };
        const run = {
            onTap: (t) => { taps.push(t); lastTap = performance.now(); addDot(); },
            cleanup: () => clearInterval(timer),
        };
        state.listening = run;
        padOn(true);
        setStatus('Your turn: tap it back.');
        $('stop-btn').innerHTML = '<i class="fas fa-stop mr-2"></i>I\'ve finished';
        $('stop-btn').onclick = done;
        show('stop-btn');
        // Done when nothing comes for a while: after the last note, a beat
        // and a half; before it, the longest gap in the rhythm and a bit more.
        const timer = setInterval(() => {
            const now = performance.now();
            if (!taps.length) {
                if (now - startedAt > FIRST_TAP_WAIT_MS) done();
                return;
            }
            const waitMs = taps.length >= n ? 1.5 * beatMs * 1.2 : (maxGap / q.rhythm.beatLen + 1.5) * beatMs * 1.2;
            if (now - lastTap > waitMs) done();
        }, 100);
    }

    function answerTap(taps, msPerSemi) {
        const q = state.q;
        if (!q || state.answered) return;
        halt();
        const on = R.onsets(q.rhythm);
        const m = R.markTaps(on.map(o => o.at), taps, msPerSemi, q.rhythm.beatLen);
        const n = on.length;
        const got = m.hits.filter(Boolean).length;
        const correct = m.right;
        const notes = [];
        let text;
        if (!taps.length) {
            text = "<strong>No taps were heard.</strong> When the rhythm has played, tap it on the pad (or press the space bar), one tap for each note.";
        } else if (correct) {
            text = '<strong>All ' + n + ' notes in time!</strong>';
        } else {
            text = '<strong>' + got + ' of ' + n + ' notes in time.</strong>';
            const early = [], late = [], missed = [];
            m.hits.forEach((h, k) => {
                if (h) return;
                const label = 'note ' + (k + 1);
                if (m.offsets[k] === null) missed.push(label);
                else if (m.offsets[k] < 0) early.push(label);
                else late.push(label);
            });
            if (early.length) notes.push(cap(listText(early)) + (early.length > 1 ? ' were' : ' was') + ' early.');
            if (late.length) notes.push(cap(listText(late)) + (late.length > 1 ? ' were' : ' was') + ' late.');
            if (missed.length) notes.push(cap(listText(missed)) + (missed.length > 1 ? " weren't" : " wasn't") + ' tapped.');
            if (m.extra.length) notes.push('There ' + (m.extra.length > 1 ? 'were ' + m.extra.length + ' extra taps' : 'was an extra tap') + '.');
        }
        if (taps.length && m.tempo !== 'ok') notes.push('You tapped much ' + (m.tempo === 'slow' ? 'slower' : 'quicker') + ' than the rhythm was played: keep the same speed.');
        feedback(correct, text + (notes.length ? ' ' + notes.join(' ') : ''));

        const colours = {};
        on.forEach((o, k) => { colours[o.index] = m.hits[k] ? COLOURS.right : COLOURS.wrong; });
        show('notation-section');
        Staff.draw($('notation-output'), null, q.rhythm.notes, q.meter, { rhythm: true, colours });
        $('notation-caption').textContent = taps.length
            ? 'The rhythm: notes in green were tapped in time, red ones weren\'t.'
            : 'The rhythm.';
        const items = [{ label: 'Hear the rhythm', play: () => playTimeline(timeline(q.meter, [{ clicks: true }, { rhythm: q.rhythm }]), q.meter) }];
        if (taps.length) items.push({ label: 'Hear your taps', play: () => playTaps(taps, q.meter) });
        compareButtons(items);
        finishAnswer(correct);
    }

    async function playTaps(taps, meter) {
        const t0 = taps[0];
        state.playing = true;
        setPlayButtons(true);
        try {
            await Audio.playTimed({ notes: taps.map(t => ({ drum: true, start: (t - t0) / 1000, dur: 0.1 })) });
        } finally {
            state.playing = false;
            setPlayButtons(false);
        }
    }

    const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
    function listText(items) {
        if (items.length < 2) return items.join('');
        return items.slice(0, -1).join(', ') + ' and ' + items[items.length - 1];
    }

    // ------------------------------------------------------------------ Feel the beat

    const MAJOR = [0, 2, 4, 5, 7, 9, 11];
    const CHORDS = { I: [0, 2, 4], IV: [3, 5, 0], V: [4, 6, 1] };
    const BASS = { I: 0, IV: 5, V: -5 };        // the bass note, in semitones from the tonic
    const CHORD_NOTES = { I: [0, 4, 7], IV: [0, 5, 9], V: [-1, 2, 7] };   // close to the tonic, smooth moves
    const BARS = { '2/4': 8, '3/4': 8, '4/4': 4, '6/8': 8 };
    const mod = (x, m) => ((x % m) + m) % m;

    // A tune in phrases of four bars (from Melodies' level 6, or in 6/8 a
    // Rhythm level 7 rhythm with Melodies' pitches).
    function beatTune(meter, bars) {
        const mLevel = M.levelFor(6, 1);
        const notes = [];
        for (let p = 0; p < bars / 4; p++) {
            let phrase = null;
            for (let tries = 0; tries < 50 && !phrase; tries++) {
                if (meter === '6/8') {
                    const r = R.generate(R.LEVELS[6]);
                    if (r.notes.some(n => n.rest)) continue;
                    phrase = M.generate(mLevel, { meter: '3/4', durs: r.notes.map(n => n.dur) });
                } else {
                    phrase = M.generate(mLevel, { meter });
                }
            }
            notes.push(...phrase.notes);
        }
        return notes;
    }

    // The chord for each bar: the one holding most of the bar's tune; I at the
    // start and the end, V just before the end of each phrase.
    function chordsFor(tune, barLen, bars) {
        const weight = Array.from({ length: bars }, () => ({ I: 0, IV: 0, V: 0 }));
        let t = 0;
        tune.forEach(n => {
            const bar = Math.floor(t / barLen);
            Object.keys(CHORDS).forEach(c => { if (CHORDS[c].includes(mod(n.s, 7))) weight[bar][c] += n.dur; });
            t += n.dur;
        });
        return weight.map((w, b) => {
            if (b === 0 || b === bars - 1 || b % 4 === 3) return 'I';
            if (b % 4 === 2) return w.V >= w.IV ? 'V' : 'IV';
            return Object.keys(w).sort((x, y) => w[y] - w[x] || (x === 'I' ? -1 : 1))[0];
        });
    }

    /*
     * Music for one Feel the beat question: tune and an oom-pah accompaniment
     * (bass on the first beat, chords after; in 6/8 on quavers 1 and 4). The
     * first beat is louder at the early levels.
     * Returns {meter, notes: [{midi, start, dur, vel}], beatSec, beats, end}.
     */
    function beatMusic(lv) {
        const meter = pick(lv.meters);
        const m = R.METERS[meter];
        const beatBpm = meter === '6/8' ? randInt(Math.round(lv.bpm[0] * 0.75), Math.round(lv.bpm[1] * 0.55)) : randInt(lv.bpm[0], lv.bpm[1]);
        const beatSec = 60 / beatBpm;
        const sps = beatSec / m.beatLen;
        const bars = BARS[meter];
        const tonic = pick([55, 57, 58, 60, 62]);
        const strong = lv.accent === 'strong';
        const vel = strong ? { bass: 1, chord: 0.35, tune: 0.7 } : { bass: 0.7, chord: 0.55, tune: 0.85 };

        const tune = beatTune(meter, bars);
        const chords = chordsFor(tune, m.barLen, bars);
        const notes = [];
        for (let b = 0; b < bars; b++) {
            const c = chords[b];
            const barStart = b * m.barLen * sps;
            const bass = tonic - 24 + BASS[c];
            const chord = CHORD_NOTES[c].map(x => tonic - 12 + x);
            const hit = (at, midis, v, dur) => midis.forEach(x => notes.push({ midi: x, start: barStart + at * sps, dur: dur * sps, vel: v }));
            if (m.compound) {
                hit(0, [bass], vel.bass, 5);
                hit(2, chord, vel.chord, 1.6); hit(4, chord, vel.chord, 1.6);
                hit(6, [bass + 7], vel.bass * 0.8, 5);   // the 5th above, on the second beat
                hit(8, chord, vel.chord, 1.6); hit(10, chord, vel.chord, 1.6);
            } else {
                hit(0, [bass], vel.bass, m.beatLen * 0.95);
                for (let k = 1; k < m.beats; k++) hit(k * m.beatLen, chord, vel.chord * (m.beats === 4 && k === 2 ? 1.15 : 1), m.beatLen * 0.5);
            }
        }
        const tuneMidis = M.soundMidis({ notes: tune }, 'major', tonic);
        let t = 0;
        tune.forEach((n, i) => {
            notes.push({ midi: tuneMidis[i], start: t * sps, dur: n.dur * sps, vel: vel.tune * (t % m.barLen === 0 && strong ? 1.15 : 1) });
            t += n.dur;
        });
        notes.sort((x, y) => x.start - y.start);
        return { meter, notes, beatSec, beats: bars * m.beats, end: bars * m.barLen * sps, bpm: beatBpm };
    }

    function renderBeatButtons(lv) {
        const box = $('beat-buttons');
        box.innerHTML = '';
        lv.answers.forEach(n => {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'btn btn-outline btn-lg';
            b.dataset.beats = n;
            b.textContent = n + ' time';
            b.addEventListener('click', () => answerBeat(n));
            box.appendChild(b);
        });
        show('beat-answers');
    }

    // Play the piece; the pad takes taps while it plays. The answer buttons
    // work at any time (answering stops the music).
    async function startBeat(again = false) {
        const q = state.q;
        if (!q || state.answered) return;
        const gen = ++state.runGen;
        endListen();
        hideFeedback();
        clearDots();
        show('pad-box');
        renderBeatButtons(level());
        const taps = [];
        q.taps = taps;
        q.t0 = null;
        const run = { onTap: (t) => { taps.push(t); addDot(); } };
        state.listening = run;
        padOn(true);
        setStatus(again ? 'Listen again, and tap along with the beat.' : 'Listen, and tap along with the beat.');
        state.playing = true;
        setPlayButtons(true);
        try {
            await Audio.playTimed({ notes: q.music.notes, onNote: (i) => { if (i === 0 && q.t0 === null) q.t0 = performance.now(); } });
        } finally {
            if (gen === state.runGen) {
                state.playing = false;
                setPlayButtons(false);
            }
        }
        if (gen !== state.runGen || state.q !== q || state.answered) return;
        endListen();
        setStatus('How many beats in a bar?');
    }

    const METER_TEXT = {
        '2/4': 'It was in 2 time (2/4): two beats in a bar.',
        '3/4': 'It was in 3 time (3/4): three beats in a bar.',
        '4/4': 'It was in 4 time (4/4): four beats in a bar.',
        '6/8': 'It was in 6/8, which counts as 2 time: two beats in a bar, each split into three.',
    };

    function answerBeat(n) {
        const q = state.q;
        if (!q || state.answered || q.activity !== 'beat') return;
        const now = performance.now();
        halt();
        const correct = n === R.beatsAnswer(q.meter);
        document.querySelectorAll('#beat-buttons .btn').forEach(b => {
            const k = Number(b.dataset.beats);
            b.classList.add('pointer-events-none');
            b.setAttribute('aria-disabled', 'true');
            if (k === R.beatsAnswer(q.meter)) b.className = b.className.replace('btn-outline', 'btn-success');
            else if (k === n) b.className = b.className.replace('btn-outline', 'btn-error');
        });
        // How the taps went, against the beats heard so far.
        let tapText = '';
        const taps = q.taps || [];
        if (q.t0 !== null) {
            const heard = [];
            for (let k = 0; k < q.music.beats; k++) {
                const t = q.t0 + k * q.music.beatSec * 1000;
                if (t <= now) heard.push(t);
            }
            const fb = R.beatFeedback(taps, heard);
            if (!taps.length) tapText = 'Next time, tap along with the beat while it plays.';
            else if (fb.pace === 'half') tapText = 'You tapped every other beat. Try tapping on every beat.';
            else if (fb.pace === 'double') tapText = 'You tapped twice in each beat. Try tapping just once a beat.';
            else if (fb.pace === 'slower') tapText = 'Your taps were slower than the beat.';
            else if (fb.pace === 'faster') tapText = 'Your taps were quicker than the beat.';
            else if (fb.withBeat === fb.of && fb.of > 0) tapText = 'You tapped right with the beat.';
            else tapText = 'You were with the beat for ' + fb.withBeat + ' of the last ' + fb.of + ' beats.';
        }
        const lead = correct ? '<strong>Yes!</strong> ' : '<strong>Not quite.</strong> ';
        feedback(correct, lead + METER_TEXT[q.meter] + ' Listen for the strong first beat of each bar.' + (tapText ? '<br>' + tapText : ''));
        compareButtons([{ label: 'Hear it with the beats counted', play: () => playWithBeats(q) }]);
        finishAnswer(correct);
    }

    // The piece again with a click on every beat (louder on the first of the bar).
    async function playWithBeats(q) {
        const beats = R.METERS[q.meter].beats;
        const clicks = [];
        for (let k = 0; k < q.music.beats; k++) clicks.push({ time: k * q.music.beatSec, accent: k % beats === 0, beat: k % beats });
        await playTimeline({ notes: q.music.notes, clicks }, q.meter);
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

    function compareButtons(items) {
        const box = $('compare-buttons');
        box.innerHTML = '';
        items.forEach(it => {
            const b = document.createElement('button');
            b.type = 'button';
            b.className = 'btn btn-outline btn-sm';
            b.innerHTML = '<i class="fas fa-volume-high mr-1"></i>' + it.label;
            b.addEventListener('click', () => { if (!state.playing) it.play(); });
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
        api('skill/practised/', { skill: skill(state.activity, state.level) }).catch(e => console.error(e));
    }

    async function finishTest() {
        const t = state.test;
        const passed = t.score >= t.pass;
        let saved = false;
        const list = state.levels[t.activity];
        try {
            const p = await api('skill/attempt/', { skill: skill(t.activity, t.level), score: t.score, max_score: t.length });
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
            ? 'Level ' + next.n + ' is unlocked: ' + levelOf(t.activity, next.n).title.toLowerCase() + '.'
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
        renderLevels();
    }

    // ------------------------------------------------------------------ Events

    document.querySelectorAll('#activity-switch [data-activity]').forEach(b =>
        b.addEventListener('click', () => selectActivity(b.dataset.activity)));
    $('practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('start-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('play-btn').addEventListener('click', replay);
    document.querySelectorAll('#speed [data-speed]').forEach(b => b.addEventListener('click', () => {
        if (state.speed === b.dataset.speed || state.playing) return;
        state.speed = b.dataset.speed;
        store(STORE.speed, state.speed);
        renderSpeed();
        applyNewSpeed();
    }));
    $('next-btn').addEventListener('click', () => { if (!state.playing) nextQuestion(); });
    $('test-again-btn').addEventListener('click', () => { if (!state.playing) startTest(); });
    $('test-practise-btn').addEventListener('click', () => { if (!state.playing) startPractice(); });
    $('test-next-level-btn').addEventListener('click', () => selectLevel(state.level + 1));

    // The tap pad: count the tap as the finger lands. The space bar works too.
    $('tap-pad').addEventListener('pointerdown', (e) => {
        if (!state.listening) return;
        e.preventDefault();
        handleTap(e.timeStamp || performance.now());
    });
    $('tap-pad').addEventListener('click', (e) => e.preventDefault());
    document.addEventListener('keydown', (e) => {
        if (!(e.key === ' ' || e.code === 'Space') || !state.listening) return;
        e.preventDefault();
        if (!e.repeat) handleTap(e.timeStamp || performance.now());
    });
    document.addEventListener('keyup', (e) => {
        if ((e.key === ' ' || e.code === 'Space') && state.listening) e.preventDefault();
    });

    let resetLevel = null;
    function openReset(n) {
        resetLevel = n;
        const name = ACTIVITY_NAMES[state.activity];
        $('start-again-title').textContent = n ? 'Reset level ' + n + '?' : 'Reset your ' + name + ' levels?';
        $('start-again-text').textContent = n
            ? 'Your level ' + n + ' test scores for ' + name + ' will be cleared, so you can do it again from the start. Your other levels aren\'t affected.'
            : 'Your ' + name + ' levels and test scores will be cleared and you\'ll start again at level 1. The other Rhythm activities and the other parts aren\'t affected.';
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
                await api('progress/reset/', { scope: 'rhythm', activity: state.activity, level: resetLevel });
                Object.assign(row(resetLevel), cleared);
                recomputeOpen();
                $('start-again-dialog').close();
                selectLevel(resetLevel);
                return;
            }
            await api('progress/reset/', { scope: 'rhythm', activity: state.activity });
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

    renderActivity();
    const current = rows().find(r => r.current);
    selectLevel(current ? current.n : 1);
})();
