// Run: node --test apps/aural_training/tests/js/chord-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const C = require('../../../../static/js/aural/chord-core.js');
const CC = require('../../../../static/js/aural/cadence-core.js');

// Pitch classes above the tonic for each chord in a major key.
const PCS = { I: [0, 4, 7], ii: [2, 5, 9], IV: [5, 9, 0], V: [7, 11, 2], V7: [7, 11, 2, 5], vi: [9, 0, 4] };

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
    assert.strictEqual(C.chordName(eb, 'vi'), 'Cm');
    assert.strictEqual(C.chordLetters(eb, 'IV'), 'A♭ C E♭');
    const e = CC.keyFor('E', 'major');
    assert.strictEqual(C.chordName(e, 'ii'), 'F♯m');
    assert.strictEqual(C.chordLetters(e, 'V7'), 'B D♯ F♯ A');
    assert.strictEqual(C.label('V'), 'V – Dominant');
    assert.strictEqual(C.label('ii'), 'ii – Supertonic');
    // vex names match midi
    for (const ex of allExamples()) for (const ch of ex.chords) for (const n of ch.notes) {
        const [name, oct] = n.vex.split('/');
        const base = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 }[name[0]];
        const acc = [...name.slice(1)].reduce((t, x) => t + (x === '#' ? 1 : -1), 0);
        assert.strictEqual(12 * (Number(oct) + 1) + base + acc, n.midi, ex.label + ' ' + n.vex);
    }
});

test('levels build up: I IV V, then vi, ii, V7', () => {
    assert.deepStrictEqual(C.levelChords(1), ['I', 'IV', 'V']);
    assert.deepStrictEqual(C.levelChords(2), ['I', 'IV', 'V', 'vi']);
    assert.deepStrictEqual(C.levelChords(4), ['I', 'IV', 'V', 'vi', 'ii', 'V7']);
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
    assert.strictEqual(C.rootSolfa('vi'), 'la');
});

test('explanations name the chord, the key and the root', () => {
    const c = CC.keyFor('C', 'major');
    assert.match(C.explain({ key: c, chord: 'V' }), /^G \(G B D\) in C major\. .*soh, the 5th note.*chord V, the dominant/);
    assert.match(C.explain({ key: c, chord: 'vi' }), /minor chord/);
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

test('Sing it: ii is re fa la, vi starts on the la below doh', () => {
    assert.deepStrictEqual(C.singChord('ii', 'up', false).names, ['re', 'fa', 'la']);
    assert.deepStrictEqual(C.singChord('vi', 'up', false).names, ['low la', 'doh', 'mi']);
    assert.deepStrictEqual(C.singChord('vi', 'down', false).semitones, [4, 0, -3]);
    assert.deepStrictEqual(C.SING_ORDER, ['I', 'IV', 'V', 'vi', 'ii', 'V7']);
    assert.strictEqual(C.singChord('vi', 'up', true), null);
    assert.strictEqual(C.singChord('ii', 'up', true), null);
});

test('Sing it: V7 starts on the soh below doh', () => {
    assert.deepStrictEqual(C.singChord('V7', 'up', false).names, ['low soh', 'low ti', 're', 'fa']);
    assert.deepStrictEqual(C.singChord('V7', 'updown', false).semitones, [-5, -1, 2, 5, 2, -1, -5]);
    assert.strictEqual(C.singChord('V7', 'up', true), null);
});
