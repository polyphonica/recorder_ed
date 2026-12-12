/*
 * Aural training: shared piano sound (Tone.js must be loaded first).
 * Exposes window.AuralAudio.
 *
 * The piano is the Salamander samples, served from our own static files
 * (static/audio/salamander/). Until they have loaded a plain synth stands in,
 * and the piano takes over as soon as it is ready.
 *
 * Playback never locks up: if the browser's sound won't start (it can stop
 * after the computer sleeps, headphones change or another app takes the
 * audio), a "Sound stopped" bar appears. Tapping it restarts the sound and
 * whatever was waiting to play carries on.
 */
(function () {
    'use strict';

    // static/js/aural/audio-engine.js -> static/audio/salamander/
    const SAMPLES_URL = (function () {
        const src = document.currentScript && document.currentScript.src;
        return src ? new URL('../../audio/salamander/', src).href : '/static/audio/salamander/';
    })();
    const SAMPLES = {
        A1: 'A1.mp3', A2: 'A2.mp3', A3: 'A3.mp3', A4: 'A4.mp3', A5: 'A5.mp3',
        C2: 'C2.mp3', C3: 'C3.mp3', C4: 'C4.mp3', C5: 'C5.mp3', C6: 'C6.mp3',
        'D#2': 'Ds2.mp3', 'D#3': 'Ds3.mp3', 'D#4': 'Ds4.mp3', 'D#5': 'Ds5.mp3',
        'F#2': 'Fs2.mp3', 'F#3': 'Fs3.mp3', 'F#4': 'Fs4.mp3', 'F#5': 'Fs5.mp3',
    };
    const PIANO_WAIT_MS = 8000;  // the first note waits this long for the piano
    const WAKE_WAIT_MS = 2000;   // how long the browser gets to start its sound

    let piano = null;
    let pianoLoaded = false;
    let backup = null;
    let click = null;            // metronome click (Melodies count-in)
    let drum = null;             // Rhythm: the rhythms, and the learner's taps
    let timedTimers = [];        // playTimed: notes and clicks not yet started
    let pianoWait = null;        // settles once: piano loaded, failed or timed out
    let restartWaiters = [];     // plays waiting for the "Sound stopped" bar
    let bar = null;

    const wait = (ms) => new Promise(r => setTimeout(r, ms));

    // Create the piano and the stand-in synth on Tone's current context.
    function build() {
        pianoLoaded = false;
        backup = new Tone.PolySynth(Tone.Synth).toDestination();
        click = new Tone.Synth({
            oscillator: { type: 'square' },
            envelope: { attack: 0.001, decay: 0.04, sustain: 0, release: 0.01 },
            volume: -14,
        }).toDestination();
        drum = new Tone.MembraneSynth({
            pitchDecay: 0.008, octaves: 2,
            envelope: { attack: 0.001, decay: 0.18, sustain: 0, release: 0.05 },
            volume: -4,
        }).toDestination();
        backup.set({
            oscillator: { type: 'triangle8' },
            envelope: { attack: 0.005, decay: 0.3, sustain: 0.1, release: 1.2 },
        });
        const loaded = new Promise((resolve) => {
            try {
                const p = new Tone.Sampler({
                    urls: SAMPLES,
                    release: 1,
                    baseUrl: SAMPLES_URL,
                    onload: () => { if (piano === p) pianoLoaded = true; resolve(); },
                    onerror: (e) => { console.error('Piano samples failed to load', e); resolve(); },
                }).toDestination();
                piano = p;
            } catch (e) {
                console.error(e);
                resolve();
            }
        });
        pianoWait = Promise.race([loaded, wait(PIANO_WAIT_MS)]);
    }

    function current() {
        return pianoLoaded ? piano : backup;
    }

    // Is the browser's sound running, with its clock moving?
    async function soundRunning() {
        const raw = Tone.getContext().rawContext;
        if (raw.state !== 'running') return false;
        const t = raw.currentTime;
        await wait(150);
        return raw.currentTime > t;
    }

    // Ask the browser to start its sound, without waiting for ever.
    async function wake() {
        if (Tone.getContext().rawContext.state !== 'running') {
            await Promise.race([Tone.start().catch(() => {}), wait(WAKE_WAIT_MS)]);
        }
        return soundRunning();
    }

    // ------------------------------------------------------------------ "Sound stopped" bar

    function showBar(message) {
        if (!bar) {
            bar = document.createElement('div');
            bar.setAttribute('role', 'alert');
            bar.className = 'alert alert-warning shadow-lg fixed bottom-4 z-50';
            bar.style.left = '50%';
            bar.style.transform = 'translateX(-50%)';
            bar.style.width = 'max-content';
            bar.style.maxWidth = 'calc(100vw - 2rem)';
            bar.innerHTML = '<i class="fas fa-volume-xmark"></i><span data-text></span>' +
                '<button type="button" class="btn btn-sm btn-primary" data-restart>Restart sound</button>';
            bar.querySelector('[data-restart]').addEventListener('click', restart);
            document.body.appendChild(bar);
        }
        bar.querySelector('[data-text]').textContent = message;
        bar.querySelector('[data-restart]').disabled = false;
        bar.classList.remove('hidden');
    }

    function hideBar() {
        if (bar) bar.classList.add('hidden');
    }

    // Called from the bar's button, so the browser lets the sound start.
    async function restart() {
        const btn = bar.querySelector('[data-restart]');
        btn.disabled = true;
        let ok = await wake();
        if (!ok) {
            // The old sound context is stuck: start a fresh one.
            const old = Tone.getContext();
            try {
                Tone.setContext(new Tone.Context());
                build();
                old.dispose();
            } catch (e) {
                console.error(e);
            }
            ok = await wake();
        }
        if (!ok) {
            showBar("The sound still won't start. Please reload the page.");
            return;
        }
        hideBar();
        const waiting = restartWaiters;
        restartWaiters = [];
        waiting.forEach(resolve => resolve());
    }

    // ------------------------------------------------------------------ Playing

    // The instrument to play on, once the sound is running.
    async function ready() {
        while (!(await wake())) {
            showBar('The sound has stopped.');
            await new Promise(resolve => restartWaiters.push(resolve));
        }
        await pianoWait;
        return current();
    }

    function name(midi) {
        return window.AuralCore.midiToNoteName(midi);
    }

    // Play one note or a chord (array of MIDI numbers) now or at `when` seconds from now.
    async function play(midis, duration = '2n', when = 0) {
        const s = await ready();
        try {
            const notes = Array.isArray(midis) ? midis.map(name) : name(midis);
            s.triggerAttackRelease(notes, duration, Tone.now() + when);
        } catch (e) {
            console.error(e);
        }
    }

    // Play notes one after another. onNote(index) is called as each one sounds.
    // Returns a promise that resolves when the last note has finished.
    async function playSequence(midis, gapSeconds = 0.6, onNote = null) {
        const s = await ready();
        const timers = [];
        try {
            s.releaseAll();
            const start = Tone.now() + 0.05;
            midis.forEach((m, i) => {
                s.triggerAttackRelease(name(m), gapSeconds * 0.95, start + i * gapSeconds);
            });
        } catch (e) {
            console.error(e);
        }
        if (onNote) {
            midis.forEach((m, i) => {
                timers.push(setTimeout(() => onNote(i), (0.05 + i * gapSeconds) * 1000));
            });
        }
        await wait((0.05 + midis.length * gapSeconds) * 1000);
        return timers;
    }

    // Play chords (arrays of MIDI numbers) one after another, the last one held a little longer.
    // onChord(index) is called as each sounds. Resolves when the last chord has finished.
    async function playChords(chords, gapSeconds = 1.2, onChord = null) {
        const s = await ready();
        try {
            s.releaseAll();
            const start = Tone.now() + 0.05;
            chords.forEach((midis, i) => {
                const last = i === chords.length - 1;
                s.triggerAttackRelease(midis.map(name), gapSeconds * (last ? 1.6 : 0.95), start + i * gapSeconds);
            });
        } catch (e) {
            console.error(e);
        }
        if (onChord) chords.forEach((c, i) => setTimeout(() => onChord(i), (0.05 + i * gapSeconds) * 1000));
        await wait((0.05 + (chords.length + 0.6) * gapSeconds) * 1000);
    }

    /*
     * Play notes and metronome clicks at set times (seconds from the start):
     *   notes  [{midi, start, dur, vel, drum}]   vel 0-1 (default 1); drum: the
 *          drum sound instead of the piano (midi ignored)
     *   clicks [{time, accent}]   accent: the first beat of the bar
     * onNote(i) and onClick(i) are called as each sounds. Each sound is
     * scheduled just before it is due, so stop() silences the rest at once.
     * Resolves when everything has finished (or straight after stop()).
     */
    async function playTimed({ notes = [], clicks = [], onNote = null, onClick = null } = {}) {
        const s = await ready();
        clearTimed();
        try { s.releaseAll(); } catch (e) { /* nothing playing */ }
        const LOOKAHEAD = 0.12;
        const t0 = Tone.now() + 0.15;
        const startedAt = performance.now();
        const at = (sec, fn) => {
            const ms = Math.max(0, (sec - LOOKAHEAD) * 1000 + 150);
            timedTimers.push(setTimeout(fn, ms));
        };
        const cue = (sec, fn) => {
            if (!fn) return;
            timedTimers.push(setTimeout(fn, sec * 1000 + 150));
        };
        clicks.forEach((c, i) => {
            at(c.time, () => {
                try { click.triggerAttackRelease(c.accent ? 'C7' : 'G6', 0.03, t0 + c.time); } catch (e) { console.error(e); }
            });
            cue(c.time, onClick && (() => onClick(i)));
        });
        notes.forEach((n, i) => {
            at(n.start, () => {
                try {
                    if (n.drum) drum.triggerAttackRelease('G4', 0.1, t0 + n.start, n.vel === undefined ? 1 : n.vel);
                    else current().triggerAttackRelease(name(n.midi), Math.max(0.1, n.dur * 0.92), t0 + n.start, n.vel === undefined ? 1 : n.vel);
                } catch (e) { console.error(e); }
            });
            cue(n.start, onNote && (() => onNote(i)));
        });
        const end = Math.max(0, ...notes.map(n => n.start + n.dur), ...clicks.map(c => c.time + 0.1));
        const run = timedRun = {};
        await new Promise(resolve => {
            run.resolve = resolve;
            timedTimers.push(setTimeout(resolve, end * 1000 + 150));
        });
        if (timedRun === run) timedRun = null;
        return performance.now() - startedAt;
    }
    let timedRun = null;

    function clearTimed() {
        timedTimers.forEach(t => clearTimeout(t));
        timedTimers = [];
        if (timedRun && timedRun.resolve) timedRun.resolve();
        timedRun = null;
    }

    function stop() {
        clearTimed();
        [piano, backup].forEach(s => { try { if (s) s.releaseAll(); } catch (e) { /* not loaded yet */ } });
    }

    build();
    // A short knock straight away (Rhythm: the learner's own taps).
    function tapSound() {
        if (!drum || Tone.getContext().state !== 'running') return;
        try { drum.triggerAttackRelease('D4', 0.08, Tone.now(), 0.6); } catch (e) { /* ignore */ }
    }

    window.AuralAudio = { ready, play, playSequence, playChords, playTimed, stop, tapSound };
})();
