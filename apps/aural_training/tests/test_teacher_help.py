"""
Expert help (agreed 12 Dec 2026): after a failed test, and on the Overview,
learners without a teacher are offered one (Find a teacher, ?from=aural);
learners with a teacher are reminded their teacher can see their progress.
Never shown to a teacher practising as themselves.
"""
from datetime import date, time

from django.test import TestCase

from apps.aural_training.models import SkillProgress
from apps.aural_training.views import learner_has_teacher, teacher_help_mode
from apps.private_teaching.models import LessonRequest, Subject, TeacherStudentApplication
from lessons.models import Lesson

from .test_children_and_teacher_view import STATIC
from .test_scale_singing import make_child, make_user

PAGES = ['/aural-training/intervals/', '/aural-training/chords/', '/aural-training/cadences/',
         '/aural-training/melodies/', '/aural-training/rhythm/']
FIND_LINK = '/private-teaching/teachers/?from=aural'


def make_teacher(name='teacher'):
    teacher = make_user(name)
    teacher.profile.is_teacher = True
    teacher.profile.save()
    return teacher


class TeacherCheckTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.parent = make_user('parent', guardian=True)
        self.amy = make_child(self.parent, 9)
        self.ben = make_child(self.parent, 11)

    def test_an_accepted_application_counts_for_that_learner_only(self):
        TeacherStudentApplication.objects.create(applicant=self.parent, child_profile=self.amy,
                                                 teacher=self.teacher, status='accepted')
        self.assertTrue(learner_has_teacher(self.parent, self.amy))
        self.assertFalse(learner_has_teacher(self.parent, self.ben))
        self.assertFalse(learner_has_teacher(self.parent))
        self.assertEqual(teacher_help_mode(self.parent, self.amy), 'ask')
        self.assertEqual(teacher_help_mode(self.parent, self.ben), 'find')

    def test_a_pending_application_does_not_count(self):
        TeacherStudentApplication.objects.create(applicant=self.parent, child_profile=self.amy,
                                                 teacher=self.teacher, status='pending')
        self.assertFalse(learner_has_teacher(self.parent, self.amy))

    def test_an_accepted_lesson_counts(self):
        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=50)
        request = LessonRequest.objects.create(student=self.parent, child_profile=self.ben)
        Lesson.objects.create(lesson_request=request, subject=subject, student=self.parent, teacher=self.teacher,
                              lesson_date=date.today(), lesson_time=time(10, 0),
                              approved_status=Lesson.ApprovalStatus.ACCEPTED)
        self.assertTrue(learner_has_teacher(self.parent, self.ben))
        self.assertFalse(learner_has_teacher(self.parent, self.amy))

    def test_never_for_a_teacher_practising_as_themselves(self):
        self.assertIsNone(teacher_help_mode(self.teacher))


@STATIC
class TeacherHelpPageTests(TestCase):
    def setUp(self):
        self.learner = make_user('learner')
        self.client.force_login(self.learner)

    def test_every_trainer_with_tests_offers_a_teacher_after_a_failed_test(self):
        for url in PAGES:
            res = self.client.get(url)
            self.assertContains(res, 'id="teacher-help"', msg_prefix=url)
            self.assertContains(res, 'data-teacher-help="find"', msg_prefix=url)
            self.assertContains(res, FIND_LINK, msg_prefix=url)

    def test_a_learner_with_a_teacher_is_reminded_instead(self):
        TeacherStudentApplication.objects.create(applicant=self.learner, teacher=make_teacher(), status='accepted')
        res = self.client.get('/aural-training/rhythm/')
        self.assertContains(res, 'data-teacher-help="ask"')
        self.assertContains(res, 'Your teacher can see how you')
        self.assertNotContains(res, FIND_LINK)

    def test_a_teacher_practising_as_themselves_sees_nothing(self):
        teacher = make_teacher('t2')
        self.client.force_login(teacher)
        for url in PAGES + ['/aural-training/']:
            res = self.client.get(url)
            self.assertNotContains(res, FIND_LINK, msg_prefix=url)
            self.assertNotContains(res, 'Want expert help?', msg_prefix=url)

    def test_a_parent_sees_their_childs_name(self):
        parent = make_user('parent', guardian=True)
        child = make_child(parent, 9)
        self.client.force_login(parent)
        res = self.client.get(f'/aural-training/melodies/?child={child.id}')
        self.assertContains(res, f'A teacher can show {child.first_name} how to hear it')

    def test_overview_offers_a_teacher_in_both_stages(self):
        for url in ('/aural-training/', '/aural-training/?stage=2'):
            res = self.client.get(url)
            self.assertContains(res, 'Want expert help?', msg_prefix=url)
            self.assertContains(res, FIND_LINK, msg_prefix=url)

    def test_overview_mentions_where_they_are_stuck(self):
        SkillProgress.objects.create(student=self.learner, skill='chord.level1', attempts=3, best_score=5, max_score=10)
        self.assertContains(self.client.get('/aural-training/'), 'been working hard on Chords level 1')

    def test_overview_with_a_teacher_speaks_up_only_when_stuck(self):
        TeacherStudentApplication.objects.create(applicant=self.learner, teacher=make_teacher(), status='accepted')
        res = self.client.get('/aural-training/')
        self.assertNotContains(res, 'id="teacher-help-overview"')
        SkillProgress.objects.create(student=self.learner, skill='chord.level1', attempts=3, best_score=5, max_score=10)
        res = self.client.get('/aural-training/')
        self.assertContains(res, 'Your teacher can see this too')
        self.assertNotContains(res, FIND_LINK)
