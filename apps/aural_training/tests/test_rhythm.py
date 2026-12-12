"""
Rhythm (agreed 12 Dec 2026): Tap it back, Which rhythm?, Spot the change and
Feel the beat. Each activity has its own levels (seven, or four for Feel the
beat), the same in both stages, passed by a test; practice is unscored but
counts as practising.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.aural_training import rhythm_levels as RL
from apps.aural_training.models import AuralPracticeDay, SkillProgress, SKILL_CHOICES
from apps.aural_training.summary import aural_one_line, learner_aural_summary

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user

ATTEMPT_URL = '/aural-training/api/skill/attempt/'
PRACTISED_URL = '/aural-training/api/skill/practised/'
RESET_URL = '/aural-training/api/progress/reset/'


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


class RhythmLevelTests(TestCase):
    def setUp(self):
        self.user = make_user('drummer')
        self.client.force_login(self.user)

    def test_skills_for_every_activity_and_level(self):
        names = dict(SKILL_CHOICES)
        for activity in ('tap', 'which', 'change'):
            for n in range(1, 8):
                self.assertIn(f'rhythm.{activity}.level{n}', names)
            self.assertNotIn(f'rhythm.{activity}.level8', names)
        for n in range(1, 5):
            self.assertIn(f'rhythm.beat.level{n}', names)
        self.assertNotIn('rhythm.beat.level5', names)
        self.assertEqual(RL.total_levels(), 25)
        self.assertIn('six-eight time', names['rhythm.tap.level7'])

    def test_each_activity_opens_its_own_levels(self):
        rows = RL.learner_rhythm_rows(self.user)
        self.assertEqual(sorted(rows), sorted(RL.ACTIVITIES))
        self.assertEqual([r['open'] for r in rows['tap']], [True] + [False] * 6)
        self.assertEqual(len(rows['beat']), 4)
        post(self.client, ATTEMPT_URL, {'skill': 'rhythm.tap.level1', 'score': 4, 'max_score': 5})
        rows = RL.learner_rhythm_rows(self.user)
        self.assertTrue(rows['tap'][1]['open'] and rows['tap'][1]['current'])
        self.assertFalse(rows['which'][1]['open'])

    def test_tests_pass_at_the_set_scores(self):
        self.assertEqual(RL.TESTS, {'tap': (5, 4), 'which': (10, 8), 'change': (10, 8), 'beat': (8, 6)})
        self.assertFalse(post(self.client, ATTEMPT_URL, {'skill': 'rhythm.beat.level1', 'score': 5, 'max_score': 8}).json()['passed'])
        self.assertTrue(post(self.client, ATTEMPT_URL, {'skill': 'rhythm.beat.level1', 'score': 6, 'max_score': 8}).json()['passed'])

    def test_practice_counts_as_practising_but_not_as_a_test(self):
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'rhythm.which.level3'}).status_code, 200)
        record = SkillProgress.objects.get(student=self.user, skill='rhythm.which.level3')
        self.assertEqual(record.attempts, 0)
        self.assertIsNotNone(record.last_practised_at)
        self.assertTrue(AuralPracticeDay.objects.filter(student=self.user).exists())
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'rhythm.beat.level5'}).status_code, 400)

    def test_reset_one_activity(self):
        for skill in ['rhythm.tap.level1', 'rhythm.tap.level2', 'rhythm.beat.level1', 'melody.which.level1']:
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True, attempts=1)
        res = post(self.client, RESET_URL, {'scope': 'rhythm', 'activity': 'tap'})
        self.assertEqual(res.json(), {'reset': 'rhythm', 'activity': 'tap'})
        self.assertEqual(sorted(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)),
                         ['melody.which.level1', 'rhythm.beat.level1'])

    def test_reset_one_level(self):
        for n in (1, 2):
            SkillProgress.objects.create(student=self.user, skill=f'rhythm.change.level{n}', passed=True, attempts=1)
        res = post(self.client, RESET_URL, {'scope': 'rhythm', 'activity': 'change', 'level': 2})
        self.assertEqual(res.json()['level'], 2)
        self.assertEqual(list(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)), ['rhythm.change.level1'])
        self.assertEqual(post(self.client, RESET_URL, {'scope': 'rhythm', 'activity': 'beat', 'level': 5}).status_code, 400)
        self.assertEqual(post(self.client, RESET_URL, {'scope': 'rhythm', 'activity': 'clap'}).status_code, 400)

    def test_each_child_has_their_own_levels(self):
        guardian = make_user('parent', guardian=True)
        child = make_child(guardian, 9)
        self.client.force_login(guardian)
        post(self.client, ATTEMPT_URL, {'skill': 'rhythm.which.level1', 'score': 9, 'max_score': 10, 'child_profile': str(child.id)})
        self.assertTrue(RL.learner_rhythm_rows(guardian, child)['which'][0]['passed'])
        self.assertFalse(RL.learner_rhythm_rows(guardian)['which'][0]['passed'])


class RhythmSummaryTests(TestCase):
    def setUp(self):
        self.user = make_user('drummer')

    def test_summary_counts_rhythm(self):
        SkillProgress.objects.create(student=self.user, skill='rhythm.tap.level1', passed=True, attempts=1,
                                     best_score=5, max_score=5, passed_at=timezone.now())
        SkillProgress.objects.create(student=self.user, skill='rhythm.beat.level1', passed=True, attempts=1,
                                     best_score=7, max_score=8, passed_at=timezone.now())
        summary = learner_aural_summary(self.user)
        self.assertEqual(summary['rhythm_passed'], 2)
        self.assertEqual(summary['rhythm_levels_total'], 25)
        self.assertEqual(summary['steps_and_levels_passed'], 2)
        self.assertIn('Rhythm 2/25', aural_one_line(summary))

    def test_one_line_leaves_rhythm_out_until_tried(self):
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True, attempts=1, best_score=8, max_score=8)
        self.assertNotIn('Rhythm', aural_one_line(learner_aural_summary(self.user)))

    def test_retest_due_and_stuck(self):
        SkillProgress.objects.create(student=self.user, skill='rhythm.which.level1', passed=True, attempts=1,
                                     best_score=9, max_score=10, passed_at=timezone.now() - timedelta(days=31))
        SkillProgress.objects.create(student=self.user, skill='rhythm.which.level2', attempts=3, best_score=6, max_score=10)
        summary = learner_aural_summary(self.user)
        which = next(a for a in summary['rhythm_activities'] if a['activity'] == 'which')
        self.assertEqual(which['retests_due'], [1])
        self.assertEqual(which['level'], 2)
        self.assertIn('Rhythm: Which rhythm? level 2', [s['short'] for s in summary['stuck']])


@STATIC
class RhythmPageTests(TestCase):
    def setUp(self):
        self.user = make_user('drummer')
        self.client.force_login(self.user)

    def test_page_sends_levels_and_tests(self):
        res = self.client.get('/aural-training/rhythm/')
        self.assertEqual(res.status_code, 200)
        for script in ['rhythm-core.js', 'melody-staff.js', 'rhythm-trainer.js', 'audio-engine.js']:
            self.assertContains(res, 'js/aural/' + script)
        self.assertContains(res, 'id="tap-pad"')
        config = res.context['trainer_config']
        self.assertEqual(sorted(config['levels']), sorted(RL.ACTIVITIES))
        self.assertEqual(len(config['levels']['tap']), 7)
        self.assertEqual(len(config['levels']['beat']), 4)
        self.assertEqual(config['tests']['beat'], {'length': 8, 'pass': 6})
        self.assertFalse(config['openAll'])

    def test_the_same_in_stage_two(self):
        post(self.client, ATTEMPT_URL, {'skill': 'rhythm.tap.level1', 'score': 5, 'max_score': 5})
        res = self.client.get('/aural-training/rhythm/?stage=2')
        self.assertContains(res, 'Rhythm is the same in both stages')
        self.assertTrue(res.context['trainer_config']['levels']['tap'][0]['passed'])

    def test_tabs_and_overview_put_rhythm_after_melodies(self):
        html = self.client.get('/aural-training/').content.decode()
        tabs = html[html.index('aural-tabs'):html.index('</nav>', html.index('aural-tabs'))]
        order = [tabs.index(t) for t in ['Sing the Scale', 'Intervals', 'Melodies', 'Rhythm', 'Chords', 'Cadences', 'Aural Tests']]
        self.assertEqual(order, sorted(order))
        for url in ('/aural-training/', '/aural-training/?stage=2'):
            html = self.client.get(url).content.decode()
            self.assertIn('data-part="rhythm"', html)
            self.assertIn('<span class="opacity-50">4.</span> Rhythm', html)
            self.assertIn('<span class="opacity-50">7.</span> Aural Tests', html)

    def test_overview_carries_on_with_rhythm_in_both_stages(self):
        SkillProgress.objects.create(student=self.user, skill='rhythm.beat.level1', attempts=1, last_practised_at=timezone.now())
        self.assertContains(self.client.get('/aural-training/'), 'Carry on with Rhythm')
        self.assertContains(self.client.get('/aural-training/?stage=2'), 'Carry on with Rhythm')

    def test_teacher_preview_opens_every_level(self):
        self.user.profile.is_teacher = True
        self.user.profile.save()
        SkillProgress.objects.create(student=self.user, skill='rhythm.tap.level1', attempts=1, best_score=1, max_score=5)
        for url in ('/aural-training/rhythm/', '/aural-training/rhythm/?stage=2'):
            res = self.client.get(url)
            self.assertContains(res, 'data-teacher-preview')
            config = res.context['trainer_config']
            self.assertTrue(config['openAll'])
            self.assertTrue(all(r['open'] for rows in config['levels'].values() for r in rows))
