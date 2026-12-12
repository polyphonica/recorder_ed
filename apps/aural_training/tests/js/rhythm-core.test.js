// Run: node --test apps/aural_training/tests/js/rhythm-core.test.js
const test = require('node:test');
const assert = require('node:assert');
const R = require('../../../../static/js/aural/rhythm-core.js');

function seeded(seed) {
    return function () {
        seed |= 0; seed = (seed + 0x6D2B79F5) | 0;
        let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}
const RUNS = 200;
const total = r => r.notes.reduce((a, n) => a + n.dur, 0);

// No note crosses a barline, and cells sit on whole beats.
function barsWhole(r) {
    let t = 0;
    for (const n of r.notes) {
        if (Math.floor(t / r.barLen) !== Math.floor((t + n.dur - 1) / r.barLen)) return false;
        t += n.dur;
    }
    let c = 0;
    for (const id of r.cells) {
        if (!R.fits(r.meter, c % r.barLen, R.CELLS[id].len)) return false;
        c += R.CELLS[id].len;
    }
    return true;
}

test('every rhythm keeps to its level', () => {
    for (const level of R.LEVELS) {
        const rand = seeded(level.n * 31);
        const meters = new Set(), cells = new Set();
        let withNew = 0;
        for (let k = 0; k < RUNS; k++) {
            const r = R.generate(level, { rand });
            const label = `level ${level.n} ${r.meter}: ${R.sig(r)}`;
            meters.add(r.meter);
            r.cells.forEach(c => cells.add(c));
            assert.ok(level.meters.includes(r.meter), label);
            assert.strictEqual(total(r), r.barLen * level.bars, label + ' bars');
            assert.ok(barsWhole(r), label + ' crosses a barline or a beat');
            assert.ok(R.valid(level, r), label + ' not valid');
            assert.ok(!r.notes[0].rest, label + ' starts with a rest');
            assert.ok(!r.notes[r.notes.length - 1].rest, label + ' ends with a rest');
            assert.ok(r.cells.every(c => level.cells.includes(c)), label + ' uses a cell from a later level');
            if (r.cells.some(c => level.adds.includes(c))) withNew++;
        }
        assert.deepStrictEqual([...meters].sort(), [...level.meters].sort(), `level ${level.n} meters`);
        if (level.n > 1) assert.ok(withNew > RUNS / 2, `level ${level.n}: new cells in ${withNew} of ${RUNS}`);
    }
});

test('levels add one thing at a time', () => {
    const has = (n, id) => R.LEVELS[n - 1].cells.includes(id);
    assert.ok(has(1, 'q') && has(1, 'h') && !has(1, 'qr') && !has(1, 'qq'));
    assert.ok(has(3, 'qr') && !has(2, 'qr'));
    assert.ok(has(4, 'qq') && !has(3, 'qq'));
    assert.ok(has(5, 'dq') && !has(4, 'dq'));
    assert.ok(has(6, 'ssss'));
    assert.deepStrictEqual(R.LEVELS[6].meters, ['6/8']);
    assert.ok(R.LEVELS[6].cells.every(c => R.CELLS[c].compound));
});

test('Which rhythm?: distinct lines, same meter and length, the right distance', () => {
    for (const level of R.LEVELS) {
        const rand = seeded(700 + level.n);
        for (let k = 0; k < 60; k++) {
            const q = R.whichQuestion(level, { rand });
            assert.strictEqual(q.lines.length, level.options);
            assert.ok(q.answer >= 0 && q.answer < q.lines.length);
            const sigs = new Set(q.lines.map(R.sig));
            assert.strictEqual(sigs.size, q.lines.length, 'lines differ');
            const answer = q.lines[q.answer];
            q.lines.forEach((line, i) => {
                assert.strictEqual(line.meter, answer.meter);
                assert.strictEqual(total(line), total(answer));
                assert.ok(barsWhole(line), R.sig(line));
                assert.ok(!line.notes[0].rest && !line.notes[line.notes.length - 1].rest);
                if (i === q.answer) return;
                const d = R.beatDiffs(line, answer);
                assert.ok(d >= 1, 'differs');
                if (level.distance === 'far') assert.ok(d >= 2, `far: ${d}`);
                if (level.distance === 'near') assert.ok(d <= R.METERS[answer.meter].beats, `near: ${d} beats (one span, at most a bar)`);
            });
        }
    }
});

test('Spot the change: one change inside whole beats, never the first or last note', () => {
    for (const level of R.LEVELS) {
        const rand = seeded(900 + level.n);
        for (let k = 0; k < RUNS; k++) {
            const q = R.changeQuestion(level, { rand });
            const w = q.written, p = q.played;
            const label = `level ${level.n}: ${R.sig(w)} -> ${R.sig(p)}`;
            assert.strictEqual(total(w), total(p), label);
            assert.notStrictEqual(R.sig(w), R.sig(p), label);
            assert.ok(barsWhole(p), label);
            assert.ok(q.indices.length >= 1, label);
            assert.ok(!q.indices.includes(0) && !q.indices.includes(w.notes.length - 1), label + ' first/last');
            // Everything outside the changed span sounds the same.
            const span = q.indices.map(i => { let t = 0; for (let k2 = 0; k2 < i; k2++) t += w.notes[k2].dur; return [t, t + w.notes[i].dur]; });
            const from = Math.min(...span.map(s => s[0])), to = Math.max(...span.map(s => s[1]));
            const onsetsOutside = r => { const out = []; let t = 0; r.notes.forEach(n => { if (t < from || t >= to) out.push(t + (n.rest ? 'r' : '')); t += n.dur; }); return out.join(' '); };
            assert.strictEqual(onsetsOutside(w), onsetsOutside(p), label + ' changed outside the span');
            // A span is at most two beats, or a whole bar.
            const len = to - from;
            assert.ok(len <= 2 * w.beatLen || len === w.barLen, label + ' span ' + len);
        }
    }
});

// Simulated taps for a rhythm at a tempo, with the learner's tempo ratio,
// jitter (ms) and a delay.
function tapsFor(r, msPerSemi, { ratio = 1, jitter = 0, delay = 0, rand = Math.random } = {}) {
    return R.onsets(r).map(o => 1000 + delay + o.at * msPerSemi * ratio + (rand() * 2 - 1) * jitter);
}

test('Tap it back: marking', () => {
    const level = R.LEVELS[4];
    const rand = seeded(42);
    for (let k = 0; k < 100; k++) {
        const r = R.generate(level, { rand });
        const ms = R.secPerSemi(r.meter, 76) * 1000;
        const on = R.onsets(r).map(o => o.at);
        const n = on.length;
        // Exact, jittery, delayed, a little slow or fast: all right.
        for (const opts of [{}, { jitter: 40, rand }, { delay: 250 }, { ratio: 1.15, jitter: 20, rand }, { ratio: 0.87, jitter: 20, rand }]) {
            const m = R.markTaps(on, tapsFor(r, ms, opts), ms, r.beatLen);
            assert.ok(m.right, `${R.sig(r)} ${JSON.stringify(opts)}: ${JSON.stringify(m)}`);
            assert.strictEqual(m.tempo, 'ok');
        }
        // A missed note: that one wrong, the rest right.
        const taps = tapsFor(r, ms);
        const miss = 1 + Math.floor(rand() * (n - 1));
        const m1 = R.markTaps(on, taps.filter((_, i) => i !== miss), ms, r.beatLen);
        assert.ok(!m1.right);
        assert.strictEqual(m1.hits.filter(h => !h).length, 1, `missed ${miss}: ${JSON.stringify(m1.hits)}`);
        assert.strictEqual(m1.hits[miss], false);
        // An extra tap halfway between two notes: reported as extra, notes still right.
        const j = Math.floor(rand() * (n - 1));
        const between = (taps[j] + taps[j + 1]) / 2;
        if (taps[j + 1] - taps[j] >= ms * 8) {
            const m2 = R.markTaps(on, [...taps.slice(0, j + 1), between, ...taps.slice(j + 1)], ms, r.beatLen);
            assert.ok(!m2.right);
            assert.strictEqual(m2.extra.length, 1);
            assert.ok(m2.hits.every(Boolean), JSON.stringify(m2));
        }
        // One note a quaver early: that note wrong.
        if (n >= 3) {
            const late = taps.slice();
            late[n - 2] -= ms * 2;
            if (on[n - 2] - on[n - 3] > 4) {
                const m3 = R.markTaps(on, late, ms, r.beatLen);
                assert.strictEqual(m3.hits[n - 2], false, JSON.stringify(m3));
                assert.ok(m3.offsets[n - 2] < 0, 'early');
            }
        }
    }
    // Much too slow is reported.
    const r = R.generate(R.LEVELS[0], { rand });
    const ms = R.secPerSemi(r.meter, 76) * 1000;
    const slow = R.markTaps(R.onsets(r).map(o => o.at), tapsFor(r, ms, { ratio: 1.6 }), ms, r.beatLen);
    assert.strictEqual(slow.tempo, 'slow');
    assert.ok(!slow.right);
    // No taps at all.
    assert.ok(!R.markTaps([0, 4, 8], [], ms, 4).right);
});

test('Tap it back: 6/8', () => {
    const rand = seeded(68);
    for (let k = 0; k < 50; k++) {
        const r = R.generate(R.LEVELS[6], { rand });
        const ms = R.secPerSemi('6/8', 76) * 1000;
        const m = R.markTaps(R.onsets(r).map(o => o.at), tapsFor(r, ms, { jitter: 30, rand }), ms, r.beatLen);
        assert.ok(m.right, R.sig(r));
    }
});

test('Feel the beat: feedback', () => {
    const beats = Array.from({ length: 16 }, (_, i) => 1000 + i * 600);
    assert.deepStrictEqual(R.beatFeedback(beats.slice(4).map(t => t + 30), beats), { withBeat: 8, of: 8, pace: 'steady' });
    assert.strictEqual(R.beatFeedback(beats.filter((_, i) => i % 2 === 0), beats).pace, 'half');
    assert.strictEqual(R.beatFeedback(Array.from({ length: 12 }, (_, i) => 1000 + i * 760), beats).pace, 'slower');
    assert.strictEqual(R.beatFeedback([], beats).pace, 'none');
    assert.strictEqual(R.beatsAnswer('6/8'), 2);
    assert.strictEqual(R.beatsAnswer('3/4'), 3);
    R.BEAT_LEVELS.forEach(l => l.meters.forEach(m => assert.ok(l.answers.includes(R.beatsAnswer(m)))));
});

// No dotted-crotchet beat starts quaver then crotchet.
function noQuaverCrotchet(r) {
    let t = 0;
    return r.notes.every((n, i) => {
        const bad = t % 6 === 0 && n.dur === 2 && r.notes[i + 1].dur !== 2;
        t += n.dur;
        return !bad;
    });
}

test('Tap it back: levels 6 and 7 are two bars, and 6/8 beats never split quaver-crotchet', () => {
    const rand = seeded(7);
    [6, 7].forEach(n => {
        const tap = R.levelFor(n, 'tap');
        assert.strictEqual(tap.bars, 2);
        for (let k = 0; k < RUNS; k++) {
            const r = R.generate(tap, { rand });
            assert.strictEqual(total(r), r.barLen * 2, R.sig(r));
            if (n === 7) assert.ok(noQuaverCrotchet(r), R.sig(r));
        }
    });
    assert.strictEqual(R.levelFor(5, 'tap'), R.levelFor(5));
});

test('Which rhythm? and Spot the change keep four bars at levels 6 and 7, with quaver-crotchet in 6/8', () => {
    const rand = seeded(9);
    [6, 7].forEach(n => {
        ['which', 'change'].forEach(activity => assert.strictEqual(R.levelFor(n, activity).bars, 4));
    });
    assert.ok(R.levelFor(7, 'which').cells.includes('qc'));
    let seen = false;
    for (let k = 0; k < RUNS && !seen; k++) seen = !noQuaverCrotchet(R.generate(R.levelFor(7, 'change'), { rand }));
    assert.ok(seen, 'quaver-crotchet appears at level 7');
});
