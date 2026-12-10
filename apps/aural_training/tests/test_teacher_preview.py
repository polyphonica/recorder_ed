"""
Teacher preview (agreed 10 Dec 2026): any teacher account practising as
themselves sees every step and level open in every part, so they can try
everything. Pupils, and a teacher's own children, keep the normal locks.
"""
from django.test import TestCase

from apps.aural_training.views import teacher_preview

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user


def make_teacher(username, guardian=False):
    user = make_user(username, guardian=guardian)
    user.profile.is_teacher = True
    user.profile.save()
    return user


@STATIC
class TeacherPreviewTests(TestCase):
    def test_teacher_sees_every_chord_level_open(self):
        self.client.force_login(make_teacher('previewer'))
        for stage in ('', '?stage=2'):
            res = self.client.get('/aural-training/chords/' + stage)
            config = res.context['trainer_config']
            self.assertTrue(config['openAll'])
            self.assertTrue(all(r['open'] for r in config['levels']))
            self.assertContains(res, 'data-teacher-preview')

    def test_teacher_sees_every_interval_level_and_interval_open(self):
        self.client.force_login(make_teacher('previewer2'))
        data = self.client.get('/aural-training/api/progress/').json()
        self.assertTrue(data['open_all'])
        self.assertTrue(all(r['open'] for r in data['levels']))
        self.assertTrue(all(p['unlocked'] for p in data['interval_progress']))
        self.assertEqual(data['test_level'], 1)   # their own progress is unchanged

    def test_scale_and_cadences_are_open_for_teachers(self):
        self.client.force_login(make_teacher('previewer3'))
        self.assertTrue(self.client.get('/aural-training/scale/').context['trainer_config']['openAll'])
        self.assertTrue(self.client.get('/aural-training/cadences/?stage=2').context['trainer_config']['openAll'])
        self.assertContains(self.client.get('/aural-training/'), 'Teacher preview')

    def test_pupils_keep_the_locks(self):
        self.client.force_login(make_user('pupil'))
        config = self.client.get('/aural-training/chords/').context['trainer_config']
        self.assertFalse(config['openAll'])
        self.assertEqual([r['open'] for r in config['levels']], [True, False, False, False])
        data = self.client.get('/aural-training/api/progress/').json()
        self.assertFalse(data['open_all'])
        self.assertEqual(sum(r['open'] for r in data['levels']), 1)
        self.assertNotContains(self.client.get('/aural-training/'), 'data-teacher-preview')

    def test_a_teachers_own_child_keeps_the_locks(self):
        teacher = make_teacher('parentteacher', guardian=True)
        child = make_child(teacher, 9)
        self.assertTrue(teacher_preview(teacher, None))
        self.assertFalse(teacher_preview(teacher, child))
        self.client.force_login(teacher)
        config = self.client.get(f'/aural-training/chords/?child={child.id}').context['trainer_config']
        self.assertFalse(config['openAll'])
        self.assertFalse(all(r['open'] for r in config['levels']))
        data = self.client.get(f'/aural-training/api/progress/?child_profile={child.id}').json()
        self.assertFalse(data['open_all'])
