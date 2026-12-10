/*
 * Sing the Scale: voice setup, the note ladder, and the steps (stages).
 * Needs aural-core.js, audio-engine.js and pitch-tracker.js loaded first.
 */
(function () {
    'use strict';

    const Core = window.AuralCore;
    const Audio = window.AuralAudio;
    const Pitch = window.AuralPitch;
    const cfg = JSON.parse(document.getElementById('scale-config').textContent);
    const $ = (id) => document.getElementById(id);

    const STAGES = ['listen', 'up', 'down', 'doh_up', 'doh_down', 'top_doh', 'jump'];
    const STAGE_SKILL = {
        listen: 'scale.listen', up: 'scale.up', down: 'scale.down',
        doh_up: 'scale.doh_up', doh_down: 'scale.doh_down', top_doh: 'scale.top_doh', jump: 'scale.jump',
    };
    // "Doh and back" steps: a pattern of leaps from doh.
    const ANCHOR_STAGES = ['doh_up', 'doh_down', 'top_doh'];
    const JUMP_QUESTIONS = 5;
    const SING_TIMEOUT_MS = 10000;   // give up on a scale if nothing new is sung for this long
    const JUMP_TIMEOUT_MS = 15000;
    const PROMPT_IGNORE_MS = 400;    // ignore the mic briefly after the piano stops
    const SPEED_SECONDS = { slow: 1.2, steady: 0.9, quick: 0.6 };   // per note
    // In Doh and back, how long each note must be held in tune before the next one is asked for.
    const ANCHOR_HOLD_MS = { slow: 700, steady: 500, quick: 300 };
    const SKIP_HOLD_MS = 1000;   // Doh and back: hold the note after a forgotten doh this long to move on

    const state = {
        voice: Object.assign({}, cfg.voice),
        draftVoice: null,
        skills: cfg.skills || {},
        mic: 'off',          // 'off', 'on' or 'unavailable'
        run: null,           // the stage being sung, if any
        ignoreUntil: 0,      // ignore mic frames until this time (piano is playing)
        trail: [],
    };

    // ------------------------------------------------------------------ API

    async function api(path, method = 'GET', body = null) {
        let url = cfg.apiBase + path;
        const opts = { method, headers: { 'X-CSRFToken': cfg.csrfToken } };
        if (method === 'GET') {
            if (cfg.childProfile) url += '?child_profile=' + encodeURIComponent(cfg.childProfile);
        } else {
            opts.headers['Content-Type'] = 'application/json';
            opts.body = JSON.stringify(Object.assign({ child_profile: cfg.childProfile }, body || {}));
        }
        const res = await fetch(url, opts);
        if (!res.ok) throw new Error('Request failed: ' + res.status);
        return res.json();
    }

    async function recordAttempt(stage, score, maxScore) {
        try {
            const p = await api('skill/attempt/', 'POST', { skill: STAGE_SKILL[stage], score, max_score: maxScore });
            state.skills[p.skill] = { passed: p.passed, best: p.best_score, max: p.max_score, attempts: p.attempts };
        } catch (e) {
            console.error(e);
        }
        renderStages();
    }

    // ------------------------------------------------------------------ Scale helpers

    // Seconds per note when the app plays the scale.
    function noteGap() {
        return SPEED_SECONDS[state.voice.playback_speed] || SPEED_SECONDS.steady;
    }

    function renderSpeed() {
        const speed = state.voice.playback_speed || 'steady';
        document.querySelectorAll('#speed-buttons .btn').forEach(b => {
            const on = b.dataset.speed === speed;
            b.classList.toggle('btn-primary', on);
            b.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
    }

    async function setSpeed(speed) {
        state.voice.playback_speed = speed;
        renderSpeed();
        try {
            const v = state.voice;
            await api('voice/', 'PUT', {
                voice_type: v.voice_type, tonic_midi: v.tonic_midi,
                five_note_mode: v.five_note_mode, playback_speed: speed,
            });
        } catch (e) {
            console.error(e);
        }
    }

    function scaleNotes(voice = state.voice) {
        return Core.scaleMidis(voice.tonic_midi, voice.five_note_mode);
    }

    function scaleLabels(voice = state.voice) {
        return Core.scaleLabels(voice.five_note_mode);
    }

    function keyDescription(voice) {
        const notes = scaleNotes(voice);
        return {
            name: Core.keyName(voice.tonic_midi),
            range: Core.midiToNoteName(notes[0]) + ' to ' + Core.midiToNoteName(notes[notes.length - 1]),
        };
    }

    // ------------------------------------------------------------------ Voice setup

    function showSetup() {
        stopRun();
        state.draftVoice = Object.assign({}, state.voice);
        $('voice-setup').classList.remove('hidden');
        $('trainer').classList.add('hidden');
        document.querySelectorAll('.voice-card').forEach(c => {
            c.classList.toggle('selected', c.dataset.voice === state.draftVoice.voice_type);
        });
        $('key-picker').classList.toggle('hidden', !state.draftVoice.voice_type);
        renderKeyPicker();
    }

    function renderKeyPicker() {
        const v = state.draftVoice;
        const d = keyDescription(v);
        $('key-name').textContent = d.name;
        $('key-range').textContent = d.range;
        $('five-note-mode').checked = !!v.five_note_mode;
        $('key-lower').disabled = v.tonic_midi <= cfg.minTonic;
        $('key-higher').disabled = v.tonic_midi >= cfg.maxTonic;
    }

    async function playKeyPreview() {
        const notes = scaleNotes(state.draftVoice);
        await Audio.playSequence([notes[0], notes[notes.length - 1]], 1.0);
    }

    function chooseVoice(type) {
        const v = state.draftVoice;
        v.voice_type = type;
        v.tonic_midi = cfg.defaultTonics[type];
        v.five_note_mode = type === 'changing';
        document.querySelectorAll('.voice-card').forEach(c => c.classList.toggle('selected', c.dataset.voice === type));
        $('key-picker').classList.remove('hidden');
        renderKeyPicker();
        playKeyPreview();
    }

    function moveKey(delta) {
        const v = state.draftVoice;
        v.tonic_midi = Math.max(cfg.minTonic, Math.min(cfg.maxTonic, v.tonic_midi + delta));
        renderKeyPicker();
        playKeyPreview();
    }

    async function saveVoice() {
        const btn = $('key-save');
        btn.disabled = true;
        try {
            const v = state.draftVoice;
            state.voice = await api('voice/', 'PUT', {
                voice_type: v.voice_type, tonic_midi: v.tonic_midi, five_note_mode: v.five_note_mode,
                playback_speed: v.playback_speed || 'steady',
            });
            showTrainer();
        } catch (e) {
            console.error(e);
            alertStatus('find-key-status', 'alert-error', "Sorry, your key couldn't be saved. Please try again.");
        } finally {
            btn.disabled = false;
        }
    }

    async function findKeyWithMic() {
        if (!(await ensureMic())) return;
        const status = $('find-key-status');
        const samples = [];
        alertStatus('find-key-status', 'alert-info', 'Sing a long, comfortable "ah" - not too high, not too low... 3');
        state.collect = (f) => { if (f.midi !== null) samples.push(f.midi); };
        for (const n of [2, 1]) {
            await wait(1000);
            status.textContent = 'Sing a long, comfortable "ah" - not too high, not too low... ' + n;
        }
        await wait(1000);
        state.collect = null;

        if (samples.length < 20) {
            alertStatus('find-key-status', 'alert-warning', "I couldn't hear you clearly. Move closer to the microphone and try again.");
            return;
        }
        const v = state.draftVoice;
        v.tonic_midi = Core.tonicFromComfortableNote(Core.median(samples), cfg.minTonic, cfg.maxTonic);
        renderKeyPicker();
        alertStatus('find-key-status', 'alert-success', 'Try ' + Core.keyName(v.tonic_midi) + '. Listen to the two dohs - if they feel comfortable, press "This feels comfortable".');
        playKeyPreview();
    }

    function alertStatus(id, cls, text) {
        const el = $(id);
        el.className = 'alert mt-3 ' + cls;
        el.textContent = text;
    }

    // ------------------------------------------------------------------ Trainer view

    function showTrainer() {
        $('voice-setup').classList.add('hidden');
        $('trainer').classList.remove('hidden');
        const d = keyDescription(state.voice);
        $('voice-chip-text').textContent = 'Your key: ' + d.name + ' (' + d.range + ')';
        drawLadder();
        renderSpeed();
        renderStages();
        renderMicPanel();
        if (!state.run) selectStage(firstUnpassedStage(), false);
    }

    // The steps for this voice: five-note mode has no top doh, so no "From top doh".
    function activeStages() {
        return state.voice.five_note_mode ? STAGES.filter(s => s !== 'top_doh') : STAGES;
    }

    function stagePassed(stage) {
        const s = state.skills[STAGE_SKILL[stage]];
        return !!(s && s.passed);
    }

    // Learners who had reached Jump to a note before the "Doh and back" steps
    // were added keep everything open: the new steps aren't put in their way.
    function reachedJumpBefore() {
        const s = state.skills[STAGE_SKILL.jump];
        return !!(s && (s.passed || s.attempts));
    }

    function stageUnlocked(stage) {
        if (cfg.openAll) return true;   // teacher preview
        const stages = activeStages();
        const i = stages.indexOf(stage);
        return i === 0 || stagePassed(stages[i - 1]) || reachedJumpBefore();
    }

    function firstUnpassedStage() {
        return activeStages().find(s => !stagePassed(s)) || 'jump';
    }

    function renderStages() {
        const stages = activeStages();
        document.querySelectorAll('.stage-btn').forEach(btn => {
            const stage = btn.dataset.stage;
            if (stage === 'free') {
                // Free sing: always open, never scored.
                btn.disabled = !!state.run;
                btn.classList.toggle('btn-primary', state.selected === stage);
                btn.classList.toggle('btn-outline', state.selected !== stage);
                return;
            }
            btn.classList.toggle('hidden', !stages.includes(stage));
            btn.querySelector('.stage-num').textContent = (stages.indexOf(stage) + 1) + '.';
            const s = state.skills[STAGE_SKILL[stage]];
            const unlocked = stageUnlocked(stage);
            btn.disabled = !unlocked || !!state.run;
            btn.classList.toggle('btn-primary', state.selected === stage);
            btn.classList.toggle('btn-outline', state.selected !== stage);
            const status = btn.querySelector('.stage-status');
            if (!unlocked) status.innerHTML = '<i class="fas fa-lock" title="Pass the step before to unlock"></i>';
            else if (s && s.passed) status.innerHTML = '<span class="badge badge-success gap-1"><i class="fas fa-check"></i>' + (stage === 'listen' ? 'Done' : 'Best ' + s.best + '/' + s.max) + '</span>';
            else if (s && s.attempts) status.innerHTML = '<span class="badge badge-ghost">Best ' + s.best + '/' + s.max + '</span>';
            else status.innerHTML = '';
        });
    }

    // A "Doh and back" pattern as words, e.g. "doh re doh mi ... doh ti doh doh'".
    function patternWords(stage) {
        const labels = Core.scaleLabels(false);
        return Core.anchorPattern(stage, state.voice.five_note_mode).degrees.map(d => labels[d]).join(' ');
    }

    const STAGE_TEXT = {
        doh_up: () => ['Doh and back, going up', "You'll hear doh. Sing doh and the next note, then back to doh each time, going up: " +
            patternWords('doh_up') + '. Only the notes you jump to count, apart from the top doh at the end. Press "Listen first" to hear how it goes.'],
        doh_down: () => state.voice.five_note_mode
            ? ['Doh and back, going down', "You'll hear doh. Now start with the highest note and work down, back to doh each time: " +
                patternWords('doh_down') + '. Only the notes you jump to count. Press "Listen first" to hear how it goes.']
            : ['Doh and back, going down', "You'll hear doh and the top doh (doh'). Sing them both, step down to ti, then work down, back to doh each time: " +
                patternWords('doh_down') + '. Only the notes you jump to count. Press "Listen first" to hear how it goes.'],
        top_doh: () => ['From top doh', "You'll hear the top doh (doh'). Sing down to a note and back up to doh' each time: " +
            patternWords('top_doh') + '. Only the notes you jump to count. Press "Listen first" to hear how it goes.'],
        listen: ['Listen and sing along', 'The piano plays the scale going up and then down. Sing along with it - each step lights up on the ladder as it plays.'],
        up: ['Sing it going up', "You'll hear doh. Then sing up the scale: doh re mi fa soh la ti doh. Hold each note until it turns green. Press \"Listen first\" to hear it."],
        down: ['Sing it going down', "You'll hear the top doh. Then sing down the scale: doh ti la soh fa mi re doh. Hold each note until it turns green. Press \"Listen first\" to hear it."],
        jump: ['Jump to a note', "You'll hear doh, then be asked to sing another note. Tip: sing quietly up the scale in your head (or out loud) until you reach it, then sing it clearly."],
        free: () => ['Free sing', "You'll hear doh. Then sing any notes you like - a tune, a jump, the notes of a chord - and the ladder shows which note you're on. Nothing is marked. Press \"Hear doh again\" whenever you lose your place." +
            (state.voice.five_note_mode ? ' La and ti are named, but the ladder only goes up to soh.' : '')],
    };

    function selectStage(stage, scroll = true) {
        if (state.run) return;
        state.selected = stage;
        const five = state.voice.five_note_mode;
        const entry = STAGE_TEXT[stage];
        const [title, text] = typeof entry === 'function' ? entry() : entry;
        $('stage-title').textContent = title;
        $('stage-instructions').textContent = five && !ANCHOR_STAGES.includes(stage)
            ? text.replace('doh re mi fa soh la ti doh', 'doh re mi fa soh').replace('doh ti la soh fa mi re doh', 'soh fa mi re doh').replace('the top doh', 'soh')
            : text;
        setTuning(null);
        $('stage-result').classList.add('hidden');
        $('free-history').classList.add('hidden');
        showButtons(startButtons(stage));
        clearLadderMarks();
        renderStages();
        if (scroll) $('stage-title').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    // The buttons shown before a step starts (and after it ends).
    // "Listen first" on the steps that sing a set run of notes (not step 1,
    // which is listening already, nor Jump to a note).
    function startButtons(stage) {
        return ['listen', 'jump', 'free'].includes(stage) ? ['stage-start'] : ['stage-start', 'stage-listen-first'];
    }

    function showButtons(ids) {
        document.querySelectorAll('#stage-buttons .btn').forEach(b => b.classList.toggle('hidden', !ids.includes(b.id)));
    }

    function setTuning(hint) {
        $('tuning-arrow').innerHTML = !hint ? '' : hint.dir > 0 ? '<i class="fas fa-arrow-up text-warning"></i>'
            : hint.dir < 0 ? '<i class="fas fa-arrow-down text-warning"></i>'
            : hint.text.startsWith('In tune') || hint.text.startsWith('Yes!') ? '<i class="fas fa-circle-check text-success"></i>' : '';
        $('tuning-text').textContent = hint ? hint.text : '';
    }

    function showResult(cls, html) {
        const el = $('stage-result');
        el.className = 'alert mb-3 ' + cls;
        el.innerHTML = html;
    }

    // ------------------------------------------------------------------ Ladder (SVG)

    const SVG_NS = 'http://www.w3.org/2000/svg';
    const LADDER = { width: 220, height: 420, padTop: 24, padBottom: 24, rungX: 80, rungW: 120, rungH: 22 };
    let rungEls = [];
    let dotEl = null;
    let trailEl = null;

    function ladderSpan() {
        return state.voice.five_note_mode ? 7 : 12;
    }

    // y position for a pitch given in semitones above doh (fractions allowed).
    function yFor(rel) {
        const span = ladderSpan();
        const usable = LADDER.height - LADDER.padTop - LADDER.padBottom;
        const clamped = Math.max(-1, Math.min(span + 1, rel));
        return LADDER.padTop + usable * (1 - (clamped + 1) / (span + 2));
    }

    function drawLadder() {
        const svg = $('ladder');
        svg.setAttribute('viewBox', '0 0 ' + LADDER.width + ' ' + LADDER.height);
        svg.innerHTML = '';
        const notes = scaleNotes();
        const labels = scaleLabels();
        const tonic = state.voice.tonic_midi;

        const rail = document.createElementNS(SVG_NS, 'line');
        rail.setAttribute('class', 'rung-line');
        rail.setAttribute('x1', LADDER.rungX + LADDER.rungW / 2);
        rail.setAttribute('x2', LADDER.rungX + LADDER.rungW / 2);
        rail.setAttribute('y1', yFor(notes[notes.length - 1] - tonic));
        rail.setAttribute('y2', yFor(0));
        svg.appendChild(rail);

        trailEl = document.createElementNS(SVG_NS, 'polyline');
        trailEl.setAttribute('class', 'pitch-trail');
        svg.appendChild(trailEl);

        rungEls = notes.map((m, i) => {
            const g = document.createElementNS(SVG_NS, 'g');
            g.setAttribute('class', 'rung');
            const y = yFor(m - tonic);
            const rect = document.createElementNS(SVG_NS, 'rect');
            rect.setAttribute('class', 'rung-box');
            rect.setAttribute('x', LADDER.rungX);
            rect.setAttribute('y', y - LADDER.rungH / 2);
            rect.setAttribute('width', LADDER.rungW);
            rect.setAttribute('height', LADDER.rungH);
            rect.setAttribute('rx', 8);
            const text = document.createElementNS(SVG_NS, 'text');
            text.setAttribute('class', 'rung-label');
            text.setAttribute('x', LADDER.rungX + LADDER.rungW / 2);
            text.setAttribute('y', y);
            text.textContent = labels[i];
            g.appendChild(rect);
            g.appendChild(text);
            svg.appendChild(g);
            return g;
        });

        dotEl = document.createElementNS(SVG_NS, 'circle');
        dotEl.setAttribute('class', 'pitch-dot');
        dotEl.setAttribute('cx', 50);
        dotEl.setAttribute('r', 9);
        dotEl.style.display = 'none';
        svg.appendChild(dotEl);
        state.trail = [];
    }

    function clearLadderMarks() {
        rungEls.forEach(g => g.setAttribute('class', 'rung'));
    }

    function markRung(i, cls, on = true) {
        const g = rungEls[i];
        if (!g) return;
        g.classList.toggle(cls, on);
    }

    // Show where the student is singing. `target` decides which octave to draw it in.
    function showPitch(midi, target, inTune) {
        if (!dotEl) return;
        if (midi === null) {
            dotEl.style.display = 'none';
            state.trail.push(null);
        } else {
            const tonic = state.voice.tonic_midi;
            const ref = target !== null && target !== undefined ? target : tonic + ladderSpan() / 2;
            const y = yFor(Core.nearestOctave(midi, ref) - tonic);
            dotEl.style.display = '';
            dotEl.setAttribute('cy', y);
            dotEl.classList.toggle('in-tune', !!inTune);
            state.trail.push(y);
        }
        if (state.trail.length > 40) state.trail.shift();
        const pts = [];
        state.trail.forEach((y, i) => {
            if (y !== null) pts.push((50 - (state.trail.length - 1 - i) * 1.1).toFixed(1) + ',' + y.toFixed(1));
        });
        trailEl.setAttribute('points', pts.join(' '));
    }

    // ------------------------------------------------------------------ Microphone

    function renderMicPanel() {
        const supported = Pitch.isSupported();
        if (!supported && state.mic !== 'unavailable') {
            state.mic = 'unavailable';
            $('mic-unavailable-text').textContent = window.isSecureContext
                ? "This browser can't use the microphone here. You can still practise: sing along and mark yourself."
                : 'The microphone only works on a secure (https) page. You can still practise: sing along and mark yourself.';
            $('mic-retry').classList.add('hidden');
        }
        $('mic-panel').classList.toggle('hidden', state.mic !== 'off');
        $('mic-unavailable').classList.toggle('hidden', state.mic !== 'unavailable');
        $('mic-on-label').classList.toggle('hidden', state.mic !== 'on');
        document.querySelectorAll('.mic-only').forEach(el => el.classList.toggle('hidden', !supported));
    }

    // Turn the mic on, or check it is still listening (call from a tap).
    async function ensureMic() {
        if (state.mic === 'on') {
            const ok = await Pitch.wake();
            if (ok) hideMicBar();
            else showMicBar(MIC_STUCK);
            return ok;
        }
        if (!Pitch.isSupported()) { renderMicPanel(); return false; }
        try {
            await Pitch.start(onFrame);
            state.mic = 'on';
        } catch (e) {
            console.error(e);
            state.mic = 'unavailable';
            $('mic-unavailable-text').textContent = (e && e.name === 'NotAllowedError')
                ? "The microphone wasn't allowed. You can allow it in your browser's settings for this site, or practise without it and mark yourself."
                : "The microphone couldn't be started. You can still practise: sing along and mark yourself.";
        }
        renderMicPanel();
        return state.mic === 'on';
    }

    // ------------------------------------------------------------------ "Microphone stopped" bar

    const MIC_STOPPED = 'The microphone has stopped.';
    const MIC_STUCK = "The microphone won't restart. Check it isn't muted, or reload the page.";
    let micBar = null;

    function showMicBar(message) {
        if (!micBar) {
            micBar = document.createElement('div');
            micBar.setAttribute('role', 'alert');
            micBar.className = 'alert alert-warning shadow-lg fixed bottom-4 z-50';
            micBar.style.left = '50%';
            micBar.style.transform = 'translateX(-50%)';
            micBar.style.width = 'max-content';
            micBar.style.maxWidth = 'calc(100vw - 2rem)';
            micBar.innerHTML = '<i class="fas fa-microphone-slash"></i><span data-text></span>' +
                '<button type="button" class="btn btn-sm btn-primary" data-mic-restart>Restart microphone</button>';
            micBar.querySelector('[data-mic-restart]').addEventListener('click', restartMic);
            document.body.appendChild(micBar);
        }
        micBar.querySelector('[data-text]').textContent = message;
        micBar.querySelector('[data-mic-restart]').disabled = false;
        micBar.classList.remove('hidden');
    }

    function hideMicBar() {
        if (micBar) micBar.classList.add('hidden');
    }

    async function restartMic() {
        micBar.querySelector('[data-mic-restart]').disabled = true;
        await ensureMic();
    }

    Pitch.onStopped(() => {
        if (state.mic === 'on') showMicBar(MIC_STOPPED);
    });

    function onFrame(f) {
        if (state.collect) state.collect(f);
        if ($('trainer').classList.contains('hidden')) return;
        const run = state.run;
        const listening = f.time >= state.ignoreUntil;
        const target = run && run.currentTarget ? run.currentTarget() : null;
        let inTune = false;
        if (f.midi !== null && target !== null) {
            inTune = Math.abs(Core.foldedOffset(f.midi, target)) <= 0.5;
        }
        // Free sing: a note between two scale notes is never shown as in tune.
        if (run && run.onScaleNote && !run.onScaleNote()) inTune = false;
        showPitch(f.midi, target, inTune);
        if (run && run.onFrame && listening) run.onFrame(f);
    }

    // ------------------------------------------------------------------ Stages

    function wait(ms) {
        return new Promise(r => setTimeout(r, ms));
    }

    // Play the prompt (one note, or a few in turn) and ignore the mic until it has died away.
    async function playPrompt(midis) {
        const list = [].concat(midis);
        const seconds = 1.2;
        state.ignoreUntil = Infinity;
        if (list.length === 1) {
            await Audio.play(list[0], seconds);
            await wait(seconds * 1000);
        } else {
            await Audio.playSequence(list, noteGap());
            await wait(300);
        }
        state.ignoreUntil = performance.now() + PROMPT_IGNORE_MS;
    }

    // "Hear doh again", "Hear top doh again", "Hear doh and top doh again" ...:
    // the replay button and the try-again message name the step's starting notes.
    function replayLabel(stage) {
        const notes = scaleNotes();
        const labels = scaleLabels();
        const first = stage === 'jump' || stage === 'free' ? [notes[0]] : promptNotes(stage, stagePattern(stage).rungs.map(i => notes[i]));
        const names = first.map(m => {
            const i = notes.indexOf(m);
            return i === 7 ? 'top doh' : labels[i];
        });
        return 'Hear ' + names.join(' and ') + ' again';
    }

    function setReplayLabel(stage) {
        $('stage-replay').innerHTML = '<i class="fas fa-volume-high mr-2"></i>' + replayLabel(stage);
    }

    // What a sung step plays first: doh (top doh going down the scale), or
    // doh then doh' for Doh and back going down, where ti is found from doh'.
    function promptNotes(stage, targets) {
        const notes = scaleNotes();
        if (stage === 'doh_down' && !state.voice.five_note_mode) return [notes[0], notes[7]];
        return [targets[0]];
    }

    function startRun(run) {
        state.run = run;
        $('trainer').classList.add('running');
        renderStages();
        // Phones: the ladder pins to the top while a step runs; bring the step's
        // words and buttons up beneath it.
        if (window.matchMedia('(max-width: 767px)').matches) {
            $('tuning-text').scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
    }

    function stopRun() {
        if (state.run && state.run.cleanup) state.run.cleanup();
        state.run = null;
        $('trainer').classList.remove('running');
        state.ignoreUntil = 0;
        Audio.stop();
        setTuning(null);
        renderStages();
    }

    async function startStage() {
        const stage = state.selected;
        clearLadderMarks();
        $('stage-result').classList.add('hidden');
        if (stage === 'listen') return runListen();
        if (stage === 'free') return runFree();
        if (state.mic !== 'unavailable') {
            // If the mic has stopped and won't restart, the bar says so: don't start a step that can't hear.
            if (!(await ensureMic()) && state.mic === 'on') return;
        }
        if (stage === 'jump') return runJump();
        return runScale(stage);
    }

    // The notes of a sung step, as rungs (scale degrees), and which of them count.
    function stagePattern(stage) {
        const count = scaleNotes().length;
        if (stage === 'up' || stage === 'down') {
            const rungs = [...Array(count).keys()];
            if (stage === 'down') rungs.reverse();
            return { rungs, scored: rungs.map(() => true) };
        }
        const p = Core.anchorPattern(stage, state.voice.five_note_mode);
        return { rungs: p.degrees, scored: p.scored };
    }

    // "Listen first": play the scale or Doh and back pattern while its rungs light up.
    async function listenFirst() {
        if (state.run) return;
        if (state.mic === 'on') ensureMic();   // check the mic while the pattern plays
        const stage = state.selected;
        const notes = scaleNotes();
        const { rungs } = stagePattern(stage);
        clearLadderMarks();
        $('stage-result').classList.add('hidden');
        startRun({});
        showButtons([]);
        setTuning({ dir: 0, text: 'Listen...' });
        let lit = null;
        await Audio.playSequence(rungs.map(r => notes[r]), noteGap(), (i) => {
            if (lit !== null) markRung(lit, 'playing', false);
            lit = rungs[i];
            markRung(lit, 'playing', true);
        });
        if (lit !== null) markRung(lit, 'playing', false);
        if (state.run) stopRun();
        showButtons(startButtons(stage));
    }

    async function runListen() {
        startRun({});
        showButtons([]);
        const notes = scaleNotes();
        const sequence = notes.concat(notes.slice(0, -1).reverse());
        const rungIndex = sequence.map((m) => notes.indexOf(m));
        let lit = null;
        await Audio.playSequence(sequence, noteGap(), (i) => {
            if (lit !== null) markRung(lit, 'playing', false);
            lit = rungIndex[i];
            markRung(lit, 'playing', true);
        });
        if (lit !== null) markRung(lit, 'playing', false);
        stopRun();
        await recordAttempt('listen', 1, 1);
        showResult('alert-success', '<i class="fas fa-check-circle"></i><span><strong>Well done!</strong> Listen again as often as you like, or go on to sing it yourself.</span>');
        state.nextStage = 'up';
        showButtons(['stage-start', 'stage-next']);
        $('stage-start').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Play again';
    }

    // Sing a run of notes: the scale up or down, or a Doh and back pattern.
    // Only the scored notes count (in Doh and back, not the dohs between).
    async function runScale(stage) {
        const notes = scaleNotes();
        const labels = scaleLabels();
        const { rungs: order, scored } = stagePattern(stage);
        const targets = order.map(i => notes[i]);
        const max = scored.filter(Boolean).length;
        // Doh and back: a longer hold, set by the playing speed, and skipping a
        // forgotten doh needs the next note held for a whole second.
        const hold = ANCHOR_STAGES.includes(stage)
            ? { holdMs: ANCHOR_HOLD_MS[state.voice.playback_speed] || ANCHOR_HOLD_MS.steady, skipHoldMs: SKIP_HOLD_MS }
            : {};
        const matcher = new Core.SequenceMatcher(targets, hold);
        const useMic = state.mic === 'on';
        let lastProgress = performance.now();
        let timer = null;

        const markResults = () => {
            matcher.results.forEach((r, k) => { if (r && scored[k]) markRung(order[k], r === 'hit' ? 'hit' : 'missed'); });
            // A doh that isn't scored lights up softly once sung, until the next note is sung.
            order.forEach(rung => markRung(rung, 'sung', false));
            const last = matcher.index - 1;
            if (last >= 0 && !scored[last] && matcher.results[last] === 'hit') markRung(order[last], 'sung', true);
        };

        const finish = async () => {
            if (!state.run) return;
            matcher.finish();
            const score = matcher.results.filter((r, k) => r === 'hit' && scored[k]).length;
            order.forEach(rung => markRung(rung, 'target', false));
            markResults();
            stopRun();
            await recordAttempt(stage, score, max);
            reportScore(score, max, stage);
        };

        // The note to sing next is lit, but only once the singer has let go of
        // the one just sung: the page waits for them, it doesn't keep a beat.
        const highlightTarget = () => {
            order.forEach(rung => markRung(rung, 'target', false));
            if (!matcher.done && !matcher.awaitingRelease) markRung(order[matcher.index], 'target', true);
        };
        const nextName = () => labels[order[matcher.index]];
        let wasAwaiting = false;

        startRun({
            // While still on the note just sung, draw the pitch against that note.
            currentTarget: () => (matcher.done ? null : targets[matcher.awaitingRelease ? matcher.index - 1 : matcher.index]),
            onFrame: useMic ? (f) => {
                const { event, offset } = matcher.update(f.midi, f.time);
                if (event) {
                    lastProgress = f.time;
                    markResults();
                    if (matcher.done) { highlightTarget(); finish(); return; }
                }
                const awaiting = matcher.awaitingRelease;
                if (event || awaiting !== wasAwaiting) {
                    if (!awaiting) lastProgress = f.time;
                    highlightTarget();
                }
                wasAwaiting = awaiting;
                // No tuning hints about the next note until the last one is let go.
                if (awaiting) setTuning({ dir: 0, text: 'Yes! ' + labels[order[matcher.index - 1]] });
                else if (offset === null) setTuning({ dir: 0, text: 'Now sing ' + nextName() + '!' });
                else setTuning(Core.tuningHint(offset));
            } : null,
            cleanup: () => clearInterval(timer),
        });

        const start = promptNotes(stage, targets);
        setReplayLabel(stage);
        showButtons(useMic ? ['stage-replay', 'stage-stop'] : []);
        setTuning({ dir: 0, text: 'Listen...' });
        highlightTarget();
        await playPrompt(start);
        if (!state.run) return;
        lastProgress = performance.now();

        if (useMic) {
            setTuning({ dir: 0, text: 'Now sing ' + labels[order[0]] + '!' });
            timer = setInterval(() => {
                if (performance.now() - lastProgress > SING_TIMEOUT_MS) finish();
            }, 500);
            $('stage-replay').onclick = () => { ensureMic(); playPrompt(start); };
            $('stage-stop').onclick = finish;
        } else {
            // No mic: sing, then compare with the piano and mark yourself.
            setTuning({ dir: 0, text: 'Now sing ' + (ANCHOR_STAGES.includes(stage) ? 'the pattern' : 'the scale') + ', then press "I\'ve finished".' });
            showButtons(['stage-stop']);
            $('stage-stop').onclick = async () => {
                showButtons([]);
                setTuning({ dir: 0, text: 'Listen - did yours sound the same?' });
                await Audio.playSequence(targets, noteGap(), (i) => {
                    order.forEach(r => markRung(r, 'playing', false));
                    markRung(order[i], 'playing', true);
                });
                order.forEach(r => markRung(r, 'playing', false));
                selfMark(stage, max);
            };
        }
    }

    function selfMark(stage, max, onDone) {
        setTuning({ dir: 0, text: 'Did you sing it in tune?' });
        showButtons(['self-yes', 'self-no']);
        const done = async (score) => {
            showButtons([]);
            if (onDone) return onDone(score);
            stopRun();
            await recordAttempt(stage, score, max);
            reportScore(score, max, stage);
        };
        $('self-yes').onclick = () => done(max);
        $('self-no').onclick = () => done(0);
    }

    function reportScore(score, max, stage) {
        const passed = score >= max * 0.75;
        const stages = activeStages();
        const next = stages[stages.indexOf(stage) + 1];
        if (passed) {
            showResult('alert-success', '<i class="fas fa-star"></i><span><strong>' + score + ' out of ' + max + ' - brilliant!</strong>' +
                (next ? ' You can go on to the next step.' : ' Now try Intervals - you can sing up the scale to find each note.') + '</span>');
        } else if (stagePassed(stage)) {
            // A lower score later doesn't undo a pass: say so, with the best score.
            const s = state.skills[STAGE_SKILL[stage]];
            showResult('alert-info', '<i class="fas fa-music"></i><span><strong>' + score + ' out of ' + max + ' this time.</strong> Your best is ' +
                s.best + ' out of ' + s.max + ', so this step is still passed. Have another go if you like.</span>');
        } else {
            showResult('alert-info', '<i class="fas fa-music"></i><span><strong>' + score + ' out of ' + max + '.</strong> Good try! Press "' +
                replayLabel(stage) + '" whenever you lose the note. Have another go.</span>');
        }
        const open = cfg.openAll || passed || stagePassed(stage);
        state.nextStage = open ? next : null;
        $('stage-start').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Try again';
        showButtons(startButtons(stage).concat(open && next ? ['stage-next'] : []));
        setTuning(null);
    }

    async function runJump() {
        const notes = scaleNotes();
        const labels = scaleLabels();
        // Not the top doh: singing the bottom doh would count for it.
        const pool = notes.map((_, i) => i).filter(i => i > 0 && i < 7);
        const useMic = state.mic === 'on';
        let score = 0;
        let previous = null;

        startRun({ currentTarget: () => null });
        for (let q = 0; q < JUMP_QUESTIONS && state.run; q++) {
            let degree;
            do { degree = pool[Math.floor(Math.random() * pool.length)]; } while (degree === previous && pool.length > 1);
            previous = degree;
            const target = notes[degree];
            const name = labels[degree];

            clearLadderMarks();
            markRung(0, 'playing', true);
            markRung(degree, 'target', true);
            $('stage-title').textContent = 'Jump to a note (' + (q + 1) + ' of ' + JUMP_QUESTIONS + ')';
            setTuning({ dir: 0, text: 'Listen to doh...' });
            showButtons([]);
            await playPrompt(notes[0]);
            markRung(0, 'playing', false);
            if (!state.run) return;
            setTuning({ dir: 0, text: 'Now sing ' + name + '!' });

            const correct = useMic ? await listenForNote(target, notes[0]) : await selfCheckNote(target);
            if (!state.run) return;
            markRung(degree, 'target', false);
            markRung(degree, correct ? 'hit' : 'missed');
            if (correct) {
                score++;
                setTuning({ dir: 0, text: 'Yes! That was ' + name + '.' });
                await wait(1200);
            } else {
                setTuning({ dir: 0, text: 'This is ' + name + ' - listen.' });
                await Audio.playSequence(notes.slice(0, degree + 1), noteGap());
                await wait(800);
            }
        }
        if (!state.run) return;
        $('stage-title').textContent = 'Jump to a note';
        stopRun();
        await recordAttempt('jump', score, JUMP_QUESTIONS);
        reportScore(score, JUMP_QUESTIONS, 'jump');
    }

    // Free sing: play doh, then show which note is being sung until Stop.
    // Nothing is scored or saved; it needs the mic.
    const FREE_HISTORY = 16;          // notes kept in "Notes you've sung"
    const FREE_QUIET_MS = 600;        // silence this long: "Sing any note"

    async function runFree() {
        if (state.mic !== 'unavailable') await ensureMic();
        if (state.mic !== 'on') {
            showResult('alert-warning', '<i class="fas fa-microphone-slash"></i><span>Free sing needs the microphone, so the app can hear which note you sing. ' +
                'The other steps work without it.</span>');
            return;
        }
        const notes = scaleNotes();
        const tonic = state.voice.tonic_midi;
        const five = state.voice.five_note_mode;
        const tracker = new Core.FreeSingTracker();
        const sung = [];
        let drawMidi = null;
        let onScaleNote = false;
        let litRung = null;
        let lastVoice = performance.now();

        const showHistory = () => {
            $('free-history-notes').textContent = sung.length ? sung.join(' ') : '-';
            $('free-history').classList.remove('hidden');
        };
        const light = (rung, held) => {
            if (litRung !== null) { markRung(litRung, 'playing', false); markRung(litRung, 'hit', false); }
            litRung = rung;
            if (rung !== null) markRung(rung, held ? 'hit' : 'playing', true);
        };

        const finish = () => {
            if (!state.run) return;
            light(null);
            stopRun();
            showButtons(startButtons('free'));
            $('stage-start').innerHTML = '<i class="fas fa-rotate-right mr-2"></i>Sing again';
        };

        startRun({
            currentTarget: () => drawMidi,
            onScaleNote: () => onScaleNote,
            onFrame: (f) => {
                const place = f.midi === null ? null : Core.placeSungNote(f.midi, tonic, five);
                const counted = tracker.update(place, f.time);
                if (counted) {
                    sung.push(counted.name);
                    if (sung.length > FREE_HISTORY) sung.shift();
                    showHistory();
                }
                if (!place) {
                    drawMidi = null;
                    if (f.time - lastVoice > FREE_QUIET_MS) {
                        light(null);
                        setTuning({ dir: 0, text: 'Sing any note!' });
                    }
                    return;
                }
                lastVoice = f.time;
                drawMidi = place.drawMidi;
                onScaleNote = place.name !== null;
                if (!place.name) {
                    light(null);
                    setTuning({ dir: 0, text: 'Between ' + place.between[0] + ' and ' + place.between[1] });
                    return;
                }
                light(place.rung, tracker.holding);
                const where = place.rung === null ? ' (above the ladder)' : '';
                const cents = place.offset * 100;
                if (Math.abs(cents) <= 50) setTuning({ dir: 0, text: 'In tune: ' + place.name + where });
                else setTuning({ dir: cents < 0 ? 1 : -1, text: place.name + where + ' - a little ' + (cents < 0 ? 'higher' : 'lower') });
            },
            cleanup: () => {
                light(null);
                $('stage-stop').innerHTML = '<i class="fas fa-stop mr-2"></i>I\'ve finished';
            },
        });

        setReplayLabel('free');
        $('stage-stop').innerHTML = '<i class="fas fa-stop mr-2"></i>Stop';
        showButtons(['stage-replay', 'stage-stop']);
        showHistory();
        setTuning({ dir: 0, text: 'Listen to doh...' });
        markRung(0, 'playing', true);
        await playPrompt(notes[0]);
        markRung(0, 'playing', false);
        if (!state.run) return;
        lastVoice = performance.now();
        setTuning({ dir: 0, text: 'Sing any note!' });
        $('stage-replay').onclick = async () => {
            ensureMic();
            markRung(0, 'playing', true);
            await playPrompt(notes[0]);
            markRung(0, 'playing', false);
        };
        $('stage-stop').onclick = finish;
    }

    // Wait until the student holds the target note (true) or time runs out (false).
    function listenForNote(target, tonic) {
        return new Promise((resolve) => {
            const matcher = new Core.SequenceMatcher([target], { holdMs: 500 });
            const started = performance.now();
            const run = state.run;
            run.currentTarget = () => target;
            run.onFrame = (f) => {
                const { event, offset } = matcher.update(f.midi, f.time);
                if (event) return finish(true);
                if (f.midi !== null && Math.abs(offset) <= 2.5) setTuning(Core.tuningHint(offset));
                if (f.time - started > JUMP_TIMEOUT_MS) finish(false);
            };
            const timer = setInterval(() => { if (performance.now() - started > JUMP_TIMEOUT_MS + 1000) finish(false); }, 500);
            setReplayLabel('jump');
            showButtons(['stage-replay', 'stage-stop']);
            $('stage-replay').onclick = () => { ensureMic(); playPrompt(tonic); };
            $('stage-stop').onclick = () => finish(false);
            $('stage-stop').innerHTML = '<i class="fas fa-forward mr-2"></i>Skip';
            function finish(ok) {
                clearInterval(timer);
                run.onFrame = null;
                run.currentTarget = () => null;
                $('stage-stop').innerHTML = '<i class="fas fa-stop mr-2"></i>I\'ve finished';
                showButtons([]);
                resolve(ok);
            }
            run.cleanup = () => finish(false);
        });
    }

    // No mic: sing it, hear the right note, then say whether it matched.
    function selfCheckNote(target) {
        return new Promise((resolve) => {
            showButtons(['stage-check']);
            $('stage-check').onclick = async () => {
                showButtons([]);
                await Audio.play(target, 1.2);
                await wait(1200);
                selfMark('jump', 1, (s) => resolve(s > 0));
                setTuning({ dir: 0, text: 'Was your note the same?' });
            };
            state.run.cleanup = () => resolve(false);
        });
    }

    // ------------------------------------------------------------------ Events

    document.querySelectorAll('.voice-card').forEach(c => c.addEventListener('click', () => chooseVoice(c.dataset.voice)));
    $('key-lower').addEventListener('click', () => moveKey(-1));
    $('key-higher').addEventListener('click', () => moveKey(1));
    $('key-play').addEventListener('click', playKeyPreview);
    $('five-note-mode').addEventListener('change', (e) => { state.draftVoice.five_note_mode = e.target.checked; renderKeyPicker(); });
    $('key-save').addEventListener('click', saveVoice);
    $('key-find').addEventListener('click', findKeyWithMic);
    $('voice-change').addEventListener('click', showSetup);
    $('start-again').addEventListener('click', () => {
        if (state.run) return;
        $('start-again-voice').checked = false;
        $('start-again-error').classList.add('hidden');
        $('start-again-dialog').showModal();
    });
    $('start-again-confirm').addEventListener('click', async () => {
        const btn = $('start-again-confirm');
        const includeVoice = $('start-again-voice').checked;
        btn.disabled = true;
        try {
            await api('progress/reset/', 'POST', { scope: 'scale', include_voice: includeVoice });
            $('start-again-dialog').close();
            stopRun();
            state.skills = {};
            if (includeVoice) {
                state.voice = Object.assign({}, cfg.voice, {
                    saved: false, voice_type: null, tonic_midi: cfg.defaultTonics.child, five_note_mode: false,
                    playback_speed: state.voice.playback_speed,
                });
                showSetup();
            } else {
                showTrainer();
                selectStage('listen', false);
            }
        } catch (e) {
            console.error(e);
            $('start-again-error').classList.remove('hidden');
        } finally {
            btn.disabled = false;
        }
    });
    document.querySelectorAll('#speed-buttons .btn').forEach(b => b.addEventListener('click', () => setSpeed(b.dataset.speed)));
    $('mic-on').addEventListener('click', ensureMic);
    $('mic-retry').addEventListener('click', () => { state.mic = 'off'; ensureMic(); });
    document.querySelectorAll('.stage-btn').forEach(b => b.addEventListener('click', () => {
        $('stage-start').innerHTML = '<i class="fas fa-play mr-2"></i>Start';
        selectStage(b.dataset.stage);
    }));
    $('stage-start').addEventListener('click', startStage);
    $('stage-listen-first').addEventListener('click', listenFirst);
    $('stage-next').addEventListener('click', () => {
        if (!state.nextStage) return;
        $('stage-start').innerHTML = '<i class="fas fa-play mr-2"></i>Start';
        selectStage(state.nextStage);
    });
    const learner = $('learner-select');
    if (learner) learner.addEventListener('change', () => {
        const url = new URL(window.location.href);
        if (learner.value) url.searchParams.set('child', learner.value);
        else url.searchParams.delete('child');
        window.location.href = url.toString();
    });

    // ------------------------------------------------------------------ Start

    if (state.voice.saved) showTrainer();
    else showSetup();
})();
