"""
Label lesson times with the teacher's time zone.

    {% load lesson_times %}
    {{ lesson.lesson_time|time:"g:i A" }} {{ lesson|lesson_tz_label }}   -> 6:00 PM UK time
    {% local_time_hint lesson %}   -> "(1:00 PM your time)", filled in by
                                      static/js/local_times.js only when the
                                      student's clock differs from the teacher's

Emails use only the label: the server can't know the reader's time zone.
"""
from datetime import datetime

from django import template
from django.utils.html import format_html

from apps.scheduling.timezones import teacher_timezone, timezone_label

register = template.Library()


def _lesson_tz(lesson):
    return teacher_timezone(getattr(lesson, 'teacher', None))


@register.filter
def lesson_tz_label(lesson):
    """'UK time' (or the teacher's zone) for a lesson."""
    return timezone_label(_lesson_tz(lesson))


@register.simple_tag
def local_time_hint(lesson, date=None, time=None):
    """
    An empty, hidden span the browser fills with the student's local time.
    Pass date/time to hint a different time for the same teacher (e.g. a
    proposed reschedule); by default the lesson's own date and time are used.
    """
    date = date or getattr(lesson, 'lesson_date', None)
    time = time or getattr(lesson, 'lesson_time', None)
    if not date or not time:
        return ''
    at = datetime.combine(date, time).strftime('%Y-%m-%dT%H:%M')
    return format_html(
        '<span class="js-local-time text-base-content/60 font-normal" '
        'data-tz="{}" data-at="{}" hidden></span>',
        _lesson_tz(lesson), at,
    )
