from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from datetime import date
import uuid

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    
    # Personal Information
    first_name = models.CharField(max_length=100, blank=True)
    last_name = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    
    # Address Information
    address_line_1 = models.CharField(max_length=255, blank=True)
    address_line_2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100, blank=True)
    state_province = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=100, blank=True)
    
    # Profile Image
    profile_image = models.ImageField(upload_to='profiles/', blank=True, null=True)

    # Role flags
    is_student = models.BooleanField(default=True, help_text="Students can enroll in courses, workshops, and request private lessons")
    is_teacher = models.BooleanField(default=False, help_text="Teachers can create courses, workshops, and offer private lessons")
    is_guardian = models.BooleanField(default=False, help_text="Guardian/parent managing child profiles (under 18)")
    
    # Teacher/Instructor Information (unified across all domains)
    bio = models.TextField(blank=True, help_text="Teacher biography displayed on profile")
    website = models.URLField(blank=True, help_text="Teacher's personal or professional website")

    # Professional Background - Structured Fields
    teaching_philosophy = models.TextField(blank=True, help_text="Your approach to teaching music")
    qualifications = models.TextField(blank=True, help_text="Degrees, diplomas, certifications (one per line)")
    professional_memberships = models.CharField(
        max_length=500,
        blank=True,
        help_text="Professional organizations (e.g., Musicians' Union, ISM)"
    )
    dbs_check_status = models.CharField(
        max_length=20,
        choices=[
            ('current', 'Current DBS Check'),
            ('in_progress', 'DBS Check In Progress'),
            ('equivalent', 'Equivalent Background Check'),
            ('none', 'No DBS Check'),
        ],
        blank=True,
        help_text="Required for teaching children in the UK"
    )

    # Teaching Specializations
    instruments_taught = models.TextField(
        blank=True,
        help_text="Instruments and levels you teach (e.g., Recorder: Beginner to Grade 8)"
    )
    exam_boards_offered = models.CharField(
        max_length=500,
        blank=True,
        help_text="Exam boards you prepare students for (e.g., Trinity, ABRSM, Rock School)"
    )
    age_groups_taught = models.CharField(
        max_length=200,
        blank=True,
        help_text="Age groups you teach (e.g., Children 5-12, Teens, Adults)"
    )

    # Legacy field - kept for backward compatibility
    teaching_experience = models.TextField(blank=True, help_text="Teaching experience and qualifications (legacy)")
    specializations = models.TextField(blank=True, help_text="Musical specializations and expertise (legacy)")

    default_zoom_link = models.URLField(
        blank=True, verbose_name='Default online lesson link',
        help_text="Zoom, Teams, Google Meet or similar. Added to new online lessons automatically."
    )

    LESSON_FORMAT_ONLINE = 'online'
    LESSON_FORMAT_IN_PERSON = 'in_person'
    LESSON_FORMAT_BOTH = 'both'
    LESSON_FORMAT_CHOICES = [
        (LESSON_FORMAT_ONLINE, 'Online'),
        (LESSON_FORMAT_IN_PERSON, 'In person'),
        (LESSON_FORMAT_BOTH, 'Online and in person'),
    ]
    lesson_formats = models.CharField(
        max_length=20, choices=LESSON_FORMAT_CHOICES, blank=True,
        help_text="How this teacher gives private lessons. Blank = not chosen yet."
    )

    @property
    def teaches_online(self):
        return self.lesson_formats in (self.LESSON_FORMAT_ONLINE, self.LESSON_FORMAT_BOTH)

    # Private teaching capacity management
    max_private_students = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Maximum number of private teaching students this teacher can accept"
    )
    accepting_new_private_students = models.BooleanField(
        default=True,
        help_text="Whether this teacher is currently accepting new private teaching students"
    )

    # Profile completion tracking
    profile_completed = models.BooleanField(default=False)

    # Teacher standing, set by admins (see apps/teacher_applications/standing.py)
    TEACHER_ACTIVE = 'active'
    TEACHER_HIDDEN = 'hidden'
    TEACHER_SUSPENDED = 'suspended'
    TEACHER_STATUS_CHOICES = [
        (TEACHER_ACTIVE, 'Active'),
        (TEACHER_HIDDEN, 'Hidden from listings'),
        (TEACHER_SUSPENDED, 'Suspended'),
    ]
    teacher_status = models.CharField(
        max_length=20, choices=TEACHER_STATUS_CHOICES, default=TEACHER_ACTIVE, db_index=True,
        help_text="Hidden: keeps teaching existing students but isn't listed. "
                  "Suspended: not listed, no new bookings, teacher area read-only."
    )
    profile_approved_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When an admin approved this teacher's profile to appear publicly"
    )
    profile_approved_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    featured_order = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Position on the private-teaching home page (1 = first). Blank = not featured."
    )

    # Notification preferences
    email_on_new_message = models.BooleanField(
        default=True,
        help_text="Send email notification when you receive a new message"
    )
    workshop_email_notifications = models.BooleanField(
        default=True,
        help_text="Receive email notifications about workshops you're registered for"
    )
    lesson_reminder_notifications = models.BooleanField(
        default=True,
        help_text="Receive reminder emails before your scheduled private lessons"
    )

    # Email verification
    email_verified = models.BooleanField(default=False, help_text="Whether the user has verified their email address")
    email_verified_at = models.DateTimeField(null=True, blank=True, help_text="When the email was verified")
    signup_source = models.CharField(
        max_length=50, blank=True,
        help_text="Where the account was created from, e.g. 'playalongs' for the Play-Along Library"
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.user.username}'s Profile"
    
    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.user.username
    
    @property
    def display_name(self):
        return self.full_name or self.user.email
    
    def get_profile_image_url(self):
        if self.profile_image:
            return self.profile_image.url
        # Return default avatar URL
        return '/static/images/default-avatar.svg'


class ChildProfile(models.Model):
    """
    Profile for students under 18.
    Linked to guardian (parent) account.
    Guardian manages all enrollments, payments, and communications.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    guardian = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='children',
        help_text="Parent/guardian who manages this child's account"
    )

    # Child Information
    first_name = models.CharField(max_length=100, help_text="Child's first name")
    last_name = models.CharField(max_length=100, help_text="Child's last name (needed for exam registration)")
    date_of_birth = models.DateField(help_text="Child's date of birth for age calculation")

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['first_name', 'last_name']
        verbose_name = 'Child Profile'
        verbose_name_plural = 'Child Profiles'

    def __str__(self):
        return f"{self.full_name} (Guardian: {self.guardian.get_full_name() or self.guardian.username})"

    @property
    def full_name(self):
        """Return child's full name"""
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def age(self):
        """Calculate current age from date of birth"""
        today = date.today()
        born = self.date_of_birth
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day))

    @property
    def is_adult(self):
        """Check if child has turned 18 (eligible for account transfer)"""
        return self.age >= 18

    def can_transfer_account(self):
        """
        Check if this child profile can be transferred to an independent account.
        Only allowed when child turns 18.
        """
        return self.is_adult


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.create(user=instance)

@receiver(post_save, sender=User)
def save_user_profile(sender, instance, **kwargs):
    if hasattr(instance, 'profile'):
        instance.profile.save()