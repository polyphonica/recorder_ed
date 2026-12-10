"""Tests for labelling lesson times with the teacher's time zone."""
from datetime import date, time
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import TestCase

from apps.scheduling.models import TeacherAvailabilitySettings
from apps.scheduling.timezones import (
    DEFAULT_TEACHER_TIMEZONE,
    teacher_timezone,
    timezone_label,
)

User = get_user_model()


class TeacherTimezoneTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            username='tz_teacher', email='tz_teacher@example.com', password='x'
        )

    def test_defaults_to_uk_without_settings(self):
        self.assertEqual(teacher_timezone(self.teacher), 'Europe/London')
        self.assertEqual(teacher_timezone(None), DEFAULT_TEACHER_TIMEZONE)

    def test_new_settings_default_to_uk(self):
        settings = TeacherAvailabilitySettings.objects.create(teacher=self.teacher)
        self.assertEqual(settings.timezone, 'Europe/London')

    def test_uses_teacher_setting(self):
        TeacherAvailabilitySettings.objects.create(teacher=self.teacher, timezone='America/New_York')
        self.assertEqual(teacher_timezone(self.teacher), 'America/New_York')

    def test_unknown_zone_falls_back_to_uk(self):
        TeacherAvailabilitySettings.objects.create(teacher=self.teacher, timezone='Mars/Olympus')
        self.assertEqual(teacher_timezone(self.teacher), 'Europe/London')

    def test_labels(self):
        self.assertEqual(timezone_label('Europe/London'), 'UK time')
        self.assertEqual(timezone_label('America/New_York'), 'New York time')
        self.assertEqual(timezone_label('UTC'), 'UTC')


class LessonTimeTagTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(
            username='tz_teacher2', email='tz_teacher2@example.com', password='x'
        )
        self.lesson = SimpleNamespace(
            teacher=self.teacher, lesson_date=date(2026, 12, 15), lesson_time=time(18, 0),
        )

    def render(self, source, **context):
        return Template('{% load lesson_times %}' + source).render(Context(context))

    def test_label_filter(self):
        self.assertEqual(self.render('{{ lesson|lesson_tz_label }}', lesson=self.lesson), 'UK time')

    def test_hint_carries_zone_and_clock_time(self):
        html = self.render('{% local_time_hint lesson %}', lesson=self.lesson)
        self.assertIn('data-tz="Europe/London"', html)
        self.assertIn('data-at="2026-12-15T18:00"', html)
        self.assertIn('hidden', html)

    def test_hint_with_other_time(self):
        html = self.render('{% local_time_hint lesson d t %}', lesson=self.lesson,
                           d=date(2026, 12, 16), t=time(9, 30))
        self.assertIn('data-at="2026-12-16T09:30"', html)

    def test_hint_empty_without_time(self):
        lesson = SimpleNamespace(teacher=self.teacher, lesson_date=None, lesson_time=None)
        self.assertEqual(self.render('{% local_time_hint lesson %}', lesson=lesson), '')

    def test_reminder_email_labels_time_and_keeps_subject_first(self):
        text = render_to_string('private_teaching/emails/lesson_reminder_student.txt', {
            'lesson': self.lesson, 'lesson_time': self.lesson.lesson_time,
            'lesson_date': self.lesson.lesson_date, 'site_name': 'RECORDER-ED',
        })
        self.assertTrue(text.startswith('Subject:'))
        self.assertIn('18:00 UK time', text)
