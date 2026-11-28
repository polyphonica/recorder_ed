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


# ---------------------------------------------------------------------------
# Phase 2: account controls
# ---------------------------------------------------------------------------
from datetime import datetime
from decimal import Decimal

from django.core import mail
from django.test import override_settings

from apps.courses.models import Course
from apps.digital_products.cart import DigitalProductCartManager
from apps.digital_products.models import DigitalProduct
from apps.private_teaching.models import Order, OrderItem
from apps.teacher_applications import standing
from apps.teacher_applications.models import SuspensionRefund, TeacherStandingChange
from apps.workshops.models import WorkshopRegistration, WorkshopSession


def approved_teacher(username, **profile):
    teacher = make_user(username, teacher=True, **profile)
    teacher.profile.profile_approved_at = timezone.now()
    teacher.profile.save()
    return teacher


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    CELERY_TASK_ALWAYS_EAGER=True,
)
class TeacherVisibilityTests(TestCase):
    def test_public_teachers_needs_approval_and_active_status_and_orders_featured_first(self):
        alice = approved_teacher('alice')
        bea = approved_teacher('bea', featured_order=1)
        approved_teacher('hidden', teacher_status=standing.HIDDEN)
        approved_teacher('suspended', teacher_status=standing.SUSPENDED)
        make_user('unapproved', teacher=True)
        self.assertEqual(list(standing.public_teachers()), [bea, alice])

    def test_unapproved_teacher_has_no_public_profile(self):
        teacher = make_user('newbie', teacher=True)
        response = self.client.get(reverse('accounts:teacher_profile', args=[teacher.id]))
        self.assertEqual(response.status_code, 404)

    def test_completing_teacher_profile_alerts_admins_once(self):
        make_user('boss', staff=True)
        User.objects.filter(username='boss').update(is_superuser=True)
        teacher = make_user('nina', teacher=True, profile_completed=False)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            teacher.profile.profile_completed = True
            teacher.profile.save()
        with self.captureOnCommitCallbacks(execute=True):
            teacher.profile.bio = 'Edited later'
            teacher.profile.save()
        alerts = [m for m in mail.outbox if 'ready for review' in m.subject]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0].to, ['boss@example.com'])

    def test_admin_approves_profile_and_teacher_is_emailed(self):
        admin = make_user('admin', staff=True)
        teacher = make_user('nina', teacher=True)
        self.client.force_login(admin)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('admin_portal:teachers_approve_profile', args=[teacher.id]))
        teacher.profile.refresh_from_db()
        self.assertIsNotNone(teacher.profile.profile_approved_at)
        self.assertEqual(teacher.profile.profile_approved_by, admin)
        self.assertIn(teacher, standing.public_teachers())
        self.assertTrue(any(m.to == ['nina@example.com'] and 'now live' in m.subject for m in mail.outbox))
        self.assertTrue(TeacherStandingChange.objects.filter(teacher=teacher, action='approved_profile').exists())

    def test_hide_and_featured_controls(self):
        admin = make_user('admin', staff=True)
        teacher = approved_teacher('tina')
        self.client.force_login(admin)
        self.client.post(reverse('admin_portal:teachers_set_hidden', args=[teacher.id]), {'hidden': '1', 'reason': 'Leave'})
        teacher.profile.refresh_from_db()
        self.assertEqual(teacher.profile.teacher_status, standing.HIDDEN)
        self.assertNotIn(teacher, standing.public_teachers())
        self.assertIn(teacher, standing.bookable_teachers())  # existing students can still book

        self.client.post(reverse('admin_portal:teachers_set_featured', args=[teacher.id]), {'featured_order': '2'})
        teacher.profile.refresh_from_db()
        self.assertEqual(teacher.profile.featured_order, 2)
        self.client.post(reverse('admin_portal:teachers_set_featured', args=[teacher.id]), {'featured_order': 'x'})
        teacher.profile.refresh_from_db()
        self.assertEqual(teacher.profile.featured_order, 2)  # invalid input ignored


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    CELERY_TASK_ALWAYS_EAGER=True,
)
class SuspensionTests(TestCase):
    def setUp(self):
        self.admin = make_user('admin', staff=True)
        self.teacher = approved_teacher('tina')
        self.sam = make_user('sam')
        self.pat = make_user('pat')

        subject = Subject.objects.create(teacher=self.teacher, subject='Recorder', base_price_60min=40)
        request = LessonRequest.objects.create(student=self.sam)
        tomorrow = timezone.localdate() + timedelta(days=1)
        self.paid_lesson = Lesson.objects.create(
            lesson_request=request, student=self.sam, teacher=self.teacher, subject=subject,
            lesson_date=tomorrow, lesson_time=time(10, 0), fee=40,
            approved_status=Lesson.ApprovalStatus.ACCEPTED, payment_status='completed',
        )
        order = Order.objects.create(student=self.sam, order_number='T-1', total_amount=Decimal('35.00'))
        OrderItem.objects.create(order=order, lesson=self.paid_lesson, price_paid=Decimal('35.00'))  # voucher used
        self.unpaid_lesson = Lesson.objects.create(
            lesson_request=request, student=self.sam, teacher=self.teacher, subject=subject,
            lesson_date=tomorrow, lesson_time=time(12, 0), fee=40,
            approved_status=Lesson.ApprovalStatus.ACCEPTED,
        )
        self.past_lesson = Lesson.objects.create(
            lesson_request=request, student=self.sam, teacher=self.teacher, subject=subject,
            lesson_date=timezone.localdate() - timedelta(days=2), lesson_time=time(10, 0), fee=40,
            approved_status=Lesson.ApprovalStatus.ACCEPTED, payment_status='completed',
        )

        self.workshop = Workshop.objects.create(
            title='Ornamentation', slug='ornamentation', description='d', short_description='s',
            learning_objectives='l', instructor=self.teacher, status=Workshop.Status.PUBLISHED,
        )
        start = timezone.now() + timedelta(days=5)
        self.session = WorkshopSession.objects.create(
            workshop=self.workshop, start_datetime=start, end_datetime=start + timedelta(hours=1),
        )
        self.paid_reg = WorkshopRegistration.objects.create(
            session=self.session, student=self.sam, email=self.sam.email,
            payment_status='completed', payment_amount=Decimal('20.00'),
        )
        self.free_reg = WorkshopRegistration.objects.create(
            session=self.session, student=self.pat, email='guardian@example.com',
        )
        self.client.force_login(self.admin)

    def test_confirmation_page_lists_impact(self):
        response = self.client.get(reverse('admin_portal:teachers_suspend', args=[self.teacher.id]))
        impact = response.context['impact']
        self.assertEqual(len(impact['lessons']), 2)  # past lesson excluded
        self.assertEqual(impact['refund_count'], 2)
        self.assertEqual(impact['refund_total'], Decimal('55.00'))  # 35 paid after voucher + 20

    def test_reason_is_required(self):
        self.client.post(reverse('admin_portal:teachers_suspend', args=[self.teacher.id]), {'reason': ''})
        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.teacher_status, standing.ACTIVE)

    def test_suspending_cancels_bookings_flags_refunds_and_emails_students(self):
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse('admin_portal:teachers_suspend', args=[self.teacher.id]), {
                'reason': 'Safeguarding concern', 'message_to_students': 'We will be in touch.',
            })

        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.teacher_status, standing.SUSPENDED)
        for lesson in (self.paid_lesson, self.unpaid_lesson):
            lesson.refresh_from_db()
            self.assertTrue(lesson.is_deleted)
        self.past_lesson.refresh_from_db()
        self.assertFalse(self.past_lesson.is_deleted)
        self.session.refresh_from_db()
        self.assertTrue(self.session.is_cancelled)
        self.paid_reg.refresh_from_db()
        self.assertEqual(self.paid_reg.status, WorkshopRegistration.Status.CANCELLED)

        refunds = {r.lesson_id or r.workshop_registration_id: r.amount for r in SuspensionRefund.objects.all()}
        self.assertEqual(refunds, {self.paid_lesson.id: Decimal('35.00'), self.paid_reg.id: Decimal('20.00')})

        by_recipient = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(set(by_recipient), {'sam@example.com', 'guardian@example.com'})
        sam_mail = by_recipient['sam@example.com']  # one email covering both lessons and the session
        self.assertIn('Ornamentation', sam_mail.body)
        self.assertIn('£55.00', sam_mail.body)
        self.assertIn('We will be in touch.', sam_mail.body)
        self.assertNotIn('Safeguarding', sam_mail.body)
        self.assertNotIn('refund', by_recipient['guardian@example.com'].body.lower())

        log = TeacherStandingChange.objects.get(teacher=self.teacher, action='suspended')
        self.assertEqual(log.reason, 'Safeguarding concern')
        self.assertEqual(log.details['refunds_flagged'], 2)

    def test_suspended_teacher_is_unlisted_and_unbookable(self):
        course = Course.objects.create(slug='c', title='C', cost=10, instructor=self.teacher, status=Course.Status.PUBLISHED)
        product = DigitalProduct.objects.create(
            slug='p', title='P', description='x', short_description='x', teacher=self.teacher,
            product_type='play_along', price=5, status='published',
        )
        standing.suspend(self.teacher, self.admin, 'test')

        self.assertNotIn(self.teacher, standing.public_teachers())
        self.assertNotIn(self.teacher, standing.bookable_teachers())
        self.assertNotIn(self.workshop, self.client.get(reverse('workshops:list')).context['workshops'])
        self.assertNotIn(course, self.client.get(reverse('courses:list')).context['courses'])
        self.assertEqual(self.client.get(reverse('accounts:teacher_profile', args=[self.teacher.id])).status_code, 404)

        self.client.force_login(self.sam)
        response = self.client.post(reverse('courses:enroll', args=[course.slug]))
        self.assertRedirects(response, reverse('courses:detail', args=[course.slug]), fetch_redirect_response=False)
        self.assertFalse(course.enrollments.exists())
        request = self.client.get('/').wsgi_request
        request.user = self.sam
        ok, _ = DigitalProductCartManager(request).add_product(product.id)
        self.assertFalse(ok)

    def test_suspended_teacher_area_is_read_only(self):
        standing.suspend(self.teacher, self.admin, 'test')
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse('courses:create')).status_code, 200)
        response = self.client.post(reverse('courses:create'), {'title': 'New'})
        self.assertRedirects(response, reverse('domain_selector'), fetch_redirect_response=False)
        self.assertFalse(Course.objects.filter(title='New').exists())
        response = self.client.post(reverse('private_teaching:update_zoom_link'), {'zoom_link': 'https://x.test'})
        self.assertRedirects(response, reverse('domain_selector'), fetch_redirect_response=False)

    def test_reactivate_and_resolve_refund(self):
        standing.suspend(self.teacher, self.admin, 'test')
        self.client.post(reverse('admin_portal:teachers_reactivate', args=[self.teacher.id]))
        self.teacher.profile.refresh_from_db()
        self.assertEqual(self.teacher.profile.teacher_status, standing.ACTIVE)
        self.paid_lesson.refresh_from_db()
        self.assertTrue(self.paid_lesson.is_deleted)  # stays cancelled

        refund = SuspensionRefund.objects.get(lesson=self.paid_lesson)
        response = self.client.get(reverse('admin_portal:refunds_list'))
        self.assertContains(response, refund.description)
        self.client.post(reverse('admin_portal:refunds_resolve', args=[refund.id]),
                         {'status': 'refunded', 'note': 're_123', 'return_status': 'evil'})
        refund.refresh_from_db()
        self.assertEqual(refund.status, SuspensionRefund.REFUNDED)
        self.assertEqual(refund.note, 're_123')
        self.assertEqual(refund.resolved_by, self.admin)


class TeacherDeletionTests(TestCase):
    def test_django_admin_refuses_to_delete_a_teacher(self):
        superuser = User.objects.create_superuser('root', 'root@example.com', 'pw')
        superuser.profile.profile_completed = True
        superuser.profile.save()
        teacher = make_user('tina', teacher=True)
        self.client.force_login(superuser)
        response = self.client.post(reverse('admin:auth_user_delete', args=[teacher.id]), {'post': 'yes'})
        self.assertTrue(User.objects.filter(id=teacher.id).exists())
        self.assertContains(response, 'suspend them in the admin portal')
