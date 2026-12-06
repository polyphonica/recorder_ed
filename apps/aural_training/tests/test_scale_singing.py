from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import ChildProfile
from apps.aural_training.models import SkillProgress, StudentIntervalProgress, VoiceSettings, suggest_voice_type

User = get_user_model()


def make_user(username, guardian=False):
    user = User.objects.create_user(username, f'{username}@example.com', 'Passw0rd!x')
    user.profile.profile_completed = True
    user.profile.is_guardian = guardian
    user.profile.save()
    return user


def make_child(guardian, years_old):
    today = date.today()
    return ChildProfile.objects.create(
        guardian=guardian, first_name='Kid', last_name='Test',
        date_of_birth=date(today.year - years_old, 1, 1),
    )


class VoiceSuggestionTests(TestCase):
    def test_young_child_gets_child_voice(self):
        parent = make_user('parent', guardian=True)
        self.assertEqual(suggest_voice_type(make_child(parent, 8)), 'child')

    def test_older_child_and_adults_are_asked(self):
        parent = make_user('parent', guardian=True)
        self.assertIsNone(suggest_voice_type(make_child(parent, 14)))
        self.assertIsNone(suggest_voice_type(None))


class VoiceSettingsAPITests(TestCase):
    url = '/aural-training/api/voice/'

    def setUp(self):
        self.user = make_user('singer')
        self.client.force_login(self.user)

    def test_get_without_settings_returns_unsaved_default(self):
        data = self.client.get(self.url).json()
        self.assertFalse(data['saved'])
        self.assertEqual(data['tonic_midi'], 60)

    def test_put_saves_and_updates(self):
        res = self.client.put(self.url, {'voice_type': 'lower', 'tonic_midi': 45}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()['saved'])
        self.client.put(self.url, {'voice_type': 'lower', 'tonic_midi': 47, 'five_note_mode': True}, content_type='application/json')
        settings = VoiceSettings.objects.get(student=self.user)
        self.assertEqual(settings.tonic_midi, 47)
        self.assertTrue(settings.five_note_mode)
        self.assertEqual(VoiceSettings.objects.count(), 1)

    def test_playback_speed_saved_and_kept_when_left_out(self):
        self.assertEqual(self.client.get(self.url).json()['playback_speed'], 'steady')
        self.client.put(self.url, {'voice_type': 'child', 'tonic_midi': 60, 'playback_speed': 'slow'}, content_type='application/json')
        self.client.put(self.url, {'voice_type': 'child', 'tonic_midi': 62}, content_type='application/json')
        data = self.client.get(self.url).json()
        self.assertEqual(data['playback_speed'], 'slow')
        self.assertEqual(data['tonic_midi'], 62)

    def test_unknown_speed_rejected(self):
        res = self.client.put(self.url, {'voice_type': 'child', 'tonic_midi': 60, 'playback_speed': 'turbo'}, content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_out_of_range_key_rejected(self):
        res = self.client.put(self.url, {'voice_type': 'child', 'tonic_midi': 90}, content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_settings_for_own_child_are_separate(self):
        self.user.profile.is_guardian = True
        self.user.profile.save()
        child = make_child(self.user, 8)
        data = self.client.get(self.url, {'child_profile': str(child.id)}).json()
        self.assertEqual(data['voice_type'], 'child')
        self.client.put(self.url, {'child_profile': str(child.id), 'voice_type': 'child', 'tonic_midi': 62}, content_type='application/json')
        self.assertEqual(VoiceSettings.objects.get(child_profile=child).tonic_midi, 62)
        self.assertFalse(VoiceSettings.objects.filter(student=self.user, child_profile=None).exists())

    def test_another_users_child_is_rejected(self):
        other_parent = make_user('other', guardian=True)
        child = make_child(other_parent, 8)
        res = self.client.get(self.url, {'child_profile': str(child.id)})
        self.assertEqual(res.status_code, 404)
        res = self.client.put(self.url, {'child_profile': str(child.id), 'voice_type': 'child', 'tonic_midi': 60}, content_type='application/json')
        self.assertEqual(res.status_code, 404)
        self.assertFalse(VoiceSettings.objects.exists())

    def test_bad_child_id_is_404_not_500(self):
        res = self.client.get(self.url, {'child_profile': 'not-a-uuid'})
        self.assertEqual(res.status_code, 404)


class SkillAttemptAPITests(TestCase):
    url = '/aural-training/api/skill/attempt/'

    def setUp(self):
        self.user = make_user('singer')
        self.client.force_login(self.user)

    def post(self, score, max_score=8, skill='scale.up'):
        return self.client.post(self.url, {'skill': skill, 'score': score, 'max_score': max_score}, content_type='application/json')

    def test_low_score_does_not_pass(self):
        data = self.post(4).json()
        self.assertFalse(data['passed'])
        self.assertEqual(data['attempts'], 1)

    def test_pass_at_three_quarters_and_stays_passed(self):
        self.post(6)
        data = self.post(2).json()
        self.assertTrue(data['passed'])
        self.assertEqual(data['best_score'], 6)
        self.assertEqual(data['last_score'], 2)
        self.assertEqual(data['attempts'], 2)

    def test_score_above_max_rejected(self):
        self.assertEqual(self.post(9).status_code, 400)
        self.assertFalse(SkillProgress.objects.exists())

    def test_progress_endpoint_lists_scale_skills(self):
        self.post(8)
        data = self.client.get('/aural-training/api/scale/progress/').json()
        self.assertEqual([s['skill'] for s in data['skills']], ['scale.up'])


# The pages reference new static files that may not be in a local manifest yet.
@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class PagesTests(TestCase):
    def setUp(self):
        self.user = make_user('singer')
        self.client.force_login(self.user)

    def test_scale_page_shows_voice_setup_config(self):
        res = self.client.get(reverse('aural_training:scale_training'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'id="scale-config"')
        self.assertContains(res, 'Find your voice')

    def test_interval_page_uses_saved_key_and_start_here_banner(self):
        res = self.client.get(reverse('aural_training:student_training'))
        self.assertContains(res, 'Start here: Sing the Scale')
        self.assertContains(res, 'const VOICE_TONIC = 60;')

        VoiceSettings.objects.create(student=self.user, voice_type='lower', tonic_midi=45)
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True, best_score=8, max_score=8)
        res = self.client.get(reverse('aural_training:student_training'))
        self.assertNotContains(res, 'Start here: Sing the Scale')
        self.assertContains(res, 'const VOICE_TONIC = 45;')


class ResetProgressAPITests(TestCase):
    url = '/aural-training/api/progress/reset/'

    def setUp(self):
        self.user = make_user('resetter', guardian=True)
        self.client.force_login(self.user)
        self.client.get('/aural-training/api/progress/')   # creates interval rows
        StudentIntervalProgress.objects.filter(student=self.user).update(unlocked=True, attempts=3)
        SkillProgress.objects.create(student=self.user, skill='scale.up', passed=True)
        VoiceSettings.objects.create(student=self.user, voice_type='lower', tonic_midi=45)

    def reset(self, **data):
        return self.client.post(self.url, data, content_type='application/json')

    def test_reset_intervals_goes_back_to_level_one_and_keeps_scale(self):
        self.assertEqual(self.reset(scope='intervals').status_code, 200)
        data = self.client.get('/aural-training/api/progress/').json()
        self.assertEqual(data['current_level'], 0)
        self.assertEqual(data['total_attempts'], 0)
        self.assertTrue(SkillProgress.objects.filter(student=self.user).exists())

    def test_reset_scale_keeps_voice_unless_asked(self):
        self.reset(scope='scale')
        self.assertFalse(SkillProgress.objects.filter(student=self.user).exists())
        self.assertTrue(VoiceSettings.objects.filter(student=self.user).exists())
        self.assertTrue(StudentIntervalProgress.objects.filter(student=self.user, attempts=3).exists())

        self.reset(scope='scale', include_voice=True)
        self.assertFalse(VoiceSettings.objects.filter(student=self.user).exists())

    def test_reset_for_a_child_leaves_the_parent_alone(self):
        child = make_child(self.user, 8)
        SkillProgress.objects.create(student=self.user, child_profile=child, skill='scale.up')
        self.reset(scope='scale', child_profile=str(child.id))
        self.assertFalse(SkillProgress.objects.filter(child_profile=child).exists())
        self.assertTrue(SkillProgress.objects.filter(student=self.user, child_profile=None).exists())

    def test_cannot_reset_another_familys_child(self):
        other = make_user('other-parent', guardian=True)
        child = make_child(other, 8)
        SkillProgress.objects.create(student=other, child_profile=child, skill='scale.up')
        self.assertEqual(self.reset(scope='scale', child_profile=str(child.id)).status_code, 404)
        self.assertTrue(SkillProgress.objects.filter(child_profile=child).exists())

    def test_unknown_scope_rejected(self):
        self.assertEqual(self.reset(scope='everything').status_code, 400)
        self.assertTrue(SkillProgress.objects.exists())
