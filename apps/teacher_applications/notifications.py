"""
Email notifications for teacher applications.
Handles approval emails with signup tokens for applicants without accounts.
"""
from django.template.loader import render_to_string
from django.conf import settings
from django.contrib.sites.shortcuts import get_current_site
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired
from django.utils.http import urlsafe_base64_encode
from django.utils.encoding import force_bytes
import logging

logger = logging.getLogger(__name__)


class TeacherSignupTokenGenerator:
    """
    Token generator for teacher signup links.
    Uses Django's signing framework to create secure, expiring tokens.
    """
    # Token expires after 7 days
    MAX_AGE = 60 * 60 * 24 * 7  # 7 days in seconds

    def make_token(self, application):
        """
        Generate a secure token for the teacher application.

        Args:
            application: TeacherApplication instance

        Returns:
            Signed token string
        """
        signer = TimestampSigner()
        # Use application ID and email as the value to sign
        value = f"{application.id}:{application.email}"
        return signer.sign(value)

    def check_token(self, token):
        """
        Verify the token and extract application data.

        Args:
            token: Signed token string

        Returns:
            dict with 'application_id' and 'email' if valid, None otherwise
        """
        try:
            signer = TimestampSigner()
            # Verify signature and check expiration
            value = signer.unsign(token, max_age=self.MAX_AGE)
            application_id, email = value.split(':', 1)
            return {
                'application_id': int(application_id),
                'email': email
            }
        except (BadSignature, SignatureExpired, ValueError):
            return None


# Create instance
teacher_signup_token = TeacherSignupTokenGenerator()


def send_approval_email(request, application):
    """
    Send approval email with signup link to approved teacher applicant.

    Args:
        request: HTTP request object (for building absolute URLs)
        application: TeacherApplication instance

    Returns:
        bool: True if email sent successfully, False otherwise
    """
    try:
        # Generate signup token
        token = teacher_signup_token.make_token(application)

        # Build signup URL
        current_site = get_current_site(request)
        signup_link = f"{request.scheme}://{current_site.domain}/accounts/teacher-signup/{token}/"

        # Prepare email context
        context = {
            'application': application,
            'signup_link': signup_link,
            'site_name': settings.SITE_NAME,
            'token_expiry_days': 7,
        }

        # Render email
        subject = f'Your teacher application has been approved! - {settings.SITE_NAME}'
        message = render_to_string('teacher_applications/emails/approval_email.txt', context)
        html_message = render_to_string('teacher_applications/emails/approval_email.html', context)

        # Send email asynchronously
        from apps.core.tasks import send_email_task
        send_email_task.delay(subject, message, html_message, [application.email], settings.DEFAULT_FROM_EMAIL)

        logger.info(f"Approval email enqueued for {application.email} (application {application.id})")
        return True

    except Exception as e:
        logger.error(f"Failed to send approval email for application {application.id}: {e}")
        return False


def _admin_emails():
    """Superuser emails, falling back to staff if no superuser has one."""
    from django.contrib.auth.models import User

    for flag in ('is_superuser', 'is_staff'):
        emails = list(
            User.objects.filter(**{flag: True, 'is_active': True})
            .exclude(email='')
            .values_list('email', flat=True)
        )
        if emails:
            return emails
    return []


def _send(template, application, recipients, log_description, **extra):
    from apps.core.notifications import BaseNotificationService

    context = BaseNotificationService.build_base_context(application=application, **extra)
    return BaseNotificationService.send_templated_email(
        template_path=f'teacher_applications/emails/{template}.txt',
        context=context,
        recipient_list=recipients,
        log_description=log_description,
    )


def send_application_received_email(application):
    """Confirm to the applicant that their application arrived."""
    return _send(
        'application_received', application, [application.email],
        f'Application received to {application.email} (application {application.id})',
    )


def send_new_application_admin_alert(application):
    """Tell the admins a new application is waiting for review."""
    from apps.core.notifications import BaseNotificationService

    recipients = _admin_emails()
    if not recipients:
        logger.warning(f'No admin emails found for teacher application {application.id}')
        return False
    review_url = BaseNotificationService.build_absolute_url(
        'admin_portal:applications_detail', kwargs={'application_id': application.id},
        use_https=not settings.DEBUG,  # staging runs on plain HTTP
    )
    return _send(
        'new_application_admin_alert', application, recipients,
        f'New teacher application alert (application {application.id})',
        review_url=review_url,
    )


def send_approved_existing_account_email(application):
    """Tell an applicant who already has an account that they are now a teacher."""
    from apps.core.notifications import BaseNotificationService

    dashboard_url = BaseNotificationService.build_absolute_url(
        'domain_selector', use_https=not settings.DEBUG
    )
    return _send(
        'approved_existing_account', application, [application.email],
        f'Approval (existing account) to {application.email} (application {application.id})',
        dashboard_url=dashboard_url,
    )


def send_rejection_email(application):
    """Tell the applicant their application was not accepted, with the reason."""
    return _send(
        'rejection', application, [application.email],
        f'Rejection to {application.email} (application {application.id})',
    )


def send_suspension_notice_to_student(email, notice, teacher_name, message_to_students=''):
    """
    Tell a student their upcoming lessons/sessions with a suspended teacher are
    cancelled. `notice` = {'name', 'lessons', 'sessions', 'refund'}.
    """
    from apps.core.notifications import BaseNotificationService

    return _send(
        'suspension_student_notice', None, [email],
        f'Suspension notice to {email} ({len(notice["lessons"])} lessons, {len(notice["sessions"])} sessions)',
        student_name=notice['name'],
        teacher_name=teacher_name,
        lessons=notice['lessons'],
        sessions=notice['sessions'],
        booking_count=len(notice['lessons']) + len(notice['sessions']),
        refund=notice['refund'],
        message_to_students=message_to_students,
        browse_url=BaseNotificationService.build_absolute_url(
            'private_teaching:home', use_https=not settings.DEBUG
        ),
    )


def send_profile_ready_for_review_alert(teacher):
    """Tell admins a teacher has completed their profile and is waiting for approval."""
    from apps.core.notifications import BaseNotificationService

    recipients = _admin_emails()
    if not recipients:
        logger.warning(f'No admin emails found for profile review of teacher {teacher.id}')
        return False
    return _send(
        'profile_ready_for_review', None, recipients,
        f'Profile ready for review (teacher {teacher.id})',
        teacher=teacher,
        review_url=BaseNotificationService.build_absolute_url(
            'admin_portal:teachers_detail', kwargs={'user_id': teacher.id}, use_https=not settings.DEBUG
        ),
    )


def send_profile_approved_email(teacher):
    """Tell a teacher their profile has been approved and is now public."""
    from apps.core.notifications import BaseNotificationService

    if not teacher.email:
        return False
    return _send(
        'profile_approved', None, [teacher.email],
        f'Profile approved to {teacher.email} (teacher {teacher.id})',
        teacher=teacher,
        profile_url=BaseNotificationService.build_absolute_url(
            'accounts:teacher_profile', kwargs={'teacher_id': teacher.id}, use_https=not settings.DEBUG
        ),
    )
