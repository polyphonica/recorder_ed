"""
Email notification service for messaging app.
Sends email notifications when users receive new messages.
"""

import logging
from apps.core.notifications import BaseNotificationService

logger = logging.getLogger(__name__)


class MessageNotificationService(BaseNotificationService):
    """Service for sending message-related email notifications"""

    @staticmethod
    def send_new_message_notification(message):
        """
        Send email notification when a user receives a new message.
        Only sends if recipient has email_on_new_message enabled.
        """
        try:
            conversation = message.conversation
            sender = message.sender

            # Determine recipient (the other participant)
            recipient = conversation.get_other_participant(sender)

            # Check if recipient has email notifications enabled
            if not MessageNotificationService.check_opt_out(recipient, 'email_on_new_message'):
                logger.info(f"Skipping email notification - {recipient.username} has notifications disabled")
                return False

            # Validate recipient email
            is_valid, email = MessageNotificationService.validate_email(recipient, 'Recipient')
            if not is_valid:
                return False

            # Build conversation URL
            conversation_url = MessageNotificationService.build_absolute_url(
                'messaging:conversation_detail',
                kwargs={'conversation_id': str(conversation.id)},
                use_https=True
            )

            # Determine context based on domain
            context_info = ""
            if conversation.domain == 'workshop' and conversation.workshop:
                context_info = f"Workshop: {conversation.workshop.title}"
            elif conversation.domain == 'course' and conversation.course:
                context_info = f"Course: {conversation.course.title}"
            elif conversation.domain == 'private_teaching':
                if conversation.child_profile:
                    context_info = f"Private Teaching - {conversation.child_profile.full_name}"
                else:
                    context_info = "Private Teaching"

            # Build email context
            context = {
                'recipient': recipient,
                'recipient_name': MessageNotificationService.get_display_name(recipient),
                'sender': sender,
                'sender_name': MessageNotificationService.get_display_name(sender),
                'message': message,
                'conversation': conversation,
                'context_info': context_info,
                'conversation_url': conversation_url,
                'site_name': MessageNotificationService.get_site_name(),
            }

            # Send email
            success = MessageNotificationService.send_templated_email(
                template_path='messaging/emails/new_message_notification.txt',
                context=context,
                recipient_list=[email],
                default_subject='New Message',
                fail_silently=False,
                log_description=f"New message notification to {recipient.username} from {sender.username}"
            )

            return success

        except Exception as e:
            logger.error(f"Failed to send new message notification: {str(e)}")
            return False


class CourseMessageNotificationService(BaseNotificationService):
    """Emails for questions asked on a course lesson (Ask Teacher) and the replies to them."""

    @staticmethod
    def send_course_message_notification(course_message):
        """Email the recipient of a CourseMessage, unless they've turned message emails off."""
        from types import SimpleNamespace
        try:
            recipient, sender = course_message.recipient, course_message.sender
            if not CourseMessageNotificationService.check_opt_out(recipient, 'email_on_new_message'):
                logger.info(f"Skipping course message email - {recipient.username} has notifications disabled")
                return False
            is_valid, email = CourseMessageNotificationService.validate_email(recipient, 'Recipient')
            if not is_valid:
                return False

            thread = course_message.parent_message or course_message
            context_info = f"Course: {course_message.course.title}"
            if course_message.lesson:
                context_info += f" (lesson: {course_message.lesson.lesson_title})"
            context = {
                'recipient': recipient,
                'recipient_name': CourseMessageNotificationService.get_display_name(recipient),
                'sender': sender,
                'sender_name': CourseMessageNotificationService.get_display_name(sender),
                'message': SimpleNamespace(content=course_message.body),
                'context_info': context_info,
                'conversation_url': CourseMessageNotificationService.build_absolute_url(
                    'courses:message_thread', kwargs={'message_id': str(thread.id)}, use_https=True),
                'site_name': CourseMessageNotificationService.get_site_name(),
            }
            return CourseMessageNotificationService.send_templated_email(
                template_path='messaging/emails/new_message_notification.txt',
                context=context,
                recipient_list=[email],
                default_subject='New Message',
                fail_silently=False,
                log_description=f"Course message notification to {recipient.username} from {sender.username}"
            )
        except Exception as e:
            logger.error(f"Failed to send course message notification: {str(e)}")
            return False
