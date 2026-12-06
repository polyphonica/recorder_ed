/*
 * Aural training: shared piano sound (Tone.js must be loaded first).
 * Uses Salamander piano samples, falling back to a synth if they don't load.
 * Exposes window.AuralAudio.
 */
(function () {
    'use strict';

    let synth = null;
    let readyPromise = null;

    function useFallbackSynth() {
        synth = new Tone.PolySynth(Tone.Synth).toDestination();
        synth.set({
            oscillator: { type: 'triangle8' },
            envelope: { attack: 0.005, decay: 0.3, sustain: 0.1, release: 1.2 },
        });
    }

    function init() {
        if (readyPromise) return readyPromise;
        readyPromise = new Promise((resolve) => {
            let settled = false;
            const done = () => { if (!settled) { settled = true; resolve(); } };
            try {
                synth = new Tone.Sampler({
                    urls: {
                        A1: 'A1.mp3', A2: 'A2.mp3', A3: 'A3.mp3', A4: 'A4.mp3', A5: 'A5.mp3',
                        C2: 'C2.mp3', C3: 'C3.mp3', C4: 'C4.mp3', C5: 'C5.mp3', C6: 'C6.mp3',
                        'D#2': 'Ds2.mp3', 'D#3': 'Ds3.mp3', 'D#4': 'Ds4.mp3', 'D#5': 'Ds5.mp3',
                        'F#2': 'Fs2.mp3', 'F#3': 'Fs3.mp3', 'F#4': 'Fs4.mp3', 'F#5': 'Fs5.mp3',
                    },
                    release: 1,
                    baseUrl: 'https://tonejs.github.io/audio/salamander/',
                    onload: done,
                    onerror: () => { useFallbackSynth(); done(); },
                }).toDestination();
                setTimeout(() => {
                    if (!settled && !synth.loaded) { useFallbackSynth(); done(); }
                }, 8000);
            } catch (e) {
                useFallbackSynth();
                done();
            }
        });
        return readyPromise;
    }

    async function ready() {
        await Tone.start();
        await init();
        return synth;
    }

    function name(midi) {
        return window.AuralCore.midiToNoteName(midi);
    }

    // Play one note or a chord (array of MIDI numbers) now or at `when` seconds from now.
    async function play(midis, duration = '2n', when = 0) {
        const s = await ready();
        const notes = Array.isArray(midis) ? midis.map(name) : name(midis);
        s.triggerAttackRelease(notes, duration, Tone.now() + when);
    }

    // Play notes one after another. onNote(index) is called as each one sounds.
    // Returns a promise that resolves when the last note has finished.
    async function playSequence(midis, gapSeconds = 0.6, onNote = null) {
        const s = await ready();
        s.releaseAll();
        const start = Tone.now() + 0.05;
        midis.forEach((m, i) => {
            s.triggerAttackRelease(name(m), gapSeconds * 0.95, start + i * gapSeconds);
        });
        const timers = [];
        if (onNote) {
            midis.forEach((m, i) => {
                timers.push(setTimeout(() => onNote(i), (0.05 + i * gapSeconds) * 1000));
            });
        }
        await new Promise(r => setTimeout(r, (0.05 + midis.length * gapSeconds) * 1000));
        return timers;
    }

    // Play chords (arrays of MIDI numbers) one after another, the last one held a little longer.
    // onChord(index) is called as each sounds. Resolves when the last chord has finished.
    async function playChords(chords, gapSeconds = 1.2, onChord = null) {
        const s = await ready();
        s.releaseAll();
        const start = Tone.now() + 0.05;
        chords.forEach((midis, i) => {
            const last = i === chords.length - 1;
            s.triggerAttackRelease(midis.map(name), gapSeconds * (last ? 1.6 : 0.95), start + i * gapSeconds);
            if (onChord) setTimeout(() => onChord(i), (0.05 + i * gapSeconds) * 1000);
        });
        await new Promise(r => setTimeout(r, (0.05 + (chords.length + 0.6) * gapSeconds) * 1000));
    }

    function stop() {
        if (synth) synth.releaseAll();
    }

    init();
    window.AuralAudio = { ready, play, playSequence, playChords, stop };
})();
