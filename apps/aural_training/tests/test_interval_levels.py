from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.aural_training.interval_levels import LEVEL_COUNT, level_intervals
from apps.aural_training.models import StudentIntervalProgress

User = get_user_model()
URL = '/aural-training/api/progress/'


class IntervalLevelTests(TestCase):
    """The level to work on, as the progress API reports it (1-10)."""

    def setUp(self):
        self.user = User.objects.create_user('lv', 'lv@example.com', 'Passw0rd!x')
        self.user.profile.profile_completed = True
        self.user.profile.save()
        self.client.force_login(self.user)

    def unlock(self, intervals):
        StudentIntervalProgress.objects.filter(student=self.user, interval__in=intervals).update(unlocked=True)

    def test_new_student_starts_on_level_one(self):
        data = self.client.get(URL).json()
        self.assertEqual(data['test_level'], 1)
        self.assertNotIn('current_level', data)

    def test_level_is_first_level_not_passed(self):
        self.client.get(URL)
        self.unlock(level_intervals(3))
        self.assertEqual(self.client.get(URL).json()['test_level'], 3)

    def test_everything_unlocked_is_last_level_not_past_the_end(self):
        self.client.get(URL)
        self.unlock(level_intervals(LEVEL_COUNT))
        self.assertEqual(self.client.get(URL).json()['test_level'], LEVEL_COUNT)
