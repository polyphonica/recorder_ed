"""
Each child keeps their own Intervals progress, and teachers see every part of
the aural trainer (Sing the Scale, Intervals, Cadences) for each learner.
"""
from datetime import date, time
from importlib import import_module

from django.apps import apps as django_apps
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.aural_training.models import (
    AuralTrainingSession, SkillProgress, StudentIntervalProgress, VoiceSettings,
)
from apps.aural_training.summary import learner_aural_summary
from apps.private_teaching.models import LessonRequest, Subject
from lessons.models import Lesson

from .test_scale_singing import make_child, make_user

API = '/aural-training/api/'
STATIC = override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})


class IntervalChildProgressTests(TestCase):
    def setUp(self):
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 8)
        self.ben = make_child(self.parent, 10)
        self.client.force_login(self.parent)

    def answer(self, child, interval='P5', correct=True):
        body = {'mode': 'training'}
        if child:
            body['child_profile'] = str(child.id)
        session = self.client.post(API + 'session/start/', body, content_type='application/json').json()
        res = self.client.post(API + 'session/answer/', {
            'session_id': session['id'], 'interval': interval, 'correct': correct,
            'child_profile': str(child.id) if child else None,
        }, content_type='application/json')
        self.assertEqual(res.status_code, 200)

    def progress(self, child):
        url = API + 'progress/' + (f'?child_profile={child.id}' if child else '')
        return {p['interval']: p for p in self.client.get(url).json()['interval_progress']}

    def test_each_child_has_their_own_interval_progress(self):
        self.answer(self.amy)
        self.answer(self.amy)
        self.answer(self.ben, correct=False)
        self.assertEqual(self.progress(self.amy)['P5']['correct'], 2)
        self.assertEqual(self.progress(self.ben)['P5']['correct'], 0)
        self.assertEqual(self.progress(self.ben)['P5']['attempts'], 1)
        self.assertEqual(self.progress(None)['P5']['attempts'], 0)
        self.assertEqual(AuralTrainingSession.objects.filter(child_profile=self.amy).count(), 2)

    def test_unlock_and_reset_only_touch_the_chosen_child(self):
        self.progress(self.amy)
        self.progress(self.ben)
        self.client.post(API + 'session/unlock/', {'intervals': ['P4'], 'child_profile': str(self.amy.id)},
                         content_type='application/json')
        self.assertTrue(self.progress(self.amy)['P4']['unlocked'])
        self.assertFalse(self.progress(self.ben)['P4']['unlocked'])

        self.answer(self.ben)
        self.client.post(API + 'progress/reset/', {'scope': 'intervals', 'child_profile': str(self.amy.id)},
                         content_type='application/json')
        self.assertFalse(self.progress(self.amy)['P4']['unlocked'])
        self.assertEqual(self.progress(self.ben)['P5']['attempts'], 1)

    def test_cannot_use_another_familys_child(self):
        other = make_child(make_user('other', guardian=True), 9)
        self.assertEqual(self.client.get(API + f'progress/?child_profile={other.id}').status_code, 404)
        res = self.client.post(API + 'session/start/', {'mode': 'training', 'child_profile': str(other.id)},
                               content_type='application/json')
        self.assertEqual(res.status_code, 404)
        res = self.client.post(API + 'session/unlock/', {'intervals': ['P4'], 'child_profile': str(other.id)},
                               content_type='application/json')
        self.assertEqual(res.status_code, 404)
        self.assertFalse(StudentIntervalProgress.objects.filter(child_profile=other).exists())

    @STATIC
    def test_intervals_page_offers_the_children_and_sends_the_chosen_one(self):
        res = self.client.get(reverse('aural_training:student_training') + f'?child={self.ben.id}')
        self.assertContains(res, 'Who is practising?')
        self.assertContains(res, f"const CHILD_PROFILE = '{self.ben.id}'")
        self.assertContains(res, f'/aural-training/tests/?child={self.ben.id}')


class MoveGuardianProgressMigrationTests(TestCase):
    def run_migration(self):
        module = import_module('apps.aural_training.migrations.0009_move_guardian_interval_progress_to_child')
        module.move_to_only_child(django_apps, None)

    def test_progress_moves_to_an_only_child(self):
        parent = make_user('parent', guardian=True)
        child = make_child(parent, 9)
        StudentIntervalProgress.objects.create(student=parent, interval='P5', attempts=4, correct=3, unlocked=True)
        AuralTrainingSession.objects.create(student=parent, mode='training')
        self.run_migration()
        progress = StudentIntervalProgress.objects.get(student=parent, interval='P5')
        self.assertEqual(progress.child_profile, child)
        self.assertEqual(progress.correct, 3)
        self.assertEqual(AuralTrainingSession.objects.get(student=parent).child_profile, child)

    def test_guardians_with_several_children_and_other_students_are_left_alone(self):
        parent = make_user('parent', guardian=True)
        make_child(parent, 9)
        make_child(parent, 11)
        pupil = make_user('pupil')
        StudentIntervalProgress.objects.create(student=parent, interval='P5')
        StudentIntervalProgress.objects.create(student=pupil, interval='P5')
        self.run_migration()
        self.assertFalse(StudentIntervalProgress.objects.exclude(child_profile=None).exists())


class TeacherSeesAllAuralProgressTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher')
        self.teacher.profile.is_teacher = True
        self.teacher.profile.save()
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 8)
        self.amy.first_name = 'Amy'
        self.amy.save()
        self.ben = make_child(self.parent, 10)   # not taught by this teacher
        self.ben.first_name = 'Ben'
        self.ben.save()
        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=50)
        request = LessonRequest.objects.create(student=self.parent, child_profile=self.amy)
        Lesson.objects.create(lesson_request=request, subject=subject, student=self.parent, teacher=self.teacher,
                              lesson_date=date.today(), lesson_time=time(10, 0),
                              approved_status=Lesson.ApprovalStatus.ACCEPTED)
        self.client.force_login(self.teacher)

    def test_summary_covers_scale_intervals_and_cadences(self):
        VoiceSettings.objects.create(student=self.parent, child_profile=self.amy, voice_type='child', tonic_midi=62)
        for skill in ['scale.listen', 'scale.up', 'cadence.level1']:
            SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill=skill,
                                         attempts=2, best_score=8, max_score=8, passed=True)
        for interval in ['P5', 'P8', 'P4']:
            StudentIntervalProgress.objects.create(student=self.parent, child_profile=self.amy,
                                                   interval=interval, attempts=5, correct=5, unlocked=True)
        summary = learner_aural_summary(self.parent, self.amy)
        self.assertEqual(summary['scale_passed'], 2)
        self.assertEqual(summary['interval_level'], 2)
        self.assertEqual(summary['cadences_passed'], 1)
        self.assertEqual(summary['steps_and_levels_passed'], 2 + 1 + 1)
        self.assertEqual(summary['voice']['doh'], 'D')
        self.assertTrue(summary['started'])
        self.assertFalse(learner_aural_summary(self.parent, self.ben)['started'])

    def test_progress_page_shows_each_taught_child_only(self):
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='scale.up',
                                     attempts=1, best_score=7, max_score=8, passed=True)
        SkillProgress.objects.create(student=self.parent, child_profile=self.ben, skill='scale.up',
                                     attempts=1, best_score=8, max_score=8, passed=True)
        url = reverse('private_teaching:teacher_student_progress', args=[self.parent.id]) + '?filter=aural'
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        learners = res.context['aural_learners']
        self.assertEqual([learner['name'] for learner in learners], [self.amy.full_name])
        self.assertEqual(res.context['aural_steps_and_levels_passed'], 1)
        self.assertContains(res, 'Sing the Scale')
        self.assertContains(res, 'Cadences')
        self.assertContains(res, '7/8')

    def test_progress_page_names_the_key_with_its_flat(self):
        VoiceSettings.objects.create(student=self.parent, child_profile=self.amy, voice_type='lower', tonic_midi=46)
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='scale.listen',
                                     attempts=1, best_score=1, max_score=1, passed=True)
        url = reverse('private_teaching:teacher_student_progress', args=[self.parent.id]) + '?filter=aural'
        self.assertContains(self.client.get(url), 'B♭ major (doh = B♭)')

    def test_progress_page_shows_rhythm_tables_for_activities_tried(self):
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='rhythm.tap.level1',
                                     attempts=1, best_score=4, max_score=5, passed=True)
        url = reverse('private_teaching:teacher_student_progress', args=[self.parent.id]) + '?filter=aural'
        res = self.client.get(url)
        self.assertContains(res, 'data-rhythm-summary')
        self.assertContains(res, '1 of 25 levels passed')
        self.assertContains(res, 'data-rhythm-levels="tap"')
        self.assertNotContains(res, 'data-rhythm-levels="beat"')
