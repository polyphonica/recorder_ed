/*
 * Draw chords on a grand staff with VexFlow, Roman numerals underneath.
 * Shared by Cadences and Chords. Needs cadence-core.js and VexFlow loaded first.
 *
 *   AuralStaff.draw(outElement, key, chords, highlightFrom)
 * chords: [{roman, figure, notes: [S, A, T, B]}] as made by CadenceCore.realise or ChordCore.realise.
 * A figure ('6/3', '6/4', '5/3': Stage 2 only) is written stacked under the bass, figured-bass
 * style, with the Roman numeral below it.
 * Chords from index highlightFrom on are drawn in colour.
 */
(function () {
    'use strict';

    const CC = window.CadenceCore;

    // VexFlow builds differ on argument order: addModifier(modifier, index) or (index, modifier).
    let modifierOrder = null;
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

    function draw(out, key, chords, highlightFrom) {
        out.innerHTML = '';
        if (!window.Vex || !Vex.Flow) {
            out.textContent = 'The music could not be shown.';
            return;
        }
        const VF = Vex.Flow;
        const keySig = CC.vexKeySignature(key);
        const sigAccs = CC.keySignatureAccidentals(key);
        const sigCount = sigAccs.filter(a => a !== 0).length;
        const measureW = 92;
        const firstExtra = 70 + 11 * sigCount;
        const n = chords.length;
        const width = 20 + firstExtra + n * measureW;
        // With figures, they sit under the bass stave and the numerals move down.
        const hasFigures = chords.some(c => c.figure);
        const height = hasFigures ? 320 : 300;
        const numeralY = hasFigures ? 305 : 285;
        const figureY = 250;

        const div = document.createElement('div');
        out.appendChild(div);
        const renderer = new VF.Renderer(div, VF.Renderer.Backends.SVG);
        renderer.resize(width, height);
        const ctx = renderer.getContext();

        const accSymbol = (acc) => acc === 0 ? 'n' : acc > 0 ? '#'.repeat(acc) : 'b'.repeat(-acc);
        const addMod = modifierAdder(VF);
        const makeNote = (clef, notes, highlight) => {
            // notes low to high
            const sn = new VF.StaveNote({ clef, keys: notes.map(x => x.vex), duration: 'w' });
            notes.forEach((x, i) => {
                if (x.acc !== sigAccs[x.letter]) addMod(sn, new VF.Accidental(accSymbol(x.acc)), i);
            });
            if (highlight) sn.setStyle({ fillStyle: '#4338ca', strokeStyle: '#4338ca' });
            return sn;
        };

        let x = 10;
        chords.forEach((chord, i) => {
            const w = measureW + (i === 0 ? firstExtra : 0);
            const treble = new VF.Stave(x, 10, w);
            const bass = new VF.Stave(x, 120, w);
            if (i === 0) {
                treble.addClef('treble').addKeySignature(keySig);
                bass.addClef('bass').addKeySignature(keySig);
            }
            treble.setContext(ctx).draw();
            bass.setContext(ctx).draw();
            if (i === 0) {
                new VF.StaveConnector(treble, bass).setType(VF.StaveConnector.type.BRACE).setContext(ctx).draw();
                new VF.StaveConnector(treble, bass).setType(VF.StaveConnector.type.SINGLE_LEFT).setContext(ctx).draw();
            }
            new VF.StaveConnector(treble, bass)
                .setType(i === n - 1 ? VF.StaveConnector.type.BOLD_DOUBLE_RIGHT : VF.StaveConnector.type.SINGLE_RIGHT)
                .setContext(ctx).draw();

            const [s, a, t, b] = chord.notes;
            const highlight = i >= highlightFrom;
            const upper = makeNote('treble', [a, s], highlight);
            const lower = makeNote('bass', [b, t], highlight);
            const tv = new VF.Voice({ num_beats: 4, beat_value: 4 }).addTickables([upper]);
            const bv = new VF.Voice({ num_beats: 4, beat_value: 4 }).addTickables([lower]);
            new VF.Formatter().joinVoices([tv]).joinVoices([bv]).formatToStave([tv, bv], treble);
            tv.draw(ctx, treble);
            bv.draw(ctx, bass);

            // Roman numeral in a row under the bass stave, centred on the chord.
            const noteX = lower.getAbsoluteX() + 6;
            ctx.save();
            ctx.setFont('Arial', 17, 'bold');
            ctx.setFillStyle(highlight ? '#4338ca' : '#000000');
            ctx.fillText(chord.roman, noteX - chord.roman.length * 4.5, numeralY);
            ctx.restore();
            if (chord.figure) {
                const [top, bottom] = chord.figure.split('/');
                ctx.save();
                ctx.setFont('Arial', 15, '');
                ctx.setFillStyle(highlight ? '#4338ca' : '#000000');
                ctx.fillText(top, noteX - 4, figureY);
                ctx.fillText(bottom, noteX - 4, figureY + 17);
                ctx.restore();
            }
            x += w;
        });
    }

    window.AuralStaff = { draw };
})();
