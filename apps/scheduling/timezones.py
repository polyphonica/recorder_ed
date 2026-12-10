"""
Which time zone a teacher's lesson times are in, and how to name it for students.

Lesson dates and times are stored as the teacher's own clock time, with no time
zone attached. These helpers say which zone that is, so pages and emails can
label the times and the browser can show students their own local time too.
"""
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TEACHER_TIMEZONE = 'Europe/London'

# Friendly names for zones; anything else falls back to the city in its name
TIMEZONE_LABELS = {
    'Europe/London': 'UK time',
}


def _valid(name):
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False


def teacher_timezone(teacher):
    """The IANA zone name a teacher's lesson times are in."""
    try:
        name = teacher.availability_settings.timezone
    except Exception:  # no settings row yet, or no teacher
        return DEFAULT_TEACHER_TIMEZONE
    return name if name and _valid(name) else DEFAULT_TEACHER_TIMEZONE


def timezone_label(name):
    """'UK time' for Europe/London, 'New York time' for America/New_York, and so on."""
    if name in TIMEZONE_LABELS:
        return TIMEZONE_LABELS[name]
    if name == 'UTC':
        return 'UTC'
    return name.rsplit('/', 1)[-1].replace('_', ' ') + ' time'
