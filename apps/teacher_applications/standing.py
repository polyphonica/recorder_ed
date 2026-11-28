"""
A teacher's standing on the platform: whether they are listed publicly, can
take new bookings, and can make changes in the teacher area.

- Approved profile: completed AND approved by an admin before it is listed.
- Hidden: keeps teaching existing students, but is not listed and takes no
  new students.
- Suspended: not listed, no new bookings, enrolments or purchases, and the
  teacher area is read-only. Suspending cancels upcoming lessons and workshop
  sessions, emails the students affected, and flags paid bookings for refund.
"""
from decimal import Decimal

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import UserProfile

from .models import SuspensionRefund, TeacherStandingChange

PROFILE_AWAITING_APPROVAL_MESSAGE = (
    "Thanks! We'll review your teacher profile and let you know once it's live. "
    "Until then it won't appear in public listings."
)

ACTIVE = UserProfile.TEACHER_ACTIVE
HIDDEN = UserProfile.TEACHER_HIDDEN
SUSPENDED = UserProfile.TEACHER_SUSPENDED

# For .exclude(**...) on listing querysets, keyed by the field that points at the teacher
SUSPENDED_INSTRUCTOR = {'instructor__profile__teacher_status': SUSPENDED}
SUSPENDED_TEACHER = {'teacher__profile__teacher_status': SUSPENDED}


def public_teachers():
    """Teachers shown in public listings and profiles, featured ones first."""
    from django.db.models import F
    return (
        User.objects.filter(
            profile__is_teacher=True,
            profile__profile_completed=True,
            profile__profile_approved_at__isnull=False,
            profile__teacher_status=ACTIVE,
        )
        .select_related('profile')
        .order_by(F('profile__featured_order').asc(nulls_last=True), 'first_name', 'last_name')
    )


def bookable_teachers():
    """Teachers existing students can still book with (anyone not suspended)."""
    return User.objects.filter(profile__is_teacher=True, profile__profile_completed=True).exclude(
        profile__teacher_status=SUSPENDED
    )


def is_suspended(user):
    profile = getattr(user, 'profile', None)
    return bool(profile and profile.is_teacher and profile.teacher_status == SUSPENDED)


def _log(teacher, action, by, reason='', **details):
    return TeacherStandingChange.objects.create(
        teacher=teacher, action=action, changed_by=by, reason=reason, details=details
    )


def approve_profile(teacher, by):
    profile = teacher.profile
    profile.profile_approved_at = timezone.now()
    profile.profile_approved_by = by
    profile.save(update_fields=['profile_approved_at', 'profile_approved_by'])
    _log(teacher, TeacherStandingChange.APPROVED_PROFILE, by)
    from .notifications import send_profile_approved_email
    transaction.on_commit(lambda: send_profile_approved_email(teacher))


def set_hidden(teacher, hidden, by, reason=''):
    profile = teacher.profile
    profile.teacher_status = HIDDEN if hidden else ACTIVE
    profile.save(update_fields=['teacher_status'])
    _log(teacher, TeacherStandingChange.HIDDEN if hidden else TeacherStandingChange.UNHIDDEN, by, reason)


def set_featured_order(teacher, order, by):
    profile = teacher.profile
    old = profile.featured_order
    profile.featured_order = order
    profile.save(update_fields=['featured_order'])
    _log(teacher, TeacherStandingChange.FEATURED, by, old=old, new=order)


def _lesson_amount_paid(lesson, order_item):
    """What the student actually paid for a lesson (after any voucher), else its fee."""
    if order_item is not None and order_item.price_paid is not None:
        return Decimal(order_item.price_paid)
    return Decimal(str(lesson.fee or 0))


def suspension_impact(teacher):
    """What suspending this teacher would cancel, and what would need refunding."""
    from apps.courses.models import CourseEnrollment
    from apps.workshops.models import WorkshopRegistration, WorkshopSession
    from lessons.models import Lesson
    from apps.private_teaching.models import OrderItem

    lessons = list(
        Lesson.objects.filter(teacher=teacher, is_deleted=False, lesson_date__gte=timezone.localdate())
        .select_related('student', 'subject', 'lesson_request__child_profile')
        .order_by('lesson_date', 'lesson_time')
    )
    order_items = {
        item.lesson_id: item for item in OrderItem.objects.filter(lesson__in=lessons)
    }
    for lesson in lessons:
        lesson.amount_paid = Decimal('0')
        if lesson.payment_status == 'completed':
            lesson.amount_paid = _lesson_amount_paid(lesson, order_items.get(lesson.id))

    sessions = list(
        WorkshopSession.objects.filter(
            workshop__instructor=teacher, start_datetime__gt=timezone.now(), is_cancelled=False
        ).select_related('workshop').order_by('start_datetime')
    )
    live = [
        WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.PROMOTED,
        WorkshopRegistration.Status.PENDING_PAYMENT, WorkshopRegistration.Status.WAITLISTED,
    ]
    registrations = list(
        WorkshopRegistration.objects.filter(session__in=sessions, status__in=live)
        .select_related('student', 'session__workshop')
        .order_by('session__start_datetime')
    )
    for reg in registrations:
        paid = reg.payment_status == 'completed' and reg.payment_amount
        reg.amount_paid = reg.payment_amount if paid else Decimal('0')

    paid_lessons = [lesson for lesson in lessons if lesson.amount_paid > 0]
    paid_registrations = [reg for reg in registrations if reg.amount_paid > 0]
    return {
        'lessons': lessons,
        'paid_lessons': paid_lessons,
        'sessions': sessions,
        'registrations': registrations,
        'paid_registrations': paid_registrations,
        'refund_total': sum((x.amount_paid for x in paid_lessons + paid_registrations), Decimal('0')),
        'refund_count': len(paid_lessons) + len(paid_registrations),
        'course_enrollments': CourseEnrollment.objects.filter(course__instructor=teacher, is_active=True).count(),
    }


def suspend(teacher, by, reason, message_to_students=''):
    """
    Suspend a teacher: cancel what they had coming up, flag paid bookings for
    refund, and email each affected student once. Returns the impact dict.
    """
    from apps.workshops.models import WorkshopRegistration
    from .notifications import send_suspension_notice_to_student

    impact = suspension_impact(teacher)
    notices = {}  # email -> {'name', 'lessons': [], 'sessions': [], 'refund': Decimal}

    def notice_for(email, name):
        return notices.setdefault(email, {'name': name, 'lessons': [], 'sessions': [], 'refund': Decimal('0')})

    with transaction.atomic():
        profile = teacher.profile
        profile.teacher_status = SUSPENDED
        profile.save(update_fields=['teacher_status'])

        for lesson in impact['lessons']:
            lesson.is_deleted = True
            lesson.in_cart = False
            lesson.save(update_fields=['is_deleted', 'in_cart'])
            if lesson.amount_paid > 0:
                SuspensionRefund.objects.create(
                    teacher=teacher, student=lesson.student, lesson=lesson, amount=lesson.amount_paid,
                    description=f"{lesson.subject} lesson on {lesson.lesson_date:%d %b %Y} at {lesson.lesson_time:%H:%M}",
                )
            if lesson.student.email:
                n = notice_for(lesson.student.email, lesson.student.get_full_name() or lesson.student.username)
                n['lessons'].append(lesson)
                n['refund'] += lesson.amount_paid

        for reg in impact['registrations']:
            reg.status = WorkshopRegistration.Status.CANCELLED
            reg.save(update_fields=['status'])
            if reg.amount_paid > 0:
                SuspensionRefund.objects.create(
                    teacher=teacher, student=reg.student, workshop_registration=reg, amount=reg.amount_paid,
                    description=f"{reg.session.workshop.title}, {reg.session.start_datetime:%d %b %Y}",
                )
            email = reg.email or reg.student.email
            if email:
                n = notice_for(email, reg.student.get_full_name() or reg.student.username)
                n['sessions'].append(reg.session)
                n['refund'] += reg.amount_paid

        for session in impact['sessions']:
            session.is_cancelled = True
            session.is_active = False
            session.cancellation_reason = 'The teacher is no longer available.'
            session.save(update_fields=['is_cancelled', 'is_active', 'cancellation_reason'])

        _log(
            teacher, TeacherStandingChange.SUSPENDED, by, reason,
            lessons_cancelled=len(impact['lessons']),
            sessions_cancelled=len(impact['sessions']),
            refunds_flagged=impact['refund_count'],
            refund_total=str(impact['refund_total']),
            students_emailed=len(notices),
        )

        teacher_name = teacher.get_full_name() or teacher.username
        transaction.on_commit(lambda: [
            send_suspension_notice_to_student(email, n, teacher_name, message_to_students)
            for email, n in notices.items()
        ])

    impact['students_emailed'] = len(notices)
    return impact


def reactivate(teacher, by, reason=''):
    """Lift a suspension. Cancelled lessons and sessions stay cancelled."""
    profile = teacher.profile
    profile.teacher_status = ACTIVE
    profile.save(update_fields=['teacher_status'])
    _log(teacher, TeacherStandingChange.REACTIVATED, by, reason)
