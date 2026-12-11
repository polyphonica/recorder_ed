"""A guardian's calendar booking must be for a child the teacher accepted."""
from datetime import date, time

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import ChildProfile
from apps.private_teaching.models import LessonRequest, Subject, TeacherStudentApplication
from apps.private_teaching.test_setup import make_teacher
from apps.scheduling.models import TeacherAvailability, TeacherAvailabilitySettings

ACCEPTED = TeacherStudentApplication.Status.ACCEPTED


class BookingLearnerTests(TestCase):
    def setUp(self):
        self.teacher = make_teacher()
        self.guardian = User.objects.create_user('liz', 'liz@example.com', 'pw')
        self.guardian.profile.is_guardian = True
        self.guardian.profile.profile_completed = True
        self.guardian.profile.save()
        self.child = ChildProfile.objects.create(
            guardian=self.guardian, first_name='Mia', last_name='Smith', date_of_birth=date(2015, 1, 1)
        )
        self.client.force_login(self.guardian)
        self.submit_url = '/private-teaching/api/student/submit-booking/'

    def submit(self, **extra):
        # No lessons: a booking that gets past the learner check fails on its
        # lessons instead, so the learner error is easy to tell apart
        payload = {'teacher_id': self.teacher.id, 'lessons': [{'datetime': 'x', 'duration': 60}], **extra}
        return self.client.post(self.submit_url, payload, content_type='application/json')

    def test_guardian_booking_with_no_child_is_refused(self):
        TeacherStudentApplication.objects.create(
            applicant=self.guardian, teacher=self.teacher, child_profile=self.child, status=ACCEPTED
        )
        response = self.submit()
        self.assertEqual(response.status_code, 400)
        self.assertIn('which child', response.json()['error'])
        self.assertFalse(LessonRequest.objects.exists())

    def test_child_not_accepted_by_this_teacher_is_refused(self):
        other = ChildProfile.objects.create(
            guardian=self.guardian, first_name='Bo', last_name='Smith', date_of_birth=date(2016, 1, 1)
        )
        TeacherStudentApplication.objects.create(
            applicant=self.guardian, teacher=self.teacher, child_profile=self.child, status=ACCEPTED
        )
        response = self.submit(child_profile_id=str(other.id))
        self.assertIn('which child', response.json()['error'])

    def test_accepted_child_passes_the_learner_check(self):
        TeacherStudentApplication.objects.create(
            applicant=self.guardian, teacher=self.teacher, child_profile=self.child, status=ACCEPTED
        )
        response = self.submit(child_profile_id=str(self.child.id))
        self.assertNotIn('which child', response.json().get('error', ''))

    def test_account_holder_accepted_themselves_may_book_with_no_child(self):
        TeacherStudentApplication.objects.create(applicant=self.guardian, teacher=self.teacher, status=ACCEPTED)
        response = self.submit()
        self.assertNotIn('which child', response.json().get('error', ''))

    def test_not_accepted_at_all_is_refused(self):
        response = self.submit()
        self.assertIn('accepted', response.json()['error'])

    def test_page_offers_only_accepted_children_and_picks_a_single_one(self):
        ChildProfile.objects.create(
            guardian=self.guardian, first_name='Bo', last_name='Smith', date_of_birth=date(2016, 1, 1)
        )
        TeacherStudentApplication.objects.create(
            applicant=self.guardian, teacher=self.teacher, child_profile=self.child, status=ACCEPTED
        )
        Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=40)
        TeacherAvailabilitySettings.objects.create(teacher=self.teacher, use_availability_calendar=True)
        TeacherAvailability.objects.create(teacher=self.teacher, day_of_week=0, start_time=time(9), end_time=time(12))
        response = self.client.get(reverse('private_teaching:book_with_teacher', args=[self.teacher.id]))
        self.assertEqual(response.context['booking_children'], [self.child])
        self.assertFalse(response.context['booking_self_allowed'])
        self.assertContains(response, 'These lessons are for Mia Smith.')
        self.assertContains(response, f"childProfileId: '{self.child.id}'")
        self.assertNotContains(response, 'Bo Smith')
