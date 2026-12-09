"""
Chords (Hear it): name a chord by what it does in a major key. Four levels
(I IV V, + vi, + ii, + V7), each passed by a 10-question test, 8 to pass,
re-test due 30 days after a pass; practice is unscored but counts as practising.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.aural_training import chord_levels as CL
from apps.aural_training.models import AuralPracticeDay, SkillProgress, VoiceSettings
from apps.aural_training.summary import aural_one_line, learner_aural_summary

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user

ATTEMPT_URL = '/aural-training/api/skill/attempt/'
PRACTISED_URL = '/aural-training/api/skill/practised/'
RESET_URL = '/aural-training/api/progress/reset/'


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


class ChordLevelTests(TestCase):
    def setUp(self):
        self.user = make_user('chorister')
        self.client.force_login(self.user)

    def test_levels_add_vi_then_ii_then_v7(self):
        self.assertEqual(CL.NEW_CHORDS, [['I', 'IV', 'V'], ['VI'], ['II'], ['V7']])
        self.assertEqual(CL.level_chords(3), ['I', 'IV', 'V', 'VI', 'II'])
        rows = CL.learner_chord_rows(self.user)
        self.assertEqual([r['open'] for r in rows], [True, False, False, False])
        self.assertEqual(CL.current_level(rows), 1)

    def test_a_test_passes_at_eight_and_opens_the_next_level(self):
        low = post(self.client, ATTEMPT_URL, {'skill': 'chord.level1', 'score': 7, 'max_score': 10}).json()
        self.assertFalse(low['passed'])
        high = post(self.client, ATTEMPT_URL, {'skill': 'chord.level1', 'score': 8, 'max_score': 10}).json()
        self.assertTrue(high['passed'])
        rows = CL.learner_chord_rows(self.user)
        self.assertTrue(rows[0]['passed'])
        self.assertTrue(rows[1]['open'] and rows[1]['current'])
        self.assertFalse(rows[2]['open'])

    def test_retest_due_thirty_days_after_passing(self):
        SkillProgress.objects.create(student=self.user, skill='chord.level1', passed=True, attempts=1,
                                     best_score=9, max_score=10, passed_at=timezone.now() - timedelta(days=31))
        rows = CL.learner_chord_rows(self.user)
        self.assertTrue(rows[0]['retest_due'])
        summary = learner_aural_summary(self.user)
        self.assertEqual(summary['chord_retests_due'], [1])
        self.assertIn('Chords 1/4 (re-test due on level 1)', aural_one_line(summary))

    def test_practice_counts_as_practising_but_not_as_a_test(self):
        res = post(self.client, PRACTISED_URL, {'skill': 'chord.level1'})
        self.assertEqual(res.status_code, 200)
        record = SkillProgress.objects.get(student=self.user, skill='chord.level1')
        self.assertEqual(record.attempts, 0)
        self.assertIsNotNone(record.last_practised_at)
        self.assertTrue(AuralPracticeDay.objects.filter(student=self.user).exists())
        # Only Chords skills, and only real ones
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'scale.up'}).status_code, 400)
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'chord.level9'}).status_code, 400)

    def test_singing_the_home_chord_marks_the_day_but_saves_no_level(self):
        res = post(self.client, PRACTISED_URL, {'skill': 'chord.sing_home'})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(AuralPracticeDay.objects.filter(student=self.user).exists())
        self.assertFalse(SkillProgress.objects.filter(student=self.user).exists())

    def test_reset_one_level_keeps_the_others_and_later_levels_open(self):
        for n in (1, 2, 3):
            post(self.client, ATTEMPT_URL, {'skill': f'chord.level{n}', 'score': 9, 'max_score': 10})
        res = post(self.client, RESET_URL, {'scope': 'chords', 'level': 2})
        self.assertEqual(res.json(), {'reset': 'chords', 'level': 2})
        rows = CL.learner_chord_rows(self.user)
        self.assertEqual([r['passed'] for r in rows], [True, False, True, False])
        self.assertEqual([r['open'] for r in rows], [True, True, True, True])
        self.assertEqual(CL.current_level(rows), 2)
        self.assertEqual(post(self.client, RESET_URL, {'scope': 'chords', 'level': 5}).status_code, 400)

    def test_reset_clears_only_chords(self):
        for skill in ['chord.level1', 'cadence.level1', 'scale.up']:
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True, attempts=1)
        res = post(self.client, RESET_URL, {'scope': 'chords'})
        self.assertEqual(res.json(), {'reset': 'chords'})
        self.assertEqual(sorted(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)),
                         ['cadence.level1', 'scale.up'])

    def test_each_child_has_their_own_levels(self):
        guardian = make_user('parent', guardian=True)
        child = make_child(guardian, 9)
        self.client.force_login(guardian)
        post(self.client, ATTEMPT_URL, {'skill': 'chord.level1', 'score': 9, 'max_score': 10, 'child_profile': str(child.id)})
        self.assertTrue(CL.learner_chord_rows(guardian, child)[0]['passed'])
        self.assertFalse(CL.learner_chord_rows(guardian)[0]['passed'])


class ChordSummaryTests(TestCase):
    def setUp(self):
        self.user = make_user('chorister')

    def test_summary_counts_chords_in_steps_and_levels(self):
        SkillProgress.objects.create(student=self.user, skill='chord.level1', passed=True, attempts=1,
                                     best_score=8, max_score=10, passed_at=timezone.now())
        summary = learner_aural_summary(self.user)
        self.assertEqual(summary['chords_passed'], 1)
        self.assertEqual(summary['chord_level'], 2)
        self.assertEqual(summary['steps_and_levels_passed'], 1)
        self.assertIn('Chords 1/4', aural_one_line(summary))

    def test_one_line_leaves_chords_out_until_tried(self):
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True, attempts=1, best_score=8, max_score=8)
        self.assertNotIn('Chords', aural_one_line(learner_aural_summary(self.user)))

    def test_stuck_on_a_chords_level(self):
        SkillProgress.objects.create(student=self.user, skill='chord.level1', attempts=3, best_score=6, max_score=10)
        stuck = learner_aural_summary(self.user)['stuck']
        self.assertIn('Chords level 1', [s['short'] for s in stuck])


@STATIC
class ChordPageTests(TestCase):
    def setUp(self):
        self.user = make_user('chorister')
        self.client.force_login(self.user)

    def test_page_sends_the_levels_and_test_rules(self):
        res = self.client.get('/aural-training/chords/')
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'js/aural/chord-trainer.js')
        config = res.context['trainer_config']
        self.assertEqual([r['new_chords'] for r in config['levels']], CL.NEW_CHORDS)
        self.assertEqual((config['testLength'], config['testPass'], config['minEachNew']), (10, 8, 3))

    def test_sing_it_uses_the_key_from_sing_the_scale(self):
        res = self.client.get('/aural-training/chords/')
        self.assertContains(res, 'js/aural/chord-sing.js')
        self.assertContains(res, 'id="sing-section"')
        self.assertFalse(res.context['trainer_config']['voice']['saved'])
        VoiceSettings.objects.create(student=self.user, voice_type='lower', tonic_midi=48)
        voice = self.client.get('/aural-training/chords/').context['trainer_config']['voice']
        self.assertEqual((voice['saved'], voice['tonic_midi']), (True, 48))

    def test_tabs_list_chords_between_intervals_and_cadences(self):
        html = self.client.get('/aural-training/').content.decode()
        tabs = html[html.index('aural-tabs'):html.index('</nav>', html.index('aural-tabs'))]
        order = [tabs.index(t) for t in ['Sing the Scale', 'Intervals', 'Chords', 'Cadences', 'Aural Tests']]
        self.assertEqual(order, sorted(order))
        self.assertContains(self.client.get('/aural-training/'), 'data-part="chords"')

    def test_overview_carries_on_with_chords(self):
        SkillProgress.objects.create(student=self.user, skill='chord.level1', attempts=1,
                                     last_practised_at=timezone.now())
        self.assertContains(self.client.get('/aural-training/'), 'Carry on with Chords')
