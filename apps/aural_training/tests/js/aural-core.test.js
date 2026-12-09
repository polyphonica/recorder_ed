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


test('doh and back patterns score only the notes leapt to', () => {
    const up = C.anchorPattern('doh_up', false);
    assert.deepStrictEqual(up.degrees, [0, 1, 0, 2, 0, 3, 0, 4, 0, 5, 0, 6, 0, 7]);
    assert.deepStrictEqual(up.degrees.filter((_, i) => up.scored[i]), [1, 2, 3, 4, 5, 6]);

    const down = C.anchorPattern('doh_down', false);
    // Ti is found from the top doh: doh doh' ti, then doh la, doh soh ...
    assert.deepStrictEqual(down.degrees, [0, 7, 6, 0, 5, 0, 4, 0, 3, 0, 2, 0, 1, 0]);
    assert.deepStrictEqual(down.degrees.filter((_, i) => down.scored[i]), [6, 5, 4, 3, 2, 1]);

    const top = C.anchorPattern('top_doh', false);
    assert.deepStrictEqual(top.degrees, [7, 6, 7, 5, 7, 4, 7, 3, 7, 2, 7, 1, 0]);
    assert.deepStrictEqual(top.degrees.filter((_, i) => top.scored[i]), [6, 5, 4, 3, 2, 1, 0]);
});

test('doh and back patterns in five-note mode', () => {
    assert.deepStrictEqual(C.anchorPattern('doh_up', true).degrees, [0, 1, 0, 2, 0, 3, 0, 4]);
    assert.deepStrictEqual(C.anchorPattern('doh_down', true).degrees, [0, 4, 0, 3, 0, 2, 0, 1, 0]);
    assert.strictEqual(C.anchorPattern('top_doh', true), null);
});

test('doh and back: an octave straight after a doh is never scored', () => {
    // The mic folds octaves, so doh followed by doh' would pass without a leap.
    for (const kind of ['doh_up', 'doh_down', 'top_doh']) {
        const { degrees, scored } = C.anchorPattern(kind, false);
        for (let i = 1; i < degrees.length; i++) {
            if (degrees[i] % 7 === degrees[i - 1] % 7) assert.ok(!scored[i], kind + ' at ' + i);
        }
    }
});

test('doh and back sung through the matcher: skipping the return to doh still scores the notes', () => {
    const { degrees, scored } = C.anchorPattern('doh_up', false);
    const midis = degrees.map(d => 60 + C.degreeSemitones(d));
    const m = new C.SequenceMatcher(midis);
    // Sings doh re, then forgets the doh and goes straight to mi, then carries on properly.
    sing(m, [midis[0], midis[1], midis[3]].concat(midis.slice(4)));
    assert.ok(m.done);
    assert.strictEqual(m.results[2], 'missed');   // the doh, not scored
    assert.strictEqual(m.results.filter((r, i) => scored[i] && r === 'hit').length, 6);
});

test('a repeated note only counts when sung afresh, not by holding on', () => {
    // doh doh' ti: holding doh must not tick off doh' as well.
    const held = new C.SequenceMatcher([60, 72, 71]);
    const t = sing(held, [60], { ms: 1500, gap: 0 });
    assert.strictEqual(held.index, 1);
    sing(held, [72, 71], { start: t });
    assert.deepStrictEqual(held.results, ['hit', 'hit', 'hit']);

    // The same octave again counts after a short break...
    const again = new C.SequenceMatcher([60, 60]);
    sing(again, [60, 60], { gap: 200 });
    assert.deepStrictEqual(again.results, ['hit', 'hit']);
    // ...but not while still holding the first one.
    const holding = new C.SequenceMatcher([60, 60]);
    sing(holding, [60], { ms: 2000, gap: 0 });
    assert.strictEqual(holding.index, 1);
});

test('after a note counts, the next is only listened for once the singer lets go', () => {
    const m = new C.SequenceMatcher([60, 62, 64]);
    assert.strictEqual(m.awaitingRelease, false);
    let t = sing(m, [60], { ms: 1000, gap: 0 });
    assert.strictEqual(m.index, 1);
    assert.strictEqual(m.awaitingRelease, true);       // still holding doh
    t = sing(m, [null], { ms: 160, gap: 0, start: t });
    assert.strictEqual(m.awaitingRelease, false);      // a breath lets go
    // Sliding straight to the next note lets go too.
    t = sing(m, [62, 64], { gap: 0, start: t });
    assert.deepStrictEqual(m.results, ['hit', 'hit', 'hit']);
});

test('a brief touch of the note after next does not skip ahead when skipHoldMs is longer', () => {
    // doh re doh mi: after re, a quick dip onto mi must not jump past the doh.
    const m = new C.SequenceMatcher([60, 62, 60, 64], { holdMs: 500, skipHoldMs: 1000 });
    let t = sing(m, [60, 62], { ms: 700, gap: 200 });
    assert.strictEqual(m.index, 2);
    t = sing(m, [64], { ms: 700, gap: 200, start: t });
    assert.strictEqual(m.index, 2);                    // still waiting for doh
    sing(m, [64], { ms: 1100, gap: 200, start: t });
    assert.deepStrictEqual(m.results, ['hit', 'hit', 'missed', 'hit']);   // held long enough: skips
});

test('doh and back going down: holding doh at the start does not count doh\'', () => {
    const { degrees } = C.anchorPattern('doh_down', false);
    const midis = degrees.map(d => 60 + C.degreeSemitones(d));
    const m = new C.SequenceMatcher(midis, { holdMs: 500 });
    const t = sing(m, [60], { ms: 2000, gap: 0 });
    assert.strictEqual(m.index, 1);
    sing(m, midis.slice(1), { ms: 700, start: t });
    assert.ok(m.results.every(r => r === 'hit'), m.results.join(' '));
});

test('doh and back: holding each doh a long time does not skip the next note', () => {
    for (const kind of ['doh_up', 'doh_down', 'top_doh']) {
        const { degrees } = C.anchorPattern(kind, false);
        const midis = degrees.map(d => 55 + C.degreeSemitones(d));
        const m = new C.SequenceMatcher(midis);
        sing(m, midis, { ms: 1500 });
        assert.ok(m.results.every(r => r === 'hit'), kind + ': ' + m.results.join(' '));
    }
});

test('free sing: places a sung pitch in the scale', () => {
    // D major, doh = D4 (62)
    let p = C.placeSungNote(69.2, 62, false);
    assert.strictEqual(p.name, 'soh');
    assert.strictEqual(p.rung, 4);
    assert.ok(Math.abs(p.offset - 0.2) < 1e-9);
    assert.strictEqual(p.drawMidi, 69);
    // Top doh, and a low voice an octave down still on the bottom rung
    assert.strictEqual(C.placeSungNote(74, 62, false).name, "doh'");
    assert.strictEqual(C.placeSungNote(74, 62, false).rung, 7);
    assert.strictEqual(C.placeSungNote(50, 62, false).rung, 0);
    assert.strictEqual(C.placeSungNote(86, 62, false).rung, 7);
    // An octave up, a scale note other than doh: same rung
    assert.strictEqual(C.placeSungNote(81, 62, false).rung, 4);
    // Between fa and soh (G#)
    p = C.placeSungNote(68, 62, false);
    assert.strictEqual(p.name, null);
    assert.deepStrictEqual(p.between, ['fa', 'soh']);
    assert.strictEqual(p.rung, null);
    assert.deepStrictEqual(C.placeSungNote(63, 62, false).between, ['doh', 're']);
    assert.deepStrictEqual(C.placeSungNote(72, 62, false).between, ['la', 'ti']);
    // Five-note mode: no top doh, la not on the ladder
    assert.strictEqual(C.placeSungNote(74, 62, true).rung, 0);
    assert.strictEqual(C.placeSungNote(74, 62, true).name, 'doh');
    p = C.placeSungNote(71, 62, true);
    assert.strictEqual(p.name, 'la');
    assert.strictEqual(p.rung, null);
});

test('free sing: counts each held note once, until let go', () => {
    const tr = new C.FreeSingTracker();
    const counted = [];
    let t = 0;
    const hold = (midi, ms) => {
        for (let e = 0; e < ms; e += 16) {
            const r = tr.update(midi === null ? null : C.placeSungNote(midi, 60, false), t);
            if (r) counted.push(r.name);
            t += 16;
        }
    };
    hold(60, 1000);          // doh, held long: counts once
    hold(null, 200);
    hold(64, 500);           // mi
    hold(67, 500);           // soh, no break (legato)
    hold(67.8, 500);         // 80 cents sharp: nearer G#, between soh and la: not counted
    hold(72, 500);           // doh'
    hold(72, 100);
    hold(60, 200);           // too short: not counted
    hold(null, 200);
    hold(64.6, 500);         // 60 cents sharp of mi -> nearer fa (65), 40 cents flat: fa
    assert.deepStrictEqual(counted, ['doh', 'mi', 'soh', "doh'", 'fa']);
});

test('free sing: the same note counts again after a breath', () => {
    const tr = new C.FreeSingTracker();
    let n = 0;
    let t = 0;
    for (const midi of [62, null, 62]) {
        for (let e = 0; e < 400; e += 16) {
            if (tr.update(midi === null ? null : C.placeSungNote(midi, 62, false), t)) n++;
            t += 16;
        }
    }
    assert.strictEqual(n, 2);
});
