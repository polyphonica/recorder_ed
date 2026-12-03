import logging

from apps.core.notifications import BaseNotificationService

logger = logging.getLogger(__name__)


def send_import_failed(piece):
    """Tell the teacher a piece couldn't be set up. The only Memory Trainer email."""
    try:
        teacher = piece.teacher
        is_valid, email = BaseNotificationService.validate_email(teacher, 'Teacher')
        if not is_valid:
            return False
        return BaseNotificationService.send_templated_email(
            template_path='memory_trainer/emails/import_failed.txt',
            context={
                'teacher': teacher,
                'piece': piece,
                'errors': piece.import_report.get('errors', []),
                'piece_url': BaseNotificationService.build_absolute_url(
                    'memory_trainer:piece_detail', kwargs={'pk': piece.pk}),
            },
            recipient_list=[email],
            default_subject='Memory Trainer: a piece needs attention',
            log_description=f"Memory Trainer import failure for piece {piece.pk}",
        )
    except Exception as exc:
        logger.error("Failed to send Memory Trainer import email: %s", exc)
        return False
