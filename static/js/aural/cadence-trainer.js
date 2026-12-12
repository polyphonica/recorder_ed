/*
 * Cadences: levels, rounds of 10 questions, feedback with notation.
 * Needs aural-core.js, audio-engine.js, cadence-core.js, grand-staff.js and VexFlow loaded first.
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
    // Stage 1: levels 1-4 (major keys); Stage 2: levels 5-8 (minor keys),
    // shown as Stage 2's levels 1-4. The skill names (cadence.levelN) don't change.
    const STAGE = cfg.stage === 2 ? 2 : 1;
    const STAGE_LEVELS = CC.LEVELS.filter(l => (STAGE === 1 ? l.n <= 4 : l.n >= 5));
    const FIRST = STAGE_LEVELS[0].n;
    const shown = (n) => n - FIRST + 1;

    const state = {
        skills: cfg.skills || {},
        level: FIRST,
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

    // Open: level 1, the level after any passed level (or before it: resetting
    // one level doesn't lock the ones after it), and any level already tried.
    // Open, within the stage: its first level, the level after any passed
    // level (or before it: resetting one level doesn't lock the ones after it),
    // and any level already tried.
    function levelUnlocked(n) {
        if (!STAGE_LEVELS.some(l => l.n === n)) return false;
        if (cfg.openAll) return true;   // teacher preview
        const passed = STAGE_LEVELS.filter(l => levelPassed(l.n)).map(l => l.n);
        const s = skillFor(n);
        return n === FIRST || n <= Math.max(FIRST - 1, ...passed) + 1 || !!(s && s.attempts);
    }

    function firstUnpassedLevel() {
        const lv = STAGE_LEVELS.find(l => !levelPassed(l.n));
        return lv ? lv.n : STAGE_LEVELS[STAGE_LEVELS.length - 1].n;
    }

    function renderLevels() {
        const list = $('level-list');
        list.innerHTML = '';
        STAGE_LEVELS.forEach(lv => {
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
            btn.innerHTML = '<span class="font-bold">Level ' + shown(lv.n) + badge + '</span><span class="text-xs font-normal opacity-80">' + lv.title + '</span>';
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
        $('round-title').textContent = 'Level ' + shown(n) + ': ' + level().title;
        $('round-intro').textContent = level().phrase
            ? 'You will hear a short phrase. Listen to the last two chords and choose the cadence.'
            : 'You will hear two chords. Choose the cadence they make.';
        resetQuestionUi();
        renderResetLevel();
        ['question-count', 'round-score', 'round-result', 'next-level-btn', 'play-btn'].forEach(id => $(id).classList.add('hidden'));
        if (window.AuralTeacherHelp) AuralTeacherHelp.show(false);
        $('start-round-btn').classList.remove('hidden');
        $('start-round-btn').innerHTML = '<i class="fas fa-play mr-2"></i>Start a round';
    }

    // "Reset this level": only once the level has a score.
    function renderResetLevel() {
        const s = skillFor(state.level);
        $('reset-level').classList.toggle('hidden', !(s && s.attempts));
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
            const chords = c === 'imperfect' ? 'I–V or IV–V' : example.romans;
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
        if (window.AuralTeacherHelp) AuralTeacherHelp.show(false);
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
        box.classList.remove('answered');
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

        // Not disabled: disabled buttons lose their colour, and the right answer should show green.
        $('answer-buttons').classList.add('answered');
        document.querySelectorAll('#answer-buttons .btn').forEach(b => {
            b.setAttribute('aria-disabled', 'true');
            if (b.dataset.cadence === q.cadence) b.classList.add('btn-success');
            else if (b.dataset.cadence === chosen) b.classList.add('btn-error');
            else b.classList.add('opacity-50');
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
        renderResetLevel();
        const passed = r.score >= PASS_SCORE;
        const next = STAGE_LEVELS.find(l => l.n === lv + 1);   // next level in this stage, if any
        const res = $('round-result');
        res.className = 'alert mb-2 ' + (passed ? 'alert-success' : 'alert-info');
        res.innerHTML = passed
            ? '<i class="fas fa-star"></i><span><strong>' + r.score + ' out of ' + ROUND_LENGTH + ' - well done!</strong>' + (next ? ' Level ' + shown(next.n) + ' is unlocked.' : ' You have finished all the Stage ' + STAGE + ' cadence levels.') + '</span>'
            : '<i class="fas fa-music"></i><span><strong>' + r.score + ' out of ' + ROUND_LENGTH + '.</strong> You need ' + PASS_SCORE + ' to unlock the next level. Try "Learn the cadences", then have another go.</span>';
        $('start-round-btn').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Play another round';
        $('start-round-btn').classList.remove('hidden');
        $('next-level-btn').classList.toggle('hidden', !(passed && next));
        if (window.AuralTeacherHelp) AuralTeacherHelp.show(!passed);
        state.round = Object.assign(r, { finished: true });
    }

    // ------------------------------------------------------------------ Notation

    function drawNotation(q) {
        $('notation-section').classList.remove('hidden');
        $('notation-caption').textContent = 'Cadence: ' + q.romans + ' (' + q.names + ')';
        window.AuralStaff.draw($('notation-output'), q.key, q.chords, q.cadenceStart);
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

    // One dialog for both resets: all levels, or just the level chosen.
    let resetLevel = null;
    function openReset(n) {
        resetLevel = n;
        $('start-again-title').textContent = n ? 'Reset level ' + shown(n) + '?' : 'Reset your Stage ' + STAGE + ' cadence levels?';
        $('start-again-text').textContent = n
            ? 'Your level ' + shown(n) + ' score will be cleared, so you can do it again from the start. Your other levels aren\'t affected.'
            : 'Your Stage ' + STAGE + ' cadence levels will be cleared and you\'ll start again at its level 1. Stage ' + (3 - STAGE) +
              ' cadences and the other parts aren\'t affected.';
        $('start-again-confirm').textContent = n ? 'Reset level ' + shown(n) : 'Reset levels';
        $('start-again-error').classList.add('hidden');
        $('start-again-dialog').showModal();
    }
    $('start-again').addEventListener('click', () => openReset(null));
    $('reset-level').addEventListener('click', () => { if (!state.playing) openReset(state.level); });
    $('start-again-confirm').addEventListener('click', async () => {
        const btn = $('start-again-confirm');
        btn.disabled = true;
        try {
            if (resetLevel) {
                await api('progress/reset/', { scope: 'cadences', level: resetLevel });
                delete state.skills['cadence.level' + resetLevel];
                $('start-again-dialog').close();
                selectLevel(resetLevel);
                return;
            }
            await api('progress/reset/', { scope: 'cadences', stage: STAGE });
            STAGE_LEVELS.forEach(l => { delete state.skills['cadence.level' + l.n]; });
            $('start-again-dialog').close();
            selectLevel(FIRST);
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
