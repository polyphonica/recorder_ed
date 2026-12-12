/*
 * Draw one melody with VexFlow: clef, key and time signature, bar lines,
 * beams and dots, on one stave (or two bars to a row on a narrow screen).
 * Used by Melodies, and by Rhythm (options.rhythm: one line, no clef or key).
 * Needs cadence-core.js and VexFlow loaded first. Exposes window.MelodyStaff.
 *
 *   MelodyStaff.draw(out, key, notes, meter, options)
 * notes: from MelodyCore.realise (each {vex, vexDur, dur, letter, acc, octave}).
 * meter: '4/4', '3/4', '2/4' or (rhythms) '6/8'.
 * With options.rhythm, notes are {dur, rest} (semiquavers) and key is ignored.
 * options:
 *   clef        'treble' (default) or 'bass'
 *   colours     {index: '#rrggbb'}: notes drawn in colour
 *   onTap(i)    put a button over each note (Spot the change); called with its index
 *   tapLabel(i) the button's accessible name
 *   showSolfa   write the solfa name under each note (after answering)
 *   maxWidth    the width to fit (default: the width of `out`)
 *   rhythm      draw a rhythm on a single line: notes are {dur, rest}
 * Returns the buttons (empty without onTap).
 */
(function () {
    'use strict';

    const CC = window.CadenceCore;
    const BEATS = { '4/4': 4, '3/4': 3, '2/4': 2 };
    // Semiquavers in a bar, and how VexFlow counts it (num_beats / beat_value).
    const BAR = { '4/4': [16, 4, 4], '3/4': [12, 3, 4], '2/4': [8, 2, 4], '6/8': [12, 6, 8] };
    // Semiquavers -> VexFlow duration ('d' = dotted).
    const VEX_DUR = { 16: 'w', 12: 'hd', 8: 'h', 6: 'qd', 4: 'q', 3: '8d', 2: '8', 1: '16' };
    const MIN_SCALE = 0.6;

    let modifierOrder = null;
    // VexFlow builds differ on argument order: addModifier(modifier, index) or (index, modifier).
    function modifierAdder(VF) {
        if (!modifierOrder) {
            try {
                new VF.StaveNote({ clef: 'treble', keys: ['c/4'], duration: 'w' }).addModifier(new VF.Accidental('#'), 0);
                modifierOrder = 'modifier-first';
            } catch (e) {
                modifierOrder = 'index-first';
            }
        }
        return modifierOrder === 'modifier-first'
            ? (note, mod, i) => note.addModifier(mod, i)
            : (note, mod, i) => note.addModifier(i, mod);
    }

    const accSymbol = (acc) => acc === 0 ? 'n' : acc > 0 ? '#'.repeat(acc) : 'b'.repeat(-acc);

    // Split the notes into bars: [[index, ...], ...].
    // The width inside the padding (clientWidth includes it).
    function innerWidth(el) {
        const cs = getComputedStyle(el);
        return el.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
    }

    function splitBars(notes, barLen) {
        const bars = [];
        let t = 0;
        notes.forEach((n, i) => {
            if (t % barLen === 0) bars.push([]);
            bars[bars.length - 1].push(i);
            t += n.dur;
        });
        return bars;
    }

    /*
     * Beams: notes shorter than a beat that start in the same beat (a
     * crotchet, or a dotted crotchet in 6/8) are beamed together. Done by
     * hand: VexFlow's own grouping loses the beat after a dotted note.
     * items: [{sn, at (semiquavers into the bar), dur, rest}] for one bar.
     */
    function beamsFor(VF, items, meter, stemUp) {
        const beatLen = meter === '6/8' ? 6 : 4;
        const beams = [];
        let group = [], beat = null;
        const flush = () => {
            if (group.length >= 2) beams.push(new VF.Beam(group, !stemUp));
            group = [];
            beat = null;
        };
        items.forEach(it => {
            const b = Math.floor(it.at / beatLen);
            // Quavers and shorter, not rests, inside one beat.
            const beamable = !it.rest && it.dur < 4 && it.at + it.dur <= (b + 1) * beatLen;
            if (!beamable) { flush(); return; }
            if (b !== beat) flush();
            beat = b;
            group.push(it.sn);
        });
        flush();
        return beams;
    }

    function draw(out, key, notes, meter, options = {}) {
        out.innerHTML = '';
        if (!window.Vex || !Vex.Flow) {
            out.textContent = 'The music could not be shown.';
            return [];
        }
        const VF = Vex.Flow;
        const rhythm = !!options.rhythm;
        const clef = options.clef || 'treble';
        const colours = options.colours || {};
        const sigAccs = rhythm ? {} : CC.keySignatureAccidentals(key);
        const sigCount = rhythm ? 0 : sigAccs.filter(a => a !== 0).length;
        const [barLen, numBeats, beatValue] = BAR[meter];
        const bars = splitBars(notes, barLen);
        // Room for each note: more for solfa names, less for rhythms (no note heads to tell apart).
        const NOTE_W = options.showSolfa ? 58 : rhythm ? 30 : 44;
        const headW = (first) => (rhythm ? 15 : 50 + 11 * sigCount) + (first ? 30 : 0);
        // A rhythm bar of a few long notes still needs room for dots and rests.
        const barW = (bar) => Math.max(rhythm ? 80 : 0, bar.length * NOTE_W);
        const rowWidth = (rowBars, first) => Math.max(300, headW(first) + rowBars.reduce((a, b) => a + barW(b), 0) + 40);
        const rowH = options.showSolfa ? 140 : rhythm ? 95 : 115;

        // On a narrow screen: two bars to a row if the line won't fit (one bar
        // for a rhythm full of short notes), then shrink it to fit (down to
        // MIN_SCALE, then it scrolls sideways). The note buttons shrink with it.
        const available = options.maxWidth || innerWidth(out);
        const rowsOf = (per) => {
            const out = [];
            for (let b = 0; b < bars.length; b += per) out.push(bars.slice(b, b + per));
            return out;
        };
        const fits = (rs) => Math.max(...rs.map((r, k) => rowWidth(r, k === 0))) * MIN_SCALE <= available;
        let rows = [bars];
        if (available > 0 && bars.length > 2 && !fits(rows)) rows = rowsOf(2);
        if (available > 0 && rhythm && bars.length > 1 && !fits(rows)) rows = rowsOf(1);
        const width = Math.max(...rows.map((r, k) => rowWidth(r, k === 0)));
        const height = rowH * rows.length + 10;
        const scale = available > 0 && available < width ? Math.max(MIN_SCALE, available / width) : 1;

        const sizer = document.createElement('div');
        sizer.style.width = (width * scale) + 'px';
        sizer.style.height = (height * scale) + 'px';
        sizer.style.margin = '0 auto';
        out.appendChild(sizer);
        const wrap = document.createElement('div');
        wrap.style.position = 'relative';
        wrap.style.width = width + 'px';
        if (scale !== 1) {
            wrap.style.transform = 'scale(' + scale + ')';
            wrap.style.transformOrigin = 'top left';
        }
        sizer.appendChild(wrap);
        const div = document.createElement('div');
        wrap.appendChild(div);
        const renderer = new VF.Renderer(div, VF.Renderer.Backends.SVG);
        renderer.resize(width, height);
        const ctx = renderer.getContext();
        const addMod = modifierAdder(VF);
        const staveNotes = [];
        const noteRow = [];

        rows.forEach((rowBars, r) => {
            const y = 5 + r * rowH;
            const last = r === rows.length - 1;
            const stave = new VF.Stave(5, y, width - 10);
            if (rhythm) {
                // Only the middle line shows; time signature and bar lines stay where they belong.
                stave.setConfigForLines([0, 1, 2, 3, 4].map(k => ({ visible: k === 2 })));
            } else {
                stave.addClef(clef).addKeySignature(CC.vexKeySignature(key));
            }
            if (r === 0) stave.addTimeSignature(meter);
            stave.setEndBarType(last ? VF.Barline.type.END : VF.Barline.type.SINGLE);
            stave.setContext(ctx).draw();

            const tickables = [];
            const beams = [];
            rowBars.forEach((bar, b) => {
                if (b > 0) tickables.push(new VF.BarNote());
                const accState = {};   // accidentals last until the bar line
                const items = [];      // for beaming: each note's place in the bar
                let at = 0;
                bar.forEach(i => {
                    const n = notes[i];
                    let sn;
                    if (rhythm) {
                        // On the middle line (treble b/4), stems up.
                        const base = VEX_DUR[n.dur];
                        sn = new VF.StaveNote({ clef: 'treble', keys: ['b/4'], duration: base + (n.rest ? 'r' : ''), stem_direction: 1 });
                        if (base.endsWith('d')) {
                            if (VF.Dot && VF.Dot.buildAndAttach) VF.Dot.buildAndAttach([sn], { all: true });
                            else addMod(sn, new VF.Dot(), 0);
                        }
                        if (colours[i]) sn.setStyle({ fillStyle: colours[i], strokeStyle: colours[i] });
                        tickables.push(sn);
                        items.push({ sn, at, dur: n.dur, rest: n.rest });
                        at += n.dur;
                        staveNotes[i] = sn;
                        noteRow[i] = r;
                        return;
                    }
                    sn = new VF.StaveNote({ clef, keys: [n.vex], duration: n.vexDur, auto_stem: true });
                    if (n.vexDur.endsWith('d')) {
                        if (VF.Dot && VF.Dot.buildAndAttach) VF.Dot.buildAndAttach([sn], { all: true });
                        else addMod(sn, new VF.Dot(), 0);
                    }
                    const place = n.letter + '/' + n.octave;
                    const showing = place in accState ? accState[place] : sigAccs[n.letter];
                    if (n.acc !== showing) {
                        addMod(sn, new VF.Accidental(accSymbol(n.acc)), 0);
                        accState[place] = n.acc;
                    }
                    if (colours[i]) sn.setStyle({ fillStyle: colours[i], strokeStyle: colours[i] });
                    tickables.push(sn);
                    items.push({ sn, at, dur: n.dur, rest: false });
                    at += n.dur;
                    staveNotes[i] = sn;
                    noteRow[i] = r;
                });
                beams.push(...beamsFor(VF, items, meter, rhythm));
            });
            const voice = new VF.Voice({ num_beats: numBeats * rowBars.length, beat_value: beatValue });
            if (voice.setMode) voice.setMode(VF.Voice.Mode.SOFT);
            else voice.setStrict(false);
            voice.addTickables(tickables);
            new VF.Formatter().joinVoices([voice]).format([voice], width - stave.getNoteStartX() - 25);
            voice.draw(ctx, stave);
            beams.forEach(bm => bm.setContext(ctx).draw());
        });

        if (options.showSolfa) {
            ctx.save();
            ctx.setFont('Arial', 13, '');
            staveNotes.forEach((sn, i) => {
                const label = notes[i].solfa || '';
                ctx.setFillStyle(colours[i] || '#000000');
                ctx.fillText(label, sn.getAbsoluteX() + 6 - label.length * 3.4, (noteRow[i] + 1) * rowH - 5);
            });
            ctx.restore();
        }

        const buttons = [];
        if (options.onTap) {
            staveNotes.forEach((sn, i) => {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'melody-note-btn';
                btn.style.left = (sn.getAbsoluteX() - 12) + 'px';
                btn.style.top = (20 + noteRow[i] * rowH) + 'px';
                btn.setAttribute('aria-label', options.tapLabel ? options.tapLabel(i) : 'Note ' + (i + 1));
                btn.addEventListener('click', () => options.onTap(i));
                wrap.appendChild(btn);
                buttons.push(btn);
            });
        }
        return buttons;
    }

    window.MelodyStaff = { draw };
})();
