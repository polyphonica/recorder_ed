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


class TrialRefundTests(TestCase):
    """Cancelling within the 7-day trial refunds what was paid minus the platform fee."""

    @patch('apps.payments.stripe_service.create_refund', return_value=SimpleNamespace(id='re_1'))
    def test_trial_refund_keeps_the_platform_fee(self, refund):
        from decimal import Decimal
        from apps.payments.models import StripePayment
        teacher = make_user('teacher', is_teacher=True)
        pupil = make_user('pupil', is_student=True)
        course = Course.objects.create(slug='consort', title='Consort Basics', description='d', cost=40,
                                       instructor=teacher, status='published', published_at=timezone.now())
        StripePayment.objects.create(stripe_payment_intent_id='pi_course', domain='courses', student=pupil,
                                     teacher=teacher, total_amount=Decimal('40'), platform_commission=Decimal('4'),
                                     teacher_share=Decimal('36'), status='completed')
        enrollment = CourseEnrollment.objects.create(course=course, student=pupil, payment_status='completed',
                                                     payment_amount=40, stripe_payment_intent_id='pi_course')
        self.client.force_login(pupil)
        page = self.client.get(reverse('courses:request_cancellation', args=[enrollment.id]))
        self.assertContains(page, '£36.00')
        self.client.post(reverse('courses:request_cancellation', args=[enrollment.id]), {'reason': 'Not for me'})
        self.assertEqual(refund.call_args.kwargs['amount'], Decimal('36.00'))
        enrollment.refresh_from_db()
        self.assertFalse(enrollment.is_active)


class MyCoursesChildNameTests(TestCase):
    def test_parent_sees_which_child_each_course_is_for(self):
        from datetime import date
        from apps.accounts.models import ChildProfile
        teacher = make_user('teacher', is_teacher=True)
        parent = make_user('parent', is_student=True, is_guardian=True)
        child = ChildProfile.objects.create(guardian=parent, first_name='Poppy', last_name='Morgan',
                                            date_of_birth=date(2016, 5, 14))
        course = Course.objects.create(slug='c', title='Consort Basics', description='d', cost=0,
                                       instructor=teacher, status='published', published_at=timezone.now())
        CourseEnrollment.objects.create(course=course, student=parent, child_profile=child, payment_status='completed')
        self.client.force_login(parent)
        self.assertContains(self.client.get(reverse('courses:student_dashboard')), 'For Poppy')


class CourseWithoutImageTests(TestCase):
    def test_course_page_opens_when_the_course_has_no_image(self):
        teacher = make_user('teacher', is_teacher=True)
        Course.objects.create(slug='no-image', title='No Image', description='d', cost=10,
                              instructor=teacher, status='published', published_at=timezone.now())
        self.assertEqual(self.client.get(reverse('courses:detail', args=['no-image'])).status_code, 200)


class CourseMessageEmailTests(TestCase):
    """Ask Teacher questions and replies are emailed, like other messages."""

    def setUp(self):
        from django.core import mail
        self.mail = mail
        self.teacher = make_user('teacher', is_teacher=True)
        self.pupil = make_user('pupil', is_student=True)
        course = Course.objects.create(slug='c', title='Consort Basics', description='d', cost=0,
                                       instructor=self.teacher, status='published', published_at=timezone.now())
        topic = Topic.objects.create(course=course, topic_number=1, topic_title='First')
        self.lesson = Lesson.objects.create(topic=topic, slug='c-1', lesson_number=1, lesson_title='Holding it',
                                            content='<p>x</p>', status='published')
        CourseEnrollment.objects.create(course=course, student=self.pupil, payment_status='completed')

    def ask(self):
        self.client.force_login(self.pupil)
        self.client.post(reverse('courses:message_compose', args=[self.lesson.id]),
                         {'category': 'content_question', 'body': 'Which finger for B?'})

    def test_question_and_reply_are_emailed(self):
        from .models import CourseMessage
        self.ask()
        self.assertEqual([m.to for m in self.mail.outbox], [['teacher@example.com']])
        self.assertIn('Which finger for B?', self.mail.outbox[0].body)
        question = CourseMessage.objects.get()
        self.client.force_login(self.teacher)
        self.client.post(reverse('courses:message_thread', args=[question.id]), {'body': 'Left thumb and first finger.'})
        self.assertEqual(self.mail.outbox[-1].to, ['pupil@example.com'])
        self.assertIn(str(question.id), self.mail.outbox[-1].body)

    def test_no_email_when_message_emails_are_turned_off(self):
        self.teacher.profile.email_on_new_message = False
        self.teacher.profile.save()
        self.ask()
        self.assertEqual(len(self.mail.outbox), 0)
