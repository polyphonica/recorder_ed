"""
Parser tests against real Sibelius exports. Expected values were verified by
ear and against the audio on 2 December 2026 (docs/MEMORY_TRAINER_PLAN.md).

memoriser_test: repeats, 1st/2nd-time bars, D.S. al Coda, metre changes,
  a rit. and a tempo, one "P" mark (bar 13, mid-bar, played twice).
allegro: Handel, repeat signs, 14 rehearsal marks, triplets, no "P" marks.
"""
import os
from fractions import Fraction
from unittest import TestCase

from apps.memory_trainer.score_import import ScoreImportError, midi, musicxml
from apps.memory_trainer.score_import.build import beat_quarters, build, pass_label
from apps.memory_trainer.score_import.order import play_order

FIXTURES = os.path.join(os.path.dirname(__file__), 'fixtures')


def _read(name):
    with open(os.path.join(FIXTURES, name), 'rb') as fh:
        return fh.read()


def _build(name, **kwargs):
    return build(_read(f'{name}.mid'), _read(f'{name}.musicxml'), f'{name}.musicxml', **kwargs)


class MidiTests(TestCase):
    def test_tempo_map_and_tracks(self):
        m = midi.parse(_read('memoriser_test.mid'))
        self.assertEqual(m.ppq, 960)
        self.assertEqual([t.name for t in m.tracks][1:], ['Alto Recorder', 'Wood Block'])
        self.assertAlmostEqual(m.length_quarters, 111, delta=0.01)
        self.assertAlmostEqual(m.bpm_at(0), 100.0, places=1)
        # The tempo change to 144 at quarter 69 lands at 41.4 s
        self.assertAlmostEqual(m.seconds(69), 41.4, places=3)
        self.assertAlmostEqual(m.bpm_at(70), 144.0, places=1)

    def test_rejects_non_midi(self):
        with self.assertRaises(ScoreImportError):
            midi.parse(b'not a midi file')


class MusicXmlTests(TestCase):
    def test_bars_repeats_and_jumps(self):
        score = musicxml.load(_read('memoriser_test.musicxml'))
        self.assertEqual(len(score.bars), 22)
        self.assertEqual([p.name for p in score.parts], ['Alto Recorder', 'Wood Block'])
        bar13 = score.bars[12]
        self.assertEqual(bar13.time, '6/8')
        self.assertIn('segno', bar13.jumps)
        self.assertIn('tocoda', score.bars[15].jumps)
        self.assertIn('dalsegno', score.bars[18].jumps)
        self.assertEqual(score.bars[7].ending_start, [1])

    def test_phrase_mark_position_ignores_visual_offset(self):
        score = musicxml.load(_read('memoriser_test.musicxml'))
        click = score.part('P2')
        self.assertEqual(click.phrase_marks, [(12, Fraction(1))])

    def test_rehearsal_marks(self):
        score = musicxml.load(_read('allegro.musicxml'))
        marks = [m for b in score.bars for m in b.rehearsal]
        self.assertEqual(marks, list('ABCDEFGHIJKLMN'))

    def test_rejects_garbage(self):
        with self.assertRaises(ScoreImportError):
            musicxml.load(b'<html></html>')


class OrderTests(TestCase):
    def test_memoriser_test_order(self):
        score = musicxml.load(_read('memoriser_test.musicxml'))
        order = [score.bars[i].number for i in play_order(score.bars)]
        self.assertEqual(' '.join(order),
                         '1 2 3 4 5 2 3 4 5 6 7 8 6 7 9 10 11 12 13 14 15 16 17 18 19 13 14 15 16 20 21 22')

    def test_allegro_repeats(self):
        score = musicxml.load(_read('allegro.musicxml'))
        order = play_order(score.bars)
        self.assertEqual(len(order), 113)


class BuildTests(TestCase):
    def test_memoriser_test(self):
        structure, report = _build('memoriser_test')
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['played_bars'], 32)
        self.assertEqual(report['note_check'], {'bars': 32, 'wrong': 0, 'inexact': 0})
        self.assertEqual(report['pupil_part'], 'Alto Recorder')
        self.assertEqual(report['click_part'], 'Wood Block')
        # The "P" was heard at these times on 2 December 2026
        [phrase] = structure['phrases']
        times = [o['time'] for o in phrase['occurrences']]
        self.assertAlmostEqual(times[0], 41.817, delta=0.001)
        self.assertAlmostEqual(times[1], 51.138, delta=0.001)
        self.assertIsNone(structure['click_first_onset'])  # no click audio given
        self.assertEqual([t['time'] for t in report['time_signatures']], ['4/4', '3/4', '6/8'])
        # No rehearsal marks: one "Start" section, plus the phrase as a landmark
        self.assertEqual(structure['sections'], ['Start'])
        self.assertEqual([lm['default_name'] for lm in structure['landmarks']], ['Start', 'Start, phrase 2'])

    def test_allegro(self):
        structure, report = _build('allegro')
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['played_bars'], 113)
        # Triplets are rounded in MusicXML; the tolerant check still passes every bar
        self.assertEqual(report['note_check']['wrong'], 0)
        self.assertTrue(report['phrase_fallback'])
        self.assertEqual(structure['sections'], list('ABCDEFGHIJKLMN'))
        # Fallback phrases are not landmarks
        self.assertTrue(all(lm['kind'] == 'section' for lm in structure['landmarks']))
        a = structure['landmarks'][0]
        self.assertEqual([o['bar'] for o in a['occurrences']], [2, 10])
        # 12/8: four dotted-crotchet beats a bar
        self.assertEqual(structure['bars'][0]['beats'], 4)
        self.assertEqual(len(structure['beats']), 113 * 4)
        self.assertAlmostEqual(structure['duration'], 678 * 60 / 126, places=2)

    def test_bars_are_contiguous(self):
        structure, _ = _build('memoriser_test')
        bars = structure['bars']
        for prev, nxt in zip(bars, bars[1:]):
            self.assertAlmostEqual(prev['start'] + prev['dur'], nxt['start'], places=3)
        self.assertAlmostEqual(bars[-1]['start'] + bars[-1]['dur'], structure['duration'], places=3)

    def test_mismatched_files_fail(self):
        structure, report = build(_read('allegro.mid'), _read('memoriser_test.musicxml'))
        self.assertIsNone(structure)
        self.assertIn("don't agree on the length", report['errors'][0])

    def midi_clicks(self):
        m = midi.parse(_read('memoriser_test.mid'))
        track = m.track_named('Wood Block')
        return sorted({m.tick_to_seconds(t) for t, _ in track.notes})

    def test_click_audio_lined_up(self):
        clicks = self.midi_clicks()
        structure, report = _build('memoriser_test', click_audio_onsets=[t + 0.01 for t in clicks])
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['click_offset_ms'], 10)
        self.assertEqual(report['click_match'], 100)
        self.assertAlmostEqual(structure['click_first_onset'], 2.41, places=3)

    def test_count_in_clicks_are_ignored_with_a_warning(self):
        # The real Memoriser Test exports have Sibelius's count-in in bar 1
        clicks = [0.0, 0.6, 1.2, 1.8] + self.midi_clicks()
        structure, report = _build('memoriser_test', click_audio_onsets=clicks)
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['click_offset_ms'], 0)
        self.assertEqual(structure['click_first_onset'], 2.4)
        self.assertIn('4 clicks before the music starts', ' '.join(report['warnings']))

    def test_late_click_audio_fails(self):
        clicks = [t + 0.1 for t in self.midi_clicks()]
        structure, report = _build('memoriser_test', click_audio_onsets=clicks)
        self.assertIsNone(structure)
        self.assertIn('100 ms later', report['errors'][0])

    def test_unrelated_click_audio_fails(self):
        structure, report = _build('memoriser_test', click_audio_onsets=[k * 0.517 for k in range(100)])
        self.assertIsNone(structure)
        self.assertIn("doesn't line up", report['errors'][0])

    def _p_on_pupil_staff(self, before_note):
        """The Memoriser Test with its "P" moved from the Wood Block staff to
        the recorder's, just before note `before_note` (0-based) of bar 13."""
        import xml.etree.ElementTree as ET
        root = ET.fromstring(_read('memoriser_test.musicxml'))
        recorder, block = root.findall('part')
        bar = block.findall('measure')[12]
        [p] = [d for d in bar.findall('direction') if d.findtext('direction-type/words') == 'P']
        bar.remove(p)
        bar = recorder.findall('measure')[12]
        note = bar.findall('note')[before_note]
        bar.insert(list(bar).index(note), p)
        return build(_read('memoriser_test.mid'), ET.tostring(root), 'memoriser_test.musicxml')

    def test_phrase_mark_on_pupil_staff(self):
        structure, report = self._p_on_pupil_staff(2)   # third quaver = beat 2 in 6/8 quavers
        self.assertEqual(report['errors'], [])
        self.assertEqual(report['phrase_marks'], 1)
        [phrase] = structure['phrases']
        self.assertAlmostEqual(phrase['occurrences'][0]['time'], 41.817, delta=0.001)

    def test_phrase_mark_on_an_offbeat_quaver(self):
        # A phrase starting on the 4th quaver: no Wood Block note there
        structure, report = self._p_on_pupil_staff(3)
        self.assertEqual(report['errors'], [])
        self.assertFalse(any('"P"' in w for w in report['warnings']))
        [phrase] = structure['phrases']
        self.assertEqual(phrase['beat_q'], 1.5)
        # One quaver (at 144 bpm) after the original mark
        self.assertAlmostEqual(phrase['occurrences'][0]['time'], 41.817 + 60 / 144 / 2, delta=0.001)

    def test_chosen_pupil_part(self):
        _, report = _build('memoriser_test', pupil_part_id='P1', click_part_id='P2')
        self.assertEqual(report['pupil_part'], 'Alto Recorder')


class HelperTests(TestCase):
    def test_beat_quarters(self):
        self.assertEqual(beat_quarters('4/4'), 1)
        self.assertEqual(beat_quarters('6/8'), Fraction(3, 2))
        self.assertEqual(beat_quarters('3/8'), Fraction(1, 2))
        self.assertEqual(beat_quarters('2/2'), 2)

    def test_pass_label(self):
        self.assertEqual(pass_label('B', 1), 'B')
        self.assertEqual(pass_label('B', 2), 'B, second time')
