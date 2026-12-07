"""
Interval training settings: clef, starting notes and directions, chosen by
the learner and saved separately for each child. Not tied to the singing voice.
"""
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.aural_training.models import IntervalSettings, VoiceSettings
from apps.aural_training.summary import learner_aural_summary

from .test_scale_singing import make_child, make_user

URL = '/aural-training/api/intervals/settings/'
STATIC = override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
GOOD = {'clef': 'bass', 'start_notes': 'any', 'play_up': True, 'play_down': False, 'play_together': True}


class IntervalSettingsAPITests(TestCase):
    def setUp(self):
        self.parent = make_user('parent', guardian=True)
        self.child = make_child(self.parent, 9)
        self.client.force_login(self.parent)

    def test_defaults_are_treble_natural_up_and_down(self):
        data = self.client.get(URL).json()
        self.assertEqual(data, {'clef': 'treble', 'start_notes': 'natural', 'play_up': True,
                                'play_down': True, 'play_together': False, 'saved': False})

    def test_saved_separately_for_each_child(self):
        res = self.client.put(URL, {**GOOD, 'child_profile': str(self.child.id)}, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.client.get(URL + f'?child_profile={self.child.id}').json()['clef'], 'bass')
        self.assertEqual(self.client.get(URL).json()['clef'], 'treble')
        self.client.put(URL, {**GOOD, 'clef': 'mixed', 'child_profile': str(self.child.id)}, content_type='application/json')
        self.assertEqual(IntervalSettings.objects.get(child_profile=self.child).clef, 'mixed')
        self.assertEqual(IntervalSettings.objects.count(), 1)

    def test_needs_at_least_one_direction_and_known_choices(self):
        none = {**GOOD, 'play_up': False, 'play_together': False}
        self.assertEqual(self.client.put(URL, none, content_type='application/json').status_code, 400)
        self.assertEqual(self.client.put(URL, {**GOOD, 'clef': 'alto'}, content_type='application/json').status_code, 400)
        self.assertFalse(IntervalSettings.objects.exists())

    def test_cannot_use_another_familys_child(self):
        other = make_child(make_user('other', guardian=True), 9)
        res = self.client.put(URL, {**GOOD, 'child_profile': str(other.id)}, content_type='application/json')
        self.assertEqual(res.status_code, 404)

    @STATIC
    def test_page_uses_settings_not_the_singing_voice(self):
        VoiceSettings.objects.create(student=self.parent, voice_type='lower', tonic_midi=46)
        IntervalSettings.objects.create(student=self.parent, clef='bass', start_notes='any')
        res = self.client.get(reverse('aural_training:student_training'))
        self.assertContains(res, 'id="interval-settings-data"')
        self.assertContains(res, '"clef": "bass"')
        self.assertContains(res, 'interval-core.js')
        self.assertNotContains(res, 'VOICE_TONIC')
        self.assertNotContains(res, 'Start here: Sing the Scale')

    def test_teacher_summary_describes_the_settings(self):
        IntervalSettings.objects.create(student=self.parent, child_profile=self.child, clef='mixed',
                                        start_notes='natural', play_up=True, play_down=False, play_together=True)
        summary = learner_aural_summary(self.parent, self.child)
        self.assertEqual(summary['interval_settings'],
                         'Mixed (treble and bass), natural notes only, played up, together')
        self.assertIsNone(learner_aural_summary(self.parent)['interval_settings'])
