// Run: node --test apps/aural_training/tests/js/aural-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const C = require('../../../../static/js/aural/aural-core.js');

// Simulate singing: each note held for `ms` at `cents` off, 60 frames/s.
function sing(matcher, notes, { ms = 600, cents = 0, gap = 100, start = 0 } = {}) {
    let t = start;
    for (const n of notes) {
        for (let e = 0; e < ms; e += 16) { matcher.update(n === null ? null : n + cents / 100, t); t += 16; }
        for (let e = 0; e < gap; e += 16) { matcher.update(null, t); t += 16; }
    }
    return t;
}

test('scale notes and labels', () => {
    assert.deepStrictEqual(C.scaleMidis(62, false), [62, 64, 66, 67, 69, 71, 73, 74]);
    assert.deepStrictEqual(C.scaleMidis(43, true), [43, 45, 47, 48, 50]);
    assert.strictEqual(C.keyName(62), 'D major');
    assert.strictEqual(C.keyName(70), 'Bb major');
    assert.strictEqual(C.midiToNoteName(45), 'A2');
});

test('interval degree map matches interval sizes', () => {
    const sizes = { P8: 12, P5: 7, P4: 5, M3: 4, M6: 9, M2: 2, M7: 11, m3: 3, m2: 1, m6: 8, m7: 10 };
    for (const [k, [a, b]] of Object.entries(C.INTERVAL_DEGREES)) {
        assert.strictEqual(C.degreeSemitones(b) - C.degreeSemitones(a), sizes[k], k);
    }
    assert.strictEqual(C.degreeName(10), "fa'");
});

test('octave folding', () => {
    assert.ok(Math.abs(C.foldedOffset(48, 60)) < 1e-9);         // an octave down counts
    assert.ok(Math.abs(C.foldedOffset(59.7, 60) + 0.3) < 1e-9);
    assert.strictEqual(C.nearestOctave(36.2, 60), 60.2);
});

test('in-tune scale going up scores 8', () => {
    const m = new C.SequenceMatcher(C.scaleMidis(60, false));
    sing(m, C.scaleMidis(60, false));
    assert.ok(m.done);
    assert.strictEqual(m.score, 8);
});

test('a man singing an octave below still passes', () => {
    const m = new C.SequenceMatcher(C.scaleMidis(57, false));
    sing(m, C.scaleMidis(45, false), { cents: 20 });
    assert.strictEqual(m.score, 8);
});

test('flat by 70 cents does not count', () => {
    const m = new C.SequenceMatcher(C.scaleMidis(60, false));
    sing(m, C.scaleMidis(60, false), { cents: -70 });
    assert.strictEqual(m.score, 0);
    m.finish();
    assert.ok(m.results.every(r => r === 'missed'));
});

test('a wrong note is marked missed once the next one is sung', () => {
    const notes = C.scaleMidis(60, false);
    const sung = notes.slice();
    sung[2] = 63;  // sang a flat mi
    const m = new C.SequenceMatcher(notes);
    sing(m, sung);
    assert.strictEqual(m.results[2], 'missed');
    assert.strictEqual(m.score, 7);
    assert.ok(m.done);
});

test('notes too short to count are not marked', () => {
    const m = new C.SequenceMatcher([60, 62]);
    sing(m, [60], { ms: 150 });
    assert.strictEqual(m.index, 0);
});

test('tuning hints', () => {
    assert.strictEqual(C.tuningHint(-0.8).dir, 1);
    assert.strictEqual(C.tuningHint(0.8).dir, -1);
    assert.strictEqual(C.tuningHint(0.2).dir, 0);
    assert.strictEqual(C.tuningHint(null), null);
});

test('comfortable note to key', () => {
    assert.strictEqual(C.tonicFromComfortableNote(64.3), 60);
    assert.strictEqual(C.tonicFromComfortableNote(30), 43);
    assert.strictEqual(C.median([3, 1, 2]), 2);
});

