from django.test import TestCase, override_settings
from django.urls import reverse

from apps.aural_training.models import SkillProgress, StudentIntervalProgress, VoiceSettings
from apps.aural_training.tests.test_scale_singing import make_user


class CadenceProgressTests(TestCase):
    def setUp(self):
        self.user = make_user('cadence-student')
        self.client.force_login(self.user)

    def attempt(self, score, level=1):
        return self.client.post('/aural-training/api/skill/attempt/', {
            'skill': f'cadence.level{level}', 'score': score, 'max_score': 10,
        }, content_type='application/json')

    def test_round_passes_at_eight_out_of_ten(self):
        self.assertFalse(self.attempt(7).json()['passed'])
        self.assertTrue(self.attempt(8).json()['passed'])

    def test_cadence_progress_lists_only_cadence_skills(self):
        self.attempt(9, level=2)
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True)
        data = self.client.get('/aural-training/api/cadence/progress/').json()
        self.assertEqual([s['skill'] for s in data['skills']], ['cadence.level2'])

    def test_reset_cadences_leaves_scale_and_intervals(self):
        self.client.get('/aural-training/api/progress/')
        StudentIntervalProgress.objects.filter(student=self.user).update(attempts=2)
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True)
        self.attempt(9)
        res = self.client.post('/aural-training/api/progress/reset/', {'scope': 'cadences'}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(SkillProgress.objects.filter(skill__startswith='cadence.').exists())
        self.assertTrue(SkillProgress.objects.filter(skill='scale.up').exists())
        self.assertTrue(StudentIntervalProgress.objects.filter(student=self.user, attempts=2).exists())

    def test_reset_one_level_leaves_the_others(self):
        for level in (1, 2, 3):
            self.attempt(9, level=level)
        res = self.client.post('/aural-training/api/progress/reset/', {'scope': 'cadences', 'level': 2},
                               content_type='application/json')
        self.assertEqual(res.json(), {'reset': 'cadences', 'level': 2})
        left = sorted(SkillProgress.objects.filter(student=self.user).values_list('skill', flat=True))
        self.assertEqual(left, ['cadence.level1', 'cadence.level3'])
        bad = self.client.post('/aural-training/api/progress/reset/', {'scope': 'cadences', 'level': 9},
                               content_type='application/json')
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(SkillProgress.objects.filter(student=self.user).count(), 2)


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class CadencePageTests(TestCase):
    def test_page_loads_with_config_and_speed(self):
        user = make_user('cadence-page')
        VoiceSettings.objects.create(student=user, voice_type='child', tonic_midi=60, playback_speed='slow')
        SkillProgress.objects.create(student=user, skill='cadence.level1', passed=True, best_score=9, max_score=10, attempts=1)
        self.client.force_login(user)
        res = self.client.get(reverse('aural_training:cadence_training'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="cadence-config"')
        self.assertContains(res, '"playbackSpeed": "slow"')
        self.assertContains(res, '"cadence.level1"')
        self.assertContains(res, 'tab-active')
