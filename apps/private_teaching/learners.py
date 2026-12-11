"""Who an account may book lessons for with a given teacher.

A guardian applies to a teacher for a particular child, so lessons must be
booked for a learner that teacher has accepted: a child (ChildProfile) or the
account holder themselves (None).
"""
from .models import TeacherStudentApplication


def accepted_learners(user, teacher):
    """Accepted learners for this user and teacher: ChildProfiles, and None for the user themselves."""
    learners = []
    applications = TeacherStudentApplication.objects.filter(
        applicant=user,
        teacher=teacher,
        status=TeacherStudentApplication.Status.ACCEPTED,
    ).select_related('child_profile')
    for application in applications:
        if application.child_profile not in learners:
            learners.append(application.child_profile)
    return learners


def booking_learner_error(user, teacher, child_profile_id):
    """Why a booking for this learner isn't allowed, or None if it is.

    child_profile_id empty means the account holder is booking for themselves.
    """
    learners = accepted_learners(user, teacher)
    if not learners:
        return 'You need to be accepted by this teacher before you can book lessons.'
    if child_profile_id:
        if str(child_profile_id) not in {str(c.id) for c in learners if c}:
            return 'Please choose which child these lessons are for.'
    elif None not in learners:
        return 'Please choose which child these lessons are for.'
    return None
