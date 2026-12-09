"""
What teachers see of a pupil's aural training: practice days, an "at a glance"
box on the progress tab, a line on lesson pages, and a column on My Students.
"""
from datetime import date, time, timedelta
from importlib import import_module

from django.apps import apps as django_apps
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.aural_training.models import (
    AuralPracticeDay, AuralTrainingSession, SkillProgress, StudentIntervalProgress,
)
from apps.aural_training.summary import aural_one_line, learner_aural_summary, learner_last_practised
from apps.private_teaching.models import LessonRequest, Subject
from lessons.models import Lesson

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user

API = '/aural-training/api/'


class PracticeDayTests(TestCase):
    def setUp(self):
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 8)
        self.client.force_login(self.parent)

    def test_skill_attempts_and_interval_answers_mark_the_day_once(self):
        for _ in range(2):
            self.client.post(API + 'skill/attempt/', {'skill': 'cadence.level1', 'score': 6, 'max_score': 10,
                                                      'child_profile': str(self.amy.id)}, content_type='application/json')
        session = self.client.post(API + 'session/start/', {'mode': 'training'}, content_type='application/json').json()
        self.client.post(API + 'session/answer/', {'session_id': session['id'], 'interval': 'P5', 'correct': True},
                         content_type='application/json')
        self.assertEqual(AuralPracticeDay.objects.filter(child_profile=self.amy).count(), 1)
        self.assertEqual(AuralPracticeDay.objects.filter(student=self.parent, child_profile=None).count(), 1)

    def test_migration_fills_in_days_from_history(self):
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='scale.up',
                                     attempts=1, last_practised_at=timezone.now() - timedelta(days=3))
        session = AuralTrainingSession.objects.create(student=self.parent, mode='training', questions_attempted=4)
        AuralTrainingSession.objects.create(student=self.parent, mode='explore')   # no answers: not a practice day
        migration = import_module('apps.aural_training.migrations.0011_aural_practice_day')
        migration.backfill(django_apps, None)
        migration.backfill(django_apps, None)   # running twice adds nothing
        self.assertEqual(AuralPracticeDay.objects.get(child_profile=self.amy).date,
                         timezone.localdate() - timedelta(days=3))
        self.assertEqual(AuralPracticeDay.objects.get(child_profile=None).date, timezone.localdate(session.started_at))

    def test_last_practised_in_words(self):
        self.assertIsNone(learner_last_practised(self.parent, self.amy))
        today = timezone.localdate()
        for days, words in [(0, 'Today'), (1, 'Yesterday'), (5, '5 days ago')]:
            AuralPracticeDay.objects.all().delete()
            AuralPracticeDay.objects.create(student=self.parent, child_profile=self.amy, date=today - timedelta(days=days))
            self.assertEqual(learner_last_practised(self.parent, self.amy), words)
        AuralPracticeDay.objects.create(student=self.parent, child_profile=self.amy, date=today - timedelta(days=30))
        self.assertEqual(learner_last_practised(self.parent, self.amy), '5 days ago')   # the latest day counts


class AtAGlanceTests(TestCase):
    def setUp(self):
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 8)
        today = timezone.localdate()
        for days in (0, 2, 5, 20):   # 3 in the last 2 weeks
            AuralPracticeDay.objects.create(student=self.parent, child_profile=self.amy, date=today - timedelta(days=days))
        for interval, attempts, correct in [('P5', 10, 10), ('m6', 10, 4), ('M7', 6, 3), ('M3', 4, 0), ('P4', 8, 6)]:
            StudentIntervalProgress.objects.create(student=self.parent, child_profile=self.amy, interval=interval,
                                                   attempts=attempts, correct=correct, unlocked=True)
        now = timezone.now()
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='scale.listen',
                                     attempts=1, best_score=4, max_score=4, passed=True, last_practised_at=now)
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='scale.up',
                                     attempts=3, best_score=5, max_score=8, last_practised_at=now)
        SkillProgress.objects.create(student=self.parent, child_profile=self.amy, skill='cadence.level1',
                                     attempts=1, best_score=6, max_score=10, last_practised_at=now)

    def test_summary(self):
        s = learner_aural_summary(self.parent, self.amy)
        self.assertEqual(s['days_practised_14'], 3)
        # Hard: under 75% after 5 or more tries, worst first; M3 has too few tries, P4 is 75%.
        self.assertEqual(s['hard_intervals'], [{'name': 'Minor 6th', 'accuracy': 40}, {'name': 'Major 7th', 'accuracy': 50}])
        # Stuck: tried at least twice without passing. Cadence level 1 tried only once.
        self.assertEqual([item['short'] for item in s['stuck']], ['Sing the Scale step 2'])
        self.assertIn('tried 3 times, best 5/8', s['stuck'][0]['text'])

    def test_one_line(self):
        line = aural_one_line(learner_aural_summary(self.parent, self.amy))
        self.assertEqual(line, 'Practised today (3 days in the last 2 weeks) · Sing the Scale 1/7 · Intervals level 3 of 10'
                               ' · Cadences 0/8 · finds Minor 6th, Major 7th hard · stuck on Sing the Scale step 2')
        self.assertEqual(aural_one_line(learner_aural_summary(self.parent)), 'No aural training yet')


@STATIC
class TeacherPagesTests(TestCase):
    def setUp(self):
        self.teacher = make_user('teacher')
        self.teacher.profile.is_teacher = True
        self.teacher.profile.profile_completed = True
        self.teacher.profile.save()
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 8)
        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=50)
        request = LessonRequest.objects.create(student=self.parent, child_profile=self.amy)
        self.lesson = Lesson.objects.create(lesson_request=request, subject=subject, student=self.parent,
                                            teacher=self.teacher, lesson_date=date.today(), lesson_time=time(10, 0),
                                            approved_status=Lesson.ApprovalStatus.ACCEPTED)
        StudentIntervalProgress.objects.create(student=self.parent, child_profile=self.amy, interval='m6',
                                               attempts=10, correct=3, unlocked=True)
        AuralPracticeDay.objects.create(student=self.parent, child_profile=self.amy,
                                        date=timezone.localdate() - timedelta(days=2))
        self.client.force_login(self.teacher)

    def test_progress_tab_has_at_a_glance(self):
        res = self.client.get(reverse('private_teaching:teacher_student_progress', args=[self.parent.id]) + '?filter=aural')
        self.assertContains(res, 'data-aural-glance')
        self.assertContains(res, '<strong>Minor 6th</strong> (30% right)', html=False)
        self.assertContains(res, 'Practised on <strong>1 day</strong> in the last 2 weeks, most recently 2 days ago.')
        # Chords levels have their own table
        self.assertContains(res, 'data-chord-levels')
        self.assertContains(res, 'I (tonic), IV (subdominant), V (dominant)')

    def test_lesson_pages_show_one_line_to_the_teacher_only(self):
        for name in ('lessons:lesson_update', 'lessons:lesson_detail'):
            res = self.client.get(reverse(name, args=[self.lesson.pk]))
            self.assertContains(res, 'data-aural-line')
            self.assertContains(res, 'finds Minor 6th hard')
            self.assertContains(res, 'Practised 2 days ago (1 day in the last 2 weeks)')
            self.assertContains(res, '?filter=aural')
        self.client.force_login(self.parent)
        self.lesson.payment_status = 'completed'
        self.lesson.status = Lesson.Status.ASSIGNED
        self.lesson.save()
        res = self.client.get(reverse('lessons:lesson_detail', args=[self.lesson.pk]))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'data-aural-line')

    def test_my_students_shows_last_practised(self):
        res = self.client.get(reverse('private_teaching:teacher_students'))
        self.assertContains(res, 'data-aural-last')
        self.assertContains(res, '2 days ago')
