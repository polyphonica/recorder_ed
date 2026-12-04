from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Course, CourseEnrollment, Lesson, Topic


def make_user(username, **profile):
    user = User.objects.create_user(username, f'{username}@example.com', 'pw', first_name=username.title())
    user.profile.profile_completed = True
    for key, value in profile.items():
        setattr(user.profile, key, value)
    user.profile.save()
    return user


@patch('apps.payments.stripe_service.create_checkout_session',
       return_value=SimpleNamespace(id='cs_test_1', url='https://checkout.stripe.test/pay'))
class PaidCourseAccessTests(TestCase):
    """A paid course opens only once it's paid for, and an abandoned checkout can be retried."""

    def setUp(self):
        teacher = make_user('teacher', is_teacher=True)
        self.course = Course.objects.create(slug='consort', title='Consort Basics', description='d', cost=40,
                                            instructor=teacher, status='published', published_at=timezone.now())
        topic = Topic.objects.create(course=self.course, topic_number=1, topic_title='Starting out')
        self.lesson = Lesson.objects.create(topic=topic, slug='first', lesson_number=1, lesson_title='First',
                                            content='<p>Hello</p>', status='published')
        self.pupil = make_user('pupil', is_student=True)
        self.client.force_login(self.pupil)

    def enrol(self):
        return self.client.post(reverse('courses:enroll', args=[self.course.slug]), {'terms_accepted': 'on'})

    def test_starting_checkout_does_not_open_the_lessons(self, checkout):
        self.assertRedirects(self.enrol(), 'https://checkout.stripe.test/pay', fetch_redirect_response=False)
        page = self.client.get(reverse('courses:view_lesson', args=[self.lesson.id]))
        self.assertRedirects(page, reverse('courses:detail', args=[self.course.slug]), fetch_redirect_response=False)

    def test_an_abandoned_checkout_can_be_tried_again(self, checkout):
        self.enrol()
        self.assertRedirects(self.enrol(), 'https://checkout.stripe.test/pay', fetch_redirect_response=False)
        self.assertEqual(CourseEnrollment.objects.filter(course=self.course).count(), 1)

    def test_lessons_open_once_paid(self, checkout):
        self.enrol()
        enrollment = CourseEnrollment.objects.get()
        with patch('apps.payments.stripe_service.retrieve_session',
                   return_value=SimpleNamespace(payment_status='paid')):
            self.client.get(reverse('courses:checkout_success', args=[enrollment.id]))
        enrollment.refresh_from_db()
        self.assertEqual((enrollment.payment_status, enrollment.is_active), ('completed', True))
        self.assertEqual(self.client.get(reverse('courses:view_lesson', args=[self.lesson.id])).status_code, 200)


class CourseTermsTests(TestCase):
    def test_version_one_terms_show_on_the_course_terms_page_and_general_terms_link_to_them(self):
        import importlib
        from django.apps import apps
        importlib.import_module('apps.courses.migrations.0026_course_terms_v1').create_terms(apps, None)
        page = self.client.get(reverse('courses:view_terms'))
        self.assertContains(page, 'Seven-Day Trial and Refunds')
        self.assertNotContains(page, 'not available at this time')
        self.assertContains(self.client.get(reverse('core:terms')), reverse('courses:view_terms'))
