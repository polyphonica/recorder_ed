from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone


class AccountMenuTests(TestCase):
    def setUp(self):
        with self.settings(DEBUG=True):
            call_command('seed_help_demo', stdout=StringIO())

    def test_every_kind_of_user_can_reach_email_preferences_and_the_year_is_current(self):
        link = f'href="{reverse("accounts:email_preferences")}"'
        for username in ('help-demo-pupil', 'help-demo-parent', 'help-demo-teacher'):
            with self.subTest(username):
                self.client.force_login(get_user_model().objects.get(username=username))
                html = self.client.get(reverse('accounts:email_preferences')).content.decode()
                self.assertIn(link, html)
                self.assertIn(f'Copyright © {timezone.now().year}', html)


class ChangePasswordTests(TestCase):
    def test_signed_in_user_can_change_password_from_a_site_page(self):
        user = get_user_model().objects.create_user('pw-user', 'pw@example.com', 'old-Passw0rd!')
        user.profile.profile_completed = True
        user.profile.save()
        self.client.force_login(user)
        page = self.client.get(reverse('password_change'))
        self.assertContains(page, 'Change Your Password')
        self.assertContains(page, 'RECORDER-ED')  # the site's own page, not the Django admin's
        self.assertContains(self.client.get(reverse('accounts:email_preferences')), f'href="{reverse("password_change")}"')
        done = self.client.post(reverse('password_change'), {
            'old_password': 'old-Passw0rd!', 'new_password1': 'N3w-recorder-pass', 'new_password2': 'N3w-recorder-pass'})
        self.assertRedirects(done, reverse('password_change_done'))
        user.refresh_from_db()
        self.assertTrue(user.check_password('N3w-recorder-pass'))
