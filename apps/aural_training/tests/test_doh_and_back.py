"""
Sing the Scale's "Doh and back" steps (doh re, doh mi ...; going down;
from top doh), between Sing it going down and Jump to a note.
"""
from django.test import TestCase

from apps.aural_training.models import SkillProgress, VoiceSettings
from apps.aural_training.summary import aural_one_line, learner_aural_summary

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_user

NEW_SKILLS = ['scale.doh_up', 'scale.doh_down', 'scale.top_doh']


class DohAndBackSkillTests(TestCase):
    def setUp(self):
        self.user = make_user('singer')
        self.client.force_login(self.user)

    def test_new_steps_record_attempts_and_pass_at_three_quarters(self):
        for skill, max_score in zip(NEW_SKILLS, [6, 6, 7]):
            low = self.client.post('/aural-training/api/skill/attempt/',
                                   {'skill': skill, 'score': max_score - 2, 'max_score': max_score},
                                   content_type='application/json').json()
            self.assertFalse(low['passed'], skill)
            high = self.client.post('/aural-training/api/skill/attempt/',
                                    {'skill': skill, 'score': max_score - 1, 'max_score': max_score},
                                    content_type='application/json').json()
            self.assertTrue(high['passed'], skill)

    def test_start_again_clears_the_new_steps_too(self):
        for skill in NEW_SKILLS:
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True)
        self.client.post('/aural-training/api/progress/reset/', {'scope': 'scale'}, content_type='application/json')
        self.assertFalse(SkillProgress.objects.filter(skill__in=NEW_SKILLS).exists())


class DohAndBackSummaryTests(TestCase):
    def setUp(self):
        self.user = make_user('singer')

    def test_seven_steps_in_order(self):
        summary = learner_aural_summary(self.user)
        self.assertEqual([r['skill'] for r in summary['scale_steps']], [
            'scale.listen', 'scale.up', 'scale.down', *NEW_SKILLS, 'scale.jump',
        ])
        self.assertEqual(summary['scale_total'], 7)

    def test_five_note_mode_has_no_top_doh_step(self):
        VoiceSettings.objects.create(student=self.user, voice_type='changing', tonic_midi=43, five_note_mode=True)
        SkillProgress.objects.create(student=self.user, skill='scale.listen', passed=True, attempts=1,
                                     best_score=1, max_score=1)
        summary = learner_aural_summary(self.user)
        self.assertNotIn('scale.top_doh', [r['skill'] for r in summary['scale_steps']])
        self.assertEqual(summary['scale_total'], 6)
        self.assertIn('Sing the Scale 1/6', aural_one_line(summary))

    def test_learner_who_passed_jump_before_is_not_reported_stuck(self):
        for skill in ['scale.listen', 'scale.up', 'scale.down', 'scale.jump']:
            SkillProgress.objects.create(student=self.user, skill=skill, passed=True, attempts=1,
                                         best_score=4, max_score=5)
        summary = learner_aural_summary(self.user)
        self.assertEqual(summary['scale_passed'], 4)
        self.assertEqual(summary['stuck'], [])


@STATIC
class DohAndBackPageTests(TestCase):
    def test_page_lists_the_seven_steps_and_listen_first(self):
        user = make_user('singer')
        self.client.force_login(user)
        res = self.client.get('/aural-training/scale/')
        for stage in ['doh_up', 'doh_down', 'top_doh']:
            self.assertContains(res, f'data-stage="{stage}"')
        self.assertContains(res, 'Doh and back, going up')
        self.assertContains(res, 'id="stage-listen-first"')
        self.assertContains(res, 'all the steps will be cleared')

    def test_page_has_free_sing(self):
        user = make_user('free_singer')
        self.client.force_login(user)
        res = self.client.get('/aural-training/scale/')
        self.assertContains(res, 'data-stage="free"')
        self.assertContains(res, 'id="free-history"')
