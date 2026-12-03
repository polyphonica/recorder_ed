"""
Combines the MIDI and MusicXML of a piece into the structure the player uses,
with cross-checks and a report for the teacher's check page.

`build()` never raises: problems that stop the import go in report["errors"]
and the structure comes back as None.

Timings come from the MIDI (it follows tempo changes, rit. and a tempo as
Sibelius plays them); the order of bars, rehearsal marks and "P" phrase marks
come from the MusicXML. Bars are numbered in played order (R22).
"""
from bisect import bisect_left
from fractions import Fraction

from . import ScoreImportError
from . import midi as midi_mod
from . import musicxml
from .order import play_order

LENGTH_TOLERANCE_Q = 0.01     # MusicXML vs MIDI total length, in quarters
ONSET_TOLERANCE_Q = 0.03      # note onsets (tuplets are rounded in MusicXML)
CLICK_TOLERANCE_S = 0.030     # MIDI click vs click audio, overall offset
CLICK_MATCH_S = 0.020         # each click, once lined up
CLICKS_COMPARED = 60
FALLBACK_PHRASE_BARS = 2      # without "P" marks: a phrase every 2 bars

PUPIL_HINTS = ('recorder', 'flute', 'flauto', 'blockflöte', 'blockflote')
CLICK_HINTS = ('wood block', 'woodblock', 'click', 'metronome', 'claves')

PASS_WORDS = {2: 'second', 3: 'third', 4: 'fourth', 5: 'fifth'}


def pass_label(name, pass_no):
    """'B' -> 'B', 'B, second time'."""
    if pass_no <= 1:
        return name
    return f"{name}, {PASS_WORDS.get(pass_no, f'{pass_no}th')} time"


def guess_roles(score):
    """Best guess at which score part is the pupil's and which is the click."""
    pupil = click = None
    for p in score.parts:
        name = p.name.lower()
        if click is None and any(h in name for h in CLICK_HINTS):
            click = p.id
        elif pupil is None and any(h in name for h in PUPIL_HINTS):
            pupil = p.id
    if click is None:
        # A part whose notes are all unpitched
        for p in score.parts:
            all_notes = [n for bar in p.notes for n in bar]
            if all_notes and all(pitch is None for _, pitch in all_notes):
                click = p.id
                break
    if pupil is None:
        pupil = next((p.id for p in score.parts if p.id != click
                      and any(pitch is not None for bar in p.notes for _, pitch in bar)), None)
    return pupil, click


def beat_quarters(time):
    """Length of one beat: a dotted crotchet in 6/8, 9/8, 12/8; else the lower number."""
    try:
        num, den = (int(x) for x in time.split('/'))
    except ValueError:
        return Fraction(1)
    if den >= 8 and num % 3 == 0 and num > 3:
        return Fraction(12, den)
    return Fraction(4, den)


def build(midi_bytes, xml_bytes, xml_filename='', pupil_part_id='', click_part_id='',
          click_audio_onsets=None):
    report = {'errors': [], 'warnings': []}
    try:
        structure = _build(report, midi_bytes, xml_bytes, xml_filename, pupil_part_id,
                           click_part_id, click_audio_onsets)
    except ScoreImportError as exc:
        report['errors'].append(str(exc))
        structure = None
    if report['errors']:
        structure = None
    return structure, report


def _build(report, midi_bytes, xml_bytes, xml_filename, pupil_part_id, click_part_id, click_audio_onsets):
    score = musicxml.load(xml_bytes, xml_filename)
    midi = midi_mod.parse(midi_bytes)

    guessed_pupil, guessed_click = guess_roles(score)
    pupil_id = pupil_part_id if score.part(pupil_part_id) else guessed_pupil
    click_id = click_part_id if score.part(click_part_id) else guessed_click
    pupil, click = score.part(pupil_id), score.part(click_id)
    report['score_parts'] = [{'id': p.id, 'name': p.name} for p in score.parts]
    report['pupil_part'] = pupil.name if pupil else ''
    report['click_part'] = click.name if click else ''
    report['written_bars'] = len(score.bars)
    if pupil is None:
        raise ScoreImportError("Couldn't tell which part in the score is the pupil's. Please choose it below.")
    if click is None:
        report['warnings'].append(
            "There's no click (Wood Block) part in the score, so the metronome can't be checked.")

    # ---- playing order, checked against the MIDI's length ----------------
    midi_q = midi.length_quarters
    order = play_order(score.bars)
    played_q = float(sum(score.bars[i].quarters for i in order))
    if abs(played_q - midi_q) > LENGTH_TOLERANCE_Q:
        alt = play_order(score.bars, repeats_after_jump=True)
        alt_q = float(sum(score.bars[i].quarters for i in alt))
        if alt != order and abs(alt_q - midi_q) <= LENGTH_TOLERANCE_Q:
            order, played_q = alt, alt_q
            report['warnings'].append("Sibelius took repeats again after the D.S./D.C. The app follows the MIDI.")
        else:
            raise ScoreImportError(
                f"The MIDI and MusicXML don't agree on the length of the piece "
                f"({_fmt_q(midi_q)} crotchet beats in the MIDI, {_fmt_q(played_q)} in the score "
                f"with repeats played). Please export both again from the same version of the score.")
    report['played_bars'] = len(order)

    # ---- bars in played order ---------------------------------------------
    bars, beats = [], []
    passes = {}
    q = Fraction(0)
    for n, idx in enumerate(order, start=1):
        wb = score.bars[idx]
        passes[idx] = passes.get(idx, 0) + 1
        start = midi.seconds(float(q))
        end = midi.seconds(float(q + wb.quarters))
        bq = beat_quarters(wb.time)
        first_beat = len(beats)
        k = Fraction(0)
        while k < wb.quarters - Fraction(1, 1000):
            beats.append(round(midi.seconds(float(q + k)), 4))
            k += bq
        bars.append({
            'n': n, 'index': idx, 'written': wb.number, 'pass': passes[idx],
            'q': float(q), 'quarters': float(wb.quarters), 'time': wb.time,
            'start': round(start, 4), 'dur': round(end - start, 4),
            'beat0': first_beat, 'beats': len(beats) - first_beat,
        })
        q += wb.quarters
    duration = midi.seconds(float(q))

    # ---- the pupil's notes, bar by bar --------------------------------------
    track = midi.track_named(pupil.name)
    if track is None:
        raise ScoreImportError(f"The MIDI file has no track called \"{pupil.name}\". "
                               "Please export the MIDI and MusicXML from the same score.")
    _check_notes(report, bars, pupil, track, midi.ppq)

    # ---- landmarks and phrases ---------------------------------------------
    occurrences = {}
    for b in bars:
        occurrences.setdefault(b['index'], []).append(b)

    def times_at(idx, pos_q):
        return [{'bar': b['n'], 'time': round(midi.seconds(b['q'] + float(pos_q)), 4), 'pass': b['pass']}
                for b in occurrences.get(idx, [])]

    sections = []
    seen_keys = set()
    for wb in score.bars:
        for text in wb.rehearsal:
            key = text if text not in seen_keys else f"{text} (bar {wb.number})"
            seen_keys.add(key)
            occ = times_at(wb.index, 0)
            if occ:
                sections.append({'key': key, 'default_name': text, 'kind': 'section',
                                 'index': wb.index, 'written': wb.number, 'beat_q': 0.0, 'beat': '1',
                                 'occurrences': occ})
    report['rehearsal_marks'] = len(sections)
    if not sections:
        report['warnings'].append(
            "The score has no rehearsal marks, so the whole piece is one section. "
            "Add rehearsal marks (A, B, C…) in Sibelius to give pupils places to start from.")
        sections.append({'key': 'Start', 'default_name': 'Start', 'kind': 'section', 'index': 0,
                         'written': score.bars[0].number, 'beat_q': 0.0, 'beat': '1', 'occurrences': times_at(0, 0)})

    # A "P" can go on any staff: on the pupil's, it can sit on the exact
    # note (a phrase starting on a quaver), which a click on crotchets can't.
    marks = sorted({m for part in score.parts for m in part.phrase_marks})
    report['phrase_marks'] = len(marks)
    pupil_onsets = {}
    for idx, bar_notes in enumerate(pupil.notes):
        pupil_onsets[idx] = [on for on, pitch in bar_notes if pitch is not None]
    phrase_fallback = not marks
    if phrase_fallback:
        report['warnings'].append(
            f"No \"P\" phrase marks found in the score. Gaps will start and end at "
            f"rehearsal marks and every {FALLBACK_PHRASE_BARS} bars instead.")
        first = 1 if score.bars[0].implicit else 0
        positions = {(i, Fraction(0)) for i in range(first, len(score.bars), FALLBACK_PHRASE_BARS)}
        positions |= {(s['index'], Fraction(0)) for s in sections}
        marks = sorted(positions)
    else:
        for idx, pos in marks:
            if not any(abs(on - pos) <= Fraction(ONSET_TOLERANCE_Q).limit_denominator(1000)
                       for on in pupil_onsets.get(idx, [])):
                report['warnings'].append(
                    f"The \"P\" in bar {score.bars[idx].number} (beat {_fmt_beat(pos, score.bars[idx].time)}) "
                    f"isn't where the {pupil.name} plays a note.")

    phrases = []
    for idx, pos in marks:
        occ = times_at(idx, pos)
        if occ:
            phrases.append({'index': idx, 'written': score.bars[idx].number, 'beat_q': float(pos),
                            'beat': _fmt_beat(pos, score.bars[idx].time), 'occurrences': occ})
    phrases.sort(key=lambda p: p['occurrences'][0]['time'])
    report['phrase_fallback'] = phrase_fallback

    # Marked phrase starts are landmarks too (stages 8-9 start "from any
    # landmark"), named after the section they fall in: the section's start
    # is its phrase 1, so the next is "A, phrase 2". Fallback phrases (every
    # 2 bars) are too mechanical to be landmarks.
    section_starts = sorted(((s['index'], s) for s in sections), key=lambda x: x[0])
    landmarks = list(sections)
    counts = {}
    for ph in sorted([] if phrase_fallback else phrases, key=lambda p: (p['index'], p['beat_q'])):
        if ph['beat_q'] == 0 and any(s['index'] == ph['index'] for s in sections):
            continue
        owner = None
        for idx, s in section_starts:
            if idx <= ph['index']:
                owner = s
        base = owner['default_name'] if owner else 'Opening'
        counts[base] = counts.get(base, 1 if owner else 0) + 1
        landmarks.append({'key': f"P{ph['index']}@{ph['beat_q']:g}",
                          'default_name': f"{base}, phrase {counts[base]}", 'kind': 'phrase',
                          'index': ph['index'], 'written': ph['written'], 'beat_q': ph['beat_q'],
                          'beat': ph['beat'], 'occurrences': ph['occurrences']})
    landmarks.sort(key=lambda lm: lm['occurrences'][0]['time'])

    # ---- the click ----------------------------------------------------------
    click_times = []
    if click:
        click_track = midi.track_named(click.name)
        if click_track and click_track.notes:
            click_times = sorted({round(midi.tick_to_seconds(t), 4) for t, _ in click_track.notes})
        else:
            report['warnings'].append(f"The MIDI file has no notes for the {click.name} part.")
    audio_first_click = None
    if click_times and click_audio_onsets is not None:
        audio_first_click = _line_up_click(report, click_times, click_audio_onsets)

    # ---- summary for the check page ----------------------------------------
    # ---- summary for the check page ----------------------------------------
    report['duration'] = round(duration, 3)
    report['tempo_start'] = round(midi.bpm_at(0), 1)
    report['tempo_changes'] = len(midi.tempos) - 1
    report['time_signatures'] = _time_changes(bars)

    return {
        'bars': bars,
        'beats': beats,
        'sections': [s['key'] for s in sections],
        'landmarks': landmarks,
        'phrases': phrases,
        # When the click part's first note sounds, as the server decodes the
        # audio: the player compares its own decode with this (encoder delay).
        'click_first_onset': audio_first_click,
        'duration': round(duration, 4),
    }


def _line_up_click(report, midi_times, audio_onsets):
    """Line the click audio up with the MIDI's click notes.

    Tries each early audio attack as the first MIDI click and keeps the
    offset that matches the most clicks, so extra sounds (such as Sibelius's
    count-in click, which it renders into every part) don't throw it.
    Returns the audio time of the first MIDI click, or None.
    """
    midi_times = midi_times[:CLICKS_COMPARED]
    if not audio_onsets:
        report['errors'].append("No clicks could be heard in the click part's audio.")
        return None

    def matched(offset):
        return sum(1 for t in midi_times if _nearest(audio_onsets, t + offset) <= CLICK_MATCH_S)

    candidates = {0.0} | {a - midi_times[0] for a in audio_onsets[:16]}
    best = max(sorted(candidates, key=abs), key=matched)
    share = matched(best) / len(midi_times)
    # Refine: the median error of the clicks that matched
    errors = sorted(e for e in (_nearest_signed(audio_onsets, t + best) for t in midi_times)
                    if abs(e) <= CLICK_MATCH_S)
    if errors:
        best += errors[len(errors) // 2]
    report['click_offset_ms'] = round(best * 1000)
    report['click_match'] = round(share * 100)
    if share < 0.8:
        report['errors'].append(
            "The click audio doesn't line up with the MIDI's click notes. Please export the audio and the "
            "MIDI again from the same version of the score.")
        return None
    if abs(best) > CLICK_TOLERANCE_S:
        report['errors'].append(
            f"The click audio is {abs(best) * 1000:.0f} ms {'later' if best > 0 else 'earlier'} than the MIDI. "
            "Please export the audio and the MIDI again from the same version of the score.")
        return None
    early = [a for a in audio_onsets if a < midi_times[0] + best - 0.05]
    if early:
        report['warnings'].append(
            f"The click audio has {len(early)} click{'s' if len(early) != 1 else ''} before the music starts, "
            "probably Sibelius's count-in. Sibelius usually puts it in every exported part, so "
            "pupils would hear it. Switch off the count-in click in Sibelius before exporting the audio.")
    return round(midi_times[0] + best, 4)


def _nearest_signed(sorted_times, t):
    """Signed distance from t to the nearest time in a sorted list."""
    i = bisect_left(sorted_times, t)
    return min((sorted_times[j] - t for j in (i - 1, i) if 0 <= j < len(sorted_times)), key=abs)


def _nearest(sorted_times, t):
    return abs(_nearest_signed(sorted_times, t))


def _check_notes(report, bars, pupil, track, ppq):
    """Does the MIDI play the pupil's written notes, bar by bar, in this order?

    A bar passes if at least half its written notes sound at the right time
    and pitch: MIDI adds notes for trills and other ornaments, and tuplets are
    rounded in MusicXML, so an exact match is too strict.
    """
    midi_notes = sorted((t / ppq, p) for t, p in track.notes)
    tol = ONSET_TOLERANCE_Q
    wrong, inexact = [], 0
    j = 0
    for b in bars:
        start, end = b['q'], b['q'] + b['quarters']
        while j < len(midi_notes) and midi_notes[j][0] < start - tol:
            j += 1
        k = j
        window = []
        while k < len(midi_notes) and midi_notes[k][0] < end - tol:
            window.append((midi_notes[k][0] - start, midi_notes[k][1]))
            k += 1
        written = [(float(on), p) for on, p in pupil.notes[b['index']] if p is not None]
        if not written:
            if window:
                wrong.append(b)
            continue
        found = sum(1 for on, p in written
                    if any(p == mp and abs(on - mon) <= tol for mon, mp in window))
        if found * 2 < len(written):
            wrong.append(b)
        elif found < len(written):
            inexact += 1
    report['note_check'] = {'bars': len(bars), 'wrong': len(wrong), 'inexact': inexact}
    if wrong:
        listed = ', '.join(f"{b['n']} (score bar {b['written']})" for b in wrong[:5])
        more = f" and {len(wrong) - 5} more" if len(wrong) > 5 else ''
        report['errors'].append(
            f"The MIDI doesn't play the {pupil.name} part in the order the score's repeats and jumps give. "
            f"Played bars that differ: {listed}{more}.")
    elif inexact:
        report['warnings'].append(
            f"{inexact} bar{'s' if inexact != 1 else ''} of the {pupil.name} part sound slightly different in the "
            f"MIDI (usually trills or other ornaments). This is fine.")


def _time_changes(bars):
    out, last = [], None
    for b in bars:
        if b['time'] != last:
            out.append({'bar': b['n'], 'time': b['time']})
            last = b['time']
    return out


def _fmt_q(q):
    return f"{q:.2f}".rstrip('0').rstrip('.')


def _fmt_beat(pos, time):
    """Position in a bar as a beat number: 1, 2, 2.5 ..."""
    beat = Fraction(pos) / beat_quarters(time) + 1
    return f"{float(beat):.2f}".rstrip('0').rstrip('.')
