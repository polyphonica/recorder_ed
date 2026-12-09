/*
 * Chords (Hear it): name a chord by what it does in a major key.
 * Pure logic (no DOM or audio), so it can be tested in Node.
 * Uses CadenceCore for keys and spelling (load cadence-core.js first).
 * Exposes window.ChordCore in the browser, module.exports in Node.
 *
 * Levels (agreed 9 Dec 2026; must match apps/aural_training/chord_levels.py):
 *   1 I, IV, V   2 + VI   3 + II   4 + V7
 * Roman numerals are capitals throughout, minor chords included (agreed 9 Dec 2026).
 */
(function (root) {
    'use strict';

    const CC = (typeof module !== 'undefined' && module.exports)
        ? require('./cadence-core.js')
        : root.CadenceCore;

    const SOLFA = ['doh', 're', 'mi', 'fa', 'soh', 'la', 'ti'];
    const ORDINAL = ['1st', '2nd', '3rd', '4th', '5th', '6th', '7th'];

    // Each chord: its root (scale degree 1-7), the degrees it is built from,
    // the Roman numeral, its proper name and whether it is a minor chord.
    const CHORDS = {
        I: { root: 1, degrees: [1, 3, 5], roman: 'I', term: 'Tonic', minor: false },
        II: { root: 2, degrees: [2, 4, 6], roman: 'II', term: 'Supertonic', minor: true },
        IV: { root: 4, degrees: [4, 6, 1], roman: 'IV', term: 'Subdominant', minor: false },
        V: { root: 5, degrees: [5, 7, 2], roman: 'V', term: 'Dominant', minor: false },
        V7: { root: 5, degrees: [5, 7, 2, 4], roman: 'V7', term: 'Dominant 7th', minor: false, seventh: true },
        VI: { root: 6, degrees: [6, 1, 3], roman: 'VI', term: 'Submediant', minor: true },
    };
    // The order the answer buttons are shown in.
    const ORDER = ['I', 'II', 'IV', 'V', 'V7', 'VI'];

    const LEVELS = [
        { n: 1, newChords: ['I', 'IV', 'V'], description: 'The three main chords of a major key: the tonic, subdominant and dominant.' },
        { n: 2, newChords: ['VI'], description: 'Adds chord VI, the submediant: a minor chord, built on la.' },
        { n: 3, newChords: ['II'], description: 'Adds chord II, the supertonic: a minor chord, built on re.' },
        { n: 4, newChords: ['V7'], description: 'Adds V7, the dominant 7th: chord V with an extra note (fa) that wants to move on.' },
    ];

    /*
     * Voicings: [S, A, T, B], each voice [degree 1-7, octave], root in the bass.
     * Octave 0 is the octave of the tonic in the bass register (as in cadence-core.js).
     */
    const VOICINGS = {
        I: [
            [[3, 2], [1, 2], [5, 1], [1, 0]],
            [[1, 2], [5, 1], [3, 1], [1, 0]],
            [[5, 2], [1, 2], [3, 1], [1, 0]],
        ],
        II: [
            [[2, 2], [6, 1], [4, 1], [2, 0]],
            [[4, 2], [2, 2], [6, 1], [2, 0]],
        ],
        IV: [
            [[1, 2], [6, 1], [4, 1], [4, 0]],
            [[6, 1], [4, 1], [1, 1], [4, 0]],
            [[4, 2], [1, 2], [6, 1], [4, 0]],
        ],
        V: [
            [[2, 2], [7, 1], [5, 1], [5, -1]],
            [[7, 1], [5, 1], [2, 1], [5, -1]],
            [[5, 2], [7, 1], [2, 1], [5, 0]],
        ],
        V7: [
            [[2, 2], [7, 1], [4, 1], [5, -1]],
            [[4, 2], [2, 2], [7, 1], [5, 0]],
        ],
        VI: [
            [[3, 2], [1, 2], [6, 1], [6, -1]],
            [[1, 2], [6, 1], [3, 1], [6, -1]],
        ],
    };
    // The key chord that comes before every question.
    const KEY_CHORD = VOICINGS.I[0];

    function noteLetters(note) {
        return note.name.replace(/-?\d+$/, '');
    }

    // The chord's name in this key, e.g. "G", "Am", "G7".
    function chordName(key, id) {
        const c = CHORDS[id];
        const rootNote = CC.spellNote(key, c.root, 0, 0);
        return noteLetters(rootNote) + (c.minor ? 'm' : '') + (c.seventh ? '7' : '');
    }

    // The chord's notes from the root up, as letters, e.g. "G B D F".
    function chordLetters(key, id) {
        return CHORDS[id].degrees.map(d => noteLetters(CC.spellNote(key, d, 0, 0))).join(' ');
    }

    // Move the whole example by an octave if the soprano would be too high or the bass too low.
    function fitShift(key, voicings) {
        for (const shift of [0, -1, 1]) {
            let sopMax = -Infinity, sopMin = Infinity, bassMin = Infinity;
            voicings.forEach(v => {
                const s = CC.spellNote(key, v[0][0], v[0][1], 0, shift).midi;
                const b = CC.spellNote(key, v[3][0], v[3][1], 0, shift).midi;
                sopMax = Math.max(sopMax, s);
                sopMin = Math.min(sopMin, s);
                bassMin = Math.min(bassMin, b);
            });
            if (sopMax <= 81 && sopMin >= 62 && bassMin >= 33) return shift;
        }
        return 0;
    }

    // Spell chords for a key: [{id, roman, name, notes}], notes from soprano down.
    function realise(key, items) {
        const shift = fitShift(key, items.map(([, v]) => v));
        return items.map(([id, voicing]) => ({
            id,
            roman: CHORDS[id].roman,
            name: chordName(key, id),
            notes: voicing.map(([deg, oct]) => CC.spellNote(key, deg, oct, 0, shift)),
        }));
    }

    function pick(list, rand) {
        return list[Math.floor(rand() * list.length)];
    }

    /*
     * A question: the key chord, then the chord to name.
     * Returns {chord, key, chords: [key chord, the chord]}.
     */
    function makeQuestion(id, key, rand = Math.random) {
        const chords = realise(key, [['I', KEY_CHORD], [id, pick(VOICINGS[id], rand)]]);
        return { chord: id, key, chords };
    }

    // The key chord on its own ("Hear the key chord").
    function keyChord(key) {
        return realise(key, [['I', KEY_CHORD]])[0];
    }

    // Practice: a chord from the level, not the same one three times running.
    function practiceChord(levelChords, recent = [], rand = Math.random) {
        let options = levelChords;
        const last2 = recent.slice(-2);
        if (last2.length === 2 && last2[0] === last2[1]) options = options.filter(c => c !== last2[0]);
        return pick(options, rand);
    }

    // A test round: each new chord at least minEachNew times, the rest from the whole level, shuffled.
    function buildTestRound(newChords, allChords, rand = Math.random, length = 10, minEachNew = 3) {
        const round = [];
        newChords.forEach(c => { for (let i = 0; i < minEachNew; i++) round.push(c); });
        while (round.length < length) round.push(pick(allChords, rand));
        for (let i = round.length - 1; i > 0; i--) {
            const j = Math.floor(rand() * (i + 1));
            [round[i], round[j]] = [round[j], round[i]];
        }
        return round.slice(0, length);
    }

    function levelChords(n) {
        return LEVELS.slice(0, n).flatMap(l => l.newChords);
    }

    // The answer button text, e.g. "V – Dominant".
    function label(id) {
        return CHORDS[id].roman + ' – ' + CHORDS[id].term;
    }

    /*
     * After answering, e.g. "G (G B D) in C major. It's built on soh, the 5th note
     * of the scale, so it's chord V, the dominant."
     */
    function explain(question) {
        const { key, chord: id } = question;
        const c = CHORDS[id];
        const solfa = SOLFA[c.root - 1];
        const what = chordName(key, id) + ' (' + chordLetters(key, id) + ') in ' + CC.keyLabel(key) + '.';
        if (c.seventh) {
            return what + ' It\'s chord V (soh ti re) with one more note, fa, which is a 7th above soh. ' +
                'So it\'s V7, the dominant 7th. It sounds as if it wants to move on to chord I.';
        }
        let text = what + ' It\'s built on ' + solfa + ', the ' + ORDINAL[c.root - 1] + ' note of the scale, so it\'s chord ' +
            c.roman + ', the ' + c.term.toLowerCase() + '.';
        if (c.minor) text += ' It\'s a minor chord.';
        return text;
    }

    // The bass notes for the hint: doh, then the chord's root (bass register, low to high).
    function bassHint(question) {
        return [question.chords[0].notes[3].midi, question.chords[1].notes[3].midi];
    }

    function rootSolfa(id) {
        return SOLFA[CHORDS[id].root - 1];
    }

    function randomKeyId(exclude, rand = Math.random) {
        return pick(CC.KEYS.major.map(k => k.id).filter(k => k !== exclude), rand);
    }

    // Sing it: a chord's notes to sing, in semitones above doh, in the
    // singer's octave (doh to doh'; V goes one step higher, to re', VI
    // starts on the la below doh, as la doh' mi' would be too high, and V7
    // starts on the soh below doh, as soh ti re' fa' would be too high).
    // `play` is what the piano plays: the chord with its root an octave below.
    // Five-note mode stops at soh, so only chord I, without doh'.
    const SING_CHORDS = {
        I: { notes: [0, 4, 7, 12], play: [-12, 0, 4, 7, 12] },
        IV: { notes: [5, 9, 12], play: [-7, 5, 9, 12] },
        V: { notes: [7, 11, 14], play: [-5, 7, 11, 14] },
        VI: { notes: [-3, 0, 4], play: [-15, -3, 0, 4] },
        II: { notes: [2, 5, 9], play: [-10, 2, 5, 9] },
        V7: { notes: [-5, -1, 2, 5], play: [-17, -5, -1, 2, 5] },
    };
    // The order of the chord buttons: as the Hear it levels add them.
    const SING_ORDER = ['I', 'IV', 'V', 'VI', 'II', 'V7'];
    const SING_NAMES = { '-5': 'low soh', '-3': 'low la', '-1': 'low ti', 0: 'doh', 2: 're', 4: 'mi', 5: 'fa', 7: 'soh', 9: 'la', 11: 'ti', 12: "doh'", 14: "re'" };

    function singChord(id, direction, fiveNote) {
        const c = SING_CHORDS[id];
        if (!c) return null;
        if (fiveNote && id !== 'I') return null;
        const up = fiveNote ? c.notes.filter(n => n <= 7) : c.notes.slice();
        const down = up.slice().reverse();
        const semis = direction === 'down' ? down
            : direction === 'updown' ? up.concat(down.slice(1))
                : up;
        return { semitones: semis, names: semis.map(n => SING_NAMES[n]), play: c.play.slice() };
    }

    // The home chord (kept for the first version's callers and tests).
    function homeChordSing(direction, fiveNote) {
        const r = singChord('I', direction, fiveNote);
        return { semitones: r.semitones, names: r.names };
    }

    const api = {
        CHORDS, ORDER, LEVELS, VOICINGS, KEY_CHORD,
        chordName, chordLetters, realise, makeQuestion, keyChord, practiceChord, buildTestRound,
        levelChords, label, explain, bassHint, rootSolfa, randomKeyId, homeChordSing,
        SING_ORDER, singChord,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.ChordCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
