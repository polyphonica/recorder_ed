/*
 * Cadences: levels, rounds of 10 questions, feedback with notation.
 * Needs aural-core.js, audio-engine.js, cadence-core.js and VexFlow loaded first.
 */
(function () {
    'use strict';

    const CC = window.CadenceCore;
    const Audio = window.AuralAudio;
    const cfg = JSON.parse(document.getElementById('cadence-config').textContent);
    const $ = (id) => document.getElementById(id);

    const ROUND_LENGTH = 10;
    const PASS_SCORE = 8;
    const SPEED_SECONDS = { slow: 1.6, steady: 1.2, quick: 0.9 };   // per chord
    const RANDOM = 'random';

    const state = {
        skills: cfg.skills || {},
        level: 1,
        round: null,      // {q, score, recent, question, answered, chosen}
        playing: false,
    };

    function gap() {
        return SPEED_SECONDS[cfg.playbackSpeed] || SPEED_SECONDS.steady;
    }

    function level() {
        return CC.LEVELS[state.level - 1];
    }

    // ------------------------------------------------------------------ Storage (per browser)

    function stored(name, fallback) {
        try { return window.localStorage.getItem(name) || fallback; } catch (e) { return fallback; }
    }

    function store(name, value) {
        try { window.localStorage.setItem(name, value); } catch (e) { /* private mode etc. */ }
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

    // ------------------------------------------------------------------ Levels

    function skillFor(n) {
        return state.skills['cadence.level' + n];
    }

    function levelPassed(n) {
        const s = skillFor(n);
        return !!(s && s.passed);
    }

    function levelUnlocked(n) {
        return n === 1 || levelPassed(n - 1);
    }

    function firstUnpassedLevel() {
        const lv = CC.LEVELS.find(l => !levelPassed(l.n));
        return lv ? lv.n : CC.LEVELS.length;
    }

    function renderLevels() {
        const list = $('level-list');
        list.innerHTML = '';
        CC.LEVELS.forEach(lv => {
            const btn = document.createElement('button');
            btn.type = 'button';
            const unlocked = levelUnlocked(lv.n);
            btn.className = 'btn level-btn ' + (state.level === lv.n ? 'btn-primary' : 'btn-outline');
            btn.disabled = !unlocked;
            const s = skillFor(lv.n);
            let badge = '';
            if (!unlocked) badge = '<i class="fas fa-lock ml-1"></i>';
            else if (s && s.passed) badge = '<span class="badge badge-success badge-sm ml-1"><i class="fas fa-check mr-1"></i>' + s.best + '/' + s.max + '</span>';
            else if (s && s.attempts) badge = '<span class="badge badge-ghost badge-sm ml-1">Best ' + s.best + '/' + s.max + '</span>';
            btn.innerHTML = '<span class="font-bold">Level ' + lv.n + badge + '</span><span class="text-xs font-normal opacity-80">' + lv.title + '</span>';
            btn.addEventListener('click', () => selectLevel(lv.n));
            list.appendChild(btn);
        });
    }

    function selectLevel(n) {
        if (!levelUnlocked(n)) return;
        Audio.stop();
        state.level = n;
        state.round = null;
        renderLevels();
        renderKeySelect();
        renderLearnList();
        $('round-title').textContent = 'Level ' + n + ': ' + level().title;
        $('round-intro').textContent = level().phrase
            ? 'You will hear a short phrase. Listen to the last two chords and choose the cadence.'
            : 'You will hear two chords. Choose the cadence they make.';
        resetQuestionUi();
        ['question-count', 'round-score', 'round-result', 'next-level-btn', 'play-btn'].forEach(id => $(id).classList.add('hidden'));
        $('start-round-btn').classList.remove('hidden');
        $('start-round-btn').innerHTML = '<i class="fas fa-play mr-2"></i>Start a round';
    }

    // ------------------------------------------------------------------ Keys

    function mode() {
        return level().mode;
    }

    function renderKeySelect() {
        const sel = $('key-select');
        const m = mode();
        sel.innerHTML = '';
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
        const saved = stored('cadence-key-' + m, m === 'major' ? 'C' : 'A');
        sel.value = [...sel.options].some(o => o.value === saved) ? saved : sel.options[0].value;
    }

    function chosenKeyId() {
        return $('key-select').value;
    }

    // The key for a new question or example.
    function pickKey(previousId) {
        const id = chosenKeyId() === RANDOM ? CC.randomKeyId(mode(), previousId) : chosenKeyId();
        return CC.keyFor(id, mode());
    }

    // ------------------------------------------------------------------ Playback

    async function playChords(chords, highlight) {
        state.playing = true;
        setPlayButtons(true);
        try {
            await Audio.playChords(chords.map(c => c.notes.map(n => n.midi)), gap(), highlight || null);
        } finally {
            state.playing = false;
            setPlayButtons(false);
        }
    }

    function setPlayButtons(disabled) {
        ['play-btn', 'key-chord-btn', 'hear-answer', 'hear-chosen', 'key-select'].forEach(id => { $(id).disabled = disabled; });
        document.querySelectorAll('#learn-list .btn').forEach(b => { b.disabled = disabled; });
    }

    async function playKeyChord(key) {
        await playChords([CC.keyChord(key)]);
    }

    // ------------------------------------------------------------------ Learn panel

    function renderLearnList() {
        const list = $('learn-list');
        list.innerHTML = '';
        level().cadences.forEach(c => {
            const info = CC.CADENCES[c];
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-outline h-auto py-2 justify-start text-left';
            const example = CC.makeExample(c, CC.keyFor(CC.KEYS[mode()][0].id, mode()), false);
            const chords = c === 'imperfect' ? (mode() === 'major' ? 'I–V or IV–V' : 'i–V or iv–V') : example.romans;
            btn.innerHTML = '<span><i class="fas fa-play mr-2"></i><strong>' + info.name + ' cadence</strong> <span class="badge badge-ghost ml-1">' + chords + '</span><br>' +
                '<span class="text-xs font-normal opacity-80">' + CC.describe(c, mode()) + '</span></span>';
            btn.addEventListener('click', () => {
                if (state.playing) return;
                const key = pickKey();
                playChords(CC.makeExample(c, key, false).chords);
            });
            list.appendChild(btn);
        });
    }

    // ------------------------------------------------------------------ Rounds

    async function startRound() {
        state.round = { q: 0, score: 0, recent: [], question: null, answered: false, keyId: null };
        $('start-round-btn').classList.add('hidden');
        ['round-result', 'next-level-btn'].forEach(id => $(id).classList.add('hidden'));
        $('question-count').classList.remove('hidden');
        $('round-score').classList.remove('hidden');
        await nextQuestion();
    }

    async function nextQuestion() {
        const r = state.round;
        if (!r) return;
        const firstOfRound = r.q === 0;
        const previousKeyId = r.question ? r.question.key.id : null;
        r.q += 1;
        r.answered = false;
        r.chosen = null;
        const key = pickKey(previousKeyId);
        r.question = CC.makeQuestion(state.level, key, r.recent);

        resetQuestionUi();
        renderAnswerButtons(true);
        $('question-count').textContent = 'Question ' + r.q + ' of ' + ROUND_LENGTH;
        renderScore();
        $('play-btn').classList.remove('hidden');

        // Set the key: at the start of a round, and whenever the key changes.
        if (firstOfRound || key.id !== previousKeyId) {
            await playKeyChord(key);
            await new Promise(res => setTimeout(res, 400));
            if (state.round !== r) return;
        }
        await playChords(r.question.chords);
    }

    function resetQuestionUi() {
        ['feedback', 'notation-section', 'compare-buttons', 'hear-chosen', 'next-btn'].forEach(id => $(id).classList.add('hidden'));
        $('answer-buttons').classList.add('hidden');
        $('answer-buttons').innerHTML = '';
    }

    function renderScore() {
        const r = state.round;
        const answered = r.answered ? r.q : r.q - 1;
        $('round-score').textContent = 'Round: ' + r.score + '/' + answered;
    }

    function renderAnswerButtons(enabled) {
        const box = $('answer-buttons');
        box.innerHTML = '';
        level().cadences.forEach(c => {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'btn btn-outline btn-lg';
            btn.dataset.cadence = c;
            btn.textContent = CC.CADENCES[c].name;
            btn.disabled = !enabled;
            btn.addEventListener('click', () => answer(c));
            box.appendChild(btn);
        });
        box.classList.remove('hidden');
    }

    async function answer(chosen) {
        const r = state.round;
        if (!r || r.answered) return;
        r.answered = true;
        r.chosen = chosen;
        const q = r.question;
        const correct = chosen === q.cadence;
        if (correct) r.score += 1;
        r.recent.push(q.cadence);
        renderScore();

        document.querySelectorAll('#answer-buttons .btn').forEach(b => {
            b.disabled = true;
            if (b.dataset.cadence === q.cadence) b.classList.add('btn-success');
            else if (b.dataset.cadence === chosen) b.classList.add('btn-error');
        });

        const info = CC.CADENCES[q.cadence];
        const what = '<strong>' + info.name + ' cadence</strong>: ' + q.romans + ' (' + q.names + ') in ' + CC.keyLabel(q.key) + '. ' + CC.describe(q.cadence, q.key.mode);
        const fb = $('feedback');
        fb.className = 'alert mb-4 ' + (correct ? 'alert-success' : 'alert-error');
        fb.innerHTML = correct
            ? '<i class="fas fa-check-circle"></i><div><strong>Yes!</strong> ' + what + '</div>'
            : '<i class="fas fa-times-circle"></i><div><strong>Not quite.</strong> That was ' + (/^[AEIOU]/.test(info.name) ? 'an ' : 'a ') + what + ' You chose ' + CC.CADENCES[chosen].name + '.</div>';

        drawNotation(q);
        $('compare-buttons').classList.remove('hidden');
        $('hear-chosen').classList.toggle('hidden', correct);

        if (r.q >= ROUND_LENGTH) await finishRound();
        else $('next-btn').classList.remove('hidden');
    }

    async function finishRound() {
        const r = state.round;
        const lv = state.level;
        try {
            const p = await api('skill/attempt/', { skill: 'cadence.level' + lv, score: r.score, max_score: ROUND_LENGTH });
            state.skills[p.skill] = { passed: p.passed, best: p.best_score, max: p.max_score, attempts: p.attempts };
        } catch (e) {
            console.error(e);
        }
        renderLevels();
        const passed = r.score >= PASS_SCORE;
        const next = CC.LEVELS[lv];   // next level, if any
        const res = $('round-result');
        res.className = 'alert mb-2 ' + (passed ? 'alert-success' : 'alert-info');
        res.innerHTML = passed
            ? '<i class="fas fa-star"></i><span><strong>' + r.score + ' out of ' + ROUND_LENGTH + ' - well done!</strong>' + (next ? ' Level ' + next.n + ' is unlocked.' : ' You have finished all the cadence levels.') + '</span>'
            : '<i class="fas fa-music"></i><span><strong>' + r.score + ' out of ' + ROUND_LENGTH + '.</strong> You need ' + PASS_SCORE + ' to unlock the next level. Try "Learn the cadences", then have another go.</span>';
        $('start-round-btn').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Play another round';
        $('start-round-btn').classList.remove('hidden');
        $('next-level-btn').classList.toggle('hidden', !(passed && next));
        state.round = Object.assign(r, { finished: true });
    }

    // ------------------------------------------------------------------ Notation

    // VexFlow builds differ on argument order: addModifier(modifier, index) or (index, modifier).
    let modifierOrder = null;
    function modifierAdder(VF) {
        if (!modifierOrder) {
            try {
                new VF.StaveNote({ clef: 'treble', keys: ['c/4'], duration: 'w' }).addModifier(new VF.Accidental('#'), 0);
                modifierOrder = 'modifier-first';
            } catch (e) {
                modifierOrder = 'index-first';
            }
        }
        return modifierOrder === 'modifier-first'
            ? (note, mod, i) => note.addModifier(mod, i)
            : (note, mod, i) => note.addModifier(i, mod);
    }

    function drawNotation(q) {
        const out = $('notation-output');
        out.innerHTML = '';
        $('notation-section').classList.remove('hidden');
        $('notation-caption').textContent = 'Cadence: ' + q.romans + ' (' + q.names + ')';
        if (!window.Vex || !Vex.Flow) {
            out.textContent = 'The music could not be shown.';
            return;
        }
        const VF = Vex.Flow;
        const keySig = CC.vexKeySignature(q.key);
        const sigAccs = CC.keySignatureAccidentals(q.key);
        const sigCount = sigAccs.filter(a => a !== 0).length;
        const measureW = 92;
        const firstExtra = 70 + 11 * sigCount;
        const n = q.chords.length;
        const width = 20 + firstExtra + n * measureW;
        const height = 300;
        const numeralY = 285;

        const div = document.createElement('div');
        out.appendChild(div);
        const renderer = new VF.Renderer(div, VF.Renderer.Backends.SVG);
        renderer.resize(width, height);
        const ctx = renderer.getContext();

        const accSymbol = (acc) => acc === 0 ? 'n' : acc > 0 ? '#'.repeat(acc) : 'b'.repeat(-acc);
        const addMod = modifierAdder(VF);
        const makeNote = (clef, notes, highlight) => {
            // notes low to high
            const sn = new VF.StaveNote({ clef, keys: notes.map(x => x.vex), duration: 'w' });
            notes.forEach((x, i) => {
                if (x.acc !== sigAccs[x.letter]) addMod(sn, new VF.Accidental(accSymbol(x.acc)), i);
            });
            if (highlight) sn.setStyle({ fillStyle: '#4338ca', strokeStyle: '#4338ca' });
            return sn;
        };

        let x = 10;
        q.chords.forEach((chord, i) => {
            const w = measureW + (i === 0 ? firstExtra : 0);
            const treble = new VF.Stave(x, 10, w);
            const bass = new VF.Stave(x, 120, w);
            if (i === 0) {
                treble.addClef('treble').addKeySignature(keySig);
                bass.addClef('bass').addKeySignature(keySig);
            }
            treble.setContext(ctx).draw();
            bass.setContext(ctx).draw();
            if (i === 0) {
                new VF.StaveConnector(treble, bass).setType(VF.StaveConnector.type.BRACE).setContext(ctx).draw();
                new VF.StaveConnector(treble, bass).setType(VF.StaveConnector.type.SINGLE_LEFT).setContext(ctx).draw();
            }
            new VF.StaveConnector(treble, bass)
                .setType(i === n - 1 ? VF.StaveConnector.type.BOLD_DOUBLE_RIGHT : VF.StaveConnector.type.SINGLE_RIGHT)
                .setContext(ctx).draw();

            const [s, a, t, b] = chord.notes;
            const inCadence = i >= q.cadenceStart;
            const upper = makeNote('treble', [a, s], inCadence);
            const lower = makeNote('bass', [b, t], inCadence);
            const tv = new VF.Voice({ num_beats: 4, beat_value: 4 }).addTickables([upper]);
            const bv = new VF.Voice({ num_beats: 4, beat_value: 4 }).addTickables([lower]);
            new VF.Formatter().joinVoices([tv]).joinVoices([bv]).formatToStave([tv, bv], treble);
            tv.draw(ctx, treble);
            bv.draw(ctx, bass);

            // Roman numeral in a row under the bass stave, centred on the chord.
            const noteX = lower.getAbsoluteX() + 6;
            ctx.save();
            ctx.setFont('Arial', 17, 'bold');
            ctx.setFillStyle(inCadence ? '#4338ca' : '#000000');
            ctx.fillText(chord.roman, noteX - chord.roman.length * 4.5, numeralY);
            ctx.restore();
            x += w;
        });
    }

    // ------------------------------------------------------------------ Events

    $('start-round-btn').addEventListener('click', () => { if (!state.playing) startRound(); });
    $('play-btn').addEventListener('click', () => {
        if (state.playing || !state.round || !state.round.question) return;
        playChords(state.round.question.chords);
    });
    $('next-btn').addEventListener('click', () => { if (!state.playing) nextQuestion(); });
    $('next-level-btn').addEventListener('click', () => selectLevel(state.level + 1));
    $('hear-answer').addEventListener('click', () => {
        if (!state.playing && state.round && state.round.question) playChords(state.round.question.chords);
    });
    $('hear-chosen').addEventListener('click', () => {
        const r = state.round;
        if (state.playing || !r || !r.chosen) return;
        playChords(CC.makeExample(r.chosen, r.question.key, level().phrase).chords);
    });
    $('key-chord-btn').addEventListener('click', () => {
        if (state.playing) return;
        const r = state.round;
        const key = r && r.question && !r.finished ? r.question.key : pickKey();
        playKeyChord(key);
    });
    // A new key applies straight away: an unanswered question is played again in
    // the new key (same cadence), after the new key chord. Otherwise it starts
    // with the next question.
    $('key-select').addEventListener('change', async () => {
        store('cadence-key-' + mode(), chosenKeyId());
        const r = state.round;
        if (state.playing || !r || !r.question || r.answered || r.finished) return;
        const key = pickKey(r.question.key.id);
        r.question = CC.makeExample(r.question.cadence, key, level().phrase);
        await playKeyChord(key);
        await new Promise(res => setTimeout(res, 400));
        if (state.round !== r || r.answered) return;
        await playChords(r.question.chords);
    });

    $('start-again').addEventListener('click', () => {
        $('start-again-error').classList.add('hidden');
        $('start-again-dialog').showModal();
    });
    $('start-again-confirm').addEventListener('click', async () => {
        const btn = $('start-again-confirm');
        btn.disabled = true;
        try {
            await api('progress/reset/', { scope: 'cadences' });
            state.skills = {};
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

    selectLevel(firstUnpassedLevel());
})();
