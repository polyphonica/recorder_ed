/*
 * Interval trainer: pure logic, no DOM or audio, so it can be tested in Node.
 * Questions start on any note (not the student's singing voice), in the treble
 * or bass clef, with both notes kept inside that clef's range.
 * Exposes window.IntervalCore in the browser, module.exports in Node.
 */
(function (root) {
    'use strict';

    const LETTERS = ['C', 'D', 'E', 'F', 'G', 'A', 'B'];
    const LETTER_PC = [0, 2, 4, 5, 7, 9, 11];
    const MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11, 12];

    // [letter steps, semitones, quality, number]
    const INTERVALS = {
        m2: [1, 1, 'minor', '2nd'], M2: [1, 2, 'major', '2nd'],
        m3: [2, 3, 'minor', '3rd'], M3: [2, 4, 'major', '3rd'],
        P4: [3, 5, 'perfect', '4th'], P5: [4, 7, 'perfect', '5th'],
        m6: [5, 8, 'minor', '6th'], M6: [5, 9, 'major', '6th'],
        m7: [6, 10, 'minor', '7th'], M7: [6, 11, 'major', '7th'],
        P8: [7, 12, 'perfect', 'octave'],
    };

    // Both notes of an interval stay inside these (MIDI numbers):
    // treble C4 (middle C) to A5, bass E2 to C4. At most one ledger line.
    const RANGES = {
        treble: { low: 60, high: 81 },
        bass: { low: 40, high: 60 },
    };

    // Starting notes [letter, accidental]. "Any note" adds the black keys, spelled
    // as the tonics of real major keys (C#, Db, Eb, F#, Gb, Ab, Bb), because the
    // explanation names the major key of the lower note.
    const NATURAL_ROOTS = LETTERS.map((_, letter) => [letter, 0]);
    const ANY_ROOTS = NATURAL_ROOTS.concat([[0, 1], [1, -1], [2, -1], [3, 1], [4, -1], [5, -1], [6, -1]]);

    function accText(acc) {
        return acc > 0 ? '♯'.repeat(acc) : '♭'.repeat(-acc);
    }

    // A pitch from its absolute letter step (letter + 7 * octave) and MIDI number.
    function pitchAt(absStep, midi) {
        const letter = ((absStep % 7) + 7) % 7;
        const octave = Math.floor(absStep / 7);
        const acc = midi - (12 * (octave + 1) + LETTER_PC[letter]);
        const sign = acc > 0 ? '#'.repeat(acc) : 'b'.repeat(-acc);
        return {
            midi, letter, octave, acc, absStep,
            accidental: sign,                                  // VexFlow accidental, '' if none
            vex: LETTERS[letter].toLowerCase() + sign + '/' + octave,
            name: LETTERS[letter] + accText(acc),
        };
    }

    function rootPitch(letter, acc, octave) {
        return pitchAt(letter + 7 * octave, 12 * (octave + 1) + LETTER_PC[letter] + acc);
    }

    // The note an interval above `low`, spelled with the right letter.
    function above(low, intervalKey) {
        const [steps, semitones] = INTERVALS[intervalKey];
        return pitchAt(low.absStep + steps, low.midi + semitones);
    }

    /*
     * Every possible (low, high) pair for an interval in a clef: both notes
     * inside the range, the top note with no more than one sharp or flat.
     */
    function candidates(intervalKey, clef, startNotes) {
        const range = RANGES[clef];
        const roots = startNotes === 'any' ? ANY_ROOTS : NATURAL_ROOTS;
        const out = [];
        for (let octave = 1; octave <= 6; octave++) {
            for (const [letter, acc] of roots) {
                const low = rootPitch(letter, acc, octave);
                if (low.midi < range.low) continue;
                const high = above(low, intervalKey);
                if (high.midi > range.high || Math.abs(high.acc) > 1) continue;
                out.push({ low, high });
            }
        }
        return out;
    }

    function pick(list, rand) {
        return list[Math.floor(rand() * list.length)];
    }

    function directionsFrom(settings) {
        const d = [];
        if (settings.play_up) d.push('ascending');
        if (settings.play_down) d.push('descending');
        if (settings.play_together) d.push('harmonic');
        return d.length ? d : ['ascending'];
    }

    function clefFor(settings, rand) {
        if (settings.clef === 'mixed') return rand() < 0.5 ? 'treble' : 'bass';
        return settings.clef === 'bass' ? 'bass' : 'treble';
    }

    /*
     * One question. `direction` can be forced (Drill and Explore play the same
     * notes up, down or together); otherwise it comes from the settings.
     */
    function makeQuestion(intervalKey, settings, rand = Math.random, direction = null) {
        const clef = clefFor(settings, rand);
        const { low, high } = pick(candidates(intervalKey, clef, settings.start_notes), rand);
        return { interval: intervalKey, clef, low, high, direction: direction || pick(directionsFrom(settings), rand) };
    }

    // The notes to play, in order, for a direction.
    function playOrder(question, direction = question.direction) {
        if (direction === 'descending') return [question.high, question.low];
        return [question.low, question.high];
    }

    // Letter names from the lower note to the upper one, e.g. C D E F G.
    function letterNames(question) {
        const names = [];
        for (let s = question.low.absStep; s <= question.high.absStep; s++) names.push(LETTERS[((s % 7) + 7) % 7]);
        return names;
    }

    /*
     * "Hear the scale": the major scale from the lower note up to the upper note's
     * letter. For minor intervals the real top note takes the place of the scale
     * note (C D E♭, not C D E E♭), so the number of notes is the interval's number.
     * scaleTop is the major-scale note the top note replaces (or equals).
     */
    function scaleToTop(question) {
        const [steps] = INTERVALS[question.interval];
        const notes = [];
        for (let d = 0; d <= steps; d++) {
            notes.push(pitchAt(question.low.absStep + d, question.low.midi + MAJOR_STEPS[d]));
        }
        const scaleTop = notes[notes.length - 1];
        const altered = scaleTop.midi !== question.high.midi;
        if (altered) notes[notes.length - 1] = question.high;
        return { notes, scaleTop, altered };
    }

    /*
     * The intervals for a level's scored test, in order: each new interval at
     * least minEachNew times, the rest picked at random from the whole level,
     * then shuffled. The levels themselves come from the server
     * (apps/aural_training/interval_levels.py).
     */
    function buildTestRound(newIntervals, levelIntervals, rand = Math.random, length = 10, minEachNew = 3) {
        const round = [];
        newIntervals.forEach(k => { for (let i = 0; i < minEachNew; i++) round.push(k); });
        while (round.length < length) round.push(levelIntervals[Math.floor(rand() * levelIntervals.length)]);
        for (let i = round.length - 1; i > 0; i--) {
            const j = Math.floor(rand() * (i + 1));
            [round[i], round[j]] = [round[j], round[i]];
        }
        return round.slice(0, length);
    }

    function intervalName(intervalKey) {
        const [, , quality, number] = INTERVALS[intervalKey];
        if (number === 'octave') return 'Octave';
        return quality.charAt(0).toUpperCase() + quality.slice(1) + ' ' + number;
    }

    /*
     * The explanation after answering, counting letter names, e.g.
     * "C up to G. Count the letter names: C D E F G = 5, so it's a 5th.
     *  G is in the scale of C major, so it's a perfect 5th."
     */
    function explain(question) {
        const [steps, , quality, number] = INTERVALS[question.interval];
        const { low, high } = question;
        const how = question.direction === 'descending' ? `${high.name} down to ${low.name}`
            : question.direction === 'harmonic' ? `${low.name} and ${high.name} together`
            : `${low.name} up to ${high.name}`;
        const names = letterNames(question).join(' ');
        const count = steps + 1;
        if (number === 'octave') {
            return `${how}. Count the letter names from the bottom: ${names} = ${count}, so it's an octave.`;
        }
        const { scaleTop } = scaleToTop(question);
        const key = `${low.name} major`;
        let why;
        if (quality === 'minor') why = `${high.name} is a semitone lower than ${scaleTop.name}, the ${number} in ${key}, so it's a minor ${number}.`;
        else why = `${high.name} is the ${number} in ${key}, so it's a ${quality} ${number}.`;
        return `${how}. Count the letter names from the bottom: ${names} = ${count}, so it's a ${number}. ${why}`;
    }

    const api = {
        INTERVALS, RANGES, LETTERS,
        candidates, makeQuestion, playOrder, letterNames, scaleToTop, explain, intervalName, buildTestRound,
        directionsFrom, rootPitch, above,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.IntervalCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
