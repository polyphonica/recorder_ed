/*
 * Rhythm: levels, a rhythm generator, the wrong lines for "Which rhythm?",
 * the one change for "Spot the change", marking for "Tap it back" and
 * feedback for "Feel the beat".
 * Pure logic (no DOM or audio), so it can be tested in Node.
 * Exposes window.RhythmCore in the browser, module.exports in Node.
 *
 * A rhythm is { level, meter, barLen, beatLen, notes: [{ dur, rest, cell }] }:
 *   dur  length in semiquavers (crotchet = 4, dotted crotchet = 6)
 *   rest true for a rest
 *   cell which cell (a group of whole beats) the note belongs to
 * It is built from cells, each filling one or more whole beats, so a change
 * or a difference always sits inside whole beats.
 */
(function (root) {
    'use strict';

    const METERS = {
        '4/4': { beats: 4, beatLen: 4, barLen: 16, compound: false },
        '3/4': { beats: 3, beatLen: 4, barLen: 12, compound: false },
        '2/4': { beats: 2, beatLen: 4, barLen: 8, compound: false },
        '6/8': { beats: 2, beatLen: 6, barLen: 12, compound: true },
    };

    // Cells: [dur, rest?] lists. `end`: may finish a rhythm.
    const CELLS = {
        // simple time (beat = crotchet)
        q: { notes: [[4]], end: true },
        h: { notes: [[8]], end: true },
        dh: { notes: [[12]], end: true },
        w: { notes: [[16]], end: true },
        qr: { notes: [[4, true]] },
        hr: { notes: [[8, true]] },
        qq: { notes: [[2], [2]] },
        dq: { notes: [[6], [2]] },
        ssss: { notes: [[1], [1], [1], [1]] },
        qss: { notes: [[2], [1], [1]] },
        ssq: { notes: [[1], [1], [2]] },
        // compound time (beat = dotted crotchet)
        c6: { notes: [[6]], end: true, compound: true },
        cq: { notes: [[4], [2]], compound: true },
        qc: { notes: [[2], [4]], compound: true },
        qqq: { notes: [[2], [2], [2]], compound: true },
        c12: { notes: [[12]], end: true, compound: true },
        c6r: { notes: [[6, true]], compound: true },
    };
    Object.values(CELLS).forEach(c => { c.len = c.notes.reduce((a, n) => a + n[0], 0); c.rest = c.notes.every(n => n[1]); });

    /*
     * The level ladder (agreed 12 Dec 2026), shared by Tap it back, Which
     * rhythm? and Spot the change. `adds`: the cells new at this level.
     * options: lines in Which rhythm?; distance: how alike the wrong lines are.
     */
    const LADDER = [
        { title: 'Crotchets and minims', short: 'crotchets, minims', adds: ['q', 'h'], meters: ['4/4'], bars: 2, options: 3, distance: 'far', minNotes: 3, maxNotes: 8 },
        { title: 'Three and two beats in a bar', short: '3/4 and 2/4', adds: ['dh', 'w'], meters: ['4/4', '3/4', '2/4'], bars: 2, options: 3, distance: 'far', minNotes: 3, maxNotes: 8 },
        { title: 'Rests', short: 'rests', adds: ['qr', 'hr'], meters: ['4/4', '3/4', '2/4'], bars: 2, options: 3, distance: 'far', minNotes: 3, maxNotes: 8 },
        { title: 'Quavers', short: 'quavers', adds: ['qq'], meters: ['4/4', '3/4', '2/4'], bars: 2, options: 4, distance: 'mid', minNotes: 4, maxNotes: 12 },
        { title: 'Dotted crotchets', short: 'dotted crotchets', adds: ['dq'], meters: ['4/4', '3/4', '2/4'], bars: 2, options: 4, distance: 'mid', minNotes: 4, maxNotes: 12 },
        // tap: Tap it back's own version (user, 12 Dec 2026): four bars are too
        // long to tap back for younger pupils, and in 6/8 a beat splits only as
        // crotchet-quaver or three quavers (quaver-crotchet is too advanced).
        // Which rhythm? and Spot the change keep four bars and every cell.
        { title: 'Semiquavers', short: 'semiquavers', adds: ['ssss', 'qss', 'ssq'], meters: ['4/4', '3/4', '2/4'], bars: 4, options: 4, distance: 'near', minNotes: 7, maxNotes: 24,
          tap: { bars: 2, minNotes: 4, maxNotes: 16 } },
        { title: 'Six-eight time', short: '6/8', adds: ['c6', 'cq', 'qc', 'qqq', 'c12', 'c6r'], meters: ['6/8'], bars: 4, options: 4, distance: 'near', minNotes: 6, maxNotes: 20,
          tap: { bars: 2, minNotes: 3, maxNotes: 12, without: ['qc'] } },
    ];
    const LEVELS = LADDER.map((l, i) => {
        const simple = LADDER.slice(0, i + 1).flatMap(x => x.adds).filter(c => !CELLS[c].compound);
        const compound = LADDER.slice(0, i + 1).flatMap(x => x.adds).filter(c => CELLS[c].compound);
        return Object.assign({ n: i + 1, cells: l.meters.includes('6/8') ? compound : simple }, l);
    });

    /*
     * Feel the beat (its own ladder). accent: how much louder the first beat
     * is; bpm: the beat's tempo range. Answers are 2, 3 or 4 beats in a bar;
     * 6/8 counts as 2 (two dotted-crotchet beats), as in ABRSM.
     */
    const BEAT_LEVELS = [
        { n: 1, title: 'Two or three time', short: '2 or 3', meters: ['2/4', '3/4'], answers: [2, 3], accent: 'strong', bpm: [80, 100], bars: 8 },
        { n: 2, title: 'Two, three or four time', short: '2, 3 or 4', meters: ['2/4', '3/4', '4/4'], answers: [2, 3, 4], accent: 'strong', bpm: [76, 104], bars: 8 },
        { n: 3, title: 'Lighter accents, more tempos', short: 'lighter accents', meters: ['2/4', '3/4', '4/4'], answers: [2, 3, 4], accent: 'light', bpm: [60, 132], bars: 8 },
        { n: 4, title: 'Six-eight time too', short: 'with 6/8', meters: ['2/4', '3/4', '4/4', '6/8'], answers: [2, 3, 4], accent: 'light', bpm: [56, 126], bars: 8 },
    ];
    const beatsAnswer = meter => METERS[meter].beats;

    function pick(list, rand) {
        return list[Math.floor(rand() * list.length)];
    }

    // A level as an activity uses it: Tap it back has its own version of some.
    function levelFor(n, activity) {
        const level = LEVELS[Math.min(Math.max(n, 1), LEVELS.length) - 1];
        if (activity !== 'tap' || !level.tap) return level;
        const without = level.tap.without || [];
        const keep = c => !without.includes(c);
        return Object.assign({}, level, level.tap, { cells: level.cells.filter(keep), adds: level.adds.filter(keep) });
    }

    // ---------------------------------------------------------------- Building

    // May a cell of `len` semiquavers start `at` semiquavers into a bar?
    // Two-beat cells start on a strong beat (no syncopation); longer ones on
    // the first beat.
    function fits(meter, at, len) {
        const m = METERS[meter];
        if (at + len > m.barLen || len % m.beatLen) return false;
        const beat = at / m.beatLen, span = len / m.beatLen;
        if (span === 1) return true;
        if (span === 2) return meter === '4/4' ? beat % 2 === 0 : meter === '3/4' ? beat <= 1 : beat === 0;
        return beat === 0;
    }

    function build(level, meter, cellIds) {
        const m = METERS[meter];
        const notes = [];
        cellIds.forEach((id, c) => CELLS[id].notes.forEach(([dur, rest]) => notes.push({ dur, rest: !!rest, cell: c })));
        return { level: level.n, meter, barLen: m.barLen, beatLen: m.beatLen, cells: cellIds.slice(), notes };
    }

    // Every way to fill `len` semiquavers from `at` (bar position) with the level's cells.
    function fillings(level, meter, at, len, limit = 200) {
        const out = [];
        const barLen = METERS[meter].barLen;
        (function go(pos, acc) {
            if (out.length >= limit) return;
            if (pos === at + len) { out.push(acc.slice()); return; }
            for (const id of level.cells) {
                const c = CELLS[id];
                if (pos + c.len > at + len || !fits(meter, pos % barLen, c.len)) continue;
                acc.push(id); go(pos + c.len, acc); acc.pop();
            }
        })(at, []);
        return out;
    }

    // A rhythm that reads well: starts with a note, ends on a note that may
    // end, no two rests running, at most one rest per bar, note count in range.
    function valid(level, r) {
        const ids = r.cells;
        if (!ids.length) return false;
        if (r.notes[0].rest) return false;
        if (!CELLS[ids[ids.length - 1]].end) return false;
        for (let i = 1; i < r.notes.length; i++) if (r.notes[i].rest && r.notes[i - 1].rest) return false;
        const rests = r.notes.filter(n => n.rest).length;
        const bars = r.notes.reduce((a, n) => a + n.dur, 0) / r.barLen;
        if (rests > Math.ceil(bars / 2)) return false;
        const count = r.notes.filter(n => !n.rest).length;
        return count >= level.minNotes && count <= level.maxNotes;
    }

    // A random rhythm for the level. A level past the first usually uses one
    // of the cells it adds, so each level sounds new.
    function generate(level, opts = {}) {
        const rand = opts.rand || Math.random;
        const meter = opts.meter || pick(level.meters, rand);
        const m = METERS[meter];
        const wantNew = level.n > 1 && rand() < 0.75;
        for (let tries = 0; tries < 400; tries++) {
            const ids = [];
            for (let b = 0; b < level.bars; b++) {
                let pos = 0;
                while (pos < m.barLen) {
                    const options = level.cells.filter(id => fits(meter, pos, CELLS[id].len));
                    const id = pick(options, rand);
                    ids.push(id);
                    pos += CELLS[id].len;
                }
            }
            const r = build(level, meter, ids);
            if (!valid(level, r)) continue;
            if (wantNew && tries < 300 && !ids.some(id => level.adds.includes(id))) continue;
            return r;
        }
        throw new Error('No rhythm for level ' + level.n + ' ' + meter);
    }

    const sig = r => r.notes.map(n => n.dur + (n.rest ? 'r' : '')).join(' ');

    // Where each cell starts (semiquavers from the beginning).
    function cellStarts(r) {
        const starts = [];
        let t = 0;
        r.cells.forEach(id => { starts.push(t); t += CELLS[id].len; });
        return starts;
    }

    /*
     * Replace a run of whole cells (one beat, two beats or a bar, never the
     * first or last cell) with a different filling. Returns the new rhythm
     * and the indices of the written notes inside the changed span.
     */
    function changeSpan(level, r, rand, avoidCells = []) {
        const m = METERS[r.meter];
        const starts = cellStarts(r);
        const total = starts.length ? starts[starts.length - 1] + CELLS[r.cells[r.cells.length - 1]].len : 0;
        const spans = [];
        for (let a = 1; a < r.cells.length - 1; a++) {
            for (let b = a; b < r.cells.length - 1; b++) {
                const at = starts[a], end = starts[b] + CELLS[r.cells[b]].len;
                const len = end - at;
                if (Math.floor(at / m.barLen) !== Math.floor((end - 1) / m.barLen)) break;
                if (len > m.barLen) break;
                const beats = len / m.beatLen;
                if (beats > 2 && len !== m.barLen) continue;
                let overlap = false;
                for (let k = a; k <= b; k++) if (avoidCells.includes(k)) overlap = true;
                if (!overlap && end < total) spans.push([a, b]);
            }
        }
        for (let tries = 0; tries < 30 && spans.length; tries++) {
            const [a, b] = pick(spans, rand);
            const at = starts[a];
            const len = starts[b] + CELLS[r.cells[b]].len - at;
            const was = r.cells.slice(a, b + 1).join(',');
            const choices = fillings(level, r.meter, at % m.barLen, len).filter(f => f.join(',') !== was);
            if (!choices.length) continue;
            const fill = pick(choices, rand);
            const ids = [...r.cells.slice(0, a), ...fill, ...r.cells.slice(b + 1)];
            const out = build(level, r.meter, ids);
            if (!valid(Object.assign({}, level, { minNotes: 2, maxNotes: 99 }), out)) continue;
            const writtenIdx = r.notes.map((n, i) => (n.cell >= a && n.cell <= b ? i : -1)).filter(i => i >= 0);
            const newCells = fill.map((_, k) => a + k);
            return { rhythm: out, indices: writtenIdx, cells: newCells, spanCells: [a, b] };
        }
        return null;
    }

    // How many beats differ between two rhythms of the same meter and length.
    function beatDiffs(x, y) {
        const total = x.notes.reduce((a, n) => a + n.dur, 0);
        const beatLen = x.beatLen;
        const onsetMap = r => {
            const out = new Map();
            let t = 0;
            r.notes.forEach(n => { out.set(t, n.rest ? 'r' : 'n'); t += n.dur; });
            return out;
        };
        const ox = onsetMap(x), oy = onsetMap(y);
        let diffs = 0;
        for (let b = 0; b < total; b += beatLen) {
            let same = true;
            for (let t = b; t < b + beatLen; t++) if (ox.get(t) !== oy.get(t)) same = false;
            if (!same) diffs++;
        }
        return diffs;
    }

    // ---------------------------------------------------------------- Which rhythm?

    function wrongRhythm(level, answer, rand) {
        if (level.distance === 'far') {
            for (let tries = 0; tries < 40; tries++) {
                const r = generate(level, { rand, meter: answer.meter });
                if (beatDiffs(r, answer) >= 2) return r;
            }
            return null;
        }
        const one = changeSpan(level, answer, rand);
        if (!one) return null;
        if (level.distance === 'near') return one.rhythm;
        const avoid = [];
        for (let k = one.cells[0] - 1; k <= one.cells[one.cells.length - 1] + 1; k++) avoid.push(k);
        const two = changeSpan(level, one.rhythm, rand, avoid);
        return two && two.rhythm;
    }

    // `lines` in shuffled order; `answer` is the index played.
    function whichQuestion(level, opts = {}) {
        const rand = opts.rand || Math.random;
        for (let tries = 0; tries < 40; tries++) {
            const answer = generate(level, { rand, meter: opts.meter });
            const lines = [answer];
            for (let k = 0; k < 80 && lines.length < level.options; k++) {
                const w = wrongRhythm(level, answer, rand);
                if (w && lines.every(l => sig(l) !== sig(w))) lines.push(w);
            }
            if (lines.length < level.options) continue;
            for (let i = lines.length - 1; i > 0; i--) {
                const j = Math.floor(rand() * (i + 1));
                [lines[i], lines[j]] = [lines[j], lines[i]];
            }
            return { lines, answer: lines.indexOf(answer) };
        }
        throw new Error('No Which rhythm? question for level ' + level.n);
    }

    // ---------------------------------------------------------------- Spot the change

    // `written` is shown and played first; `played` has one change, inside
    // whole beats. Tapping any written note in `indices` is right;
    // `playedIndices` are the changed notes in `played`.
    function changeQuestion(level, opts = {}) {
        const rand = opts.rand || Math.random;
        for (let tries = 0; tries < 60; tries++) {
            const written = generate(level, { rand, meter: opts.meter });
            const c = changeSpan(level, written, rand);
            if (c) {
                const playedIndices = c.rhythm.notes.map((n, i) => (c.cells.includes(n.cell) ? i : -1)).filter(i => i >= 0);
                return { written, played: c.rhythm, indices: c.indices, playedIndices };
            }
        }
        throw new Error('No Spot the change question for level ' + level.n);
    }

    // ---------------------------------------------------------------- Timing

    // Seconds per semiquaver. `bpm` is the crotchet speed; in 6/8 the
    // dotted-crotchet beat is 0.7 of it, so quavers aren't too quick.
    function secPerSemi(meter, bpm) {
        const m = METERS[meter];
        const beatBpm = m.compound ? Math.round(bpm * 0.7) : bpm;
        return 60 / beatBpm / m.beatLen;
    }

    // Note starts (semiquavers) of the notes, rests left out, with their note index.
    function onsets(r) {
        const out = [];
        let t = 0;
        r.notes.forEach((n, i) => { if (!n.rest) out.push({ at: t, index: i }); t += n.dur; });
        return out;
    }

    /*
     * Mark tapped times (ms, any clock) against a rhythm's note starts.
     *   onsetSemis: note starts in semiquavers (first = 0)
     *   taps:       tap times in ms
     *   msPerSemi:  the tempo it was played at
     *   beatLen:    semiquavers in a beat (for the tolerance)
     * The first tap stands for the first note, so any delay in the screen,
     * speaker or touch doesn't matter. The learner's own tempo is fitted
     * (within 20% of the one played), then taps and notes are lined up
     * (an edit-distance alignment, so one missed or extra tap doesn't upset
     * the rest).
     * Returns { hits: [bool per note], offsets: [ms or null; + is late],
     *           extra: [tap indices], tempo: 'ok' | 'fast' | 'slow', right }.
     */
    function markTaps(onsetSemis, taps, msPerSemi, beatLen = 4) {
        const n = onsetSemis.length;
        const empty = { hits: onsetSemis.map(() => false), offsets: onsetSemis.map(() => null), extra: taps.map((_, i) => i), tempo: 'ok', right: false };
        if (!n || !taps.length) return empty;
        let a = taps[0] - onsetSemis[0] * msPerSemi;
        let b = msPerSemi;
        const tol = () => Math.max(90, 0.15 * b * beatLen);
        let pairs = [];

        function align() {
            const T = tol();
            const skip = T * 1.2;
            const m = taps.length;
            const D = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
            const P = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(''));
            for (let i = 1; i <= n; i++) { D[i][0] = i * skip; P[i][0] = 'n'; }
            for (let j = 1; j <= m; j++) { D[0][j] = j * skip; P[0][j] = 't'; }
            for (let i = 1; i <= n; i++) {
                for (let j = 1; j <= m; j++) {
                    const d = Math.abs(taps[j - 1] - (a + b * onsetSemis[i - 1]));
                    const match = D[i - 1][j - 1] + (d <= T * 2 ? d : 1e6);
                    const missNote = D[i - 1][j] + skip;
                    const extraTap = D[i][j - 1] + skip;
                    D[i][j] = Math.min(match, missNote, extraTap);
                    P[i][j] = D[i][j] === match ? 'm' : D[i][j] === missNote ? 'n' : 't';
                }
            }
            const out = [];
            out.cost = D[n][m];
            let i = n, j = m;
            while (i > 0 || j > 0) {
                const p = P[i][j];
                if (p === 'm') { out.push([i - 1, j - 1]); i--; j--; }
                else if (p === 'n') i--;
                else j--;
            }
            const cost = out.cost;
            out.reverse();
            out.cost = cost;
            return out;
        }

        // Start from the tempo (within 20% of the one played) that lines up best.
        let best = null;
        for (let r = 0.8; r <= 1.2001; r += 0.025) {
            b = msPerSemi * r;
            a = taps[0] - onsetSemis[0] * b;
            const p = align();
            if (!best || p.cost < best.cost) best = { cost: p.cost, b };
        }
        b = best.b;
        a = taps[0] - onsetSemis[0] * b;
        let freeB = b;
        for (let round = 0; round < 4; round++) {
            pairs = align();
            if (pairs.length >= 2) {
                // Least squares: tap = a + b * onset.
                const xs = pairs.map(([i]) => onsetSemis[i]), ys = pairs.map(([, j]) => taps[j]);
                const mx = xs.reduce((s, x) => s + x, 0) / xs.length, my = ys.reduce((s, y) => s + y, 0) / ys.length;
                let sxy = 0, sxx = 0;
                xs.forEach((x, k) => { sxy += (x - mx) * (ys[k] - my); sxx += (x - mx) * (x - mx); });
                if (sxx > 0) {
                    freeB = sxy / sxx;
                    b = Math.min(Math.max(freeB, msPerSemi * 0.8), msPerSemi * 1.2);
                    a = my - b * mx;
                }
            }
        }
        pairs = align();
        const T = tol();
        const hits = onsetSemis.map(() => false), offsets = onsetSemis.map(() => null);
        const used = new Set();
        pairs.forEach(([i, j]) => {
            const d = taps[j] - (a + b * onsetSemis[i]);
            offsets[i] = Math.round(d);
            if (Math.abs(d) <= T) hits[i] = true;
            used.add(j);
        });
        // A missed note with a spare tap between its neighbours' taps was
        // tapped, just too early or late: pair them, so it shows as early or late.
        const tapOf = onsetSemis.map(() => null);
        pairs.forEach(([i, j]) => { tapOf[i] = j; });
        for (let i = 0; i < n; i++) {
            if (tapOf[i] !== null) continue;
            let lo = -1, hi = taps.length;
            for (let k = i - 1; k >= 0; k--) if (tapOf[k] !== null) { lo = tapOf[k]; break; }
            for (let k = i + 1; k < n; k++) if (tapOf[k] !== null) { hi = tapOf[k]; break; }
            const spare = [];
            for (let j = lo + 1; j < hi; j++) if (!used.has(j)) spare.push(j);
            if (spare.length !== 1) continue;
            const j = spare[0];
            tapOf[i] = j;
            used.add(j);
            offsets[i] = Math.round(taps[j] - (a + b * onsetSemis[i]));
        }
        const extra = taps.map((_, j) => j).filter(j => !used.has(j));
        // Tempo: from the whole length of the taps when there are about the
        // right number of them, otherwise from the fit.
        let ratio = freeB / msPerSemi;
        const spanSemis = onsetSemis[n - 1] - onsetSemis[0];
        if (Math.abs(taps.length - n) <= 1 && taps.length >= 2 && spanSemis > 0) {
            const tapSpan = taps[taps.length - 1] - taps[0];
            ratio = tapSpan / (spanSemis * msPerSemi);
        }
        const tempo = ratio < 0.8 ? 'fast' : ratio > 1.2 ? 'slow' : 'ok';
        return { hits, offsets, extra, tempo, right: hits.every(Boolean) && !extra.length };
    }

    /*
     * Feel the beat: how well taps kept with the beats (times in ms, same clock).
     * Returns { withBeat, of, pace: 'steady' | 'faster' | 'slower' | 'half' | 'double' | 'none' }.
     */
    function beatFeedback(taps, beatTimes, lastN = 8) {
        if (!taps.length || beatTimes.length < 2) return { withBeat: 0, of: Math.min(lastN, beatTimes.length), pace: 'none' };
        const beatMs = (beatTimes[beatTimes.length - 1] - beatTimes[0]) / (beatTimes.length - 1);
        const recent = beatTimes.slice(-lastN);
        const window = beatMs * 0.25;
        const withBeat = recent.filter(t => taps.some(x => Math.abs(x - t) <= window)).length;
        let pace = 'steady';
        if (taps.length >= 3) {
            const gaps = taps.slice(1).map((t, i) => t - taps[i]).sort((x, y) => x - y);
            const median = gaps[Math.floor(gaps.length / 2)];
            const ratio = median / beatMs;
            if (ratio > 1.7 && ratio < 2.3) pace = 'half';
            else if (ratio > 0.4 && ratio < 0.6) pace = 'double';
            else if (ratio > 1.12) pace = 'slower';
            else if (ratio < 0.88) pace = 'faster';
        }
        return { withBeat, of: recent.length, pace };
    }

    const api = {
        METERS, CELLS, LADDER, LEVELS, BEAT_LEVELS, beatsAnswer,
        levelFor, fits, build, fillings, valid, generate, sig, cellStarts, changeSpan, beatDiffs,
        wrongRhythm, whichQuestion, changeQuestion, secPerSemi, onsets, markTaps, beatFeedback,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.RhythmCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
