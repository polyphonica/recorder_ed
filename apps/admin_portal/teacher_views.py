"""
Admin portal: teacher directory (read-only).

Phase 1 of the teacher administration plan: one list of every teacher and a
page per teacher pulling together what they have running on the platform.
"""
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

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
    if profile_filter == 'complete':
        teachers = teachers.filter(profile__profile_completed=True)
    elif profile_filter == 'incomplete':
        teachers = teachers.filter(profile__profile_completed=False)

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
        })

    from apps.accounts.models import UserProfile
    context = {
        'rows': rows,
        'total_teachers': User.objects.filter(profile__is_teacher=True).count(),
        'profile_filter': profile_filter,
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
    }
    return render(request, 'admin_portal/teachers/detail.html', context)
