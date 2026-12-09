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

    /*
     * "Doh and back" patterns for Sing the Scale, as scale degrees (0 = doh,
     * 7 = top doh) with which notes are scored: only the notes the learner
     * leaps to count, not the dohs they keep coming back to.
     *   'doh_up':   doh re doh mi ... doh ti doh doh' (doh' is sung but not scored)
     *   'doh_down': doh doh' ti doh la ... doh re doh (widest leap first; ti is found
     *               from the top doh, so the pattern starts doh doh', not scored)
     *   'top_doh':  doh' ti doh' la ... doh' re doh (re steps down to doh)
     * The mic can't tell doh from doh', since singing in another octave is
     * allowed, so a doh' straight after a doh is never scored.
     * In five-note mode (doh to soh) there is no top doh, so no 'top_doh'.
     */
    function anchorPattern(kind, fiveNote) {
        const top = fiveNote ? 4 : 6;   // highest note leapt to from doh
        const degrees = [];
        if (kind === 'doh_up') {
            for (let d = 1; d <= top; d++) degrees.push(0, d);
            if (!fiveNote) degrees.push(0, 7);
        } else if (kind === 'doh_down') {
            // Ti is too far to pitch from the bottom doh: go up to doh' first and step down.
            if (!fiveNote) degrees.push(0, 7);
            for (let d = top; d >= 1; d--) {
                if (d !== 6) degrees.push(0);   // ti comes straight down from doh'
                degrees.push(d);
            }
            degrees.push(0);
        } else if (kind === 'top_doh' && !fiveNote) {
            for (let d = 6; d >= 1; d--) degrees.push(7, d);
            degrees.push(0);
        } else {
            return null;
        }
        const anchor = kind === 'top_doh' ? 7 : 0;
        const scored = degrees.map((d, i) => d !== anchor && !(d === 7 && degrees[i - 1] === 0));
        return { degrees, scored };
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
     *
     * After a note counts, the singer leads: nothing more is listened for until
     * they let go of it - a short break (breakMs), a move to another pitch, or
     * an octave jump (doh to doh'). So holding a note never counts the next
     * one, and the page can wait to show the next note until then
     * (awaitingRelease).
     *
     * Singing the note after the expected one, held for skipHoldMs, moves on
     * and marks the skipped note as missed (for a forgotten doh in doh re doh mi).
     */
    class SequenceMatcher {
        constructor(targets, options = {}) {
            this.targets = targets;
            this.toleranceCents = options.toleranceCents || 50;
            this.holdMs = options.holdMs || 300;
            this.skipHoldMs = options.skipHoldMs || this.holdMs;
            this.graceMs = options.graceMs || 150;
            this.breakMs = options.breakMs || 120;
            this.releaseCents = options.releaseCents || 75;
            this.index = 0;
            this.results = targets.map(() => null);   // null, 'hit' or 'missed'
            this._held = [0, 0];       // in-tune time for current and next note
            this._lastTune = [-Infinity, -Infinity];
            this._lastTime = null;
            this._lastHit = null;      // the note just sung in tune
            this._lastHitMidi = null;  // what was actually sung for it (not folded)
            this._silentMs = 0;
            this._released = true;     // let go of the note just sung
        }

        get done() {
            return this.index >= this.targets.length;
        }

        get score() {
            return this.results.filter(r => r === 'hit').length;
        }

        // True while the singer is still on the note that has just counted.
        get awaitingRelease() {
            return !this.done && !this._released;
        }

        // Call with each pitch frame (midiFloat null = silence/unclear).
        // Returns {event, offset}: event is 'hit', 'skip' or null;
        // offset is the folded distance from the current target (semitones) or null.
        update(midiFloat, timeMs) {
            if (this.done) return { event: null, offset: null };
            const dt = this._lastTime === null ? 0 : Math.min(timeMs - this._lastTime, 100);
            this._lastTime = timeMs;
            if (midiFloat === null || midiFloat === undefined) {
                this._silentMs += dt;
                if (this._silentMs >= this.breakMs) this._released = true;
                this._decay(timeMs);
                return { event: null, offset: null };
            }
            this._silentMs = 0;

            if (!this._released) {
                const movedOff = Math.abs(foldedOffset(midiFloat, this._lastHit)) * 100 > this.releaseCents;
                const octave = Math.abs(midiFloat - this._lastHitMidi) > 6;
                if (movedOff || octave) this._released = true;
            }
            const offset = foldedOffset(midiFloat, this.targets[this.index]);
            if (!this._released) return { event: null, offset };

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
                this._advance(1, midiFloat);
                return { event: 'hit', offset };
            }
            if (this._held[1] >= this.skipHoldMs) {
                this.results[this.index] = 'missed';
                this.results[this.index + 1] = 'hit';
                this._advance(2, midiFloat);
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

        _advance(n, sungMidi) {
            this._lastHit = this.targets[this.index + n - 1];
            this._lastHitMidi = sungMidi;
            this._released = false;
            this._silentMs = 0;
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

    /*
     * Free sing: where a sung pitch sits in the scale of this doh.
     * Returns:
     *   semitone  nearest semitone above doh, octave included (doh' = 12, a low doh = -12)
     *   offset    distance from that semitone, in semitones [-0.5, 0.5]
     *   name      solfa name ('soh', "doh'"), or null between scale notes
     *   between   [lower, upper] solfa names when between scale notes (fa/soh), else null
     *   rung      ladder rung to light (index into scaleMidis), or null if not on the ladder
     *   drawMidi  where to draw the pitch on the ladder (a scale or in-between note)
     * A doh above the bottom doh is the top doh (doh'), so a low voice singing an
     * octave down still lands on the bottom rung. In five-note mode only doh to soh
     * are rungs; la and ti are named but not on the ladder.
     */
    function placeSungNote(midiFloat, tonicMidi, fiveNote) {
        const rel = midiFloat - tonicMidi;
        const semitone = Math.round(rel);
        const offset = rel - semitone;
        const cls = ((semitone % 12) + 12) % 12;
        const degree = MAJOR_STEPS.indexOf(cls);
        const top = degree === 0 && semitone > 0 && !fiveNote;
        if (degree >= 0) {
            const rung = top ? 7 : (fiveNote && degree > 4 ? null : degree);
            return {
                semitone, offset, name: top ? SOLFEGE[7] : SOLFEGE[degree], between: null,
                rung, drawMidi: tonicMidi + (top ? 12 : cls),
            };
        }
        // Not a scale note: every gap in the major scale is one semitone wide.
        const lower = MAJOR_STEPS.indexOf(cls - 1);
        return {
            semitone, offset, name: null, between: [SOLFEGE[lower], SOLFEGE[lower + 1]],
            rung: null, drawMidi: tonicMidi + cls,
        };
    }

    /*
     * Free sing: notices each scale note held in tune, for the "Notes you've sung" list.
     * A note counts once held within toleranceCents for holdMs; the same note
     * (same octave) counts again only after a break (breakMs of silence) or
     * another note. In-between notes never count.
     */
    class FreeSingTracker {
        constructor(options = {}) {
            this.toleranceCents = options.toleranceCents || 50;
            this.holdMs = options.holdMs || 300;
            this.graceMs = options.graceMs || 150;
            this.breakMs = options.breakMs || 120;
            this._semitone = null;   // the note being held
            this._held = 0;
            this._lastTune = -Infinity;
            this._lastTime = null;
            this._silentMs = 0;
            this._counted = null;    // the note last counted, until let go
        }

        // place: the result of placeSungNote, or null for silence.
        // Returns the place when a note has just counted, else null.
        update(place, timeMs) {
            const dt = this._lastTime === null ? 0 : Math.min(timeMs - this._lastTime, 100);
            this._lastTime = timeMs;
            if (!place) {
                this._silentMs += dt;
                if (this._silentMs >= this.breakMs) this._counted = null;
                if (timeMs - this._lastTune > this.graceMs) this._held = 0;
                return null;
            }
            this._silentMs = 0;
            if (this._counted !== null && place.semitone !== this._counted) this._counted = null;
            const inTune = place.name !== null && Math.abs(place.offset) * 100 <= this.toleranceCents;
            if (place.semitone !== this._semitone) {
                this._semitone = place.semitone;
                this._held = 0;
            }
            if (inTune) {
                this._held += dt;
                this._lastTune = timeMs;
            } else if (timeMs - this._lastTune > this.graceMs) {
                this._held = 0;
            }
            if (this._held >= this.holdMs && this._counted === null) {
                this._counted = place.semitone;
                this._held = 0;
                return place;
            }
            return null;
        }

        // True while the note last counted is still being held.
        get holding() {
            return this._counted !== null;
        }
    }

    function median(values) {
        if (!values.length) return null;
        const s = values.slice().sort((a, b) => a - b);
        const m = Math.floor(s.length / 2);
        return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
    }

    const api = {
        SOLFEGE, MAJOR_STEPS, INTERVAL_DEGREES,
        degreeSemitones, degreeName, scaleMidis, scaleLabels, keyName, anchorPattern,
        midiToNoteName, frequencyToMidi, foldedOffset, nearestOctave,
        SequenceMatcher, tuningHint, tonicFromComfortableNote, median,
        placeSungNote, FreeSingTracker,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.AuralCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
