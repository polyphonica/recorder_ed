"""
Melodies (agreed 12 Dec 2026): Which line?, Spot the change, and Sing or play
it back. Each activity has its own seven levels (Stage 1 major, Stage 2 minor),
passed by a test; practice is unscored but counts as practising.
"""
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from apps.aural_training import melody_levels as ML
from apps.aural_training.models import AuralPracticeDay, IntervalSettings, SkillProgress, SKILL_CHOICES, VoiceSettings
from apps.aural_training.summary import aural_one_line, learner_aural_summary

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user

ATTEMPT_URL = '/aural-training/api/skill/attempt/'
PRACTISED_URL = '/aural-training/api/skill/practised/'
RESET_URL = '/aural-training/api/progress/reset/'


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


class MelodyLevelTests(TestCase):
    def setUp(self):
        self.user = make_user('melodist')
        self.client.force_login(self.user)

    def test_skills_for_every_activity_level_and_stage(self):
        names = dict(SKILL_CHOICES)
        for activity in ML.ACTIVITIES:
            for n in range(1, 8):
                self.assertIn(f'melody.{activity}.level{n}', names)
                self.assertIn(f'melody.s2.{activity}.level{n}', names)
        self.assertNotIn('melody.which.level8', names)
        self.assertIn('minor: la, ti and doh', names['melody.s2.sing.level1'])

    def test_each_activity_opens_its_own_levels(self):
        rows = ML.learner_melody_rows(self.user)
        self.assertEqual(sorted(rows), sorted(ML.ACTIVITIES))
        self.assertEqual([r['open'] for r in rows['which']], [True] + [False] * 6)
        post(self.client, ATTEMPT_URL, {'skill': 'melody.which.level1', 'score': 8, 'max_score': 10})
        rows = ML.learner_melody_rows(self.user)
        self.assertTrue(rows['which'][1]['open'] and rows['which'][1]['current'])
        self.assertFalse(rows['change'][1]['open'])
        self.assertFalse(rows['sing'][1]['open'])

    def test_sing_test_is_five_tunes_four_to_pass(self):
        self.assertEqual(ML.TESTS['sing'], (5, 4))
        self.assertFalse(post(self.client, ATTEMPT_URL, {'skill': 'melody.sing.level1', 'score': 3, 'max_score': 5}).json()['passed'])
        self.assertTrue(post(self.client, ATTEMPT_URL, {'skill': 'melody.sing.level1', 'score': 4, 'max_score': 5}).json()['passed'])

    def test_stage_two_levels_are_separate(self):
        post(self.client, ATTEMPT_URL, {'skill': 'melody.s2.change.level1', 'score': 9, 'max_score': 10})
        self.assertTrue(ML.learner_melody_rows(self.user, stage=2)['change'][0]['passed'])
        self.assertFalse(ML.learner_melody_rows(self.user)['change'][0]['passed'])
        self.assertEqual(ML.learner_melody_rows(self.user, stage=2)['change'][0]['label'], 'La, ti and doh')

    def test_practice_counts_as_practising_but_not_as_a_test(self):
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'melody.change.level2'}).status_code, 200)
        record = SkillProgress.objects.get(student=self.user, skill='melody.change.level2')
        self.assertEqual(record.attempts, 0)
        self.assertIsNotNone(record.last_practised_at)
        self.assertTrue(AuralPracticeDay.objects.filter(student=self.user).exists())
        self.assertEqual(post(self.client, PRACTISED_URL, {'skill': 'melody.change.level9'}).status_code, 400)

    def test_reset_one_activity_one_stage(self):
        for skill in ['melody.which.level1', 'melody.which.level2', 'melody.sing.level1', 'melody.s2.which.level1', 'chord.level1']:
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True, attempts=1)
        res = post(self.client, RESET_URL, {'scope': 'melodies', 'activity': 'which', 'stage': 1})
        self.assertEqual(res.json(), {'reset': 'melodies', 'activity': 'which', 'stage': 1})
        self.assertEqual(sorted(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)),
                         ['chord.level1', 'melody.s2.which.level1', 'melody.sing.level1'])

    def test_reset_one_level(self):
        for n in (1, 2):
            SkillProgress.objects.create(student=self.user, skill=f'melody.sing.level{n}', passed=True, attempts=1)
        res = post(self.client, RESET_URL, {'scope': 'melodies', 'activity': 'sing', 'stage': 1, 'level': 1})
        self.assertEqual(res.json()['level'], 1)
        self.assertEqual(list(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True)), ['melody.sing.level2'])
        self.assertEqual(post(self.client, RESET_URL, {'scope': 'melodies', 'activity': 'sing', 'level': 8}).status_code, 400)
        self.assertEqual(post(self.client, RESET_URL, {'scope': 'melodies', 'activity': 'hum'}).status_code, 400)

    def test_each_child_has_their_own_levels(self):
        guardian = make_user('parent', guardian=True)
        child = make_child(guardian, 9)
        self.client.force_login(guardian)
        post(self.client, ATTEMPT_URL, {'skill': 'melody.which.level1', 'score': 9, 'max_score': 10, 'child_profile': str(child.id)})
        self.assertTrue(ML.learner_melody_rows(guardian, child)['which'][0]['passed'])
        self.assertFalse(ML.learner_melody_rows(guardian)['which'][0]['passed'])


class MelodySummaryTests(TestCase):
    def setUp(self):
        self.user = make_user('melodist')

    def test_summary_counts_melodies(self):
        SkillProgress.objects.create(student=self.user, skill='melody.which.level1', passed=True, attempts=1,
                                     best_score=8, max_score=10, passed_at=timezone.now())
        SkillProgress.objects.create(student=self.user, skill='melody.s2.sing.level1', passed=True, attempts=1,
                                     best_score=4, max_score=5, passed_at=timezone.now())
        summary = learner_aural_summary(self.user)
        self.assertEqual((summary['melodies_passed'], summary['melodies2_passed']), (1, 1))
        self.assertEqual(summary['melody_levels_total'], 21)
        self.assertEqual(summary['steps_and_levels_passed'], 2)
        line = aural_one_line(summary)
        self.assertIn('Melodies 1/21', line)
        self.assertIn('Melodies Stage 2 1/21', line)

    def test_one_line_leaves_melodies_out_until_tried(self):
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True, attempts=1, best_score=8, max_score=8)
        self.assertNotIn('Melodies', aural_one_line(learner_aural_summary(self.user)))

    def test_retest_due_and_stuck(self):
        SkillProgress.objects.create(student=self.user, skill='melody.change.level1', passed=True, attempts=1,
                                     best_score=9, max_score=10, passed_at=timezone.now() - timedelta(days=31))
        SkillProgress.objects.create(student=self.user, skill='melody.change.level2', attempts=3, best_score=6, max_score=10)
        summary = learner_aural_summary(self.user)
        change = next(a for a in summary['melody_activities'] if a['stage'] == 1 and a['activity'] == 'change')
        self.assertEqual(change['retests_due'], [1])
        self.assertEqual(change['level'], 2)
        self.assertIn('Melodies: Spot the change level 2', [s['short'] for s in summary['stuck']])


@STATIC
class MelodyPageTests(TestCase):
    def setUp(self):
        self.user = make_user('melodist')
        self.client.force_login(self.user)

    def test_page_sends_levels_tests_voice_and_clef(self):
        res = self.client.get('/aural-training/melodies/')
        self.assertEqual(res.status_code, 200)
        for script in ['melody-core.js', 'melody-staff.js', 'melody-trainer.js', 'pitch-tracker.js']:
            self.assertContains(res, 'js/aural/' + script)
        config = res.context['trainer_config']
        self.assertEqual(sorted(config['levels']), sorted(ML.ACTIVITIES))
        self.assertEqual(len(config['levels']['sing']), 7)
        self.assertEqual(config['tests']['which'], {'length': 10, 'pass': 8})
        self.assertEqual(config['tests']['sing'], {'length': 5, 'pass': 4})
        self.assertEqual(config['clef'], 'treble')
        self.assertFalse(config['voice']['saved'])
        VoiceSettings.objects.create(student=self.user, voice_type='lower', tonic_midi=48)
        IntervalSettings.objects.create(student=self.user, clef='bass')
        config = self.client.get('/aural-training/melodies/').context['trainer_config']
        self.assertEqual((config['voice']['tonic_midi'], config['clef']), (48, 'bass'))

    def test_stage_two(self):
        config = self.client.get('/aural-training/melodies/?stage=2').context['trainer_config']
        self.assertEqual(config['stage'], 2)
        self.assertTrue(all(r['skill'].startswith('melody.s2.') for rows in config['levels'].values() for r in rows))

    def test_tabs_list_melodies_between_intervals_and_chords(self):
        html = self.client.get('/aural-training/').content.decode()
        tabs = html[html.index('aural-tabs'):html.index('</nav>', html.index('aural-tabs'))]
        order = [tabs.index(t) for t in ['Sing the Scale', 'Intervals', 'Melodies', 'Chords', 'Cadences', 'Aural Tests']]
        self.assertEqual(order, sorted(order))
        self.assertContains(self.client.get('/aural-training/'), 'data-part="melodies"')
        self.assertContains(self.client.get('/aural-training/?stage=2'), 'data-part="melodies"')

    def test_overview_carries_on_with_melodies(self):
        SkillProgress.objects.create(student=self.user, skill='melody.sing.level1', attempts=1, last_practised_at=timezone.now())
        self.assertContains(self.client.get('/aural-training/'), 'Carry on with Melodies')

    def test_teacher_preview_opens_every_level(self):
        self.user.profile.is_teacher = True
        self.user.profile.save()
        # Every level of every activity, in both stages, with no test passed,
        # even after failing one.
        SkillProgress.objects.create(student=self.user, skill='melody.which.level1', attempts=1, best_score=2, max_score=10)
        for url in ('/aural-training/melodies/', '/aural-training/melodies/?stage=2'):
            res = self.client.get(url)
            self.assertContains(res, 'data-teacher-preview')
            config = res.context['trainer_config']
            self.assertTrue(config['openAll'])
            self.assertTrue(all(r['open'] for rows in config['levels'].values() for r in rows))
