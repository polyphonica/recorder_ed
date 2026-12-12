// Run: node --test apps/aural_training/tests/js/melody-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const M = require('../../../../static/js/aural/melody-core.js');
const CC = require('../../../../static/js/aural/cadence-core.js');

// Seeded random numbers, so a failure can be repeated.
function seeded(seed) {
    return function () {
        seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
        let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

const ALL_LEVELS = [...M.LEVELS, ...M.LEVELS2];
const RUNS = 150;
const mod = (n, m) => ((n % m) + m) % m;

test('every melody keeps to its level', () => {
    for (const level of ALL_LEVELS) {
        const rand = seeded(level.n * 100 + level.stage);
        const meters = new Set();
        for (let r = 0; r < RUNS; r++) {
            const m = M.generate(level, { rand });
            const ss = m.notes.map(n => n.s);
            const label = `stage ${level.stage} level ${level.n}: ${M.sig(m)}`;
            meters.add(m.meter);
            assert.ok(level.meters.includes(m.meter), label);
            assert.ok(M.valid(level, m), label + ' not valid');
            assert.ok(ss.every(s => s >= level.low && s <= level.high), label + ' out of range');
            assert.ok(Math.max(...ss) - Math.min(...ss) <= level.span, label + ' span');
            assert.ok(level.starts.includes(ss[0]), label + ' start');
            assert.ok(level.ends.includes(ss[ss.length - 1]), label + ' end');
            assert.ok(ss.length >= level.minNotes && ss.length <= level.maxNotes, label + ' note count');
            // Fills exactly the level's number of bars.
            const total = m.notes.reduce((a, n) => a + n.dur, 0);
            assert.strictEqual(total, m.barLen * level.bars, label + ' bars');
            // Every bar is full: no note crosses a barline.
            let t = 0;
            for (const n of m.notes) {
                const barEnd = (Math.floor(t / m.barLen) + 1) * m.barLen;
                assert.ok(t + n.dur <= barEnd, label + ' note crosses a barline');
                t += n.dur;
            }
            // Leaps.
            for (let i = 1; i < ss.length; i++) {
                const d = Math.abs(ss[i] - ss[i - 1]);
                if (level.leaps === 'none') assert.ok(d <= 1, label + ' leap at level without leaps');
                assert.ok(d <= Math.max(level.maxLeap, 1), label + ' leap too big');
                if (level.leaps === 'triad' && d >= 2) {
                    assert.ok([0, 2, 4].includes(mod(ss[i], 7)) && [0, 2, 4].includes(mod(ss[i - 1], 7)), label + ' leap outside doh-mi-soh');
                }
                assert.ok(!M.awkward(ss[i - 1], ss[i], level.mode), label + ' awkward step');
            }
            // Never the same note three times running.
            for (let i = 2; i < ss.length; i++) assert.ok(!(ss[i] === ss[i - 1] && ss[i] === ss[i - 2]), label + ' three repeats');
        }
        assert.deepStrictEqual([...meters].sort(), [...level.meters].sort(), `level ${level.n} uses every time signature`);
    }
});

test('rhythm tiers: plain levels have only crotchets and longer', () => {
    for (const level of M.LEVELS) {
        const rand = seeded(7 + level.n);
        for (let r = 0; r < RUNS; r++) {
            const durs = M.generate(level, { rand }).notes.map(n => n.dur);
            if (level.rhythm === 'plain') assert.ok(durs.every(d => d >= 4), `level ${level.n}: ${durs}`);
            if (level.rhythm !== 'dotted') assert.ok(durs.every(d => d !== 6 && d !== 3), `level ${level.n} dotted: ${durs}`);
            assert.ok(durs[durs.length - 1] >= 8, `level ${level.n}: ends on a long note`);
        }
    }
});

test('level 1 is doh, re and mi only, steps, starting and ending on doh', () => {
    const rand = seeded(1);
    for (let r = 0; r < RUNS; r++) {
        const ss = M.generate(M.LEVELS[0], { rand }).notes.map(n => n.s);
        assert.ok(ss.every(s => s >= 0 && s <= 2));
        assert.strictEqual(ss[0], 0);
        assert.strictEqual(ss[ss.length - 1], 0);
    }
});

test('Which line?: the right number of different lines, one of them the answer', () => {
    for (const level of ALL_LEVELS) {
        const rand = seeded(300 + level.n);
        for (let r = 0; r < 60; r++) {
            const q = M.whichLineQuestion(level, { rand });
            assert.strictEqual(q.lines.length, level.options);
            assert.ok(q.answer >= 0 && q.answer < q.lines.length);
            const sigs = q.lines.map(M.sig);
            assert.strictEqual(new Set(sigs).size, sigs.length, 'lines all different');
            for (const line of q.lines) {
                assert.ok(M.valid(level, line), `level ${level.n}: ${M.sig(line)}`);
                assert.strictEqual(line.meter, q.lines[q.answer].meter);
                if (level.distance !== 'far') assert.strictEqual(line.notes.length, q.lines[q.answer].notes.length);
            }
            const answer = q.lines[q.answer];
            for (const line of q.lines) {
                if (line === answer) continue;
                if (level.distance === 'far') {
                    assert.notStrictEqual(M.contour(line), M.contour(answer), 'far: different shape');
                    continue;
                }
                const diffs = line.notes.filter((n, i) => n.s !== answer.notes[i].s || n.dur !== answer.notes[i].dur).length;
                if (level.distance === 'mid') assert.ok(diffs >= 1 && diffs <= 2, `mid: ${diffs} notes differ`);
                if (level.distance === 'near') assert.ok(diffs >= 1 && diffs <= 2, `near: ${diffs} notes differ`);
            }
        }
    }
});

test('Spot the change: exactly one change, never the first or last note', () => {
    for (const level of ALL_LEVELS) {
        const rand = seeded(500 + level.n);
        const kinds = new Set();
        for (let r = 0; r < RUNS; r++) {
            const q = M.spotChangeQuestion(level, { rand });
            kinds.add(q.kind);
            const w = q.written.notes, p = q.played.notes;
            assert.strictEqual(w.length, p.length);
            assert.ok(M.valid(level, q.played));
            const diff = w.map((n, i) => (n.s !== p[i].s || n.dur !== p[i].dur) ? i : -1).filter(i => i >= 0);
            assert.deepStrictEqual(diff, q.indices, `level ${level.n} ${q.kind}`);
            assert.ok(!diff.includes(0) && !diff.includes(w.length - 1), 'first and last note unchanged');
            if (q.kind === 'pitch') {
                assert.strictEqual(diff.length, 1);
                assert.strictEqual(w[diff[0]].dur, p[diff[0]].dur);
            } else {
                // Two neighbouring notes swap lengths; pitches unchanged.
                assert.strictEqual(diff.length, 2);
                assert.deepStrictEqual(w.map(n => n.s), p.map(n => n.s));
            }
            assert.strictEqual(q.askKind, level.rhythm !== 'plain');
        }
        if (level.rhythm === 'plain') assert.deepStrictEqual([...kinds], ['pitch']);
        else assert.deepStrictEqual([...kinds].sort(), ['pitch', 'rhythm'], `level ${level.n} has both kinds`);
    }
});

test('spelling: notes match the key, written in the clef', () => {
    const rand = seeded(9);
    for (const mode of ['major', 'minor']) {
        const levels = mode === 'major' ? M.LEVELS : M.LEVELS2;
        for (const k of CC.KEYS[mode]) {
            const key = CC.keyFor(k.id, mode);
            for (const level of levels) {
                const m = M.generate(level, { rand });
                for (const clef of ['treble', 'bass']) {
                    const notes = M.realise(m, key, clef);
                    const [lo, hi] = clef === 'treble' ? [57, 84] : [38, 64];
                    notes.forEach((n, i) => {
                        assert.ok(n.midi >= lo && n.midi <= hi, `${CC.keyLabel(key)} ${clef}: ${n.name} (${n.midi})`);
                        // Pitch above the tonic matches the scale step.
                        assert.strictEqual(mod(n.midi - key.pc, 12), mod(M.semis(m.notes[i].s, mode), 12), n.name);
                        assert.ok(Math.abs(n.acc) <= 1 || (mode === 'minor'), `${n.name}: double accidental`);
                        assert.ok(n.vexDur, 'has a VexFlow duration');
                    });
                    // Intervals between notes are kept (one octave shift for the whole line).
                    for (let i = 1; i < notes.length; i++) {
                        assert.strictEqual(notes[i].midi - notes[i - 1].midi, M.semis(m.notes[i].s, mode) - M.semis(m.notes[i - 1].s, mode));
                    }
                }
            }
        }
    }
});

test('spelling examples', () => {
    const c = CC.keyFor('C', 'major');
    const m = { meter: '4/4', barLen: 16, notes: [0, 1, 2, 4, -3, 7].map(s => ({ s, dur: 4 })) };
    assert.deepStrictEqual(M.realise(m, c, 'treble', 1).map(n => n.name), ['C4', 'D4', 'E4', 'G4', 'G3', 'C5']);
    assert.deepStrictEqual(M.realise(m, c).map(n => n.solfa), ['doh', 're', 'mi', 'soh', 'soh,', "doh'"]);
    const fs = CC.keyFor('F#', 'minor');
    const mm = { meter: '4/4', barLen: 16, notes: [0, -1, 0, 2].map(s => ({ s, dur: 4 })) };
    const names = M.realise(mm, fs, 'treble', 2).map(n => n.name);
    assert.deepStrictEqual(names, ['F♯4', 'E♯4', 'F♯4', 'A4']);
    assert.deepStrictEqual(M.realise(mm, fs).map(n => n.solfa), ['la', 'si,', 'la', 'doh']);
});

test('sound: Sing mode keys sit near the learner\'s doh', () => {
    const rand = seeded(11);
    for (const mode of ['major', 'minor']) {
        for (let tonic = 43; tonic <= 67; tonic++) {
            for (let r = 0; r < 10; r++) {
                const k = M.singKeyNear(tonic, mode, rand);
                assert.ok(k, `a key near ${tonic}`);
                assert.ok(Math.abs(k.tonicMidi - tonic) <= 3);
                assert.strictEqual(mod(k.tonicMidi, 12), CC.keyFor(k.keyId, mode).pc);
            }
        }
    }
    const m = { notes: [0, 2, 4, -3].map(s => ({ s, dur: 4 })) };
    assert.deepStrictEqual(M.soundMidis(m, 'major', 60), [60, 64, 67, 55]);
    assert.deepStrictEqual(M.soundMidis({ notes: [{ s: -1 }, { s: 2 }] }, 'minor', 57), [56, 60]);
});

test('tempo', () => {
    assert.strictEqual(M.durSeconds(4, 60), 1);
    assert.strictEqual(M.durSeconds(8, 120), 1);
    assert.strictEqual(M.durSeconds(6, 60), 1.5);
});
