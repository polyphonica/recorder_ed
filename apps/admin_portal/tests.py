from datetime import time, timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.private_teaching.models import LessonRequest, Subject, TeacherStudentApplication
from apps.teacher_applications.models import TeacherApplication
from apps.workshops.models import Workshop
from lessons.models import Lesson


def make_user(username, teacher=False, staff=False, **profile):
    user = User.objects.create_user(
        username, f'{username}@example.com', 'pw',
        first_name=username.title(), last_name='Test', is_staff=staff,
    )
    user.profile.is_teacher = teacher
    user.profile.profile_completed = True  # else ProfileCompletionMiddleware redirects
    for field, value in profile.items():
        setattr(user.profile, field, value)
    user.profile.save()
    return user


class TeacherDirectoryTests(TestCase):
    def setUp(self):
        self.admin = make_user('admin', staff=True)
        self.teacher = make_user('tina', teacher=True, instruments_taught='Recorder', dbs_check_status='current')
        self.other_teacher = make_user('olly', teacher=True, profile_completed=False)
        self.student = make_user('sam')

        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=40)
        request = LessonRequest.objects.create(student=self.student)
        tomorrow = timezone.localdate() + timedelta(days=1)
        Lesson.objects.create(
            lesson_request=request, student=self.student, teacher=self.teacher, subject=subject,
            lesson_date=tomorrow, lesson_time=time(10, 0),
            approved_status=Lesson.ApprovalStatus.ACCEPTED,
        )
        # A past lesson and a pending one don't count as upcoming
        Lesson.objects.create(
            lesson_request=request, student=self.student, teacher=self.teacher, subject=subject,
            lesson_date=timezone.localdate() - timedelta(days=3), lesson_time=time(10, 0),
            approved_status=Lesson.ApprovalStatus.ACCEPTED,
        )
        Lesson.objects.create(
            lesson_request=request, student=self.student, teacher=self.teacher, subject=subject,
            lesson_date=tomorrow, lesson_time=time(12, 0),
        )
        TeacherStudentApplication.objects.create(
            applicant=self.student, teacher=self.teacher, status=TeacherStudentApplication.Status.ACCEPTED,
        )
        Workshop.objects.create(
            title='Ornamentation', slug='ornamentation', description='d', short_description='s',
            learning_objectives='l', instructor=self.teacher, status=Workshop.Status.PUBLISHED,
        )
        self.application = TeacherApplication.objects.create(
            user=self.teacher, name='Tina Test', email='tina@example.com', teaching_biography='b',
            qualifications='q', subjects='Recorder', dbs_check_status='yes', teaching_formats='online',
            availability='a', status='approved',
        )

    def test_requires_admin(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse('admin_portal:teachers_list'))
        self.assertRedirects(response, reverse('domain_selector'), fetch_redirect_response=False)
        response = self.client.get(reverse('admin_portal:teachers_detail', args=[self.teacher.id]))
        self.assertRedirects(response, reverse('domain_selector'), fetch_redirect_response=False)

    def test_list_shows_teachers_with_counts(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_portal:teachers_list'))
        self.assertEqual(response.status_code, 200)
        rows = {row['teacher'].username: row for row in response.context['rows']}
        self.assertEqual(set(rows), {'tina', 'olly'})  # not the admin or the student
        self.assertEqual(rows['tina']['students'], 1)
        self.assertEqual(rows['tina']['upcoming_lessons'], 1)
        self.assertEqual(rows['tina']['live_listings'], 1)
        self.assertEqual(rows['olly']['upcoming_lessons'], 0)

    def test_list_filters(self):
        self.client.force_login(self.admin)
        url = reverse('admin_portal:teachers_list')

        def names(**params):
            return [r['teacher'].username for r in self.client.get(url, params).context['rows']]

        self.assertEqual(names(profile='incomplete'), ['olly'])
        self.assertEqual(names(dbs='current'), ['tina'])
        self.assertEqual(names(dbs='unset'), ['olly'])
        self.assertEqual(names(q='recorder'), ['tina'])
        self.assertEqual(names(sort='bogus'), ['olly', 'tina'])  # falls back to name order

    def test_detail_pulls_teacher_activity_together(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_portal:teachers_detail', args=[self.teacher.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['upcoming_lessons_total'], 1)
        self.assertEqual(list(response.context['students'].values_list('applicant__username', flat=True)), ['sam'])
        self.assertEqual(response.context['application'], self.application)
        self.assertContains(response, 'Ornamentation')
        self.assertContains(response, reverse('admin_portal:applications_detail', args=[self.application.id]))

    def test_detail_404_for_non_teacher(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_portal:teachers_detail', args=[self.student.id]))
        self.assertEqual(response.status_code, 404)

    def test_sidebar_links_to_teachers(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_portal:dashboard'))
        self.assertContains(response, reverse('admin_portal:teachers_list'))
