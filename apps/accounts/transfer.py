"""
Moving a child's records to their own account when they turn 18.

Everything that is the child's learning moves to the new account and stops being
marked as the child's: lessons, bookings, enrolments, purchases, practice log and
clips, exams, assignments, quizzes, aural and sight-reading work, Memory Trainer
pieces, shared documents and conversations with teachers.

What stays with the parent is the money side, because the parent paid: orders,
voucher redemptions, refunds, and the terms they accepted when paying.
"""
from django.db import transaction

# (model label, the field naming the pupil) for every record with a child_profile.
# A test checks this covers every model that points at ChildProfile.
CHILD_RECORDS = [
    ('workshops.WorkshopRegistration', 'student'),
    ('workshops.WorkshopCompetitionEntry', 'participant'),
    ('private_teaching.LessonRequest', 'student'),
    ('private_teaching.TeacherStudentApplication', 'applicant'),
    ('private_teaching.StudentPieceAssignment', 'student'),
    ('private_teaching.StudentCollectionAssignment', 'student'),
    ('practice.PracticeEntry', 'student'),
    ('exams.ExamRegistration', 'student'),
    ('quizzes.QuizAssignment', 'student'),
    ('courses.CourseEnrollment', 'student'),
    ('digital_products.ProductPurchase', 'student'),
    ('lessons.LessonAssignment', 'student'),
    ('aural_training.StudentIntervalProgress', 'student'),
    ('aural_training.AuralTrainingSession', 'student'),
    ('aural_training.SkillProgress', 'student'),
    ('aural_training.VoiceSettings', 'student'),
    ('aural_training.IntervalSettings', 'student'),
    ('aural_training.AuralPracticeDay', 'student'),
    ('sight_reading.SightReadingAssignment', 'student'),
    ('memory_trainer.MemoryAssignment', 'student'),
]
# Handled separately below
SPECIAL = {'messaging.Conversation', 'lessons.StandaloneDocument', 'lessons.StandaloneUrl',
           'workshops.WorkshopCartItem'}


@transaction.atomic
def transfer_child_records(child, new_user):
    """Give everything that is `child`'s to `new_user`. Call before deleting the child profile."""
    from django.apps import apps
    from lessons.models import Lesson, StandaloneDocument, StandaloneUrl
    from apps.digital_products.models import ProductReview
    from apps.messaging.models import Conversation, ConversationReadStatus, Message
    from apps.practice.models import PracticeClip, PracticeClipReply
    from apps.private_teaching.models import ApplicationMessage, LessonRequestMessage, TeacherStudentApplication
    from apps.workshops.models import WorkshopCartItem, WorkshopRegistration

    guardian = child.guardian

    # Records hanging off the child's records, written by the parent for the child.
    # Found first, while the child_profile links still say whose they are.
    clips = list(PracticeClip.objects.filter(entry__child_profile=child).values_list('pk', flat=True))
    application_ids = list(TeacherStudentApplication.objects.filter(child_profile=child).values_list('pk', flat=True))
    lessons = Lesson.objects.filter(lesson_request__child_profile=child, student=guardian)

    PracticeClip.objects.filter(pk__in=clips, uploaded_by=guardian).update(uploaded_by=new_user)
    PracticeClipReply.objects.filter(clip_id__in=clips, author=guardian).update(author=new_user)
    ApplicationMessage.objects.filter(application_id__in=application_ids, author=guardian).update(author=new_user)
    LessonRequestMessage.objects.filter(lesson_request__child_profile=child, author=guardian).update(author=new_user)
    ProductReview.objects.filter(purchase__child_profile=child, student=guardian).update(student=new_user)
    lessons.update(student=new_user)

    # Conversations with teachers: the new account takes the parent's place
    for conversation in Conversation.objects.filter(child_profile=child):
        if conversation.participant_1_id == guardian.pk:
            conversation.participant_1 = new_user
        if conversation.participant_2_id == guardian.pk:
            conversation.participant_2 = new_user
        conversation.child_profile = None
        conversation.save()
        Message.objects.filter(conversation=conversation, sender=guardian).update(sender=new_user)
        ConversationReadStatus.objects.filter(conversation=conversation, user=guardian).update(user=new_user)

    # Documents and links a teacher shared with the child
    for model in (StandaloneDocument, StandaloneUrl):
        for resource in model.objects.filter(child_profile=child):
            resource.shared_with_students.remove(guardian)
            resource.shared_with_students.add(new_user)
            resource.child_profile = None
            resource.save(update_fields=['child_profile'])

    # Workshop bookings: reminders and joining links go to the new account's email
    WorkshopRegistration.objects.filter(child_profile=child).update(email=new_user.email)

    for label, field in CHILD_RECORDS:
        apps.get_model(label).objects.filter(child_profile=child).update(**{field: new_user, 'child_profile': None})

    # Unpaid items in the parent's basket stay the parent's to buy or remove
    WorkshopCartItem.objects.filter(child_profile=child).update(child_profile=None)
