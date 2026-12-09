"""
The aural trainer's overview page (/aural-training/): a card for each part,
progress for the chosen learner, and a button back to what they did last.
"""
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.aural_training.models import AuralTest, AuralTestSet, SkillProgress, StudentIntervalProgress

from .test_scale_singing import make_child, make_user

STATIC = override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})


@STATIC
class OverviewTests(TestCase):
    def setUp(self):
        self.parent = make_user('parent', guardian=True)
        self.child = make_child(self.parent, 10)
        self.client.force_login(self.parent)
        self.url = reverse('aural_training:overview')

    def test_front_page_is_the_overview_and_intervals_moved(self):
        self.assertEqual(self.url, '/aural-training/')
        self.assertEqual(reverse('aural_training:student_training'), '/aural-training/intervals/')
        res = self.client.get(self.url)
        self.assertContains(res, 'New here? Start with Sing the Scale')
        self.assertContains(res, 'Start here')
        for part in ('scale', 'intervals', 'cadences', 'tests'):
            self.assertContains(res, f'data-part="{part}"')

    def test_carry_on_goes_to_the_part_practised_last_for_that_child(self):
        now = timezone.now()
        SkillProgress.objects.create(student=self.parent, child_profile=self.child, skill='scale.listen',
                                     passed=True, best_score=4, max_score=4,
                                     last_practised_at=now - timezone.timedelta(days=2))
        SkillProgress.objects.create(student=self.parent, child_profile=self.child, skill='cadence.level1',
                                     passed=True, best_score=8, max_score=10, last_practised_at=now)
        res = self.client.get(self.url + f'?child={self.child.id}')
        self.assertContains(res, 'Carry on with Cadences')
        self.assertContains(res, f'/aural-training/cadences/?child={self.child.id}')
        self.assertContains(res, '1 of 7 steps passed')
        self.assertContains(res, '1 of 4 levels passed')   # Stage 1 Cadences: levels 1-4
        self.assertNotContains(res, 'Start here</span>')

        # The parent's own record is separate.
        self.assertContains(self.client.get(self.url), 'New here?')

    def test_intervals_level_and_carry_on(self):
        StudentIntervalProgress.objects.create(student=self.parent, interval='P5', attempts=6, correct=6, unlocked=True)
        res = self.client.get(self.url)
        self.assertContains(res, 'Carry on with Intervals')
        self.assertContains(res, 'Level 1 of 10')

    def test_counts_test_sets_from_teachers_with_tests(self):
        teacher = make_user('teacher')
        shared = AuralTestSet.objects.create(name='Grade 1', created_by=teacher, is_shared=True)
        AuralTestSet.objects.create(name='Empty', created_by=teacher, is_shared=True)
        AuralTest.objects.create(test_set=shared, title='One', instructions='Clap', audio_file='aural_tests/a.mp3')
        AuralTest.objects.create(test_set=shared, title='Two', instructions='Sing', audio_file='aural_tests/b.mp3')
        self.assertContains(self.client.get(self.url), '1 set of tests to try')
