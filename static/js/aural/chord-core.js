/*
 * Chords (Hear it): name a chord by what it does in a major key.
 * Pure logic (no DOM or audio), so it can be tested in Node.
 * Uses CadenceCore for keys and spelling (load cadence-core.js first).
 * Exposes window.ChordCore in the browser, module.exports in Node.
 *
 * Levels (agreed 9 Dec 2026; must match apps/aural_training/chord_levels.py):
 *   1 I, IV, V   2 + VI   3 + II   4 + V7
 * Stage 2: 1-4 inversions in major (Ia/Ib, Va/Vb, IVa/IVb, Ic); 5-8 minor keys in
 * root position (I and V, + IV, + VI, + V7); 9-13 minor inversions (Ia/Ib, Va/Vb,
 * IVa/IVb, Ic before V-I, IIb before V-I).
 * Roman numerals are capitals throughout, minor chords included (agreed 9 Dec 2026).
 */
(function (root) {
    'use strict';

    const CC = (typeof module !== 'undefined' && module.exports)
        ? require('./cadence-core.js')
        : root.CadenceCore;

    const SOLFA = ['doh', 're', 'mi', 'fa', 'soh', 'la', 'ti'];
    // Minor keys, la-based (agreed 9 Dec 2026): the key note is la. The raised
    // 7th in chord V is sung si (agreed 10 Dec 2026).
    const SOLFA_MINOR = ['la', 'ti', 'doh', 're', 'mi', 'fa', 'soh'];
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

    /*
     * Stage 2 (agreed 9 Dec 2026): inversions in a major key, named the UK way,
     * with figured bass: a = root position (5/3), b = first inversion (6/3),
     * c = second inversion (6/4). `inversion` is which chord note is in the
     * bass (0 root, 1 3rd, 2 5th).
     */
    const POSITIONS = [
        { figure: '5/3', name: 'root position' },
        { figure: '6/3', name: 'first inversion' },
        { figure: '6/4', name: 'second inversion' },
    ];
    function inverted(base, letter, inversion) {
        const c = CHORDS[base];
        return Object.assign({}, c, {
            roman: c.roman + letter, base, inversion, figure: POSITIONS[inversion].figure,
            term: c.term + ' · ' + POSITIONS[inversion].figure,
        });
    }
    Object.assign(CHORDS, {
        Ia: inverted('I', 'a', 0), Ib: inverted('I', 'b', 1), Ic: inverted('I', 'c', 2),
        IVa: inverted('IV', 'a', 0), IVb: inverted('IV', 'b', 1),
        Va: inverted('V', 'a', 0), Vb: inverted('V', 'b', 1),
    });
    /*
     * Stage 2, minor keys in root position (agreed 10 Dec 2026). The chords come
     * from the natural minor scale, except V and V7, which raise the 7th (as in
     * harmonic minor, and as cadence-core.js does), so V is a major chord.
     * Ids start with m; the numerals are the same as in major.
     */
    function minorChord(base, minor) {
        const c = CHORDS[base];
        return Object.assign({}, c, {
            base, mode: 'minor', minor,
            term: c.term + ' (' + (minor ? 'minor' : 'major') + ' chord)',
        });
    }
    Object.assign(CHORDS, {
        mI: minorChord('I', true), mIV: minorChord('IV', true), mV: minorChord('V', false),
        mV7: Object.assign(minorChord('V7', false), { term: 'Dominant 7th' }), mVI: minorChord('VI', false),
    });
    /*
     * Stage 2, minor inversions (agreed 10 Dec 2026): as in major, plus IIb
     * (II is diminished in a minor key, ti re fa; IIb has re in the bass).
     * Buttons show the figures only, as in major.
     */
    function minorInverted(base, letter, inversion, extra) {
        return Object.assign(inverted(base, letter, inversion), {
            mode: 'minor', minor: base === 'I' || base === 'IV',
        }, extra || {});
    }
    Object.assign(CHORDS, {
        mIa: minorInverted('I', 'a', 0), mIb: minorInverted('I', 'b', 1), mIc: minorInverted('I', 'c', 2),
        mIVa: minorInverted('IV', 'a', 0), mIVb: minorInverted('IV', 'b', 1),
        mVa: minorInverted('V', 'a', 0), mVb: minorInverted('V', 'b', 1),
        mIIb: minorInverted('II', 'b', 1, { minor: false, dim: true }),
    });
    const ORDER2 = ['Ia', 'Ib', 'Ic', 'IVa', 'IVb', 'Va', 'Vb', 'mI', 'mIV', 'mV', 'mV7', 'mVI',
        'mIa', 'mIb', 'mIc', 'mIIb', 'mIVa', 'mIVb', 'mVa', 'mVb'];
    // Is this an inversion-style chord (named a, b or c, with figures)?
    function isPositioned(id) {
        return CHORDS[id].inversion !== undefined;
    }

    // Stage 2 levels (must match apps/aural_training/chord_levels.py). Level 3
    // asks which chord comes before V–I, the place where Ic (the cadential 6/4) lives.
    const LEVELS2 = [
        {
            n: 1, newChords: ['Ia', 'Ib'], chords: ['Ia', 'Ib'],
            title: 'Chord I: root position or first inversion',
            description: 'Chord I with doh in the bass is in root position: Ia, figured 5/3. With mi in the bass it is in first inversion: Ib, figured 6/3. Listen to the bass.',
        },
        {
            n: 2, newChords: ['Va', 'Vb'], chords: ['Ia', 'Ib', 'Va', 'Vb'],
            title: 'Chord V: root position or first inversion',
            description: 'Adds chord V. With soh in the bass it is Va (5/3). With ti in the bass it is Vb (6/3): ti is the leading note, and pulls up to doh. Practice starts with just Va and Vb, then mixes in chord I.',
        },
        {
            n: 3, newChords: ['IVa', 'IVb'], chords: ['Ia', 'Ib', 'IVa', 'IVb', 'Va', 'Vb'],
            title: 'Chord IV: root position or first inversion',
            description: 'Adds chord IV. With fa in the bass it is IVa (5/3). With la in the bass it is IVb (6/3). Practice starts with just IVa and IVb, then mixes in chords I and V.',
        },
        {
            n: 4, newChords: ['Ic'], chords: ['Ia', 'Ib', 'Ic', 'IVa', 'IVb'], context: 'cadence',
            title: 'Before the cadence: the cadential 6/4 (Ic)',
            description: 'You hear a chord, then V and I. Which chord comes before V–I? Listen for Ic, chord I with soh in the bass (6/4), which pushes on to V.',
        },
        // Minor keys, root position (agreed 10 Dec 2026): I and V first, then one chord at a time.
        {
            n: 5, newChords: ['mI', 'mV'], chords: ['mI', 'mV'], mode: 'minor', first: true,
            title: 'Minor keys: chords I and V',
            description: 'Now in minor keys, where the key note is la. Chord I (la doh mi) is a minor chord. Chord V (mi si ti) is a major chord: si is the raised 7th, which pulls up to la.',
        },
        {
            n: 6, newChords: ['mIV'], chords: ['mI', 'mIV', 'mV'], mode: 'minor',
            title: 'Minor keys: add chord IV',
            description: 'Adds chord IV (re fa la). In a minor key it is a minor chord, so it sounds darker than IV in a major key.',
        },
        {
            n: 7, newChords: ['mVI'], chords: ['mI', 'mIV', 'mV', 'mVI'], mode: 'minor',
            title: 'Minor keys: add chord VI',
            description: 'Adds chord VI (fa la doh). In a minor key it is a major chord: the one you hear in a minor interrupted cadence.',
        },
        {
            n: 8, newChords: ['mV7'], chords: ['mI', 'mIV', 'mV', 'mV7', 'mVI'], mode: 'minor',
            title: 'Minor keys: add V7',
            description: 'Adds V7, the dominant 7th: chord V (mi si ti) with re added on top, which wants to move on to chord I.',
        },
        // Minor inversions (agreed 10 Dec 2026): as in major, V before IV, then IIb before the cadence.
        {
            n: 9, newChords: ['mIa', 'mIb'], chords: ['mIa', 'mIb'], mode: 'minor', first: true,
            title: 'Minor keys: chord I, root position or first inversion',
            description: 'Chord I in a minor key with la in the bass is Ia, figured 5/3. With doh in the bass it is Ib, figured 6/3. Listen to the bass.',
        },
        {
            n: 10, newChords: ['mVa', 'mVb'], chords: ['mIa', 'mIb', 'mVa', 'mVb'], mode: 'minor',
            title: 'Minor keys: chord V, root position or first inversion',
            description: 'Adds chord V. With mi in the bass it is Va (5/3). With si in the bass it is Vb (6/3): si is the raised 7th, and pulls up to la. Practice starts with just Va and Vb, then mixes in chord I.',
        },
        {
            n: 11, newChords: ['mIVa', 'mIVb'], chords: ['mIa', 'mIb', 'mIVa', 'mIVb', 'mVa', 'mVb'], mode: 'minor',
            title: 'Minor keys: chord IV, root position or first inversion',
            description: 'Adds chord IV. With re in the bass it is IVa (5/3). With fa in the bass it is IVb (6/3). Practice starts with just IVa and IVb, then mixes in chords I and V.',
        },
        {
            n: 12, newChords: ['mIc'], chords: ['mIa', 'mIb', 'mIc', 'mIVa', 'mIVb'], mode: 'minor', context: 'cadence',
            title: 'Minor keys, before the cadence: the cadential 6/4 (Ic)',
            description: 'You hear a chord, then V and I. Which chord comes before V–I? Listen for Ic, chord I with mi in the bass (6/4), which pushes on to V.',
        },
        {
            n: 13, newChords: ['mIIb'], chords: ['mIa', 'mIb', 'mIc', 'mIIb', 'mIVa', 'mIVb'], mode: 'minor', context: 'cadence',
            title: 'Minor keys, before the cadence: add IIb',
            description: 'Adds IIb: chord II (ti re fa) with re in the bass (6/3). In a minor key it is a diminished chord, and IIb, V, I is a favourite way to end. IVa has re in the bass too: listen above it for ti (IIb) or la (IVa).',
        },
    ];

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
    // Stage 2: the same root-position voicings, and voicings with the 3rd or 5th in the bass.
    Object.assign(VOICINGS, {
        Ia: VOICINGS.I,
        Ib: [
            [[1, 2], [5, 1], [1, 1], [3, 0]],
            [[5, 2], [1, 2], [5, 1], [3, 0]],
        ],
        Ic: [
            [[3, 2], [1, 2], [5, 1], [5, 0]],
            [[1, 2], [5, 1], [3, 1], [5, 0]],
        ],
        IVa: VOICINGS.IV,
        IVb: [
            [[1, 2], [4, 1], [1, 1], [6, 0]],
            [[4, 2], [1, 2], [4, 1], [6, 0]],
        ],
        Va: VOICINGS.V,
        // Minor keys: the same shapes (degrees count from la; realise() raises the 7th in V).
        mI: VOICINGS.I, mIV: VOICINGS.IV, mV: VOICINGS.V, mV7: VOICINGS.V7, mVI: VOICINGS.VI,
        mIa: VOICINGS.I, mIVa: VOICINGS.IV, mVa: VOICINGS.V,
        Vb: [
            [[2, 2], [5, 1], [2, 1], [7, -1]],
            [[5, 1], [2, 1], [5, 0], [7, -1]],
        ],
    });
    Object.assign(VOICINGS, {
        mIb: VOICINGS.Ib, mIc: VOICINGS.Ic, mIVb: VOICINGS.IVb, mVb: VOICINGS.Vb,
        mIIb: [[[2, 2], [6, 1], [4, 1], [4, 0]]],
    });
    // Before the cadence (Stage 2, level 3): the chord, then V and I. The upper
    // voices start on the same notes each time, so only the bass gives it away.
    const CADENCE_VOICINGS = {
        Ia: [[1, 2], [5, 1], [3, 1], [1, 0]],
        Ib: [[1, 2], [5, 1], [1, 1], [3, 0]],
        Ic: [[1, 2], [5, 1], [3, 1], [5, 0]],
        IVa: [[1, 2], [6, 1], [4, 1], [4, 0]],
        IVb: [[1, 2], [4, 1], [1, 1], [6, 0]],
    };
    // Minor keys: the same voicings; IIb doubles its bass (re), as is usual.
    Object.assign(CADENCE_VOICINGS, {
        mIa: CADENCE_VOICINGS.Ia, mIb: CADENCE_VOICINGS.Ib, mIc: CADENCE_VOICINGS.Ic,
        mIVa: CADENCE_VOICINGS.IVa, mIVb: CADENCE_VOICINGS.IVb,
        mIIb: [[2, 2], [6, 1], [4, 1], [4, 0]],
    });
    const CADENCE_V = [[7, 1], [5, 1], [2, 1], [5, 0]];
    const CADENCE_I = [[1, 2], [5, 1], [3, 1], [1, 0]];

    // The key chord that comes before every question.
    const KEY_CHORD = VOICINGS.I[0];

    function noteLetters(note) {
        return note.name.replace(/-?\d+$/, '');
    }

    // In a minor key, chord V (and V7) raises the 7th, so it is a major chord.
    function alt(key, id, degree) {
        return key.mode === 'minor' && CHORDS[id].root === 5 && degree === 7 ? 1 : 0;
    }

    // The chord's name in this key, e.g. "G", "Am", "G7".
    function chordName(key, id) {
        const c = CHORDS[id];
        const rootNote = CC.spellNote(key, c.root, 0, 0);
        return noteLetters(rootNote) + (c.minor ? 'm' : '') + (c.dim ? '°' : '') + (c.seventh ? '7' : '');
    }

    // The chord's notes from the root up, as letters, e.g. "G B D F", "E G♯ B".
    function chordLetters(key, id) {
        return CHORDS[id].degrees.map(d => noteLetters(CC.spellNote(key, d, 0, alt(key, id, d)))).join(' ');
    }

    // Move the whole example by an octave if the soprano would be too high or the bass too low.
    function fitShift(key, items) {
        for (const shift of [0, -1, 1]) {
            let sopMax = -Infinity, sopMin = Infinity, bassMin = Infinity;
            items.forEach(([id, v]) => {
                const s = CC.spellNote(key, v[0][0], v[0][1], alt(key, id, v[0][0]), shift).midi;
                const b = CC.spellNote(key, v[3][0], v[3][1], alt(key, id, v[3][0]), shift).midi;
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
        const shift = fitShift(key, items);
        return items.map(([id, voicing]) => ({
            id,
            roman: CHORDS[id].roman,
            figure: CHORDS[id].figure || null,
            name: chordName(key, id),
            notes: voicing.map(([deg, oct]) => CC.spellNote(key, deg, oct, alt(key, id, deg), shift)),
        }));
    }

    function pick(list, rand) {
        return list[Math.floor(rand() * list.length)];
    }

    /*
     * A question: the key chord, then the chord to name (chords[1]).
     * With context 'cadence' (Stage 2, level 3), V and I follow it.
     * Returns {chord, key, context, chords}.
     */
    function makeQuestion(id, key, rand = Math.random, context = null) {
        const m = key.mode === 'minor' ? 'm' : '';
        const home = m + 'I';
        const items = context === 'cadence'
            ? [[home, KEY_CHORD], [id, CADENCE_VOICINGS[id]], [m + 'Va', CADENCE_V], [m + 'Ia', CADENCE_I]]
            : [[home, KEY_CHORD], [id, pick(VOICINGS[id], rand)]];
        return { chord: id, key, context, chords: realise(key, items) };
    }

    // The key chord on its own ("Hear the key chord").
    function keyChord(key) {
        return realise(key, [[key.mode === 'minor' ? 'mI' : 'I', KEY_CHORD]])[0];
    }

    // Practice: a chord from the level, not the same one three times running.
    // Practice for a level with two or more new chords starts with only those
    // (a warm-up), then mixes in the chords from earlier levels.
    const WARMUP = 6;
    function warmupLength(newChords, allChords) {
        return newChords.length >= 2 && allChords.length > newChords.length ? WARMUP : 0;
    }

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

    // All the chords in a level of either stage. Stage 1 levels list only their
    // new chords (each level has those before it too); Stage 2 levels list all.
    function stageLevelChords(stage, n) {
        if (stage === 2) return LEVELS2[n - 1] ? LEVELS2[n - 1].chords : [];
        return LEVELS[n - 1] ? levelChords(n) : [];
    }

    // Is this an inversion level (chords named a, b or c, with figures), where
    // the bass note gives the answer? Asked by the page for its wording and hint.
    function levelIsPositioned(stage, n) {
        return stageLevelChords(stage, n).some(isPositioned);
    }

    // How many of each new chord a test must have: 3, or fewer when there are
    // so many new chords that 3 each wouldn't fit.
    function minEachNew(newChords, length = 10, wanted = 3) {
        return Math.max(1, Math.min(wanted, Math.floor(length / newChords.length)));
    }

    // The answer button text, e.g. "V – Dominant".
    function label(id) {
        return CHORDS[id].roman + ' – ' + CHORDS[id].term;
    }

    // The solfa of a scale degree for the chord's key: la-based in minor.
    function solfaFor(id, degree) {
        const c = CHORDS[id];
        if (c.mode === 'minor' && c.root === 5 && degree === 7) return 'si';
        return (c.mode === 'minor' ? SOLFA_MINOR : SOLFA)[degree - 1];
    }

    /*
     * After answering, e.g. "G (G B D) in C major. It's built on soh, the 5th note
     * of the scale, so it's chord V, the dominant."
     */
    function explain(question) {
        const { key, chord: id } = question;
        const c = CHORDS[id];
        if (c.mode === 'minor' && !isPositioned(id)) return explainMinor(question);
        if (c.base) return explainInversion(question);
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

    /*
     * Minor keys, e.g. "E (E G♯ B) in A minor. It's built on mi, the 5th note of
     * the minor scale (la is the 1st), so it's chord V, the dominant. ..."
     */
    function explainMinor(question) {
        const { key, chord: id } = question;
        const c = CHORDS[id];
        const what = chordName(key, id) + ' (' + chordLetters(key, id) + ') in ' + CC.keyLabel(key) + '.';
        const raised = noteLetters(CC.spellNote(key, 7, 0, 1));
        if (c.seventh) {
            return what + ' It\'s chord V (mi si ti) with one more note, re, which is a 7th above mi. ' +
                'So it\'s V7, the dominant 7th. It sounds as if it wants to move on to chord I.';
        }
        let text = what + ' It\'s built on ' + solfaFor(id, c.root) + ', the ' + ORDINAL[c.root - 1] +
            ' note of the minor scale (la is the 1st), so it\'s chord ' + c.roman + ', the ' + CHORDS[c.base].term.toLowerCase() + '.';
        if (c.base === 'I') {
            const relative = noteLetters(CC.spellNote(key, 3, 0, 0)) + ' major';
            text += ' It\'s a minor chord: the same notes as chord VI in ' + relative + '.';
        } else if (c.base === 'V') {
            text += ' It\'s a major chord, because the 7th is raised to ' + raised + ' (si), which pulls up to la.';
        } else {
            text += ' It\'s a ' + (c.minor ? 'minor' : 'major') + ' chord.';
        }
        return text;
    }

    // Stage 2: which note of the chord is in the bass, and what that makes it.
    function explainInversion(question) {
        const { key, chord: id } = question;
        const c = CHORDS[id];
        const bassDegree = c.degrees[c.inversion];
        const bassLetter = noteLetters(CC.spellNote(key, bassDegree, 0, alt(key, id, bassDegree)));
        const parts = [chordName(key, id) + ' (' + chordLetters(key, id) + ') in ' + CC.keyLabel(key) +
            ', chord ' + c.base + ', with ' + bassLetter + ' (' + solfaFor(id, bassDegree) + ') in the bass.'];
        if (c.inversion === 0) parts.push('The root is in the bass, so it\'s in root position: ' + c.roman + ', figured 5/3 (the other notes are a 5th and a 3rd above the bass).');
        if (c.inversion === 1) parts.push('The 3rd of the chord is in the bass, so it\'s in first inversion: ' + c.roman + ', figured 6/3 (the other notes are a 6th and a 3rd above the bass).');
        if (c.inversion === 2) parts.push('The 5th of the chord is in the bass, so it\'s in second inversion: ' + c.roman + ', figured 6/4 (the other notes are a 6th and a 4th above the bass).');
        if (c.base === 'I' && c.inversion === 2 && question.context === 'cadence') parts.push('Ic, then V, then I is the cadential 6/4: it sounds like a big push towards V.');
        if (id === 'mIIb') parts.push('In a minor key chord II (ti re fa) is diminished. With re in the bass it sounds softer, and IIb, V, I is a favourite way to end.');
        return parts.join(' ');
    }

    // The solfa of a chord's bass note (Stage 2), e.g. Ib: mi.
    function bassSolfa(id) {
        const c = CHORDS[id];
        return solfaFor(id, c.degrees[c.inversion || 0]);
    }

    // The bass notes for the hint: doh, then the chord's root (bass register, low to high).
    function bassHint(question) {
        return [question.chords[0].notes[3].midi, question.chords[1].notes[3].midi];
    }

    function rootSolfa(id) {
        return solfaFor(id, CHORDS[id].root);
    }

    function randomKeyId(exclude, rand = Math.random, mode = 'major') {
        return pick(CC.KEYS[mode].map(k => k.id).filter(k => k !== exclude), rand);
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
        POSITIONS, ORDER2, LEVELS2, CADENCE_VOICINGS, minEachNew, bassSolfa, WARMUP, warmupLength,
        chordName, chordLetters, realise, makeQuestion, keyChord, practiceChord, buildTestRound,
        levelChords, label, explain, bassHint, rootSolfa, randomKeyId, homeChordSing, SOLFA_MINOR, solfaFor, isPositioned,
        stageLevelChords, levelIsPositioned,
        SING_ORDER, singChord,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.ChordCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
