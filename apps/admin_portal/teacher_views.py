"""
Admin portal: teacher directory (read-only).

Phase 1 of the teacher administration plan: one list of every teacher and a
page per teacher pulling together what they have running on the platform.
Phase 2 adds the controls: approve profile, hide, featured order, suspend.
"""
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.private_teaching.setup import setup_summary
from apps.teacher_applications import standing
from apps.teacher_applications.models import SuspensionRefund

from .decorators import admin_required

SORTS = {
    'name': ('first_name', 'last_name', 'username'),
    'joined': ('-date_joined',),
    'last_login': ('-last_login',),
}


def _counts_by_teacher(queryset, teacher_field):
    """{teacher_id: count} for a queryset, in one grouped query."""
    return dict(
        queryset.values_list(teacher_field).annotate(n=Count('pk', distinct=True)).values_list(teacher_field, 'n')
    )


def _month_start():
    """Midnight on the 1st of this month, local time (aware, as FinanceService expects)."""
    return timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _active_students(teacher_ids):
    from apps.private_teaching.models import TeacherStudentApplication
    return _counts_by_teacher(
        TeacherStudentApplication.objects.filter(
            teacher_id__in=teacher_ids, status=TeacherStudentApplication.Status.ACCEPTED
        ),
        'teacher',
    )


def _upcoming_lessons_qs():
    from lessons.models import Lesson
    return Lesson.objects.filter(
        lesson_date__gte=timezone.localdate(),
        approved_status=Lesson.ApprovalStatus.ACCEPTED,
        is_deleted=False,
    )


def _live_listing_counts(teacher_ids):
    from apps.courses.models import Course
    from apps.digital_products.models import DigitalProduct
    from apps.workshops.models import Workshop

    totals = {}
    for counts in (
        _counts_by_teacher(Workshop.objects.filter(instructor_id__in=teacher_ids, status=Workshop.Status.PUBLISHED), 'instructor'),
        _counts_by_teacher(Course.objects.filter(instructor_id__in=teacher_ids, status=Course.Status.PUBLISHED), 'instructor'),
        _counts_by_teacher(DigitalProduct.objects.filter(teacher_id__in=teacher_ids, status='published'), 'teacher'),
    ):
        for teacher_id, n in counts.items():
            totals[teacher_id] = totals.get(teacher_id, 0) + n
    return totals


@admin_required
def teacher_list(request):
    from apps.payments.finance_service import FinanceService

    teachers = User.objects.filter(profile__is_teacher=True).select_related('profile')

    profile_filter = request.GET.get('profile', '')
    if profile_filter == 'awaiting':
        teachers = teachers.filter(profile__profile_completed=True, profile__profile_approved_at__isnull=True)
    elif profile_filter == 'complete':
        teachers = teachers.filter(profile__profile_completed=True)
    elif profile_filter == 'incomplete':
        teachers = teachers.filter(profile__profile_completed=False)

    status_filter = request.GET.get('status', '')
    if status_filter in (standing.ACTIVE, standing.HIDDEN, standing.SUSPENDED):
        teachers = teachers.filter(profile__teacher_status=status_filter)
    else:
        status_filter = ''

    dbs_filter = request.GET.get('dbs', '')
    if dbs_filter == 'unset':
        teachers = teachers.filter(profile__dbs_check_status='')
    elif dbs_filter:
        teachers = teachers.filter(profile__dbs_check_status=dbs_filter)

    search_query = request.GET.get('q', '').strip()
    if search_query:
        teachers = teachers.filter(
            Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
            | Q(username__icontains=search_query)
            | Q(email__icontains=search_query)
            | Q(profile__instruments_taught__icontains=search_query)
        )

    sort_by = request.GET.get('sort', 'name')
    if sort_by not in SORTS:
        sort_by = 'name'
    teachers = list(teachers.order_by(*SORTS[sort_by]))

    ids = [t.id for t in teachers]
    students = _active_students(ids)
    upcoming = _counts_by_teacher(_upcoming_lessons_qs().filter(teacher_id__in=ids), 'teacher')
    listings = _live_listing_counts(ids)
    month_start = _month_start()

    rows = []
    for teacher in teachers:
        # Same figure the teacher sees on their own finance dashboard
        month = FinanceService.get_teacher_revenue_summary(teacher, start_date=month_start)
        rows.append({
            'teacher': teacher,
            'students': students.get(teacher.id, 0),
            'upcoming_lessons': upcoming.get(teacher.id, 0),
            'live_listings': listings.get(teacher.id, 0),
            'earnings_month': month['total_revenue'],
            'setup': setup_summary(teacher),
        })

    from apps.accounts.models import UserProfile
    context = {
        'rows': rows,
        'total_teachers': User.objects.filter(profile__is_teacher=True).count(),
        'profile_filter': profile_filter,
        'status_filter': status_filter,
        'status_choices': UserProfile.TEACHER_STATUS_CHOICES,
        'awaiting_count': User.objects.filter(
            profile__is_teacher=True, profile__profile_completed=True, profile__profile_approved_at__isnull=True
        ).count(),
        'dbs_filter': dbs_filter,
        'dbs_choices': UserProfile._meta.get_field('dbs_check_status').choices,
        'search_query': search_query,
        'sort_by': sort_by,
        'month_start': month_start,
    }
    return render(request, 'admin_portal/teachers/list.html', context)


@admin_required
def teacher_detail(request, user_id):
    from apps.courses.models import Course
    from apps.digital_products.models import DigitalProduct
    from apps.payments.finance_service import FinanceService
    from apps.private_teaching.models import LessonCancellationRequest, TeacherStudentApplication
    from apps.support.models import Ticket
    from apps.teacher_applications.models import TeacherApplication
    from apps.workshops.models import Workshop

    teacher = get_object_or_404(User.objects.select_related('profile'), id=user_id, profile__is_teacher=True)

    students = (
        TeacherStudentApplication.objects
        .filter(teacher=teacher, status=TeacherStudentApplication.Status.ACCEPTED)
        .select_related('applicant', 'child_profile')
        .order_by('applicant__first_name', 'applicant__last_name')
    )

    context = {
        'teacher': teacher,
        'profile': teacher.profile,
        'application': TeacherApplication.objects.filter(user=teacher).order_by('-created_at').first(),
        'students': students,
        'upcoming_lessons': (
            _upcoming_lessons_qs().filter(teacher=teacher)
            .select_related('student', 'subject')
            .order_by('lesson_date', 'lesson_time')[:10]
        ),
        'upcoming_lessons_total': _upcoming_lessons_qs().filter(teacher=teacher).count(),
        'workshops': Workshop.objects.filter(instructor=teacher, status=Workshop.Status.PUBLISHED).order_by('title'),
        'courses': Course.objects.filter(instructor=teacher, status=Course.Status.PUBLISHED).order_by('title'),
        'products': DigitalProduct.objects.filter(teacher=teacher, status='published').order_by('title'),
        'earnings_all_time': FinanceService.get_teacher_revenue_summary(teacher),
        'earnings_month': FinanceService.get_teacher_revenue_summary(teacher, start_date=_month_start()),
        'month_start': _month_start(),
        'pending_cancellations': (
            LessonCancellationRequest.objects
            .filter(teacher=teacher, status=LessonCancellationRequest.PENDING)
            .select_related('student', 'lesson')
            .order_by('-created_at')
        ),
        'open_tickets': (
            Ticket.objects.filter(user=teacher, status__in=['open', 'in_progress', 'waiting_user'])
            .order_by('-created_at')
        ),
        'standing_changes': teacher.standing_changes.select_related('changed_by')[:20],
        'refunds_to_process': SuspensionRefund.objects.filter(teacher=teacher, status=SuspensionRefund.TO_REFUND),
        'is_public': standing.public_teachers().filter(id=teacher.id).exists(),
        'setup': setup_summary(teacher),
    }
    return render(request, 'admin_portal/teachers/detail.html', context)


# ---------------------------------------------------------------------------
# Phase 2: account controls. Every change goes through standing.py, which logs
# who made it and why.
# ---------------------------------------------------------------------------

def _get_teacher(user_id):
    return get_object_or_404(User.objects.select_related('profile'), id=user_id, profile__is_teacher=True)


def _back_to_teacher(teacher):
    return redirect('admin_portal:teachers_detail', user_id=teacher.id)


@admin_required
@require_POST
def teacher_approve_profile(request, user_id):
    teacher = _get_teacher(user_id)
    if not teacher.profile.profile_completed:
        messages.error(request, "This teacher hasn't completed their profile yet.")
    elif teacher.profile.profile_approved_at:
        messages.info(request, 'This profile is already approved.')
    else:
        standing.approve_profile(teacher, request.user)
        messages.success(request, f"Profile approved. {teacher.get_full_name() or teacher.username} has been emailed "
                                  f"and now appears in public listings.")
    return _back_to_teacher(teacher)


@admin_required
@require_POST
def teacher_set_hidden(request, user_id):
    teacher = _get_teacher(user_id)
    hide = request.POST.get('hidden') == '1'
    if teacher.profile.teacher_status == standing.SUSPENDED:
        messages.error(request, 'This teacher is suspended. Reactivate them first.')
    else:
        standing.set_hidden(teacher, hide, request.user, request.POST.get('reason', '').strip())
        messages.success(request, 'Hidden from public listings.' if hide else 'Shown in public listings again.')
    return _back_to_teacher(teacher)


@admin_required
@require_POST
def teacher_set_featured(request, user_id):
    teacher = _get_teacher(user_id)
    raw = request.POST.get('featured_order', '').strip()
    if raw == '':
        order = None
    elif raw.isdigit() and 1 <= int(raw) <= 999:
        order = int(raw)
    else:
        messages.error(request, 'Featured position must be a whole number from 1 to 999, or blank.')
        return _back_to_teacher(teacher)
    standing.set_featured_order(teacher, order, request.user)
    messages.success(request, f'Featured position set to {order}.' if order else 'No longer featured.')
    return _back_to_teacher(teacher)


@admin_required
def teacher_suspend(request, user_id):
    teacher = _get_teacher(user_id)
    if teacher.profile.teacher_status == standing.SUSPENDED:
        messages.info(request, 'This teacher is already suspended.')
        return _back_to_teacher(teacher)

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip()
        if not reason:
            messages.error(request, 'Please give a reason for the suspension (for the record; students don\'t see it).')
        else:
            impact = standing.suspend(
                teacher, request.user, reason, request.POST.get('message_to_students', '').strip()
            )
            refunds = impact['refund_count']
            messages.success(
                request,
                f"Suspended. Cancelled {len(impact['lessons'])} lesson(s) and {len(impact['sessions'])} workshop "
                f"session(s), emailed {impact['students_emailed']} student(s), and flagged {refunds} refund(s) "
                f"(£{impact['refund_total']:.2f}) on the Refunds page."
            )
            return _back_to_teacher(teacher)

    return render(request, 'admin_portal/teachers/suspend.html', {
        'teacher': teacher,
        'impact': standing.suspension_impact(teacher),
    })


@admin_required
@require_POST
def teacher_reactivate(request, user_id):
    teacher = _get_teacher(user_id)
    if teacher.profile.teacher_status != standing.SUSPENDED:
        messages.info(request, "This teacher isn't suspended.")
    else:
        standing.reactivate(teacher, request.user, request.POST.get('reason', '').strip())
        messages.success(request, 'Reactivated. Lessons and sessions cancelled by the suspension stay cancelled.')
    return _back_to_teacher(teacher)


@admin_required
def refund_list(request):
    status_filter = request.GET.get('status', SuspensionRefund.TO_REFUND)
    refunds = SuspensionRefund.objects.select_related(
        'teacher', 'student', 'resolved_by', 'lesson', 'workshop_registration'
    ).order_by('-created_at')
    if status_filter in dict(SuspensionRefund.STATUS_CHOICES):
        refunds = refunds.filter(status=status_filter)
    else:
        status_filter = 'all'
    to_refund = SuspensionRefund.objects.filter(status=SuspensionRefund.TO_REFUND)
    return render(request, 'admin_portal/teachers/refunds.html', {
        'refunds': refunds,
        'status_filter': status_filter,
        'status_choices': SuspensionRefund.STATUS_CHOICES,
        'to_refund_count': to_refund.count(),
        'to_refund_total': sum((r.amount for r in to_refund), Decimal('0')),
    })


@admin_required
@require_POST
def refund_resolve(request, refund_id):
    refund = get_object_or_404(SuspensionRefund, id=refund_id)
    status = request.POST.get('status')
    if status not in (SuspensionRefund.REFUNDED, SuspensionRefund.DISMISSED):
        messages.error(request, 'Choose whether this was refunded or needs no refund.')
    elif refund.status != SuspensionRefund.TO_REFUND:
        messages.info(request, 'This refund has already been resolved.')
    else:
        refund.resolve(status, request.user, request.POST.get('note', '').strip())
        messages.success(request, f'Marked "{refund.description}" as {refund.get_status_display().lower()}.')
    back = request.POST.get('return_status')
    if back not in dict(SuspensionRefund.STATUS_CHOICES) and back != 'all':
        back = SuspensionRefund.TO_REFUND
    return redirect(f"{reverse('admin_portal:refunds_list')}?status={back}")
