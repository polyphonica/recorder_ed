from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.aural_training.api.views import LEVEL_INTERVALS
from apps.aural_training.models import StudentIntervalProgress

User = get_user_model()
URL = '/aural-training/api/progress/'


class IntervalLevelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('lv', 'lv@example.com', 'Passw0rd!x')
        self.user.profile.profile_completed = True
        self.user.profile.save()
        self.client.force_login(self.user)

    def unlock(self, intervals):
        StudentIntervalProgress.objects.filter(student=self.user, interval__in=intervals).update(unlocked=True)

    def test_new_student_starts_on_level_one(self):
        self.assertEqual(self.client.get(URL).json()['current_level'], 0)

    def test_level_is_highest_fully_unlocked_level(self):
        self.client.get(URL)
        self.unlock(LEVEL_INTERVALS[2])
        self.assertEqual(self.client.get(URL).json()['current_level'], 2)

    def test_everything_unlocked_is_last_level_not_past_the_end(self):
        self.client.get(URL)
        self.unlock(LEVEL_INTERVALS[-1])
        self.assertEqual(self.client.get(URL).json()['current_level'], len(LEVEL_INTERVALS) - 1)
