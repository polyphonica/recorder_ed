/*
 * Chords: Sing it - chords I, IV, V, VI, II and V7 (practice only, nothing is scored).
 * The app plays the home chord (then the chosen chord), stops it, then plays
 * the first note; the pupil sings the chord's notes (up, down, or up and down)
 * in the key chosen in Sing the Scale: I doh mi soh doh', IV fa la doh',
 * V soh ti re', VI low la doh mi, II re fa la, V7 low soh low ti re fa. The mic listens only once the piano has stopped, so it
 * hears the voice and not the chord.
 * Needs aural-core.js, audio-engine.js, chord-core.js and pitch-tracker.js.
 */
(function () {
    'use strict';

    const Core = window.AuralCore;
    const Audio = window.AuralAudio;
    const Pitch = window.AuralPitch;
    const Chords = window.ChordCore;
    const cfg = JSON.parse(document.getElementById('chord-config').textContent);
    const $ = (id) => document.getElementById(id);

    const voice = cfg.voice || { tonic_midi: 60, five_note_mode: false, saved: false };
    const tonic = voice.tonic_midi;
    const five = !!voice.five_note_mode;
    const speed = cfg.playbackSpeed || 'steady';
    const SPEED_SECONDS = { slow: 1.2, steady: 0.9, quick: 0.6 };   // per note, as in Sing the Scale
    const HOLD_MS = { slow: 700, steady: 500, quick: 400 };          // hold each note in tune this long
    const SKIP_HOLD_MS = 1000;        // hold the next note this long to move past a missed one
    const SING_TIMEOUT_MS = 10000;    // stop if nothing new is sung for this long
    const PROMPT_IGNORE_MS = 400;     // ignore the mic briefly after the piano stops
    const CHORD_SECONDS = 1.6;
    const DIRECTION_KEY = 'chord-sing-direction';
    const CHORD_KEY = 'chord-sing-chord';

    const state = {
        chord: 'I',
        direction: 'up',
        mic: 'off',          // 'off', 'on' or 'unavailable'
        run: null,
        ignoreUntil: 0,
        pinged: false,
    };
    try {
        const saved = localStorage.getItem(DIRECTION_KEY);
        if (saved === 'up' || saved === 'down' || saved === 'updown') state.direction = saved;
        const chord = localStorage.getItem(CHORD_KEY);
        if (Chords.SING_ORDER.includes(chord) && Chords.singChord(chord, 'up', five)) state.chord = chord;
    } catch (e) { /* private mode */ }

    const wait = (ms) => new Promise(r => setTimeout(r, ms));

    function pattern() {
        const p = Chords.singChord(state.chord, state.direction, five);
        return { names: p.names, targets: p.semitones.map(s => tonic + s), play: p.play.map(s => tonic + s) };
    }

    // The home chord as the piano plays it, in the singer's own octave.
    function homeChord() {
        return Chords.singChord('I', 'up', false).play.map(s => tonic + s);
    }

    // ------------------------------------------------------------------ Drawing

    function renderKey() {
        $('sing-key').textContent = 'Your key: ' + Core.keyName(tonic) + ' (doh is ' + Core.midiToNoteName(tonic) + ').';
        $('sing-no-voice').classList.toggle('hidden', !!voice.saved);
    }

    function renderChord() {
        document.querySelectorAll('#sing-chord [data-chord]').forEach(b => {
            const on = b.dataset.chord === state.chord;
            b.classList.toggle('btn-primary', on);
            b.classList.toggle('btn-outline', !on);
            b.classList.toggle('btn-active', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
            b.disabled = !!state.run || !Chords.singChord(b.dataset.chord, 'up', five);
        });
        $('sing-five-note').classList.toggle('hidden', !five);
        const label = state.chord === 'I' ? 'the chord' : 'the chords';
        $('sing-replay').innerHTML = '<i class="fas fa-volume-high mr-2"></i>Hear ' + label + ' again';
    }

    function renderDirection() {
        renderChord();
        document.querySelectorAll('#sing-direction [data-direction]').forEach(b => {
            const on = b.dataset.direction === state.direction;
            b.classList.toggle('btn-primary', on);
            b.classList.toggle('btn-active', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
            b.disabled = !!state.run;
        });
        const p = pattern();
        const heard = state.chord === 'I' ? 'the home chord' : 'the home chord, then chord ' + state.chord;
        $('sing-intro').textContent = "You'll hear " + heard + ', then ' + p.names[0] +
            ' on its own. Sing ' + p.names.join(', ') + ', one note at a time, and hold each one until it turns green.';
    }

    function renderNotes() {
        const box = $('sing-notes');
        box.innerHTML = '';
        pattern().names.forEach(n => {
            const el = document.createElement('div');
            el.className = 'sing-note';
            el.textContent = n;
            box.appendChild(el);
        });
    }

    function mark(i, cls, on = true) {
        const el = $('sing-notes').children[i];
        if (el) el.classList.toggle(cls, on);
    }

    function clearMarks() {
        Array.from($('sing-notes').children).forEach(el => el.classList.remove('playing', 'target', 'hit', 'missed'));
    }

    function setTuning(text) {
        $('sing-tuning').textContent = text || '';
    }

    function showButtons(ids) {
        ['sing-start', 'sing-replay', 'sing-stop', 'sing-hear'].forEach(id => $(id).classList.toggle('hidden', !ids.includes(id)));
    }

    function showResult(cls, html) {
        const el = $('sing-result');
        el.className = 'alert mt-3 ' + cls;
        el.innerHTML = html;
    }

    function hideResult() {
        $('sing-result').className = 'alert mt-3 hidden';
    }

    // ------------------------------------------------------------------ Microphone

    async function ensureMic() {
        if (state.mic === 'on') return Pitch.wake();
        if (state.mic === 'unavailable' || !Pitch.isSupported()) { state.mic = 'unavailable'; return false; }
        try {
            await Pitch.start(onFrame);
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
                ? "This browser can't use the microphone here, so sing, then listen and check yourself."
                : 'The microphone only works on a secure (https) page, so sing, then listen and check yourself.';
        }
        return "The microphone isn't on, so sing, then listen and check yourself. You can allow the microphone in your browser's settings for this site.";
    }

    function onFrame(f) {
        const run = state.run;
        if (run && run.onFrame && f.time >= state.ignoreUntil) run.onFrame(f);
    }

    Pitch.onStopped(() => {
        if (state.run && state.run.useMic) {
            finishRun();
            showResult('alert-warning', '<i class="fas fa-microphone-slash"></i><span>The microphone has stopped. Press Start singing to try again.</span>');
        }
    });

    // ------------------------------------------------------------------ Playing

    // The home chord (then chord IV or V), stopped, then the first note on
    // its own; then listen.
    async function playPrompt(first, firstIndex) {
        state.ignoreUntil = Infinity;
        $('sing-hear').disabled = true;   // one sound at a time
        try {
            await playPromptSounds(first, firstIndex);
        } finally {
            $('sing-hear').disabled = false;
        }
    }

    async function playPromptSounds(first, firstIndex) {
        const boxes = $('sing-notes').children.length;
        const chords = state.chord === 'I' ? [homeChord()] : [homeChord(), pattern().play];
        for (let c = 0; c < chords.length; c++) {
            const last = c === chords.length - 1;
            if (last) for (let i = 0; i < boxes; i++) mark(i, 'playing', true);
            await Audio.play(chords[c], CHORD_SECONDS);
            await wait(CHORD_SECONDS * 1000);
            Audio.stop();
            if (!state.run) break;
        }
        for (let i = 0; i < boxes; i++) mark(i, 'playing', false);
        if (!state.run) return;
        await wait(300);
        mark(firstIndex, 'playing', true);
        await Audio.play(first, 1.2);
        await wait(1200);
        mark(firstIndex, 'playing', false);
        state.ignoreUntil = performance.now() + PROMPT_IGNORE_MS;
    }

    async function hearNotes() {
        const { targets } = pattern();
        const gap = SPEED_SECONDS[speed] || SPEED_SECONDS.steady;
        await Audio.playSequence(targets, gap, (i) => {
            Array.from($('sing-notes').children).forEach(el => el.classList.remove('playing'));
            mark(i, 'playing', true);
        });
        Array.from($('sing-notes').children).forEach(el => el.classList.remove('playing'));
    }

    // Practice counts towards the practice days (once a visit); nothing is scored.
    function pingPractised() {
        if (state.pinged) return;
        state.pinged = true;
        fetch(cfg.apiBase + 'skill/practised/', {
            method: 'POST',
            headers: { 'X-CSRFToken': cfg.csrfToken, 'Content-Type': 'application/json' },
            body: JSON.stringify({ skill: 'chord.sing_home', child_profile: cfg.childProfile }),
        }).catch(e => console.error(e));
    }

    // ------------------------------------------------------------------ A run

    function finishRun() {
        const run = state.run;
        if (!run) return;
        if (run.cleanup) run.cleanup();
        state.run = null;
        state.ignoreUntil = 0;
        Audio.stop();
        setTuning('');
        $('sing-start').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Sing again';
        $('sing-stop').innerHTML = '<i class="fas fa-stop mr-2"></i>Stop';
        showButtons(['sing-start', 'sing-hear']);
        renderDirection();
    }

    async function start() {
        if (state.run) return;
        hideResult();
        renderNotes();
        clearMarks();
        const useMic = await ensureMic();
        pingPractised();
        return useMic ? runWithMic() : runWithoutMic();
    }

    async function runWithMic() {
        const { names, targets } = pattern();
        const matcher = new Core.SequenceMatcher(targets, {
            holdMs: HOLD_MS[speed] || HOLD_MS.steady, skipHoldMs: SKIP_HOLD_MS,
        });
        let lastProgress = performance.now();
        let timer = null;
        let wasAwaiting = false;

        const markResults = () => {
            matcher.results.forEach((r, k) => {
                if (!r) return;
                mark(k, 'target', false);
                mark(k, r === 'hit' ? 'hit' : 'missed', true);
            });
        };
        // The next note is lit once the singer has let go of the one just sung.
        const highlightTarget = () => {
            names.forEach((n, k) => mark(k, 'target', false));
            if (!matcher.done && !matcher.awaitingRelease) mark(matcher.index, 'target', true);
        };
        const done = () => {
            if (state.run !== run) return;
            matcher.finish();
            markResults();
            highlightTarget();
            finishRun();
            const hit = matcher.score;
            const all = targets.length;
            if (hit === all) {
                showResult('alert-success', '<i class="fas fa-circle-check"></i><span>All ' + all + ' notes in tune. Well done! Try another way (Up, Down, or Up and down)' + (five ? '.' : ', or another chord.') + '</span>');
            } else {
                showResult('alert-info', '<i class="fas fa-circle-info"></i><span>' + hit + ' of ' + all +
                    ' notes in tune. Press <b>Hear the notes</b> to listen, then sing again.</span>');
            }
        };

        const run = {
            useMic: true,
            onFrame: (f) => {
                const { event, offset } = matcher.update(f.midi, f.time);
                if (event) {
                    lastProgress = f.time;
                    markResults();
                    if (matcher.done) { highlightTarget(); done(); return; }
                }
                const awaiting = matcher.awaitingRelease;
                if (event || awaiting !== wasAwaiting) {
                    if (!awaiting) lastProgress = f.time;
                    highlightTarget();
                }
                wasAwaiting = awaiting;
                if (awaiting) setTuning('Yes! ' + names[matcher.index - 1]);
                else if (offset === null) setTuning('Now sing ' + names[matcher.index] + '!');
                else setTuning(Core.tuningHint(offset).text);
            },
            cleanup: () => clearInterval(timer),
            afterHear: () => { lastProgress = performance.now(); },
        };
        state.run = run;
        renderDirection();
        showButtons(['sing-replay', 'sing-hear', 'sing-stop']);
        setTuning('Listen...');
        await playPrompt(targets[0], 0);
        if (state.run !== run) return;
        lastProgress = performance.now();
        highlightTarget();
        setTuning('Now sing ' + names[0] + '!');
        timer = setInterval(() => {
            if (performance.now() - lastProgress > SING_TIMEOUT_MS) done();
        }, 500);
        $('sing-replay').onclick = async () => {
            ensureMic();
            await playPrompt(targets[matcher.done ? 0 : matcher.index], matcher.index);
            lastProgress = performance.now();
        };
        $('sing-stop').onclick = done;
    }

    // No mic: sing, then hear the notes and check yourself.
    async function runWithoutMic() {
        const { names, targets } = pattern();
        const run = { useMic: false };
        state.run = run;
        renderDirection();
        showResult('alert-warning', '<i class="fas fa-microphone-slash"></i><span>' + micMissingText() + '</span>');
        showButtons(['sing-replay', 'sing-hear', 'sing-stop']);
        setTuning('Listen...');
        await playPrompt(targets[0], 0);
        if (state.run !== run) return;
        setTuning('Now sing ' + names.join(' ') + ', then press "I\'ve finished".');
        $('sing-replay').onclick = () => playPrompt(targets[0], 0);
        $('sing-stop').innerHTML = '<i class="fas fa-check mr-2"></i>I\'ve finished';
        $('sing-stop').onclick = async () => {
            showButtons([]);
            setTuning('Listen - did yours sound the same?');
            await hearNotes();
            if (state.run !== run) return;
            finishRun();
            setTuning('Did yours sound the same?');
        };
    }

    // ------------------------------------------------------------------ Events

    document.querySelectorAll('#sing-direction [data-direction]').forEach(b => b.addEventListener('click', () => {
        if (state.run) return;
        state.direction = b.dataset.direction;
        try { localStorage.setItem(DIRECTION_KEY, state.direction); } catch (e) { /* private mode */ }
        hideResult();
        renderDirection();
        renderNotes();
    }));
    document.querySelectorAll('#sing-chord [data-chord]').forEach(b => b.addEventListener('click', () => {
        if (state.run || !Chords.singChord(b.dataset.chord, 'up', five)) return;
        state.chord = b.dataset.chord;
        try { localStorage.setItem(CHORD_KEY, state.chord); } catch (e) { /* private mode */ }
        hideResult();
        $('sing-start').innerHTML = '<i class="fas fa-play mr-2"></i>Start singing';
        renderDirection();
        renderNotes();
    }));
    $('sing-start').addEventListener('click', start);
    // Hear the notes: any time, before, during or after singing. While
    // singing, the mic ignores the piano, and the wait for the next note
    // starts again afterwards.
    $('sing-hear').addEventListener('click', async () => {
        const run = state.run;
        if (!run) clearMarks();
        ['sing-hear', 'sing-replay', 'sing-start'].forEach(id => { $(id).disabled = true; });
        if (run) state.ignoreUntil = Infinity;
        await hearNotes();
        if (run && state.run === run) {
            state.ignoreUntil = performance.now() + PROMPT_IGNORE_MS;
            if (run.afterHear) run.afterHear();
        }
        ['sing-hear', 'sing-replay', 'sing-start'].forEach(id => { $(id).disabled = false; });
    });

    renderKey();
    renderDirection();
    renderNotes();
    showButtons(['sing-start', 'sing-hear']);
})();
