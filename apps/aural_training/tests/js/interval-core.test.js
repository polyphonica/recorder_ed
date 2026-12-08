// Run: node --test apps/aural_training/tests/js/interval-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const I = require('../../../../static/js/aural/interval-core.js');

const KEYS = Object.keys(I.INTERVALS);
const seq = (...values) => { let i = 0; return () => values[i++ % values.length]; };

test('every interval has questions in both clefs, for both kinds of starting note', () => {
    for (const k of KEYS) for (const clef of ['treble', 'bass']) for (const start of ['natural', 'any']) {
        assert.ok(I.candidates(k, clef, start).length > 0, `${k} ${clef} ${start}`);
    }
});

test('both notes stay inside the clef range, spelled correctly', () => {
    for (const k of KEYS) {
        const [steps, semis] = I.INTERVALS[k];
        for (const clef of ['treble', 'bass']) for (const start of ['natural', 'any']) {
            for (const { low, high } of I.candidates(k, clef, start)) {
                assert.ok(low.midi >= I.RANGES[clef].low && high.midi <= I.RANGES[clef].high, `${k} ${clef} ${low.vex}`);
                assert.strictEqual(high.midi - low.midi, semis);
                assert.strictEqual(high.absStep - low.absStep, steps);
                assert.ok(Math.abs(high.acc) <= 1, `${low.name}-${high.name}`);
                if (start === 'natural') assert.strictEqual(low.acc, 0);
            }
        }
    }
});

test('limits: treble C4 to A5, bass E2 to C4', () => {
    const lows = I.candidates('P8', 'treble', 'natural').map(c => c.low.vex);
    assert.strictEqual(lows[0], 'c/4');
    assert.ok(!lows.includes('b/4'));                      // B4 up an octave is B5, above A5
    const bass = I.candidates('m2', 'bass', 'natural').map(c => c.low.vex);
    assert.strictEqual(bass[0], 'e/2');
    assert.ok(!bass.includes('c/4'));
});

test('spelling: a minor 3rd from D is F, a major 3rd F sharp', () => {
    const d = I.rootPitch(1, 0, 4);
    assert.strictEqual(I.above(d, 'm3').name, 'F');
    assert.strictEqual(I.above(d, 'M3').name, 'F♯');
    assert.strictEqual(I.above(I.rootPitch(2, -1, 4), 'M7').name, 'D');
});

test('questions follow the settings', () => {
    const settings = { clef: 'bass', start_notes: 'natural', play_up: false, play_down: true, play_together: false };
    for (let i = 0; i < 50; i++) {
        const q = I.makeQuestion('P5', settings);
        assert.strictEqual(q.clef, 'bass');
        assert.strictEqual(q.direction, 'descending');
        assert.deepStrictEqual(I.playOrder(q).map(p => p.midi), [q.high.midi, q.low.midi]);
    }
    const mixed = { ...settings, clef: 'mixed', play_up: true, play_together: true };
    assert.strictEqual(I.makeQuestion('P5', mixed, seq(0.1, 0, 0)).clef, 'treble');
    assert.strictEqual(I.makeQuestion('P5', mixed, seq(0.9, 0, 0)).clef, 'bass');
    assert.deepStrictEqual(I.directionsFrom({}), ['ascending']);
    assert.strictEqual(I.makeQuestion('M3', settings, Math.random, 'harmonic').direction, 'harmonic');
});

test('hear the scale: major scale, with the minor note in place of the top note', () => {
    const q = { interval: 'm3', low: I.rootPitch(0, 0, 4) };
    q.high = I.above(q.low, 'm3');
    const s = I.scaleToTop(q);
    assert.deepStrictEqual(s.notes.map(p => p.name), ['C', 'D', 'E♭']);
    assert.strictEqual(s.scaleTop.name, 'E');
    assert.ok(s.altered);
    const expected = { m2: ['C', 'D♭'], m6: ['C', 'D', 'E', 'F', 'G', 'A♭'], m7: ['C', 'D', 'E', 'F', 'G', 'A', 'B♭'] };
    for (const [key, names] of Object.entries(expected)) {
        const m = { interval: key, low: q.low, high: I.above(q.low, key) };
        assert.deepStrictEqual(I.scaleToTop(m).notes.map(p => p.name), names, key);
    }
    const p5 = { interval: 'P5', low: q.low, high: I.above(q.low, 'P5') };
    assert.deepStrictEqual(I.scaleToTop(p5).notes.map(p => p.name), ['C', 'D', 'E', 'F', 'G']);
});

test('explanations count letter names', () => {
    const low = I.rootPitch(0, 0, 4);
    const q = (k, direction) => ({ interval: k, low, high: I.above(low, k), direction });
    assert.strictEqual(I.explain(q('P5', 'ascending')),
        "C up to G. Count the letter names from the bottom: C D E F G = 5, so it's a 5th. G is the 5th in C major, so it's a perfect 5th.");
    assert.match(I.explain(q('m3', 'descending')), /^E♭ down to C\..*C D E = 3.*E♭ is a semitone lower than E, the 3rd in C major, so it's a minor 3rd\.$/);
    assert.match(I.explain(q('P8', 'harmonic')), /C and C together.*= 8, so it's an octave\./);
    assert.strictEqual(I.intervalName('m6'), 'Minor 6th');
    assert.strictEqual(I.intervalName('P8'), 'Octave');
});

test('test round: 10 questions from the level, each new interval at least 3 times', () => {
    const level4 = ['P5', 'P8', 'P4', 'M3', 'm3'];
    for (let t = 0; t < 200; t++) {
        const round = I.buildTestRound(['m3'], level4);
        assert.strictEqual(round.length, 10);
        assert.ok(round.every(k => level4.includes(k)));
        assert.ok(round.filter(k => k === 'm3').length >= 3);
    }
    for (let t = 0; t < 200; t++) {
        const round = I.buildTestRound(['P5', 'P8'], ['P5', 'P8']);
        assert.ok(round.filter(k => k === 'P5').length >= 3 && round.filter(k => k === 'P8').length >= 3);
    }
});

test('test round: the new interval is shuffled in, not all at the start', () => {
    const level9 = ['P5', 'P8', 'P4', 'M3', 'm3', 'M6', 'M2', 'm6', 'm2', 'M7'];
    const starts = new Set();
    for (let t = 0; t < 50; t++) starts.add(I.buildTestRound(['M7'], level9).slice(0, 3).join());
    assert.ok(starts.size > 1);
    assert.ok(!starts.has(undefined));
});
