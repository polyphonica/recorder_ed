// Run: node --test apps/aural_training/tests/js/chord-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const C = require('../../../../static/js/aural/chord-core.js');
const CC = require('../../../../static/js/aural/cadence-core.js');

// Pitch classes above the tonic for each chord in a major key.
const PCS = { I: [0, 4, 7], II: [2, 5, 9], IV: [5, 9, 0], V: [7, 11, 2], V7: [7, 11, 2, 5], VI: [9, 0, 4] };

function allExamples() {
    const out = [];
    for (const k of CC.KEYS.major) {
        const key = CC.keyFor(k.id, 'major');
        for (const id of C.ORDER) {
            for (const v of C.VOICINGS[id]) {
                out.push({ key, id, chords: C.realise(key, [['I', C.KEY_CHORD], [id, v]]), label: `${CC.keyLabel(key)} ${id} ${JSON.stringify(v)}` });
            }
        }
    }
    return out;
}

test('every voicing has exactly its chord tones, root in the bass', () => {
    for (const ex of allExamples()) {
        for (const ch of ex.chords) {
            const rel = ch.notes.map(n => ((n.midi - ex.key.pc) % 12 + 12) % 12);
            const want = PCS[ch.id];
            assert.deepStrictEqual([...new Set(rel)].sort((a, b) => a - b), [...want].sort((a, b) => a - b), `${ex.label} ${ch.id}`);
            assert.strictEqual(rel[3], want[0], `${ex.label} ${ch.id}: root in bass`);
        }
    }
});

test('voices in order, sensible spacing, comfortable ranges', () => {
    for (const ex of allExamples()) {
        for (const ch of ex.chords) {
            const m = ch.notes.map(n => n.midi);
            for (let v = 0; v < 3; v++) assert.ok(m[v] > m[v + 1], `${ex.label}: voices cross or touch`);
            assert.ok(m[0] - m[1] <= 12 && m[1] - m[2] <= 12, `${ex.label}: upper voices too far apart`);
            assert.ok(m[0] <= 81 && m[0] >= 62, `${ex.label}: soprano ${m[0]}`);
            assert.ok(m[3] >= 33 && m[3] <= 60, `${ex.label}: bass ${m[3]}`);
        }
    }
});

test('names, letters and spelling', () => {
    const c = CC.keyFor('C', 'major');
    assert.deepStrictEqual(C.ORDER.map(id => C.chordName(c, id)), ['C', 'Dm', 'F', 'G', 'G7', 'Am']);
    assert.strictEqual(C.chordLetters(c, 'V7'), 'G B D F');
    const eb = CC.keyFor('Eb', 'major');
    assert.strictEqual(C.chordName(eb, 'VI'), 'Cm');
    assert.strictEqual(C.chordLetters(eb, 'IV'), 'A♭ C E♭');
    const e = CC.keyFor('E', 'major');
    assert.strictEqual(C.chordName(e, 'II'), 'F♯m');
    assert.strictEqual(C.chordLetters(e, 'V7'), 'B D♯ F♯ A');
    assert.strictEqual(C.label('V'), 'V – Dominant');
    assert.strictEqual(C.label('II'), 'II – Supertonic');
    // vex names match midi
    for (const ex of allExamples()) for (const ch of ex.chords) for (const n of ch.notes) {
        const [name, oct] = n.vex.split('/');
        const base = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 }[name[0]];
        const acc = [...name.slice(1)].reduce((t, x) => t + (x === '#' ? 1 : -1), 0);
        assert.strictEqual(12 * (Number(oct) + 1) + base + acc, n.midi, ex.label + ' ' + n.vex);
    }
});

test('levels build up: I IV V, then VI, II, V7', () => {
    assert.deepStrictEqual(C.levelChords(1), ['I', 'IV', 'V']);
    assert.deepStrictEqual(C.levelChords(2), ['I', 'IV', 'V', 'VI']);
    assert.deepStrictEqual(C.levelChords(4), ['I', 'IV', 'V', 'VI', 'II', 'V7']);
});

test('test rounds: 10 questions, at least 3 of each new chord, only the level\'s chords', () => {
    for (let n = 1; n <= 4; n++) {
        for (let i = 0; i < 100; i++) {
            const lv = C.LEVELS[n - 1];
            const round = C.buildTestRound(lv.newChords, C.levelChords(n));
            assert.strictEqual(round.length, 10);
            lv.newChords.forEach(c => assert.ok(round.filter(x => x === c).length >= 3, `level ${n} ${c}`));
            round.forEach(c => assert.ok(C.levelChords(n).includes(c)));
        }
    }
});

test('questions start with the key chord; practice avoids three in a row', () => {
    const key = CC.keyFor('G', 'major');
    const q = C.makeQuestion('IV', key);
    assert.strictEqual(q.chords[0].id, 'I');
    assert.strictEqual(q.chords[1].name, 'C');
    assert.deepStrictEqual(C.bassHint(q).length, 2);
    for (let i = 0; i < 200; i++) assert.notStrictEqual(C.practiceChord(['I', 'IV', 'V'], ['V', 'V']), 'V');
    assert.strictEqual(C.rootSolfa('VI'), 'la');
});

test('explanations name the chord, the key and the root', () => {
    const c = CC.keyFor('C', 'major');
    assert.match(C.explain({ key: c, chord: 'V' }), /^G \(G B D\) in C major\. .*soh, the 5th note.*chord V, the dominant/);
    assert.match(C.explain({ key: c, chord: 'VI' }), /minor chord/);
    assert.match(C.explain({ key: c, chord: 'V7' }), /G7 \(G B D F\).*dominant 7th/);
});

test('Sing it: the home chord up, down and up-and-down', () => {
    assert.deepStrictEqual(C.homeChordSing('up', false), { semitones: [0, 4, 7, 12], names: ['doh', 'mi', 'soh', "doh'"] });
    assert.deepStrictEqual(C.homeChordSing('down', false).names, ["doh'", 'soh', 'mi', 'doh']);
    assert.deepStrictEqual(C.homeChordSing('updown', false).semitones, [0, 4, 7, 12, 7, 4, 0]);
});

test('Sing it: five-note mode has no top doh', () => {
    assert.deepStrictEqual(C.homeChordSing('up', true).names, ['doh', 'mi', 'soh']);
    assert.deepStrictEqual(C.homeChordSing('down', true).names, ['soh', 'mi', 'doh']);
    assert.deepStrictEqual(C.homeChordSing('updown', true).names, ['doh', 'mi', 'soh', 'mi', 'doh']);
});

test('Sing it: every chord: notes, and the piano plays them with the root in the bass', () => {
    assert.deepStrictEqual(C.singChord('IV', 'up', false).names, ['fa', 'la', "doh'"]);
    assert.deepStrictEqual(C.singChord('IV', 'down', false).names, ["doh'", 'la', 'fa']);
    assert.deepStrictEqual(C.singChord('V', 'updown', false).names, ['soh', 'ti', "re'", 'ti', 'soh']);
    assert.deepStrictEqual(C.singChord('V', 'up', false).semitones, [7, 11, 14]);
    // The piano plays the chord's own notes, with its root in the bass
    for (const id of C.SING_ORDER) {
        const c = C.singChord(id, 'up', false);
        const pc = (n) => ((n % 12) + 12) % 12;
        assert.deepStrictEqual(new Set(c.play.map(pc)), new Set(c.semitones.map(pc)), id);
        assert.strictEqual(pc(c.play[0]), pc(c.semitones[0]), id + ' root in the bass');
    }
});

test('Sing it: five-note mode has only chord I', () => {
    assert.strictEqual(C.singChord('IV', 'up', true), null);
    assert.strictEqual(C.singChord('V', 'up', true), null);
    assert.deepStrictEqual(C.singChord('I', 'updown', true).names, ['doh', 'mi', 'soh', 'mi', 'doh']);
});

test('Sing it: II is re fa la, VI starts on the la below doh', () => {
    assert.deepStrictEqual(C.singChord('II', 'up', false).names, ['re', 'fa', 'la']);
    assert.deepStrictEqual(C.singChord('VI', 'up', false).names, ['low la', 'doh', 'mi']);
    assert.deepStrictEqual(C.singChord('VI', 'down', false).semitones, [4, 0, -3]);
    assert.deepStrictEqual(C.SING_ORDER, ['I', 'IV', 'V', 'VI', 'II', 'V7']);
    assert.strictEqual(C.singChord('VI', 'up', true), null);
    assert.strictEqual(C.singChord('II', 'up', true), null);
});

test('Sing it: V7 starts on the soh below doh', () => {
    assert.deepStrictEqual(C.singChord('V7', 'up', false).names, ['low soh', 'low ti', 're', 'fa']);
    assert.deepStrictEqual(C.singChord('V7', 'updown', false).semitones, [-5, -1, 2, 5, 2, -1, -5]);
    assert.strictEqual(C.singChord('V7', 'up', true), null);
});

// ---------------------------------------------------------------- Stage 2: inversions

const PCS2 = { Ia: [0, 4, 7], Ib: [0, 4, 7], Ic: [0, 4, 7], IVa: [5, 9, 0], IVb: [5, 9, 0], Va: [7, 11, 2], Vb: [7, 11, 2] };
const BASS2 = { Ia: 0, Ib: 4, Ic: 7, IVa: 5, IVb: 9, Va: 7, Vb: 11 };

function stage2Examples() {
    const out = [];
    for (const k of CC.KEYS.major) {
        const key = CC.keyFor(k.id, 'major');
        for (const id of C.ORDER2) {
            for (const v of C.VOICINGS[id]) out.push({ key, id, chord: C.realise(key, [['I', C.KEY_CHORD], [id, v]])[1] });
            if (C.CADENCE_VOICINGS[id]) {
                C.makeQuestion(id, key, Math.random, 'cadence').chords.forEach(ch => out.push({ key, id: ch.id === 'I' ? 'Ia' : ch.id, chord: ch }));
            }
        }
    }
    return out;
}

test('Stage 2: every voicing has its chord tones, the right note in the bass, and sensible spacing', () => {
    for (const { key, id, chord } of stage2Examples()) {
        const label = CC.keyLabel(key) + ' ' + id;
        const m = chord.notes.map(n => n.midi);
        const rel = m.map(x => ((x - key.pc) % 12 + 12) % 12);
        assert.deepStrictEqual([...new Set(rel)].sort((a, b) => a - b), [...PCS2[id]].sort((a, b) => a - b), label);
        assert.strictEqual(rel[3], BASS2[id], label + ': bass note');
        for (let v = 0; v < 3; v++) assert.ok(m[v] > m[v + 1], label + ': voices cross or touch');
        assert.ok(m[0] - m[1] <= 12 && m[1] - m[2] <= 12, label + ': upper voices too far apart');
        assert.ok(m[0] <= 81 && m[0] >= 62, label + ': soprano ' + m[0]);
        assert.ok(m[3] >= 33 && m[3] <= 62, label + ': bass ' + m[3]);   // inversions put the bass up to D4
    }
});

test('Stage 2: names, figures and levels', () => {
    assert.deepStrictEqual(C.ORDER2.map(id => C.CHORDS[id].figure), ['5/3', '6/3', '6/4', '5/3', '6/3', '5/3', '6/3']);
    assert.strictEqual(C.label('Ib'), 'Ib – Tonic · 6/3');
    assert.deepStrictEqual(C.LEVELS2.map(l => l.newChords), [['Ia', 'Ib'], ['Va', 'Vb'], ['IVa', 'IVb'], ['Ic']]);
    assert.strictEqual(C.LEVELS2[3].context, 'cadence');
    // One chord at a time: never more than two new chords, never more than six to choose from.
    C.LEVELS2.forEach(l => { assert.ok(l.newChords.length <= 2); assert.ok(l.chords.length <= 6); });
    assert.strictEqual(C.bassSolfa('Ib'), 'mi');
    assert.strictEqual(C.bassSolfa('Ic'), 'soh');
    assert.strictEqual(C.bassSolfa('Vb'), 'ti');
    const c = CC.keyFor('C', 'major');
    assert.match(C.explain({ key: c, chord: 'Ib' }), /E \(mi\) in the bass.*first inversion: Ib, figured 6\/3/);
    assert.match(C.explain({ key: c, chord: 'Ic', context: 'cadence' }), /cadential 6\/4/);
});

test('Stage 2: cadence questions are the key chord, the chord, then V and I', () => {
    const q = C.makeQuestion('Ic', CC.keyFor('G', 'major'), Math.random, 'cadence');
    assert.deepStrictEqual(q.chords.map(c => c.roman), ['I', 'Ic', 'Va', 'Ia']);
    assert.strictEqual(q.chords[1].figure, '6/4');
    assert.strictEqual(q.chords[0].figure, null);
});

test('practice warms up on the new chords only when there are earlier ones to mix in', () => {
    assert.deepStrictEqual(C.LEVELS2.map(l => C.warmupLength(l.newChords, l.chords)), [0, C.WARMUP, C.WARMUP, 0]);
    assert.deepStrictEqual(C.LEVELS.map(l => C.warmupLength(l.newChords, C.levelChords(l.n))), [0, 0, 0, 0]);
});

test('test rounds fit when there are many new chords', () => {
    assert.strictEqual(C.minEachNew(['Ia', 'Ib']), 3);
    assert.strictEqual(C.minEachNew(['IVa', 'IVb', 'Va', 'Vb']), 2);
    for (let i = 0; i < 100; i++) {
        const lv = C.LEVELS2[2];
        const round = C.buildTestRound(lv.newChords, lv.chords, Math.random, 10, C.minEachNew(lv.newChords));
        assert.strictEqual(round.length, 10);
        lv.newChords.forEach(c => assert.ok(round.filter(x => x === c).length >= 2, c));
    }
});
