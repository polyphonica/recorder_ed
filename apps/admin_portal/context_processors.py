"""
Context processors for admin portal templates.
"""

def admin_metrics(request):
    """
    Add admin metrics to template context.
    Only runs for admin portal pages.
    """
    # Only add metrics if we're in the admin portal
    if not request.path.startswith('/admin-portal/'):
        return {}

    # Only for staff users
    if not request.user.is_authenticated or not (request.user.is_staff or request.user.is_superuser):
        return {}

    from apps.support.models import Ticket
    from django.contrib.auth.models import User
    from apps.teacher_applications.models import SuspensionRefund, TeacherApplication

    # Calculate metrics
    open_tickets = Ticket.objects.filter(
        status__in=['open', 'in_progress']
    ).count()

    pending_teacher_apps = TeacherApplication.objects.filter(
        status='pending'
    ).count()

    profiles_awaiting_approval = User.objects.filter(
        profile__is_teacher=True, profile__profile_completed=True, profile__profile_approved_at__isnull=True
    ).count()

    refunds_to_process = SuspensionRefund.objects.filter(status=SuspensionRefund.TO_REFUND).count()

    return {
        'open_tickets': open_tickets,
        'pending_teacher_apps': pending_teacher_apps,
        'profiles_awaiting_approval': profiles_awaiting_approval,
        'refunds_to_process': refunds_to_process,
    }
