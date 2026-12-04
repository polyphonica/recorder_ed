import logging

from apps.core.notifications import BaseNotificationService

logger = logging.getLogger(__name__)


def send_import_failed(piece):
    """Tell the teacher a piece couldn't be set up."""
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


def send_piece_assigned(assignment):
    """Tell the pupil (or a child's guardian) they have a new piece to memorise."""
    try:
        student = assignment.student
        is_valid, email = BaseNotificationService.validate_email(student, 'Student')
        if not is_valid:
            return False
        teacher = assignment.teacher
        teacher_profile = getattr(teacher, 'profile', None)
        return BaseNotificationService.send_templated_email(
            template_path='memory_trainer/emails/piece_assigned.txt',
            context={
                'assignment': assignment,
                'piece': assignment.piece,
                'student': student,
                'child': assignment.child_profile,
                'teacher_name': (getattr(teacher_profile, 'full_name', '') or teacher.get_full_name()
                                 or 'Your teacher'),
                'player_url': BaseNotificationService.build_absolute_url(
                    'memory_trainer:pupil_player', kwargs={'pk': assignment.pk}),
            },
            recipient_list=[email],
            default_subject='A new piece in the Memory Trainer',
            log_description=f"Memory Trainer piece assigned {assignment.pk}",
        )
    except Exception as exc:
        logger.error("Failed to send Memory Trainer assignment email: %s", exc)
        return False
