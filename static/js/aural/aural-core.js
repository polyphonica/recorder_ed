/*
 * Aural training: pure music logic shared by the scale and interval trainers.
 * No DOM or audio here, so it can be tested in Node.
 * Exposes window.AuralCore in the browser, module.exports in Node.
 */
(function (root) {
    'use strict';

    const SOLFEGE = ['doh', 're', 'mi', 'fa', 'soh', 'la', 'ti', "doh'"];
    const MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11, 12];   // semitones above doh
    const NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
    const SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];

    // Where each interval sits in the major scale, for "sing up the scale" hints.
    // [from degree, to degree] as indexes into SOLFEGE.
    const INTERVAL_DEGREES = {
        P8: [0, 7], P5: [0, 4], P4: [0, 3], M3: [0, 2], M6: [0, 5], M2: [0, 1], M7: [0, 6],
        m3: [2, 4], m2: [6, 7], m6: [2, 7], m7: [4, 10],
    };

    // Degree index -> semitones above doh. Degrees above 7 continue into the next octave.
    function degreeSemitones(degree) {
        const octave = Math.floor(degree / 7);
        return MAJOR_STEPS[degree % 7] + 12 * octave;
    }

    function degreeName(degree) {
        if (degree <= 7) return SOLFEGE[degree];
        return SOLFEGE[degree % 7] + "'";
    }

    // The MIDI notes of the scale from doh. fiveNote: doh to soh only.
    function scaleMidis(tonicMidi, fiveNote) {
        const steps = fiveNote ? MAJOR_STEPS.slice(0, 5) : MAJOR_STEPS;
        return steps.map(s => tonicMidi + s);
    }

    function scaleLabels(fiveNote) {
        return fiveNote ? SOLFEGE.slice(0, 5) : SOLFEGE.slice();
    }

    // Name of the major key with this doh, e.g. 62 -> "D major".
    function keyName(tonicMidi) {
        return NOTE_NAMES[((tonicMidi % 12) + 12) % 12] + ' major';
    }

    // Tone.js note name for a MIDI number, e.g. 60 -> "C4".
    function midiToNoteName(midi) {
        return SHARP_NAMES[((midi % 12) + 12) % 12] + (Math.floor(midi / 12) - 1);
    }

    function frequencyToMidi(hz) {
        return 69 + 12 * Math.log2(hz / 440);
    }

    // Signed distance in semitones from the target, ignoring which octave was sung.
    // Result is in [-6, 6).
    function foldedOffset(midiFloat, targetMidi) {
        const diff = midiFloat - targetMidi;
        return ((((diff + 6) % 12) + 12) % 12) - 6;
    }

    // Move a sung pitch into the octave nearest the target, so it can be drawn
    // on the ladder (a low voice singing an octave down still lands on the right rung).
    function nearestOctave(midiFloat, targetMidi) {
        return targetMidi + foldedOffset(midiFloat, targetMidi);
    }

    /*
     * Follows a student singing a sequence of notes, e.g. up the scale.
     * Feed it pitch frames; a note counts once it has been held in tune for holdMs
     * (in-tune time builds up, and only resets after a gap longer than graceMs).
     * Singing the next note in tune moves on and marks a skipped note as missed.
     */
    class SequenceMatcher {
        constructor(targets, options = {}) {
            this.targets = targets;
            this.toleranceCents = options.toleranceCents || 50;
            this.holdMs = options.holdMs || 300;
            this.graceMs = options.graceMs || 150;
            this.index = 0;
            this.results = targets.map(() => null);   // null, 'hit' or 'missed'
            this._held = [0, 0];       // in-tune time for current and next note
            this._lastTune = [-Infinity, -Infinity];
            this._lastTime = null;
        }

        get done() {
            return this.index >= this.targets.length;
        }

        get score() {
            return this.results.filter(r => r === 'hit').length;
        }

        // Call with each pitch frame (midiFloat null = silence/unclear).
        // Returns {event, offset}: event is 'hit', 'skip' or null;
        // offset is the folded distance from the current target (semitones) or null.
        update(midiFloat, timeMs) {
            if (this.done) return { event: null, offset: null };
            const dt = this._lastTime === null ? 0 : Math.min(timeMs - this._lastTime, 100);
            this._lastTime = timeMs;
            if (midiFloat === null || midiFloat === undefined) {
                this._decay(timeMs);
                return { event: null, offset: null };
            }

            const current = this.targets[this.index];
            const offset = foldedOffset(midiFloat, current);
            const tol = this.toleranceCents / 100;

            for (let k = 0; k < 2; k++) {
                const t = this.targets[this.index + k];
                if (t === undefined) continue;
                if (Math.abs(foldedOffset(midiFloat, t)) <= tol) {
                    this._held[k] += dt;
                    this._lastTune[k] = timeMs;
                }
            }
            this._decay(timeMs);

            if (this._held[0] >= this.holdMs) {
                this.results[this.index] = 'hit';
                this._advance(1);
                return { event: 'hit', offset };
            }
            if (this._held[1] >= this.holdMs) {
                this.results[this.index] = 'missed';
                this.results[this.index + 1] = 'hit';
                this._advance(2);
                return { event: 'skip', offset };
            }
            return { event: null, offset };
        }

        // Give up on the remaining notes.
        finish() {
            for (let i = this.index; i < this.targets.length; i++) this.results[i] = 'missed';
            this.index = this.targets.length;
        }

        _decay(timeMs) {
            for (let k = 0; k < 2; k++) {
                if (timeMs - this._lastTune[k] > this.graceMs) this._held[k] = 0;
            }
        }

        _advance(n) {
            this.index += n;
            this._held = [0, 0];
            this._lastTune = [-Infinity, -Infinity];
        }
    }

    // Short, encouraging feedback for a sung pitch against the target.
    function tuningHint(offset, toleranceCents = 50) {
        if (offset === null || offset === undefined) return null;
        const cents = offset * 100;
        if (Math.abs(cents) <= toleranceCents) return { dir: 0, text: 'In tune - hold it!' };
        if (Math.abs(offset) > 2.5) return { dir: 0, text: 'Listen to the note and try to match it' };
        if (cents < 0) return { dir: 1, text: 'Nearly - try a little higher' };
        return { dir: -1, text: 'Nearly - try a little lower' };
    }

    // Comfortable doh from the middle of a comfortable sung "ah":
    // put that note around mi/fa, so doh is 4 semitones below.
    function tonicFromComfortableNote(midiFloat, min = 43, max = 67) {
        return Math.max(min, Math.min(max, Math.round(midiFloat) - 4));
    }

    function median(values) {
        if (!values.length) return null;
        const s = values.slice().sort((a, b) => a - b);
        const m = Math.floor(s.length / 2);
        return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
    }

    /*
     * Spell an interval written up from doh, for the stave in the student's own key.
     * Doh is spelled as in keyName (C# D Eb ... Bb B); the top note takes the letter
     * the interval needs, so a minor 3rd from D is F (not E#) and a major 3rd is F#.
     */
    const LETTERS = ['C', 'D', 'E', 'F', 'G', 'A', 'B'];
    const LETTER_PC = [0, 2, 4, 5, 7, 9, 11];
    const TONIC_SPELLING = [[0, 0], [0, 1], [1, 0], [2, -1], [2, 0], [3, 0], [3, 1], [4, 0], [5, -1], [5, 0], [6, -1], [6, 0]];
    const INTERVAL_SIZES = {
        m2: [1, 1], M2: [1, 2], m3: [2, 3], M3: [2, 4], P4: [3, 5], P5: [4, 7],
        m6: [5, 8], M6: [5, 9], m7: [6, 10], M7: [6, 11], P8: [7, 12],
    };   // [letter steps, semitones]

    function spellPitch(midi, absStep) {
        const letter = ((absStep % 7) + 7) % 7;
        const octave = Math.floor(absStep / 7);
        const acc = midi - (12 * (octave + 1) + LETTER_PC[letter]);
        const sign = acc > 0 ? '#'.repeat(acc) : 'b'.repeat(-acc);
        return {
            midi, letter, octave, acc,
            accidental: sign,                                  // VexFlow accidental, '' if none
            vex: LETTERS[letter].toLowerCase() + sign + '/' + octave,
            name: LETTERS[letter] + (acc > 0 ? '♯'.repeat(acc) : '♭'.repeat(-acc)),
        };
    }

    function spellInterval(tonicMidi, intervalKey) {
        const [steps, semitones] = INTERVAL_SIZES[intervalKey];
        const [letter, acc] = TONIC_SPELLING[((tonicMidi % 12) + 12) % 12];
        const octave = Math.floor((tonicMidi - acc) / 12) - 1;
        const absStep = letter + 7 * octave;
        return {
            low: spellPitch(tonicMidi, absStep),
            high: spellPitch(tonicMidi + semitones, absStep + steps),
        };
    }

    // Treble clef for most voices; bass clef when doh is low (below F3 or so),
    // so the notes sit on the stave. Fixed per student, not per question.
    function clefForTonic(tonicMidi) {
        return tonicMidi + 6 < 60 ? 'bass' : 'treble';
    }

    const api = {
        spellInterval, clefForTonic,
        SOLFEGE, MAJOR_STEPS, INTERVAL_DEGREES,
        degreeSemitones, degreeName, scaleMidis, scaleLabels, keyName,
        midiToNoteName, frequencyToMidi, foldedOffset, nearestOctave,
        SequenceMatcher, tuningHint, tonicFromComfortableNote, median,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.AuralCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
