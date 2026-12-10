"""
Stage 1 and Stage 2 (agreed 9 Dec 2026): Stage 2 is minor keys and inversions.
Cadences levels 5-8 (minor) moved to Stage 2; Chords Stage 2 is inversions in a
major key with figured bass (chord.s2.level1-4: Ia/Ib, then V, then IV, then Ic).
"""
from django.test import TestCase

from apps.aural_training import chord_levels as CL
from apps.aural_training.models import SkillProgress
from apps.aural_training.summary import aural_one_line, learner_aural_summary

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_user

ATTEMPT_URL = '/aural-training/api/skill/attempt/'
RESET_URL = '/aural-training/api/progress/reset/'


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


@STATIC
class StageSwitchTests(TestCase):
    def setUp(self):
        self.user = make_user('stager')
        self.client.force_login(self.user)

    def test_stage_two_links_keep_the_stage(self):
        html = self.client.get('/aural-training/?stage=2').content.decode()
        self.assertIn('id="stage-switch"', html)
        self.assertIn('Chords: inversions', html)
        self.assertIn('/aural-training/chords/?', html)
        self.assertIn('stage=2', html[html.index('aural-tabs'):])

    def test_stage_one_is_the_default(self):
        res = self.client.get('/aural-training/chords/')
        self.assertEqual(res.context['stage'], 1)
        self.assertEqual(res.context['trainer_config']['stage'], 1)
        self.assertContains(res, 'id="sing-section"')

    def test_stage_two_chords_page_has_the_inversion_levels(self):
        res = self.client.get('/aural-training/chords/?stage=2')
        config = res.context['trainer_config']
        self.assertEqual(config['stage'], 2)
        self.assertEqual([r['new_chords'] for r in config['levels']],
                         [['Ia', 'Ib'], ['Va', 'Vb'], ['IVa', 'IVb'], ['Ic'], ['mI', 'mV'], ['mIV'], ['mVI'], ['mV7'],
                          ['mIa', 'mIb'], ['mVa', 'mVb'], ['mIVa', 'mIVb'], ['mIc'], ['mIIb']])
        self.assertEqual(config['levels'][1]['chords'], ['Ia', 'Ib', 'Va', 'Vb'])
        self.assertEqual(config['levels'][3]['chords'], ['Ia', 'Ib', 'Ic', 'IVa', 'IVb'])
        self.assertNotContains(res, 'id="sing-section"')   # Sing it is Stage 1 for now

    def test_stage_two_notes_on_tabs_that_are_the_same(self):
        self.assertContains(self.client.get('/aural-training/scale/?stage=2'), 'minor scale is coming')
        self.assertContains(self.client.get('/aural-training/intervals/?stage=2'), 'same in both stages')


class StageProgressTests(TestCase):
    def setUp(self):
        self.user = make_user('stager2')
        self.client.force_login(self.user)

    def test_chords_stage_two_levels_are_separate_from_stage_one(self):
        self.assertTrue(post(self.client, ATTEMPT_URL, {'skill': 'chord.s2.level1', 'score': 9, 'max_score': 10}).json()['passed'])
        stage1 = CL.learner_chord_rows(self.user)
        stage2 = CL.learner_chord_rows(self.user, stage=2)
        self.assertFalse(any(r['passed'] for r in stage1))
        self.assertEqual([r['passed'] for r in stage2], [True] + [False] * 12)
        self.assertEqual([r['open'] for r in stage2], [True, True] + [False] * 11)
        s = learner_aural_summary(self.user)
        self.assertEqual((s['chords_passed'], s['chords2_passed']), (0, 1))
        self.assertEqual(s['steps_and_levels_passed'], 1)
        self.assertIn('Chords Stage 2 1/13', aural_one_line(s))

    def test_reset_a_stage_leaves_the_other(self):
        for skill in ('chord.level1', 'chord.s2.level1', 'chord.s2.level2', 'cadence.level1', 'cadence.level5'):
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True, attempts=1, best_score=9, max_score=10)
        post(self.client, RESET_URL, {'scope': 'chords', 'stage': 2, 'level': 2})
        post(self.client, RESET_URL, {'scope': 'cadences', 'stage': 2})
        left = set(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True))
        self.assertEqual(left, {'chord.level1', 'chord.s2.level1', 'cadence.level1'})
        post(self.client, RESET_URL, {'scope': 'chords', 'stage': 1})
        left = set(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True))
        self.assertEqual(left, {'chord.s2.level1', 'cadence.level1'})

    def test_minor_cadences_are_stage_two(self):
        SkillProgress.objects.create(student=self.user, skill='cadence.level5', passed=False, attempts=3, best_score=5, max_score=10)
        s = learner_aural_summary(self.user)
        rows = {r['skill']: r for r in s['cadence_levels']}
        self.assertEqual((rows['cadence.level5']['stage'], rows['cadence.level5']['stage_n']), (2, 1))
        self.assertEqual((rows['cadence.level4']['stage'], rows['cadence.level4']['stage_n']), (1, 4))
        self.assertIn('Cadences Stage 2 level 1', [x['short'] for x in s['stuck']])


class FiguresTests(TestCase):
    def test_figures_are_stacked_without_a_line(self):
        from apps.aural_training.templatetags.aural_figures import figures
        html = figures('Ib (6/3) & <b>')
        self.assertIn('<span class="fig"', html)
        self.assertIn('<span>6</span><span>3</span>', html)
        self.assertNotIn('6/3', html)
        self.assertIn('&amp; &lt;b&gt;', html)

    def test_help_shorthand_makes_stacked_figures(self):
        from apps.help_center.management.commands.sync_help_articles import render
        html = render('The cadential {6/4}, scored 8/10.', [])
        self.assertIn('<span>6</span><span>4</span>', html)
        self.assertIn('8/10', html)


@STATIC
class MinorChordLevelTests(TestCase):
    """Chords Stage 2 levels 5-8 (agreed 10 Dec 2026): minor keys in root position."""

    def setUp(self):
        self.user = make_user('minorchords')
        self.client.force_login(self.user)

    def test_minor_levels_follow_the_inversions(self):
        self.assertEqual(CL.STAGE2_COUNT, 13)
        self.assertEqual(CL.level_chords(8, stage=2), ['mI', 'mIV', 'mV', 'mV7', 'mVI'])
        self.assertEqual(CL.level_label(5, stage=2), 'minor keys: I (tonic, minor chord), V (dominant, major chord)')
        self.assertEqual(CL.level_label(6, stage=2), 'minor keys: adds IV (subdominant, minor chord)')

    def test_minor_levels_save_reset_and_show_to_teachers(self):
        for n in (4, 5):
            self.assertTrue(post(self.client, ATTEMPT_URL, {'skill': f'chord.s2.level{n}', 'score': 9, 'max_score': 10}).json()['passed'])
        rows = CL.learner_chord_rows(self.user, stage=2)
        self.assertEqual([r['passed'] for r in rows[3:6]], [True, True, False])
        self.assertTrue(rows[5]['open'])
        s = learner_aural_summary(self.user, None)
        self.assertEqual((s['chords2_passed'], s['chord2_levels_total']), (2, 13))
        self.assertIn('Chords Stage 2 2/13', aural_one_line(s))
        post(self.client, RESET_URL, {'scope': 'chords', 'stage': 2, 'level': 5})
        self.assertEqual(set(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)), {'chord.s2.level4'})

    def test_practice_on_a_minor_level_is_noted(self):
        res = post(self.client, '/aural-training/api/skill/practised/', {'skill': 'chord.s2.level8'})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(SkillProgress.objects.filter(student=self.user, skill='chord.s2.level8').exists())

    def test_minor_inversion_levels(self):
        self.assertEqual(CL.level_chords(13, stage=2), ['mIa', 'mIb', 'mIc', 'mIIb', 'mIVa', 'mIVb'])
        self.assertEqual(CL.level_label(9, stage=2), 'minor inversions: Ia (5/3), Ib (6/3)')
        self.assertEqual(CL.level_label(13, stage=2), 'minor inversions: adds IIb (6/3, before V-I)')
        self.assertEqual(CL.level_label(8, stage=2), 'minor keys: adds V7 (dominant 7th)')
        self.assertEqual(post(self.client, ATTEMPT_URL, {'skill': 'chord.s2.level13', 'score': 8, 'max_score': 10}).status_code, 200)

    def test_overview_names_minor_keys(self):
        self.assertContains(self.client.get('/aural-training/?stage=2'), 'Chords: inversions and minor keys')
