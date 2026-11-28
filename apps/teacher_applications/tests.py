import time

from django.contrib.auth.models import User
from django.core import mail, signing
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import TeacherApplication


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    CELERY_TASK_ALWAYS_EAGER=True,
    TURNSTILE_SITE_KEY='',
    TURNSTILE_SECRET_KEY='',
)
class TeacherApplicationEmailTests(TestCase):
    """Emails sent when someone applies to teach and when the application is decided."""

    def setUp(self):
        self.admin = User.objects.create_superuser('admin', 'admin@example.com', 'pw')

    def make_application(self, user=None):
        return TeacherApplication.objects.create(
            user=user, name='Ann Applicant', email='ann@example.com',
            teaching_biography='Bio', qualifications='ARCM', subjects='Recorder',
            dbs_check_status='yes', teaching_formats='online', availability='Weekdays',
            terms_agreed=True,
        )

    def test_submitting_application_emails_applicant_and_admin(self):
        form_loaded_at = signing.dumps(time.time() - 10)
        response = self.client.post(reverse('support:apply_to_teach'), {
            'name': 'Ann Applicant', 'email': 'ann@example.com',
            'teaching_biography': 'Bio', 'qualifications': 'ARCM', 'subjects': 'Recorder',
            'dbs_check': 'yes', 'teaching_format': ['online'], 'availability': 'Weekdays',
            'terms_agreed': 'on', 'form_loaded_at': form_loaded_at,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(TeacherApplication.objects.count(), 1)

        recipients = {m.to[0]: m for m in mail.outbox}
        self.assertIn('ann@example.com', recipients)
        self.assertIn("received your application", recipients['ann@example.com'].subject)
        self.assertIn('admin@example.com', recipients)
        admin_mail = recipients['admin@example.com']
        self.assertIn('New teacher application: Ann Applicant', admin_mail.subject)
        application = TeacherApplication.objects.get()
        self.assertIn(f'/admin-portal/applications/{application.id}/', admin_mail.body)

    def test_approving_logged_in_applicant_emails_them(self):
        user = User.objects.create_user('ann', 'ann@example.com', 'pw')
        application = self.make_application(user=user)
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_portal:applications_approve', args=[application.id]))

        user.profile.refresh_from_db()
        self.assertTrue(user.profile.is_teacher)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['ann@example.com'])
        self.assertIn('approved', mail.outbox[0].subject)
        self.assertNotIn('teacher-signup', mail.outbox[0].body)

    def test_approving_applicant_without_account_sends_signup_link(self):
        application = self.make_application()
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_portal:applications_approve', args=[application.id]))

        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('/accounts/teacher-signup/', mail.outbox[0].body)

    def test_rejecting_emails_applicant_with_reason(self):
        application = self.make_application()
        self.client.force_login(self.admin)
        self.client.post(
            reverse('admin_portal:applications_reject', args=[application.id]),
            {'rejection_reason': 'We are not taking new teachers for oboe.'},
        )

        application.refresh_from_db()
        self.assertEqual(application.status, 'rejected')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['ann@example.com'])
        self.assertIn('We are not taking new teachers for oboe.', mail.outbox[0].body)


class SignupPageTeachOptionTests(TestCase):
    def test_signup_page_links_to_teacher_application(self):
        response = self.client.get(reverse('accounts:signup'))
        self.assertContains(response, reverse('support:apply_to_teach'))
        self.assertContains(response, 'I want to teach on Recorder-ed')


@override_settings(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    CELERY_TASK_ALWAYS_EAGER=True,
    TURNSTILE_SITE_KEY='',
    TURNSTILE_SECRET_KEY='',
)
class TeacherSignupLinkTests(TestCase):
    """The emailed signup link only asks for a password; the rest comes from the application."""

    def setUp(self):
        from .notifications import teacher_signup_token
        self.application = TeacherApplication.objects.create(
            name='Dee Actyl Jones', email='dee@example.com', phone='07700 900123',
            teaching_biography='Bio', qualifications='ARCM', subjects='Recorder',
            dbs_check_status='yes', teaching_formats='online', availability='Weekdays',
            terms_agreed=True, status='approved',
        )
        self.url = reverse('accounts:teacher_signup', args=[teacher_signup_token.make_token(self.application)])

    def test_password_alone_creates_teacher_account(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        response = self.client.post(self.url, {
            'email': 'dee@example.com', 'password1': 'Str0ng-Passw0rd!', 'password2': 'Str0ng-Passw0rd!',
        })
        self.assertRedirects(response, reverse('accounts:profile_setup'), fetch_redirect_response=False)
        user = User.objects.get(email='dee@example.com')
        self.assertEqual((user.username, user.first_name, user.last_name), ('dee@example.com', 'Dee', 'Actyl Jones'))
        self.assertTrue(user.profile.is_teacher)
        self.assertEqual(user.profile.phone, '07700 900123')
        self.assertEqual(user.profile.lesson_formats, 'online')  # from the application
        self.application.refresh_from_db()
        self.assertEqual(self.application.user, user)

    def test_mismatched_passwords_show_an_error(self):
        response = self.client.post(self.url, {'password1': 'Str0ng-Passw0rd!', 'password2': 'different'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email='dee@example.com').exists())
        self.assertIn('password2', response.context['form'].errors)
