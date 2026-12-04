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
