/*
 * Cadence trainer: keys, note spelling, SATB voicings and questions.
 * Pure logic (no DOM or audio), so it can be tested in Node.
 * Exposes window.CadenceCore in the browser, module.exports in Node.
 */
(function (root) {
    'use strict';

    const LETTERS = ['C', 'D', 'E', 'F', 'G', 'A', 'B'];
    const LETTER_PC = [0, 2, 4, 5, 7, 9, 11];
    const SCALE = {
        major: [0, 2, 4, 5, 7, 9, 11],
        minor: [0, 2, 3, 5, 7, 8, 10],   // natural minor; V raises the leading note
    };

    // Keys offered (up to 4 sharps or flats). letter: index into LETTERS, acc: -1 flat, +1 sharp.
    const KEYS = {
        major: [
            { id: 'C', letter: 0, acc: 0 }, { id: 'G', letter: 4, acc: 0 }, { id: 'D', letter: 1, acc: 0 },
            { id: 'A', letter: 5, acc: 0 }, { id: 'E', letter: 2, acc: 0 }, { id: 'F', letter: 3, acc: 0 },
            { id: 'Bb', letter: 6, acc: -1 }, { id: 'Eb', letter: 2, acc: -1 }, { id: 'Ab', letter: 5, acc: -1 },
        ],
        minor: [
            { id: 'A', letter: 5, acc: 0 }, { id: 'E', letter: 2, acc: 0 }, { id: 'B', letter: 6, acc: 0 },
            { id: 'F#', letter: 3, acc: 1 }, { id: 'C#', letter: 0, acc: 1 }, { id: 'D', letter: 1, acc: 0 },
            { id: 'G', letter: 4, acc: 0 }, { id: 'C', letter: 0, acc: 0 }, { id: 'F', letter: 3, acc: 0 },
        ],
    };

    const CADENCES = {
        perfect: { name: 'Perfect', description: 'Sounds finished, like a full stop.' },
        plagal: { name: 'Plagal', description: "Sounds finished and gentle - the 'Amen' at the end of a hymn." },
        imperfect: { name: 'Imperfect', description: 'Sounds unfinished, like a comma or a question. It ends on chord V.' },
        interrupted: { name: 'Interrupted', description: "A surprise: you expect chord I but hear chord VI instead." },
    };

    const LEVELS = [
        { n: 1, title: 'Finished or unfinished?', cadences: ['perfect', 'imperfect'], phrase: false, mode: 'major' },
        { n: 2, title: 'Add the Plagal cadence', cadences: ['perfect', 'imperfect', 'plagal'], phrase: false, mode: 'major' },
        { n: 3, title: 'Add the Interrupted cadence', cadences: ['perfect', 'imperfect', 'plagal', 'interrupted'], phrase: false, mode: 'major' },
        { n: 4, title: 'Cadences at the end of a phrase', cadences: ['perfect', 'imperfect', 'plagal', 'interrupted'], phrase: true, mode: 'major' },
        // The same four steps again in minor keys.
        { n: 5, title: 'Minor keys: finished or unfinished?', cadences: ['perfect', 'imperfect'], phrase: false, mode: 'minor' },
        { n: 6, title: 'Minor keys: add the Plagal cadence', cadences: ['perfect', 'imperfect', 'plagal'], phrase: false, mode: 'minor' },
        { n: 7, title: 'Minor keys: add the Interrupted cadence', cadences: ['perfect', 'imperfect', 'plagal', 'interrupted'], phrase: false, mode: 'minor' },
        { n: 8, title: 'Minor keys: at the end of a phrase', cadences: ['perfect', 'imperfect', 'plagal', 'interrupted'], phrase: true, mode: 'minor' },
    ];

    /*
     * Chords are written as [root degree, [S, A, T, B]], each voice [degree 1-7, octave].
     * Octave 0 is the octave of the tonic in the bass register.
     */
    const I_A = [1, [[3, 2], [1, 2], [5, 1], [1, 0]]];
    const I_B = [1, [[1, 2], [5, 1], [3, 1], [1, 0]]];
    const I_C = [1, [[5, 2], [1, 2], [3, 1], [1, 0]]];
    const IV_A = [4, [[1, 2], [6, 1], [4, 1], [4, 0]]];
    const IV_B = [4, [[6, 1], [4, 1], [1, 1], [4, 0]]];
    const IV_C = [4, [[4, 2], [1, 2], [6, 1], [4, 0]]];     // from I_A
    const IV_D = [4, [[4, 2], [1, 2], [6, 1], [4, -1]]];    // from vi_A
    const V_A = [5, [[2, 2], [7, 1], [5, 1], [5, -1]]];
    const V_B = [5, [[7, 1], [5, 1], [2, 1], [5, -1]]];
    const V_C = [5, [[2, 2], [7, 1], [2, 1], [5, 0]]];     // from I_B, bass rising
    const V_D = [5, [[7, 1], [5, 1], [2, 1], [5, 0]]];     // from IV_A
    const V_E = [5, [[5, 2], [7, 1], [2, 1], [5, 0]]];     // before vi
    const V_F = [5, [[2, 2], [7, 1], [5, 1], [5, 0]]];     // from IV_C
    const V_G = [5, [[2, 2], [7, 1], [5, 1], [5, -1]]];    // from IV_D
    const VI_A = [6, [[3, 2], [1, 2], [6, 1], [6, -1]]];
    const VI_B = [6, [[3, 2], [1, 2], [1, 1], [6, 0]]];     // after V_E (third doubled)
    const VI_C = [6, [[1, 2], [3, 1], [1, 1], [6, 0]]];     // after V_D (third doubled)

    // Cadence chord pairs. Imperfect has two pairs (I-V and IV-V).
    const PAIRS = {
        perfect: [[V_A, I_A], [V_B, I_B]],
        plagal: [[IV_A, I_B], [IV_B, [1, [[5, 1], [3, 1], [1, 1], [1, 0]]]]],
        imperfect: [[I_A, V_A], [I_B, V_C], [IV_A, V_D], [IV_B, [5, [[5, 1], [2, 1], [7, 0], [5, 0]]]]],
        interrupted: [[V_E, VI_B], [V_D, VI_C]],
    };

    // Short phrases ending in each cadence (level 4+).
    const PHRASES = {
        perfect: [[I_A, IV_C, V_F, [1, [[3, 2], [1, 2], [5, 1], [1, 0]]]]],
        plagal: [[I_A, VI_A, IV_D, [1, [[3, 2], [1, 2], [5, 1], [1, 0]]]]],
        imperfect: [[I_A, IV_C, [1, [[3, 2], [1, 2], [5, 1], [1, 0]]], V_A], [I_A, VI_A, IV_D, V_G]],
        interrupted: [[I_A, IV_C, I_C, V_E, VI_B]],
    };

    // ---------------------------------------------------------------- Keys

    function keyFor(id, mode) {
        const k = KEYS[mode].find(x => x.id === id);
        if (!k) throw new Error('Unknown key ' + id + ' ' + mode);
        const pc = (LETTER_PC[k.letter] + k.acc + 12) % 12;
        // Tonic in the bass register, between F2 (41) and E3 (52).
        const tonicMidi = 41 + ((pc - 5 + 12) % 12);
        const tonicOctave = Math.floor((tonicMidi - k.acc) / 12) - 1;
        return { id, mode, letter: k.letter, acc: k.acc, pc, tonicMidi, tonicAbsStep: k.letter + 7 * tonicOctave };
    }

    function accText(acc) {
        return acc > 0 ? '♯'.repeat(acc) : acc < 0 ? '♭'.repeat(-acc) : '';
    }

    function keyLabel(key) {
        const name = LETTERS[key.letter] + accText(key.acc);
        return key.mode === 'major' ? name + ' major' : name + ' minor';
    }

    // VexFlow key signature name, e.g. "Bb" or "F#m".
    function vexKeySignature(key) {
        const name = LETTERS[key.letter] + (key.acc > 0 ? '#' : key.acc < 0 ? 'b' : '');
        return key.mode === 'minor' ? name + 'm' : name;
    }

    // Accidental of each letter in the key signature (index by letter).
    function keySignatureAccidentals(key) {
        const accs = new Array(7).fill(0);
        for (let d = 0; d < 7; d++) {
            const letter = (key.letter + d) % 7;
            const naturalPc = LETTER_PC[letter];
            const pc = (key.pc + SCALE[key.mode][d]) % 12;
            let acc = pc - naturalPc;
            if (acc > 6) acc -= 12;
            if (acc < -6) acc += 12;
            accs[letter] = acc;
        }
        return accs;
    }

    // ---------------------------------------------------------------- Notes and chords

    // One note: scale degree (1-7), octave, chromatic alteration.
    function spellNote(key, degree, octave, alt, shiftOctaves = 0) {
        const d = degree - 1;
        const midi = key.tonicMidi + SCALE[key.mode][d] + alt + 12 * (octave + shiftOctaves);
        const absStep = key.tonicAbsStep + d + 7 * (octave + shiftOctaves);
        const letter = ((absStep % 7) + 7) % 7;
        const oct = Math.floor(absStep / 7);
        const naturalMidi = 12 * (oct + 1) + LETTER_PC[letter];
        const acc = midi - naturalMidi;
        return {
            midi, letter, acc, octave: oct,
            name: LETTERS[letter] + accText(acc) + oct,
            vex: LETTERS[letter].toLowerCase() + (acc > 0 ? '#'.repeat(acc) : acc < 0 ? 'b'.repeat(-acc) : '') + '/' + oct,
        };
    }

    // In minor keys chord V uses the raised leading note.
    function alteration(key, rootDegree, degree) {
        return key.mode === 'minor' && rootDegree === 5 && degree === 7 ? 1 : 0;
    }

    // Roman numerals in capitals throughout (agreed 9 Dec 2026), as in UK
    // figured-bass and exam use; which chords are minor is kept separately.
    const ROMAN = {
        major: { 1: 'I', 4: 'IV', 5: 'V', 6: 'VI' },
        minor: { 1: 'I', 4: 'IV', 5: 'V', 6: 'VI' },
    };
    const MINOR_CHORD = {
        major: { 6: true },
        minor: { 1: true, 4: true },
    };

    function chordName(key, rootDegree) {
        const root = spellNote(key, rootDegree, 0, 0);
        const minorChord = !!MINOR_CHORD[key.mode][rootDegree];
        return LETTERS[root.letter] + accText(root.acc) + (minorChord ? 'm' : '');
    }

    // Choose an octave shift so the soprano sits comfortably and the bass isn't too low.
    function fitShift(key, chords) {
        for (const shift of [0, -1, 1]) {
            let sopMax = -Infinity, bassMin = Infinity;
            chords.forEach(([root, voices]) => {
                const s = spellNote(key, voices[0][0], voices[0][1], alteration(key, root, voices[0][0]), shift);
                const b = spellNote(key, voices[3][0], voices[3][1], alteration(key, root, voices[3][0]), shift);
                sopMax = Math.max(sopMax, s.midi);
                bassMin = Math.min(bassMin, b.midi);
            });
            if (sopMax <= 81 && sopMax >= 64 && bassMin >= 33) return shift;
        }
        return 0;
    }

    // Turn chord templates into spelled notes for a key.
    function realise(key, chords) {
        const shift = fitShift(key, chords);
        return chords.map(([root, voices]) => ({
            root,
            roman: ROMAN[key.mode][root],
            name: chordName(key, root),
            notes: voices.map(([deg, oct]) => spellNote(key, deg, oct, alteration(key, root, deg), shift)),
        }));
    }

    // Description (Roman numerals are the same in major and minor).
    function describe(cadence, mode) {
        return CADENCES[cadence].description;
    }

    function pick(list) {
        return list[Math.floor(Math.random() * list.length)];
    }

    // One example of a cadence, optionally at the end of a phrase.
    function makeExample(cadence, key, phrase) {
        const template = phrase ? pick(PHRASES[cadence]) : pick(PAIRS[cadence]);
        const chords = realise(key, template);
        const pair = chords.slice(-2);
        return {
            cadence,
            key,
            chords,
            cadenceStart: chords.length - 2,
            romans: pair.map(c => c.roman).join('–'),
            names: pair.map(c => c.name).join('–'),
        };
    }

    // A question for a level. `recent` is the list of recent cadences, to avoid
    // the same answer more than twice in a row.
    function makeQuestion(levelNumber, key, recent = []) {
        const level = LEVELS[levelNumber - 1];
        let options = level.cadences;
        const last2 = recent.slice(-2);
        if (last2.length === 2 && last2[0] === last2[1]) options = options.filter(c => c !== last2[0]);
        return makeExample(pick(options), key, level.phrase);
    }

    // The key chord (I or i) for "hear the key chord".
    function keyChord(key) {
        return realise(key, [I_A])[0];
    }

    function randomKeyId(mode, exclude) {
        const ids = KEYS[mode].map(k => k.id).filter(id => id !== exclude);
        return pick(ids);
    }

    const api = {
        LETTERS, KEYS, CADENCES, LEVELS, PAIRS, PHRASES, ROMAN, MINOR_CHORD,
        keyFor, keyLabel, describe, vexKeySignature, keySignatureAccidentals, spellNote,
        realise, makeExample, makeQuestion, keyChord, randomKeyId, chordName,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.CadenceCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
