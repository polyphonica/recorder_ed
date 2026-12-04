"""
Run plan rules (docs/MEMORY_TRAINER_PLAN.md "Run plans"), checked over many
seeds: every gap ends where the audio can rejoin, shares near the target,
G1 keeps bars 1-2 and the final bar, lead-ins and count-ins.
"""
from unittest import TestCase

from apps.memory_trainer.runplan import (
    GAP_LEVELS, MIN_ANCHOR_BARS, STAGES, PlanError, Timeline, listen_plan, make_plan, rejoin_points,
    stage_settings,
)
from apps.memory_trainer.tests.test_score_import import _build

SEEDS = range(1, 41)


def synthetic(n_bars=48, bar_dur=2.0, phrase_bars=(), sections=(), upbeat_phrases=()):
    """A 4/4 piece at 120 bpm. Bars are 1-based in the arguments.

    upbeat_phrases: bars whose phrase starts on beat 4 of the bar before.
    """
    bars = [{'n': i + 1, 'index': i, 'written': str(i + 1), 'pass': 1, 'q': i * 4.0, 'quarters': 4.0,
             'time': '4/4', 'start': i * bar_dur, 'dur': bar_dur, 'beat0': i * 4, 'beats': 4}
            for i in range(n_bars)]
    beats = [i * bar_dur / 4 for i in range(n_bars * 4)]

    def occ(bar, offset=0.0):
        return [{'bar': bar, 'time': (bar - 1) * bar_dur + offset, 'pass': 1}]

    phrases = [{'index': b - 1, 'written': str(b), 'beat_q': 0.0, 'beat': '1', 'occurrences': occ(b)}
               for b in phrase_bars]
    phrases += [{'index': b - 2, 'written': str(b - 1), 'beat_q': 3.0, 'beat': '4',
                 'occurrences': occ(b, -bar_dur / 4)} for b in upbeat_phrases]
    landmarks = [{'key': label, 'default_name': label, 'kind': 'section', 'index': b - 1, 'written': str(b),
                  'beat_q': 0.0, 'beat': '1', 'occurrences': occ(b)} for label, b in sections]
    landmarks += [{'key': f'P{p["index"]}@{p["beat_q"]:g}', 'default_name': f'phrase {p["written"]}',
                   'kind': 'phrase', 'index': p['index'], 'written': p['written'], 'beat_q': p['beat_q'],
                   'beat': p['beat'], 'occurrences': p['occurrences']} for p in phrases]
    landmarks.sort(key=lambda lm: lm['occurrences'][0]['time'])
    return {'bars': bars, 'beats': beats, 'landmarks': landmarks, 'phrases': phrases,
            'sections': [s[0] for s in sections], 'duration': n_bars * bar_dur, 'click_first_onset': 0.0}


# 2-bar phrases, with three 1-bar and 4-bar ones mixed in, sections every 8 bars
PIECE = synthetic(
    n_bars=48,
    phrase_bars=[1, 3, 5, 6, 7, 9, 11, 13, 17, 19, 21, 23, 25, 26, 27, 29, 33, 35, 37, 39, 41, 43, 45, 47],
    sections=[('A', 1), ('B', 9), ('C', 17), ('D', 25), ('E', 33), ('F', 41)],
)


class RunPlanTestMixin:
    def assert_plan_rules(self, structure, plan):
        tl = Timeline(structure)
        rejoin = set(rejoin_points(structure)) | {plan['end'], structure['duration']}
        gaps = plan['gaps']
        level = plan['settings']['gaps']
        for g in gaps:
            self.assertLess(g['from'], g['to'])
            self.assertGreaterEqual(g['from'], plan['start'] - 1e-4)
            self.assertLessEqual(g['to'], plan['end'] + 1e-4)
            # R6/R10: the audio rejoins only where a phrase or section starts
            self.assertTrue(any(abs(g['to'] - t) < 1e-4 for t in rejoin), g)
            if level in ('G1', 'G2'):
                self.assertTrue(any(abs(g['from'] - t) < 1e-4 for t in rejoin | {plan['start']}), g)
        for a, b in zip(gaps, gaps[1:]):
            self.assertGreaterEqual(tl.bars_between(a['to'], b['from']), MIN_ANCHOR_BARS - 0.02)
        self.assertLessEqual(plan['play_from'], plan['start'])
        self.assertGreaterEqual(plan['play_to'], plan['end'])


class StageTests(RunPlanTestMixin, TestCase):
    def test_every_stage_obeys_the_rules(self):
        for stage in STAGES:
            for seed in SEEDS:
                with self.subTest(stage=stage, seed=seed):
                    plan = make_plan(PIECE, stage_settings(stage), seed=seed)
                    self.assert_plan_rules(PIECE, plan)
                    self.assertTrue(plan['gaps'], 'every run has at least one gap')

    def test_run_through_shares_near_target(self):
        for stage in (1, 2):
            target = GAP_LEVELS[STAGES[stage]['gaps']]['share']
            for seed in SEEDS:
                plan = make_plan(PIECE, stage_settings(stage), seed=seed)
                self.assertAlmostEqual(plan['share'], target, delta=0.10, msg=f'stage {stage} seed {seed}')

    def test_gap_lengths_in_range_where_phrases_allow(self):
        for stage in (1, 2, 6):
            lo, hi = GAP_LEVELS[STAGES[stage]['gaps']]['bars']
            for seed in SEEDS:
                plan = make_plan(PIECE, stage_settings(stage), seed=seed)
                for g in plan['gaps']:
                    self.assertTrue(lo - 0.01 <= g['bars'] <= hi + 0.01, (stage, seed, g))

    def test_g1_keeps_opening_bars_and_final_bar(self):
        for seed in SEEDS:
            plan = make_plan(PIECE, stage_settings(1), seed=seed)
            for g in plan['gaps']:
                self.assertGreaterEqual(g['from'], 4.0)      # bar 3 starts at 4 s
                self.assertLessEqual(g['to'], 94.0)          # bar 48 starts at 94 s

    def test_gaps_change_between_runs(self):
        layouts = {tuple((g['from'], g['to']) for g in make_plan(PIECE, stage_settings(2), seed=s)['gaps'])
                   for s in SEEDS}
        self.assertGreater(len(layouts), 10)

    def test_same_seed_same_plan(self):
        self.assertEqual(make_plan(PIECE, stage_settings(6), seed=7), make_plan(PIECE, stage_settings(6), seed=7))

    def test_full_run_through(self):
        plan = make_plan(PIECE, stage_settings(3), seed=1)
        self.assertEqual([(g['from'], g['to']) for g in plan['gaps']], [(0.0, 96.0)])
        self.assertEqual(plan['share'], 1.0)
        self.assertIsNone(plan['count_in'])

    def test_g4_mostly_silent(self):
        shares = [make_plan(PIECE, {'gaps': 'G4', 'start': 'beginning', 'lead_in': None}, seed=s)['share']
                  for s in SEEDS]
        self.assertAlmostEqual(sum(shares) / len(shares), 0.65, delta=0.10)


class StartTests(RunPlanTestMixin, TestCase):
    def test_section_starts_use_sections_only(self):
        starts = {make_plan(PIECE, stage_settings(4), seed=s)['start'] for s in SEEDS}
        self.assertTrue(starts <= {0.0, 16.0, 32.0, 48.0, 64.0, 80.0}, starts)
        self.assertGreater(len(starts), 3)

    def test_first_gap_starts_at_the_landmark(self):
        for stage in range(4, 10):
            for seed in SEEDS:
                plan = make_plan(PIECE, stage_settings(stage), seed=seed)
                self.assertAlmostEqual(plan['gaps'][0]['from'], plan['start'], places=4)

    def test_section_run_stops_at_next_section_with_a_tail(self):
        plan = make_plan(PIECE, stage_settings(5), start_at=('B', 1), seed=1)
        self.assertEqual((plan['start'], plan['end']), (16.0, 32.0))
        self.assertEqual(plan['play_to'], 34.0)  # one bar more to hear the audio rejoin
        self.assertEqual(plan['start_label'], 'B')

    def test_lead_ins(self):
        four = make_plan(PIECE, stage_settings(4), start_at=('C', 1), seed=1)
        self.assertEqual(four['lead_in'], {'from': 24.0, 'to': 32.0})
        self.assertEqual(four['play_from'], 24.0)
        self.assertIsNone(four['count_in'])
        one = make_plan(PIECE, stage_settings(5), start_at=('C', 1), seed=1)
        self.assertEqual(one['lead_in'], {'from': 30.0, 'to': 32.0})

    def test_lead_in_clamped_at_the_start(self):
        plan = make_plan(PIECE, stage_settings(4), start_at=('B', 1), seed=1)
        self.assertEqual(plan['lead_in'], {'from': 8.0, 'to': 16.0})

    def test_count_in_is_one_bar_of_click(self):
        plan = make_plan(PIECE, stage_settings(7), start_at=('C', 1), seed=1)
        self.assertIsNone(plan['lead_in'])
        self.assertEqual((plan['count_in']['from'], plan['count_in']['to']), (30.0, 32.0))
        self.assertEqual(plan['count_in']['beats'], [30.0, 30.5, 31.0, 31.5])
        self.assertFalse(plan['count_in']['synthetic'])

    def test_count_in_leads_into_an_upbeat(self):
        piece = synthetic(n_bars=24, phrase_bars=[1, 5, 13], upbeat_phrases=[9],
                          sections=[('A', 1), ('B', 13)])
        plan = make_plan(piece, stage_settings(8), start_at=('P7@3', 1), seed=1)
        self.assertEqual(plan['start'], 15.5)   # beat 4 of bar 8
        self.assertEqual((plan['count_in']['from'], plan['count_in']['to']), (13.5, 15.5))
        self.assertEqual(plan['gaps'][0]['from'], 15.5)

    def test_count_in_at_the_very_start_is_synthetic(self):
        plan = make_plan(PIECE, stage_settings(7), start_at=('A', 1), seed=1)
        self.assertTrue(plan['count_in']['synthetic'])
        self.assertEqual(plan['count_in']['beats'], [-2.0, -1.5, -1.0, -0.5])
        self.assertEqual(plan['play_from'], 0.0)

    def test_any_landmark_includes_phrases(self):
        kinds = {make_plan(PIECE, stage_settings(8), seed=s)['start'] for s in SEEDS}
        self.assertTrue(kinds - {0.0, 16.0, 32.0, 48.0, 64.0, 80.0}, 'some starts are phrase landmarks')

    def test_last_section_first_starts_run_through_at_a_section(self):
        plan = make_plan(PIECE, stage_settings(2), start_at=('F', 1), seed=3)
        self.assertEqual((plan['start'], plan['end']), (80.0, 96.0))
        self.assertEqual(plan['count_in']['to'], 80.0)
        self.assert_plan_rules(PIECE, plan)

    def test_landmark_names_and_metronome(self):
        plan = make_plan(PIECE, stage_settings(4), names={'B': 'Second idea'}, start_at=('B', 1),
                         metronome='gaps', seed=1)
        self.assertEqual(plan['start_label'], 'Second idea')
        self.assertIn([16.0, 'Second idea'], plan['landmarks'])
        self.assertEqual(plan['metronome'], 'gaps')
        self.assertEqual(make_plan(PIECE, stage_settings(4), metronome='loud', seed=1)['metronome'], 'throughout')

    def test_bad_input(self):
        with self.assertRaises(PlanError):
            stage_settings(10)
        with self.assertRaises(PlanError):
            make_plan(PIECE, stage_settings(4), start_at=('Z', 1))
        with self.assertRaises(PlanError):
            make_plan({}, stage_settings(1))

    def test_teacher_plan_has_bar_numbers(self):
        self.assertNotIn('bars', make_plan(PIECE, stage_settings(4), seed=1))
        plan = make_plan(PIECE, stage_settings(4), start_at=('B', 1), seed=1, teacher=True)
        self.assertEqual(plan['bars'][0], [8.0, 5, '5'])


class RealPieceTests(RunPlanTestMixin, TestCase):
    """The real exports: repeats (landmarks played twice) and sparse "P" marks."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.allegro = _build('allegro')[0]
        cls.memoriser = _build('memoriser_test')[0]

    def test_all_stages_on_real_pieces(self):
        for name, structure in (('allegro', self.allegro), ('memoriser', self.memoriser)):
            for stage in STAGES:
                for seed in range(1, 16):
                    with self.subTest(piece=name, stage=stage, seed=seed):
                        plan = make_plan(structure, stage_settings(stage), seed=seed)
                        self.assert_plan_rules(structure, plan)
                        self.assertTrue(plan['gaps'])

    def test_allegro_run_through_shares(self):
        for stage in (1, 2):
            target = GAP_LEVELS[STAGES[stage]['gaps']]['share']
            for seed in range(1, 16):
                self.assertAlmostEqual(make_plan(self.allegro, stage_settings(stage), seed=seed)['share'],
                                       target, delta=0.10)

    def test_real_piece_gaps_change_between_runs(self):
        # Always taking the fill nearest the target share gave identical runs
        for stage in (1, 2):
            layouts = {tuple(g['from'] for g in make_plan(self.allegro, stage_settings(stage), seed=s)['gaps'])
                       for s in range(1, 21)}
            self.assertGreater(len(layouts), 10, f'stage {stage}')

    def test_second_time_through_is_a_separate_start(self):
        plan = make_plan(self.allegro, stage_settings(4), start_at=('C', 2), seed=1)
        self.assertEqual(plan['start_label'], 'C, second time')
        self.assertGreater(plan['start'], make_plan(self.allegro, stage_settings(4), start_at=('C', 1), seed=1)['start'])

    def test_sparse_phrase_marks_still_give_a_first_gap(self):
        # One "P" (played twice): a start there runs to the end of the piece
        plan = make_plan(self.memoriser, stage_settings(8), start_at=('P12@1', 2), seed=1)
        self.assertEqual(plan['gaps'][0]['from'], plan['start'])

    def test_listen_plan(self):
        plan = listen_plan(self.allegro, 10.0, audio_offset=0.002)
        self.assertEqual((plan['play_from'], plan['gaps'], plan['audio_offset']), (10.0, [], 0.002))
