"""
Interval Training's scored levels (docs/INTERVAL_LEVELS_PLAN.md, step 1):
ten levels, level results as SkillProgress, pupils keep their place from the
old 8 levels, and re-tests are due 30 days after a pass.
"""
import importlib
from datetime import timedelta

from django.apps import apps as django_apps
from django.test import TestCase
from django.utils import timezone

from apps.aural_training import interval_levels as IL
from apps.aural_training.models import SkillProgress, StudentIntervalProgress

from .test_scale_singing import make_child, make_user

PROGRESS_URL = '/aural-training/api/progress/'
ATTEMPT_URL = '/aural-training/api/skill/attempt/'
RESET_URL = '/aural-training/api/progress/reset/'

# The intervals unlocked at each OLD level (1-8), as the old page left them.
OLD_LEVELS = [
    ['P5', 'P8'], ['P5', 'P8', 'P4'], ['P5', 'P8', 'P4', 'M3'], ['P5', 'P8', 'P4', 'M3', 'm3'],
    ['P5', 'P8', 'P4', 'M3', 'm3', 'M6'], ['P5', 'P8', 'P4', 'M3', 'm3', 'M6', 'M2'],
    ['P5', 'P8', 'P4', 'M3', 'm3', 'M6', 'M2', 'm6', 'm2'],
    ['P5', 'P8', 'P4', 'M3', 'm3', 'M6', 'M2', 'm6', 'm2', 'M7', 'm7'],
]
# Old level -> the new level the pupil is working on.
OLD_TO_NEW = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 8, 8: 10}


class LevelListTests(TestCase):
    def test_ten_levels_one_new_interval_each_after_the_first(self):
        self.assertEqual(IL.LEVEL_COUNT, 10)
        self.assertEqual(IL.level_intervals(1), ['P5', 'P8'])
        self.assertTrue(all(len(new) == 1 for new in IL.NEW_INTERVALS[1:]))
        self.assertEqual(sorted(IL.level_intervals(10)),
                         sorted(k for k, _ in StudentIntervalProgress.INTERVAL_CHOICES))

    def test_every_level_has_a_skill(self):
        from apps.aural_training.models import SKILL_CHOICES
        names = {k for k, _ in SKILL_CHOICES}
        for n in range(1, 11):
            self.assertIn(IL.skill_name(n), names)

    def test_pass_mark_is_eight_of_ten(self):
        from apps.aural_training.api.views import PASS_FRACTION
        self.assertTrue(8 >= 10 * PASS_FRACTION > 7)


class LevelProgressTests(TestCase):
    def setUp(self):
        self.user = make_user('lvl')
        self.client.force_login(self.user)

    def unlock(self, intervals, child=None):
        StudentIntervalProgress.objects.filter(
            student=self.user, child_profile=child, interval__in=intervals).update(unlocked=True)

    def load(self, child=None):
        url = PROGRESS_URL + (f'?child_profile={child.id}' if child else '')
        return self.client.get(url).json()

    def attempt(self, n, score, child=None):
        body = {'skill': IL.skill_name(n), 'score': score, 'max_score': 10}
        if child:
            body['child_profile'] = str(child.id)
        return self.client.post(ATTEMPT_URL, body, content_type='application/json').json()

    def test_new_pupil_is_on_level_one_with_the_rest_locked(self):
        data = self.load()
        self.assertEqual(data['test_level'], 1)
        self.assertEqual([r['open'] for r in data['levels']], [True] + [False] * 9)
        self.assertFalse(any(r['passed'] for r in data['levels']))

    def test_passing_a_test_records_the_score_and_when(self):
        self.load()
        result = self.attempt(1, 9)
        self.assertTrue(result['passed'])
        self.assertIsNotNone(result['passed_at'])
        self.assertFalse(self.attempt(2, 7)['passed'])

    def test_passed_level_moves_the_pupil_on_once_the_next_interval_is_unlocked(self):
        self.load()
        self.attempt(1, 8)
        self.unlock(['P4'])           # the page unlocks the next level's interval on a pass
        data = self.load()
        self.assertEqual(data['test_level'], 2)
        self.assertEqual(data['levels'][0]['best_score'], 8)

    def test_old_levels_map_to_new_levels(self):
        for old, new in OLD_TO_NEW.items():
            with self.subTest(old_level=old):
                SkillProgress.objects.filter(student=self.user).delete()
                StudentIntervalProgress.objects.filter(student=self.user).delete()
                self.load()
                self.unlock(OLD_LEVELS[old - 1])
                data = self.load()
                self.assertEqual(data['test_level'], new)
                below = data['levels'][:new - 1]
                self.assertTrue(all(r['passed'] and r['best_score'] is None for r in below))
                # Recorded, so the re-test clock has started.
                self.assertEqual(SkillProgress.objects.filter(
                    student=self.user, skill__startswith='interval.', passed=True).count(), new - 1)

    def test_retest_due_thirty_days_after_a_pass_and_a_retest_restarts_the_clock(self):
        self.load()
        self.attempt(1, 10)
        self.unlock(['P4'])
        record = SkillProgress.objects.get(student=self.user, skill='interval.level1')
        record.passed_at = timezone.now() - timedelta(days=29)
        record.save()
        self.assertFalse(self.load()['levels'][0]['retest_due'])
        record.passed_at = timezone.now() - timedelta(days=31)
        record.save()
        level1 = self.load()['levels'][0]
        self.assertTrue(level1['retest_due'])
        self.assertTrue(level1['passed'])                  # a prompt, not a lock
        self.assertEqual(self.load()['test_level'], 2)
        self.attempt(1, 5)                                  # failed re-test: still passed, still due
        self.assertTrue(self.load()['levels'][0]['retest_due'])
        self.attempt(1, 8)
        self.assertFalse(self.load()['levels'][0]['retest_due'])

    def test_reset_all_clears_level_results(self):
        self.load()
        self.attempt(1, 9)
        self.client.post(RESET_URL, {'scope': 'intervals'}, content_type='application/json')
        self.assertFalse(SkillProgress.objects.filter(student=self.user, skill__startswith='interval.').exists())
        self.assertEqual(self.load()['test_level'], 1)

    def test_each_child_has_their_own_levels(self):
        parent = make_user('lvlparent', guardian=True)
        self.client.force_login(parent)
        self.user = parent
        amy, ben = make_child(parent, 8), make_child(parent, 10)
        self.load(amy)
        self.load(ben)
        self.unlock(OLD_LEVELS[3], child=amy)
        self.assertEqual(self.load(amy)['test_level'], 4)
        self.assertEqual(self.load(ben)['test_level'], 1)
        self.attempt(1, 9, child=ben)
        self.assertEqual(SkillProgress.objects.get(child_profile=ben, skill='interval.level1').best_score, 9)
        self.assertFalse(SkillProgress.objects.filter(child_profile=amy, skill='interval.level1', best_score=9).exists())


class MigrationTests(TestCase):
    """The data migration (0013) gives pupils the same levels as the load-time rule."""

    def run_migration(self):
        module = importlib.import_module('apps.aural_training.migrations.0013_interval_levels')
        module.record_levels_passed(django_apps, None)

    def test_pupils_and_children_keep_their_place(self):
        pupil = make_user('mig')
        parent = make_user('migparent', guardian=True)
        child = make_child(parent, 9)
        for interval, _ in StudentIntervalProgress.INTERVAL_CHOICES:
            StudentIntervalProgress.objects.create(student=pupil, interval=interval,
                                                   unlocked=interval in OLD_LEVELS[6])
            StudentIntervalProgress.objects.create(student=parent, child_profile=child, interval=interval,
                                                   unlocked=interval in OLD_LEVELS[1])
        self.run_migration()
        self.run_migration()   # safe to run twice
        pupil_levels = set(SkillProgress.objects.filter(student=pupil, child_profile=None)
                           .values_list('skill', flat=True))
        self.assertEqual(pupil_levels, {f'interval.level{n}' for n in range(1, 8)})
        child_levels = set(SkillProgress.objects.filter(child_profile=child).values_list('skill', flat=True))
        self.assertEqual(child_levels, {'interval.level1'})
        self.assertFalse(SkillProgress.objects.filter(student=parent, child_profile=None).exists())
        self.assertTrue(all(r.passed and r.passed_at for r in SkillProgress.objects.all()))

    def test_existing_passed_skills_get_a_passed_date(self):
        pupil = make_user('mig2')
        when = timezone.now() - timedelta(days=3)
        SkillProgress.objects.create(student=pupil, skill='cadence.level1', passed=True,
                                     best_score=9, max_score=10, last_practised_at=when)
        self.run_migration()
        self.assertEqual(SkillProgress.objects.get(student=pupil, skill='cadence.level1').passed_at, when)
