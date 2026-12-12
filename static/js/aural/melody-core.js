/*
 * Melodies: levels, a rule-based melody generator, spelling, the wrong lines
 * for "Which line?" and the one change for "Spot the change".
 * Pure logic (no DOM or audio), so it can be tested in Node.
 * Exposes window.MelodyCore in the browser, module.exports in Node.
 *
 * A melody is { level, meter, barLen, notes: [{ s, dur }] }:
 *   s   scale step from the tonic: 0 doh (la in minor), 4 soh, -3 the soh below,
 *       7 the doh above.
 *   dur length in semiquavers (crotchet = 4).
 */
(function (root) {
    'use strict';

    const CadenceCore = (typeof module !== 'undefined' && module.exports)
        ? require('./cadence-core.js') : root.CadenceCore;

    const SCALE = {
        major: [0, 2, 4, 5, 7, 9, 11],
        minor: [0, 2, 3, 5, 7, 8, 11],   // harmonic minor: the leading note is raised
    };
    const SOLFA = {
        major: ['doh', 're', 'mi', 'fa', 'soh', 'la', 'ti'],
        minor: ['la', 'ti', 'doh', 're', 'mi', 'fa', 'si'],   // la-based minor
    };

    const METERS = {
        '4/4': { beats: 4, beatValue: 4, barLen: 16 },
        '3/4': { beats: 3, beatValue: 4, barLen: 12 },
        '2/4': { beats: 2, beatValue: 4, barLen: 8 },
    };

    // Bar rhythms in semiquavers. Each tier adds to the ones before it.
    // `end` bars finish on a long note.
    const RHYTHMS = {
        plain: {
            '4/4': { bars: [[4, 4, 4, 4], [4, 4, 8], [8, 4, 4], [8, 8]], end: [[4, 4, 8], [8, 8], [16]] },
            '3/4': { bars: [[4, 4, 4], [8, 4]], end: [[4, 8], [12]] },
            '2/4': { bars: [[4, 4], [8]], end: [[8]] },
        },
        quaver: {
            '4/4': { bars: [[2, 2, 4, 4, 4], [4, 4, 2, 2, 4], [4, 2, 2, 4, 4], [2, 2, 2, 2, 8], [2, 2, 4, 8]], end: [[2, 2, 4, 8]] },
            '3/4': { bars: [[2, 2, 4, 4], [4, 2, 2, 4], [4, 4, 2, 2]], end: [[2, 2, 8]] },
            '2/4': { bars: [[2, 2, 4], [4, 2, 2], [2, 2, 2, 2]], end: [] },
        },
        dotted: {
            '4/4': { bars: [[6, 2, 4, 4], [4, 4, 6, 2], [6, 2, 8], [12, 4]], end: [[6, 2, 8]] },
            '3/4': { bars: [[6, 2, 4], [12]], end: [] },
            '2/4': { bars: [[6, 2]], end: [] },
        },
    };
    const TIERS = { plain: ['plain'], quaver: ['plain', 'quaver'], dotted: ['plain', 'quaver', 'dotted'] };

    /*
     * The level ladder (agreed 12 Dec 2026). Stage 2 repeats it in minor keys.
     * low/high: lowest and highest scale step; span: widest range in steps;
     * leaps: 'none', 'triad' (between doh, mi and soh) or 'any';
     * options: lines in "Which line?"; distance: how alike the wrong lines are.
     */
    const LADDER = [
        { title: 'Doh, re and mi', short: 'doh–mi, steps', low: 0, high: 2, span: 2, starts: [0], ends: [0], leaps: 'none', maxLeap: 1, repeats: true, bars: 2, meters: ['4/4'], rhythm: 'plain', options: 3, distance: 'far', minNotes: 4, maxNotes: 7 },
        { title: 'Up to soh', short: 'doh–soh, steps', low: 0, high: 4, span: 4, starts: [0, 2, 4], ends: [0], leaps: 'none', maxLeap: 1, repeats: true, bars: 2, meters: ['4/4'], rhythm: 'plain', options: 3, distance: 'far', minNotes: 5, maxNotes: 8 },
        { title: 'Leaps between doh, mi and soh', short: 'doh–soh, leaps', low: 0, high: 4, span: 4, starts: [0, 2, 4], ends: [0], leaps: 'triad', maxLeap: 4, repeats: true, bars: 2, meters: ['4/4'], rhythm: 'plain', options: 3, distance: 'far', minNotes: 5, maxNotes: 8 },
        { title: 'Add la and the soh below', short: 'a 6th', low: -3, high: 5, span: 5, starts: [0, 2, 4, -3], ends: [0], leaps: 'triad', maxLeap: 4, repeats: true, bars: 2, meters: ['4/4'], rhythm: 'plain', options: 4, distance: 'mid', minNotes: 5, maxNotes: 8 },
        { title: 'The whole octave', short: 'an octave', low: -3, high: 7, span: 7, starts: [0, 2, 4, -3], ends: [0], leaps: 'any', maxLeap: 4, repeats: true, bars: 2, meters: ['4/4'], rhythm: 'plain', options: 4, distance: 'mid', minNotes: 5, maxNotes: 8 },
        { title: 'Four bars, new time signatures and quavers', short: '4 bars, quavers', low: -3, high: 7, span: 7, starts: [0, 2, 4, -3], ends: [0], leaps: 'any', maxLeap: 4, repeats: true, bars: 4, meters: ['4/4', '3/4', '2/4'], rhythm: 'quaver', options: 4, distance: 'near', minNotes: 6, maxNotes: 16 },
        { title: 'Dotted rhythms and endings on soh', short: 'dotted, soh endings', low: -3, high: 7, span: 7, starts: [0, 2, 4, -3], ends: [0, 4, -3], leaps: 'any', maxLeap: 4, repeats: true, bars: 4, meters: ['4/4', '3/4', '2/4'], rhythm: 'dotted', options: 4, distance: 'near', minNotes: 6, maxNotes: 16 },
    ];
    // Stage 2 titles use la-based solfa (la is the key note).
    const MINOR_TITLES = [
        'La, ti and doh', 'Up to mi', 'Leaps between la, doh and mi', 'Add fa and the mi below',
        'The whole octave', 'Four bars, new time signatures and quavers', 'Dotted rhythms and endings on mi',
    ];
    const LEVELS = LADDER.map((l, i) => Object.assign({ n: i + 1, stage: 1, mode: 'major' }, l));
    const MINOR_SHORT = ['la–doh, steps', 'la–mi, steps', 'la–mi, leaps', 'a 6th', 'an octave', '4 bars, quavers', 'dotted, mi endings'];
    const LEVELS2 = LADDER.map((l, i) => Object.assign({ n: i + 1, stage: 2, mode: 'minor' }, l, { title: MINOR_TITLES[i], short: MINOR_SHORT[i] }));

    function levelFor(n, stage) {
        const list = stage === 2 ? LEVELS2 : LEVELS;
        const level = list[n - 1];
        if (!level) throw new Error('Unknown level ' + n);
        return level;
    }

    // ---------------------------------------------------------------- Helpers

    const mod = (n, m) => ((n % m) + m) % m;

    function pick(list, rand) {
        return list[Math.floor(rand() * list.length)];
    }

    function weightedPick(items, rand) {
        const total = items.reduce((a, it) => a + it.w, 0);
        let r = rand() * total;
        for (const it of items) {
            r -= it.w;
            if (r < 0) return it.v;
        }
        return items[items.length - 1].v;
    }

    // Semitones from the tonic.
    function semis(s, mode) {
        return 12 * Math.floor(s / 7) + SCALE[mode][mod(s, 7)];
    }

    // Steps that are never sung or written here: the tritone, and in minor
    // the augmented 2nd between fa and si.
    function awkward(a, b, mode) {
        const d = Math.abs(semis(a, mode) - semis(b, mode));
        if (d === 6) return true;
        if (Math.abs(a - b) === 1 && d === 3) return true;
        return false;
    }

    const isTriad = s => [0, 2, 4].includes(mod(s, 7));

    function solfa(s, mode) {
        const name = SOLFA[mode][mod(s, 7)];
        const oct = Math.floor(s / 7);
        return name + (oct > 0 ? "'" : oct < 0 ? ',' : '');
    }

    // ---------------------------------------------------------------- Rhythm

    function barPool(level, meter, which) {
        const out = [];
        for (const tier of TIERS[level.rhythm]) out.push(...RHYTHMS[tier][meter][which]);
        return out;
    }

    function makeRhythm(level, meter, rand) {
        for (let tries = 0; tries < 200; tries++) {
            const durs = [];
            for (let b = 0; b < level.bars - 1; b++) durs.push(...pick(barPool(level, meter, 'bars'), rand));
            durs.push(...pick(barPool(level, meter, 'end'), rand));
            if (durs.length >= level.minNotes && durs.length <= level.maxNotes) return durs;
        }
        throw new Error('No rhythm for level ' + level.n + ' ' + meter);
    }

    // ---------------------------------------------------------------- Pitches

    function moveAllowed(level, prev, t, ctx) {
        const d = t - prev;
        const size = Math.abs(d);
        if (awkward(prev, t, level.mode)) return false;
        if (size === 0) return level.repeats && !ctx.lastWasRepeat && !ctx.last;
        if (ctx.mustStepBack && !(size === 1 && Math.sign(d) === -ctx.lastDir)) return false;
        if (size === 1) return true;
        if (level.leaps === 'none' || size > level.maxLeap) return false;
        if (ctx.leapsInRow >= 2) return false;
        if (level.leaps === 'triad' && !(isTriad(prev) && isTriad(t))) return false;
        return true;
    }

    function makePitches(level, count, rand) {
        const pool = [];
        for (let s = level.low; s <= level.high; s++) pool.push(s);
        for (let tries = 0; tries < 150; tries++) {
            const out = [pick(level.starts.filter(s => s >= level.low && s <= level.high), rand)];
            let leapsInRow = 0, lastWasRepeat = false, mustStepBack = false, lastDir = 0, ok = true;
            for (let i = 1; i < count; i++) {
                const prev = out[i - 1];
                const last = i === count - 1;
                let cands = pool.filter(t => moveAllowed(level, prev, t, { leapsInRow, lastWasRepeat, mustStepBack, lastDir, last }));
                // Keep within the span so far.
                cands = cands.filter(t => Math.max(...out, t) - Math.min(...out, t) <= level.span);
                if (last) {
                    // End on an allowed note, by step or from soh to doh.
                    cands = cands.filter(t => level.ends.includes(t) &&
                        (Math.abs(t - prev) === 1 || (mod(t, 7) === 0 && mod(prev, 7) === 4)));
                } else if (i === count - 2) {
                    // The note before last must lead into an ending.
                    cands = cands.filter(t => level.ends.some(e =>
                        Math.abs(e - t) === 1 || (mod(e, 7) === 0 && mod(t, 7) === 4 && Math.abs(e - t) <= level.maxLeap)));
                }
                if (!cands.length) { ok = false; break; }
                const t = weightedPick(cands.map(c => {
                    const size = Math.abs(c - prev);
                    return { v: c, w: size === 0 ? 0.4 : size === 1 ? 3 : 1.2 };
                }), rand);
                const d = t - prev;
                lastWasRepeat = d === 0;
                leapsInRow = Math.abs(d) >= 2 ? leapsInRow + 1 : 0;
                mustStepBack = Math.abs(d) >= 3;
                lastDir = Math.sign(d);
                out.push(t);
            }
            if (!ok) continue;
            if (new Set(out).size < Math.min(3, pool.length)) continue;
            if (level.leaps !== 'none' && !out.some((s, i) => i > 0 && Math.abs(s - out[i - 1]) >= 2)) continue;
            return out;
        }
        return null;
    }

    // ---------------------------------------------------------------- Melodies

    function generate(level, opts = {}) {
        const rand = opts.rand || Math.random;
        const meter = opts.meter || pick(level.meters, rand);
        let durs, pitches = null;
        // Some rhythms can't fit a tune (e.g. 4 notes using doh, re and mi and
        // ending re-doh); then try another rhythm.
        for (let tries = 0; tries < 30 && !pitches; tries++) {
            durs = opts.durs || makeRhythm(level, meter, rand);
            pitches = makePitches(level, durs.length, rand);
            if (!pitches && opts.durs) return null;
        }
        if (!pitches) throw new Error('No melody for level ' + level.n);
        return {
            level: level.n, stage: level.stage, mode: level.mode, meter,
            barLen: METERS[meter].barLen,
            notes: durs.map((dur, i) => ({ s: pitches[i], dur })),
        };
    }

    // Index of the first note in each bar, and which bar each note is in.
    function bars(melody) {
        const out = [];
        let t = 0;
        melody.notes.forEach((n, i) => {
            if (t % melody.barLen === 0) out.push([]);
            out[out.length - 1].push(i);
            t += n.dur;
        });
        return out;
    }

    // A melody still within the level's range and free of awkward steps.
    function valid(level, melody) {
        const ss = melody.notes.map(n => n.s);
        if (ss.some(s => s < level.low || s > level.high)) return false;
        if (Math.max(...ss) - Math.min(...ss) > level.span) return false;
        for (let i = 1; i < ss.length; i++) if (awkward(ss[i - 1], ss[i], level.mode)) return false;
        const total = melody.notes.reduce((a, n) => a + n.dur, 0);
        if (total % melody.barLen !== 0) return false;
        return true;
    }

    const sig = m => m.notes.map(n => n.s + ':' + n.dur).join(' ');
    const clone = m => Object.assign({}, m, { notes: m.notes.map(n => Object.assign({}, n)) });

    // Move one note (not the first or last) up or down by a step or a 3rd.
    function changePitch(level, melody, rand, exclude = []) {
        const n = melody.notes.length;
        const idxs = [];
        for (let i = 1; i < n - 1; i++) if (!exclude.includes(i)) idxs.push(i);
        for (let tries = 0; tries < 60; tries++) {
            const i = pick(idxs, rand);
            const by = pick([-2, -1, 1, 2], rand);
            const m = clone(melody);
            m.notes[i].s += by;
            if (valid(level, m)) return { melody: m, indices: [i], kind: 'pitch' };
        }
        return null;
    }

    // Swap two neighbouring notes of different lengths in the same bar.
    function changeRhythm(melody, rand) {
        const pairs = [];
        for (const bar of bars(melody)) {
            for (let k = 0; k < bar.length - 1; k++) {
                const i = bar[k];
                if (i >= 1 && i + 1 < melody.notes.length - 1 && melody.notes[i].dur !== melody.notes[i + 1].dur) pairs.push(i);
            }
        }
        if (!pairs.length) return null;
        const i = pick(pairs, rand);
        const m = clone(melody);
        [m.notes[i].dur, m.notes[i + 1].dur] = [m.notes[i + 1].dur, m.notes[i].dur];
        return { melody: m, indices: [i, i + 1], kind: 'rhythm' };
    }

    // ---------------------------------------------------------------- Which line?

    // How many notes differ in pitch (same rhythm).
    function pitchDiffs(a, b) {
        return a.notes.reduce((c, n, i) => c + (n.s !== b.notes[i].s ? 1 : 0), 0);
    }

    function contour(m) {
        return m.notes.slice(1).map((n, i) => Math.sign(n.s - m.notes[i].s)).join('');
    }

    function makeWrongLine(level, answer, rand) {
        if (level.distance === 'far') {
            // A different tune with a different shape, to the same rhythm if one
            // fits (at level 1 some rhythms allow only one tune), otherwise any.
            for (let tries = 0; tries < 40; tries++) {
                const m = generate(level, { rand, meter: answer.meter, durs: answer.notes.map(n => n.dur) });
                if (m && contour(m) !== contour(answer) && pitchDiffs(m, answer) >= 2) return m;
            }
            for (let tries = 0; tries < 40; tries++) {
                const m = generate(level, { rand, meter: answer.meter });
                if (contour(m) !== contour(answer)) return m;
            }
            return null;
        }
        if (level.distance === 'mid') {
            // Two notes changed.
            const one = changePitch(level, answer, rand);
            if (!one) return null;
            const two = changePitch(level, one.melody, rand, one.indices);
            return two && two.melody;
        }
        // 'near': one note, in pitch or (when the level has varied rhythms) rhythm.
        if (level.rhythm !== 'plain' && rand() < 0.35) {
            const r = changeRhythm(answer, rand);
            if (r) return r.melody;
        }
        const p = changePitch(level, answer, rand);
        return p && p.melody;
    }

    // A "Which line?" question: `lines` in shuffled order, `answer` is the index played.
    function whichLineQuestion(level, opts = {}) {
        const rand = opts.rand || Math.random;
        for (let tries = 0; tries < 40; tries++) {
            const answer = generate(level, { rand, meter: opts.meter });
            const lines = [answer];
            const seen = new Set([sig(answer)]);
            for (let k = 0; k < 200 && lines.length < level.options; k++) {
                const m = makeWrongLine(level, answer, rand);
                if (m && !seen.has(sig(m))) {
                    seen.add(sig(m));
                    lines.push(m);
                }
            }
            if (lines.length < level.options) continue;
            // Shuffle.
            const order = lines.map((_, i) => i);
            for (let i = order.length - 1; i > 0; i--) {
                const j = Math.floor(rand() * (i + 1));
                [order[i], order[j]] = [order[j], order[i]];
            }
            return { lines: order.map(i => lines[i]), answer: order.indexOf(0) };
        }
        throw new Error('No Which line? question for level ' + level.n);
    }

    // ---------------------------------------------------------------- Spot the change

    // `written` is shown and played first; `played` is the second playing with one change.
    // Levels with varied rhythm also ask whether the pitch or the rhythm changed.
    function spotChangeQuestion(level, opts = {}) {
        const rand = opts.rand || Math.random;
        for (let tries = 0; tries < 40; tries++) {
            const written = generate(level, { rand, meter: opts.meter });
            let change = null;
            if (level.rhythm !== 'plain' && rand() < 0.4) change = changeRhythm(written, rand);
            if (!change) change = changePitch(level, written, rand);
            if (!change) continue;
            return {
                written, played: change.melody, indices: change.indices, kind: change.kind,
                askKind: level.rhythm !== 'plain',
            };
        }
        throw new Error('No Spot the change question for level ' + level.n);
    }

    // ---------------------------------------------------------------- Keys and spelling

    const VEX_DURS = { 16: 'w', 12: 'hd', 8: 'h', 6: 'qd', 4: 'q', 3: '8d', 2: '8', 1: '16' };
    const CLEF_RANGE = { treble: [60, 81], bass: [40, 62] };

    function noteFor(key, s, shift) {
        const deg = mod(s, 7) + 1;
        const alt = key.mode === 'minor' && deg === 7 ? 1 : 0;
        return CadenceCore.spellNote(key, deg, Math.floor(s / 7), alt, shift);
    }

    // Octave shift that writes the melody comfortably in the clef.
    function writtenShift(key, melody, clef = 'treble') {
        const [lo, hi] = CLEF_RANGE[clef];
        const mid = (lo + hi) / 2;
        let best = 0, bestScore = Infinity;
        for (let shift = -1; shift <= 3; shift++) {
            const ms = melody.notes.map(n => noteFor(key, n.s, shift).midi);
            const out = ms.reduce((a, m) => a + Math.max(0, lo - m, m - hi), 0);
            const centre = Math.abs((Math.max(...ms) + Math.min(...ms)) / 2 - mid);
            const score = out * 100 + centre;
            if (score < bestScore) { bestScore = score; best = shift; }
        }
        return best;
    }

    // Spelled notes for a key, for the stave and for playing.
    function realise(melody, key, clef = 'treble', shift) {
        if (shift === undefined) shift = writtenShift(key, melody, clef);
        return melody.notes.map(n => {
            const note = noteFor(key, n.s, shift);
            return Object.assign({}, note, { s: n.s, dur: n.dur, vexDur: VEX_DURS[n.dur], solfa: solfa(n.s, key.mode) });
        });
    }

    // The sound of the melody with its tonic at `tonicMidi` (Sing mode: the learner's doh).
    function soundMidis(melody, mode, tonicMidi) {
        return melody.notes.map(n => tonicMidi + semis(n.s, mode));
    }

    // A key near the learner's doh: the tonic within 3 semitones, so the range
    // still suits the voice but the key changes. Returns { keyId, tonicMidi }.
    function singKeyNear(voiceTonicMidi, mode, rand = Math.random, exclude) {
        const cands = [];
        for (const k of CadenceCore.KEYS[mode]) {
            if (k.id === exclude) continue;
            const key = CadenceCore.keyFor(k.id, mode);
            for (let off = -3; off <= 3; off++) {
                if (mod(voiceTonicMidi + off, 12) === key.pc) cands.push({ keyId: k.id, tonicMidi: voiceTonicMidi + off });
            }
        }
        return pick(cands, rand);
    }

    // Seconds per note at a tempo in crotchet beats per minute.
    function durSeconds(dur, bpm) {
        return (dur / 4) * (60 / bpm);
    }

    const api = {
        METERS, RHYTHMS, LEVELS, LEVELS2, SOLFA,
        levelFor, semis, awkward, solfa, generate, bars, valid, makeRhythm, makePitches,
        changePitch, changeRhythm, whichLineQuestion, spotChangeQuestion, makeWrongLine,
        writtenShift, realise, soundMidis, singKeyNear, durSeconds, sig, contour,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    else root.MelodyCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
