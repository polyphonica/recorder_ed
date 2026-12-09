// Run: node --test apps/aural_training/tests/js/cadence-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const C = require('../../../../static/js/aural/cadence-core.js');

const MODES = ['major', 'minor'];
// Pitch classes (relative to the key) of each chord, by root degree.
const CHORD_PCS = {
    major: { 1: [0, 4, 7], 4: [5, 9, 0], 5: [7, 11, 2], 6: [9, 0, 4] },
    minor: { 1: [0, 3, 7], 4: [5, 8, 0], 5: [7, 11, 2], 6: [8, 0, 3] },
};

function allExamples() {
    const out = [];
    for (const mode of MODES) {
        for (const k of C.KEYS[mode]) {
            const key = C.keyFor(k.id, mode);
            for (const cadence of Object.keys(C.CADENCES)) {
                for (const t of C.PAIRS[cadence]) out.push({ key, cadence, chords: C.realise(key, t), label: `${C.keyLabel(key)} ${cadence} pair` });
                for (const t of C.PHRASES[cadence]) out.push({ key, cadence, chords: C.realise(key, t), label: `${C.keyLabel(key)} ${cadence} phrase` });
            }
        }
    }
    return out;
}

test('every chord has exactly its chord tones, root in the bass', () => {
    for (const ex of allExamples()) {
        for (const ch of ex.chords) {
            const rel = ch.notes.map(n => ((n.midi - ex.key.pc) % 12 + 12) % 12);
            const want = CHORD_PCS[ex.key.mode][ch.root];
            assert.deepStrictEqual([...new Set(rel)].sort(), [...want].sort(), `${ex.label} ${ch.roman}`);
            assert.strictEqual(rel[3], want[0], `${ex.label} ${ch.roman}: root in bass`);
        }
    }
});

test('no parallel fifths or octaves, no crossed voices, sensible spacing', () => {
    for (const ex of allExamples()) {
        ex.chords.forEach((ch, i) => {
            const m = ch.notes.map(n => n.midi);
            for (let v = 0; v < 3; v++) assert.ok(m[v] >= m[v + 1], `${ex.label} chord ${i}: voices cross`);
            assert.ok(m[0] - m[1] <= 12 && m[1] - m[2] <= 12, `${ex.label} chord ${i}: upper voices too far apart`);
            if (i === 0) return;
            const p = ex.chords[i - 1].notes.map(n => n.midi);
            for (let a = 0; a < 4; a++) for (let b = a + 1; b < 4; b++) {
                const before = (p[a] - p[b]) % 12, after = (m[a] - m[b]) % 12;
                const moved = p[a] !== m[a] || p[b] !== m[b];
                if (moved && before === after && (after === 0 || after === 7)) {
                    assert.fail(`${ex.label}: parallel ${after ? 'fifths' : 'octaves'} between voices ${a} and ${b} into chord ${i}`);
                }
            }
        });
    }
});

test('ranges: soprano and bass stay playable and singable', () => {
    for (const ex of allExamples()) {
        const s = ex.chords.map(c => c.notes[0].midi), b = ex.chords.map(c => c.notes[3].midi);
        assert.ok(Math.max(...s) <= 81 && Math.max(...s) >= 62, `${ex.label}: soprano ${Math.max(...s)}`);
        assert.ok(Math.min(...b) >= 33 && Math.max(...b) <= 64, `${ex.label}: bass ${Math.min(...b)}`);
    }
});

test('the leading note rises to the tonic in perfect cadences', () => {
    for (const ex of allExamples().filter(e => e.cadence === 'perfect')) {
        const n = ex.chords.length;
        const v = ex.chords[n - 2].notes, i = ex.chords[n - 1].notes;
        const lt = v.findIndex(x => ((x.midi - ex.key.pc) % 12 + 12) % 12 === 11);
        assert.ok(lt >= 0 && lt < 3, ex.label);
        assert.strictEqual(i[lt].midi - v[lt].midi, 1, `${ex.label}: leading note`);
    }
});

test('spelling and key signatures', () => {
    const fsm = C.keyFor('F#', 'minor');
    const v = C.realise(fsm, C.PAIRS.perfect[0])[0];
    assert.ok(v.notes.some(n => n.name.startsWith('E♯')), 'F# minor V has E#');
    assert.strictEqual(v.name, 'C♯');
    const bb = C.keyFor('Bb', 'major');
    assert.strictEqual(C.realise(bb, C.PAIRS.plagal[0])[0].name, 'E♭');
    assert.strictEqual(C.vexKeySignature(fsm), 'F#m');
    assert.strictEqual(C.vexKeySignature(bb), 'Bb');
    assert.deepStrictEqual(C.keySignatureAccidentals(C.keyFor('A', 'major')), [1, 0, 0, 1, 1, 0, 0]);
    assert.strictEqual(C.realise(C.keyFor('C', 'minor'), C.PAIRS.interrupted[0])[1].name, 'A♭');
    assert.strictEqual(C.realise(C.keyFor('A', 'major'), C.PAIRS.interrupted[0])[1].roman, 'VI');
    assert.strictEqual(C.keyLabel(C.keyFor('Eb', 'major')), 'E♭ major');
    // vex names match midi
    for (const ex of allExamples()) for (const ch of ex.chords) for (const n of ch.notes) {
        const [name, oct] = n.vex.split('/');
        const base = { c: 0, d: 2, e: 4, f: 5, g: 7, a: 9, b: 11 }[name[0]];
        const acc = [...name.slice(1)].reduce((t, ch2) => t + (ch2 === '#' ? 1 : -1), 0);
        assert.strictEqual(12 * (Number(oct) + 1) + base + acc, n.midi, ex.label + ' ' + n.vex);
    }
});

test('questions only use the level\'s cadences and avoid three in a row', () => {
    const key = C.keyFor('C', 'major');
    for (let i = 0; i < 200; i++) {
        const q = C.makeQuestion(1, key, ['perfect', 'perfect']);
        assert.strictEqual(q.cadence, 'imperfect');
        assert.strictEqual(q.chords.length, 2);
    }
    const q4 = C.makeQuestion(4, key);
    assert.ok(q4.chords.length >= 4);
    const minor = C.makeQuestion(5, C.keyFor('D', 'minor'));
    assert.strictEqual(minor.key.mode, 'minor');
    const seen = new Set();
    for (let i = 0; i < 300; i++) seen.add(C.makeQuestion(3, key).cadence);
    assert.deepStrictEqual([...seen].sort(), ['imperfect', 'interrupted', 'perfect', 'plagal']);
});

test('Roman numerals are capitals in major and minor; minor chords are still named minor', () => {
    assert.match(C.describe('interrupted', 'minor'), /chord I but hear chord VI/);
    assert.match(C.describe('interrupted', 'major'), /chord I but hear chord VI/);
    assert.strictEqual(C.chordName(C.keyFor('C', 'major'), 6), 'Am');
    assert.strictEqual(C.chordName(C.keyFor('A', 'minor'), 1), 'Am');
    assert.strictEqual(C.chordName(C.keyFor('A', 'minor'), 4), 'Dm');
    assert.strictEqual(C.chordName(C.keyFor('A', 'minor'), 5), 'E');
    assert.strictEqual(C.chordName(C.keyFor('A', 'minor'), 6), 'F');
});

test('minor levels mirror the major levels', () => {
    assert.strictEqual(C.LEVELS.length, 8);
    for (let i = 0; i < 4; i++) {
        const maj = C.LEVELS[i], min = C.LEVELS[i + 4];
        assert.strictEqual(maj.mode, 'major');
        assert.strictEqual(min.mode, 'minor');
        assert.deepStrictEqual(min.cadences, maj.cadences);
        assert.strictEqual(min.phrase, maj.phrase);
    }
    const key = C.keyFor('G', 'minor');
    for (let i = 0; i < 100; i++) assert.ok(['perfect', 'imperfect'].includes(C.makeQuestion(5, key).cadence));
    assert.ok(C.makeQuestion(8, key).chords.length >= 4);
});
