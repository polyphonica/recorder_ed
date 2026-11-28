"""
The teacher setup checklist: what a new teacher needs to do before students can
book private lessons with them.

Each step is worked out from the teacher's real data rather than stored flags,
so it stays right however the teacher set something up.
"""
from dataclasses import dataclass, field

from django.urls import reverse


@dataclass
class SetupStep:
    key: str
    title: str
    done: bool
    detail: str
    url: str = ''
    action_label: str = ''
    waiting_on_admin: bool = False
    warning: str = ''
    extra: dict = field(default_factory=dict)


def _availability_settings(teacher):
    from apps.scheduling.models import TeacherAvailabilitySettings
    return TeacherAvailabilitySettings.objects.filter(teacher=teacher).first()


def has_open_calendar(teacher):
    """Calendar switched on AND at least one active weekly slot to book."""
    from apps.scheduling.models import TeacherAvailability
    settings = _availability_settings(teacher)
    return bool(
        settings and settings.use_availability_calendar
        and TeacherAvailability.objects.filter(teacher=teacher, is_active=True).exists()
    )


def setup_steps(teacher):
    """The required steps, in order. Every step must be done before setup is complete."""
    from apps.private_teaching.models import Subject
    from apps.scheduling.models import TeacherAvailability

    profile = teacher.profile
    steps = []

    # 1. Profile approved (the admin's part)
    if not profile.profile_completed:
        steps.append(SetupStep(
            'profile', 'Complete your teacher profile', False,
            'Tell students about yourself. We review every profile before it goes live.',
            reverse('accounts:profile_setup'), 'Complete profile',
        ))
    else:
        approved = profile.profile_approved_at is not None
        steps.append(SetupStep(
            'profile', 'Profile approved', approved,
            'Your profile is live, so new students can find you.' if approved
            else "We're reviewing your profile. We'll email you when it's live; you can carry on setting up meanwhile.",
            waiting_on_admin=not approved,
        ))

    # 2. Subjects and prices
    subjects = Subject.objects.filter(teacher=teacher, is_active=True, base_price_60min__gt=0).count()
    steps.append(SetupStep(
        'subjects', 'Add what you teach, with prices', subjects > 0,
        f'{subjects} subject{"s" if subjects != 1 else ""} with a price.' if subjects
        else 'Students choose a subject when they book, so you need at least one with a price.',
        reverse('private_teaching:teacher_settings') + '?from=setup#add-subject', 'Add a subject',
    ))

    # 3. How you teach, and the online link if teaching online
    if not profile.lesson_formats:
        steps.append(SetupStep(
            'format', 'Choose how you teach', False,
            'Online, in person, or both. If you teach online, add the meeting link students should use.',
        ))
    elif profile.teaches_online and not profile.default_zoom_link:
        steps.append(SetupStep(
            'format', 'Add your online lesson link', False,
            'Add a Zoom, Teams or Google Meet link. It is added to your online lessons automatically.',
        ))
    else:
        steps.append(SetupStep(
            'format', 'How you teach', True,
            profile.get_lesson_formats_display()
            + (' · lessons use your default link' if profile.teaches_online else ''),
        ))

    # 4. How students book
    settings = _availability_settings(teacher)
    calendar_on = bool(settings and settings.use_availability_calendar)
    slots = TeacherAvailability.objects.filter(teacher=teacher, is_active=True).count()
    availability_url = reverse('scheduling:teacher_availability')
    if calendar_on and slots:
        steps.append(SetupStep(
            'availability', 'Students book from your calendar', True,
            f'{slots} weekly time slot{"s" if slots != 1 else ""} open for booking.',
            availability_url, 'Edit availability',
        ))
    elif calendar_on:
        steps.append(SetupStep(
            'availability', 'Add times to your calendar', False,
            'Your calendar is switched on but has no weekly times yet. Until you add some, '
            'students send you lesson requests instead.',
            availability_url, 'Add weekly times',
            warning='Calendar on, but no times added',
        ))
    elif settings and settings.booking_method_confirmed:
        steps.append(SetupStep(
            'availability', 'Students send you lesson requests', True,
            'You can switch to the availability calendar at any time.',
            availability_url, 'Set up a calendar instead',
        ))
    else:
        steps.append(SetupStep(
            'availability', 'Choose how students book', False,
            'Either students pick a free time from your availability calendar and book straight away '
            '(recommended), or they send you requests with times they suggest.',
            availability_url, 'Set up my calendar',
        ))

    return steps


def setup_summary(teacher):
    steps = setup_steps(teacher)
    done = sum(step.done for step in steps)
    return {
        'steps': steps,
        'done': done,
        'total': len(steps),
        # The admin's approval isn't the teacher's job, so it doesn't keep the card up
        'teacher_complete': all(step.done or step.waiting_on_admin for step in steps),
        'complete': done == len(steps),
    }


def clean_meeting_link(raw):
    """Return (link, error). Blank is allowed; anything else must be an http(s) URL."""
    from django.core.exceptions import ValidationError
    from django.core.validators import URLValidator

    link = (raw or '').strip()
    if not link:
        return '', None
    try:
        URLValidator(schemes=['http', 'https'])(link)
    except ValidationError:
        return link, 'Please enter a full web address starting with https://, for example https://zoom.us/j/123456789'
    return link, None


def add_link_to_upcoming_online_lessons(teacher, link):
    """Fill the link into upcoming online lessons that don't have one. Returns how many."""
    from django.utils import timezone
    from lessons.models import Lesson

    return Lesson.objects.filter(
        teacher=teacher, location=Lesson.ONLINE, zoom_link='', is_deleted=False,
        lesson_date__gte=timezone.localdate(),
    ).update(zoom_link=link)


def lesson_formats_from_application(application):
    """Map an application's teaching formats ('online,in_person') to a profile choice, or ''."""
    chosen = {f.strip() for f in (application.teaching_formats or '').split(',') if f.strip()}
    return {
        frozenset({'online'}): 'online',
        frozenset({'in_person'}): 'in_person',
        frozenset({'online', 'in_person'}): 'both',
    }.get(frozenset(chosen), '')
