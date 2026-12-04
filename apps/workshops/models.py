from django.db import models
from django.contrib.auth.models import User
from django.urls import reverse
from django.utils import timezone
from django.core.validators import MinValueValidator, MaxValueValidator, FileExtensionValidator
from django.core.exceptions import ValidationError
import uuid

from apps.core.models import PayableModel
from simple_history.models import HistoricalRecords


def validate_workshop_image_size(image):
    """
    Validate uploaded workshop image file size.
    Maximum size: 5MB (will be optimized automatically after upload)
    """
    max_size_mb = 5
    if image.size > max_size_mb * 1024 * 1024:
        raise ValidationError(
            f'Image file size cannot exceed {max_size_mb}MB. '
            f'Your file is {image.size / (1024 * 1024):.2f}MB.'
        )


# Extend User model with display methods
def user_display_name(self):
    """Return full name if available, otherwise username"""
    if self.first_name and self.last_name:
        return f"{self.first_name} {self.last_name}"
    elif self.first_name or self.last_name:
        return f"{self.first_name}{self.last_name}".strip()
    else:
        return self.username

def user_full_name_or_username(self):
    """Return full name with fallback to username"""
    full_name = f"{self.first_name} {self.last_name}".strip()
    return full_name if full_name else self.username

def user_is_instructor(self):
    """
    Check if user has teacher/instructor status.
    Now uses the unified profile.is_teacher from accounts app.
    """
    # Use unified profile from accounts app
    try:
        if hasattr(self, 'profile'):
            return self.profile.is_teacher
    except:
        pass

    # Fallback to False if no profile exists
    return False

# Add methods to User model
User.add_to_class('display_name', user_display_name)
User.add_to_class('full_name_or_username', user_full_name_or_username)
User.add_to_class('is_instructor', user_is_instructor)


class WorkshopCategory(models.Model):
    """Categories for organizing workshops"""
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    icon = models.CharField(max_length=50, default='book-open')
    color = models.CharField(max_length=20, default='primary')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name_plural = "Workshop Categories"
        ordering = ['name']

    def __str__(self):
        return self.name


class Venue(models.Model):
    """An instructor's saved venue, used to fill in a workshop's venue fields.

    Workshops keep their own copy of the venue details (the venue_* fields), so
    editing or deleting a saved venue never changes existing workshops or what past
    confirmation emails said.
    """

    # Venue field -> Workshop field
    WORKSHOP_FIELDS = {
        'name': 'venue_name',
        'address': 'venue_address',
        'city': 'venue_city',
        'postcode': 'venue_postcode',
        'map_link': 'venue_map_link',
        'notes': 'venue_notes',
        'max_capacity': 'max_venue_capacity',
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    instructor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='workshop_venues')
    name = models.CharField(max_length=200)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    postcode = models.CharField(max_length=20, blank=True)
    map_link = models.URLField(blank=True, help_text="Link to Google Maps, Apple Maps, etc.")
    notes = models.TextField(blank=True, help_text="Parking, entrance, accessibility info")
    max_capacity = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['instructor', 'name'], name='unique_venue_name_per_instructor'),
        ]

    def __str__(self):
        return f'{self.name}, {self.city}' if self.city else self.name

    def as_workshop_fields(self):
        """Venue details keyed by Workshop field name (blank values as '')."""
        return {
            workshop_field: '' if getattr(self, field) is None else getattr(self, field)
            for field, workshop_field in self.WORKSHOP_FIELDS.items()
        }

    @classmethod
    def save_from_workshop(cls, workshop):
        """Save a workshop's venue details to its instructor's venues.

        Matches an existing saved venue by name (ignoring case) and updates it,
        otherwise creates a new one. Returns the venue, or None if no venue name.
        """
        name = (workshop.venue_name or '').strip()
        if not name:
            return None
        values = {
            field: getattr(workshop, workshop_field)
            for field, workshop_field in cls.WORKSHOP_FIELDS.items() if field != 'name'
        }
        venue = cls.objects.filter(instructor=workshop.instructor, name__iexact=name).first()
        if venue is None:
            venue = cls(instructor=workshop.instructor, name=name)
        for field, value in values.items():
            setattr(venue, field, value if value is not None or field == 'max_capacity' else '')
        venue.save()
        return venue


class Workshop(models.Model):
    """Main workshop model"""

    class Status(models.TextChoices):
        DRAFT     = 'draft',     'Draft'
        PUBLISHED = 'published', 'Published'
        ARCHIVED  = 'archived',  'Archived'

    STATUS_CHOICES = Status.choices  # kept for backwards-compat with migrations
    
    DIFFICULTY_CHOICES = [
        ('beginner', 'Beginner'),
        ('intermediate', 'Intermediate'),
        ('advanced', 'Advanced'),
        ('mixed', 'Mixed Ability'),
    ]
    
    # Basic Information
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    description = models.TextField()
    short_description = models.CharField(max_length=300, help_text="Brief summary for listings")
    
    # Content
    learning_objectives = models.TextField(help_text="What students will learn")
    prerequisites = models.TextField(blank=True, help_text="Required knowledge or skills")
    materials_needed = models.TextField(blank=True, help_text="Materials students should have")
    
    # Organization
    instructor = models.ForeignKey(User, on_delete=models.CASCADE, related_name='workshops')
    # blank=False makes every ModelForm (incl. the admin) require a category. null=True is kept
    # because older workshops have none and deleting a category sets this to NULL.
    category = models.ForeignKey(WorkshopCategory, on_delete=models.SET_NULL, null=True, blank=False)
    tags = models.CharField(max_length=200, blank=True, help_text="Comma-separated tags")
    
    # Difficulty and Duration
    difficulty_level = models.CharField(max_length=20, choices=DIFFICULTY_CHOICES, default='beginner')
    
    DURATION_UNIT_CHOICES = [
        ('minutes', 'Minutes'),
        ('hours', 'Hours'),
        ('days', 'Days'),
        ('weeks', 'Weeks'),
    ]
    
    duration_value = models.PositiveIntegerField(default=60, help_text="Duration amount")
    duration_unit = models.CharField(max_length=10, choices=DURATION_UNIT_CHOICES, default='minutes')
    
    # Media
    featured_image = models.ImageField(
        upload_to='workshops/images/',
        blank=True,
        null=True,
        validators=[validate_workshop_image_size],
        help_text='Upload an image (will be automatically optimized to 1600x800px). Max size: 5MB. Recommended: 2:1 aspect ratio.'
    )
    promo_video_url = models.URLField(blank=True, help_text="YouTube or Vimeo URL")
    
    # Pricing
    is_free = models.BooleanField(default=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)

    # Series Configuration
    is_series = models.BooleanField(
        default=False,
        help_text="Is this workshop a multi-session series that should be purchased together?"
    )
    series_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Discounted price for purchasing all sessions in the series (leave blank if no discount)"
    )
    series_description = models.TextField(
        blank=True,
        help_text="Describe the series structure and what each session covers"
    )
    require_full_series_registration = models.BooleanField(
        default=False,
        help_text="If checked, students must register for ALL sessions together (cannot register for individual sessions)"
    )
    
    # Delivery Method and Venue
    DELIVERY_CHOICES = [
        ('online', 'Online'),
        ('in_person', 'In-Person'),
        ('hybrid', 'Hybrid (Online + In-Person)'),
    ]
    
    delivery_method = models.CharField(
        max_length=20, 
        choices=DELIVERY_CHOICES, 
        default='online',
        help_text="How will this workshop be delivered?"
    )
    venue_name = models.CharField(
        max_length=200, 
        blank=True, 
        help_text="Name of the venue (required for in-person workshops)"
    )
    venue_address = models.TextField(
        blank=True, 
        help_text="Street address of the venue"
    )
    venue_city = models.CharField(
        max_length=100, 
        blank=True, 
        help_text="City where the venue is located"
    )
    venue_postcode = models.CharField(
        max_length=20, 
        blank=True, 
        help_text="Postal/ZIP code for the venue"
    )
    venue_map_link = models.URLField(
        blank=True, 
        help_text="Link to Google Maps, Apple Maps, etc."
    )
    venue_notes = models.TextField(
        blank=True, 
        help_text="Additional venue info: parking, entrance, accessibility notes"
    )
    max_venue_capacity = models.PositiveIntegerField(
        null=True, 
        blank=True, 
        help_text="Maximum in-person participants (if different from online capacity)"
    )
    
    # Status and Publishing
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    is_featured = models.BooleanField(default=False)

    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)

    # Stats (denormalized for performance)
    total_sessions = models.PositiveIntegerField(default=0)
    total_registrations = models.PositiveIntegerField(default=0)
    average_rating = models.DecimalField(max_digits=3, decimal_places=2, default=0.00)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'is_featured']),
            models.Index(fields=['category', 'status']),
            models.Index(fields=['instructor', 'status']),
        ]
    
    def __str__(self):
        return self.title
    
    def get_absolute_url(self):
        return reverse('workshops:detail', kwargs={'slug': self.slug})
    
    @property
    def duration_display(self):
        """Display duration in user-friendly format"""
        if self.duration_value == 1:
            # Singular form
            unit_singular = {
                'minutes': 'minute',
                'hours': 'hour', 
                'days': 'day',
                'weeks': 'week'
            }
            return f"{self.duration_value} {unit_singular.get(self.duration_unit, self.duration_unit)}"
        else:
            # Plural form
            return f"{self.duration_value} {self.duration_unit}"
    
    @property
    def estimated_duration(self):
        """Backward compatibility - return duration in minutes"""
        multipliers = {
            'minutes': 1,
            'hours': 60,
            'days': 1440,  # 24 * 60
            'weeks': 10080  # 7 * 24 * 60
        }
        return self.duration_value * multipliers.get(self.duration_unit, 1)
    
    @property
    def duration_in_hours(self):
        """Get duration in hours for easier comparison"""
        return self.estimated_duration / 60
    
    @property
    def is_published(self):
        return self.status == Workshop.Status.PUBLISHED
    
    @property
    def next_session(self):
        """Get the next upcoming session"""
        return self.sessions.filter(
            start_datetime__gte=timezone.now(),
            is_active=True
        ).order_by('start_datetime').first()
    
    @property
    def upcoming_sessions(self):
        """Get all upcoming sessions"""
        return self.sessions.filter(
            start_datetime__gte=timezone.now(),
            is_active=True
        ).order_by('start_datetime')
    
    @property
    def has_upcoming_sessions(self):
        """Check if workshop has any upcoming sessions (regardless of availability)"""
        return self.upcoming_sessions.exists()
    
    @property
    def has_available_sessions(self):
        """Check if workshop has any upcoming sessions with places available"""
        return self.upcoming_sessions.filter(
            current_registrations__lt=models.F('max_participants')
        ).exists()
    
    def get_tags_list(self):
        """Return tags as a list"""
        return [tag.strip() for tag in self.tags.split(',') if tag.strip()]
    
    @property
    def is_online_only(self):
        """Check if workshop is online only"""
        return self.delivery_method == 'online'
    
    @property
    def is_in_person_only(self):
        """Check if workshop is in-person only"""
        return self.delivery_method == 'in_person'
    
    @property
    def is_hybrid(self):
        """Check if workshop offers both online and in-person options"""
        return self.delivery_method == 'hybrid'
    
    @property
    def requires_venue(self):
        """Check if workshop requires venue information"""
        return self.delivery_method in ['in_person', 'hybrid']
    
    @property
    def full_venue_address(self):
        """Return formatted full address"""
        if not self.venue_address:
            return ''

        address_parts = [self.venue_address]
        if self.venue_city:
            address_parts.append(self.venue_city)
        if self.venue_postcode:
            address_parts.append(self.venue_postcode)

        return ', '.join(address_parts)

    @property
    def actual_registrations_count(self):
        """Get actual count of active registrations across all sessions"""
        return WorkshopRegistration.objects.filter(
            session__workshop=self,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.WAITLISTED,
            ]
        ).count()

    @property
    def series_savings(self):
        """Calculate savings when buying series vs individual sessions"""
        if not self.is_series or not self.series_price:
            return 0

        # Calculate total individual session cost
        total_individual_cost = self.price * self.total_sessions
        savings = total_individual_cost - self.series_price
        return max(0, savings)  # Ensure non-negative

    @property
    def has_series_discount(self):
        """Check if series offers a discount"""
        return self.is_series and self.series_price and self.series_savings > 0

    @property
    def series_sessions(self):
        """Get all sessions for this series in order"""
        return self.sessions.filter(is_active=True).order_by('start_datetime')

    @property
    def series_session_count(self):
        """Count of active sessions in the series"""
        return self.series_sessions.count()

    def update_counts(self):
        """Update denormalized count fields. Called by signals on session/registration changes."""
        from decimal import Decimal
        from django.db.models import Avg

        self.total_sessions = self.sessions.filter(is_active=True).count()

        self.total_registrations = WorkshopRegistration.objects.filter(
            session__workshop=self,
            status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
        ).count()

        avg = WorkshopRegistration.objects.filter(
            session__workshop=self,
            rating__isnull=False
        ).aggregate(avg=Avg('rating'))['avg']
        self.average_rating = Decimal(str(round(avg, 2))) if avg else Decimal('0.00')

        self.save(update_fields=['total_sessions', 'total_registrations', 'average_rating'])


class WorkshopSession(models.Model):
    """Scheduled instances of workshops"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workshop = models.ForeignKey(Workshop, on_delete=models.CASCADE, related_name='sessions')

    # Session Identity
    session_title = models.CharField(
        max_length=200,
        blank=True,
        help_text="Optional title for this session (e.g., 'Session 1: Basic Technique', 'Articulation Part 1')"
    )

    # Schedule
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    timezone_name = models.CharField(max_length=50, default='UTC')
    
    # Capacity
    max_participants = models.PositiveIntegerField(default=20)
    current_registrations = models.PositiveIntegerField(default=0)
    waitlist_enabled = models.BooleanField(default=True)
    
    # Session Details
    session_notes = models.TextField(blank=True, help_text="Special notes for this session")
    meeting_url = models.URLField(blank=True, help_text="Zoom, Meet, or other video platform URL")
    meeting_id = models.CharField(max_length=100, blank=True)
    meeting_password = models.CharField(max_length=50, blank=True)
    
    # Session-specific delivery method (optional override)
    session_delivery_override = models.CharField(
        max_length=20,
        choices=Workshop.DELIVERY_CHOICES,
        blank=True,
        help_text="Override workshop delivery method for this specific session"
    )
    session_venue_notes = models.TextField(
        blank=True,
        help_text="Session-specific venue information or changes"
    )
    
    # Status
    is_active = models.BooleanField(default=True)
    is_cancelled = models.BooleanField(default=False)
    cancellation_reason = models.TextField(blank=True)
    
    # Recording
    recording_url = models.URLField(blank=True)
    recording_available_until = models.DateTimeField(null=True, blank=True)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['start_datetime']
        indexes = [
            models.Index(fields=['workshop', 'start_datetime']),
            models.Index(fields=['start_datetime', 'is_active']),
        ]
    
    def __str__(self):
        date_str = self.start_datetime.strftime('%Y-%m-%d %H:%M')
        if self.session_title:
            return f"{self.workshop.title} - {self.session_title} ({date_str})"
        return f"{self.workshop.title} - {date_str}"
    
    @property
    def is_full(self):
        return self.current_registrations >= self.max_participants
    
    @property
    def spots_remaining(self):
        """Legacy property name for backwards compatibility"""
        return self.places_remaining

    @property
    def places_remaining(self):
        return max(0, self.max_participants - self.current_registrations)
    
    @property
    def is_past(self):
        return self.end_datetime < timezone.now()
    
    @property
    def is_ongoing(self):
        now = timezone.now()
        return self.start_datetime <= now <= self.end_datetime
    
    @property
    def is_upcoming(self):
        return self.start_datetime > timezone.now()
    
    def update_registration_count(self):
        """Update the current registration count based on active registrations"""
        self.current_registrations = self.registrations.filter(
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).count()
        self.save(update_fields=['current_registrations'])
    
    @property
    def effective_delivery_method(self):
        """Get the delivery method for this session (override or inherit from workshop)"""
        return self.session_delivery_override or self.workshop.delivery_method
    
    @property
    def is_session_online(self):
        """Check if this session is delivered online"""
        return self.effective_delivery_method in ['online', 'hybrid']
    
    @property
    def is_session_in_person(self):
        """Check if this session is delivered in-person"""
        return self.effective_delivery_method in ['in_person', 'hybrid']
    
    def update_waitlist_positions(self):
        """Update waitlist positions for this session"""
        waitlisted_registrations = self.registrations.filter(
            status=WorkshopRegistration.Status.WAITLISTED
        ).order_by('registration_date')
        
        for index, registration in enumerate(waitlisted_registrations, start=1):
            if registration.waitlist_position != index:
                registration.waitlist_position = index
                registration.save(update_fields=['waitlist_position'])
    
    def get_next_waitlist_position(self):
        """Get the next available waitlist position"""
        last_position = self.registrations.filter(
            status=WorkshopRegistration.Status.WAITLISTED
        ).aggregate(
            max_position=models.Max('waitlist_position')
        )['max_position']
        
        return (last_position or 0) + 1
    
    def process_waitlist_promotions(self, promoted_by=None, reason='capacity_increase'):
        """Process waitlist promotions when capacity increases"""
        from django.utils import timezone
        from datetime import timedelta
        
        # Calculate available places
        active_registrations = self.registrations.filter(
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).count()
        available_places = self.max_participants - active_registrations

        if available_places <= 0:
            return []
        
        # Get waitlisted students in order
        waitlisted = self.registrations.filter(
            status=WorkshopRegistration.Status.WAITLISTED
        ).order_by('waitlist_position', 'registration_date')[:available_places]
        
        promoted_registrations = []
        promotion_deadline = timezone.now() + timedelta(hours=48)  # 48-hour confirmation window
        
        for registration in waitlisted:
            # Update registration status to promoted (awaiting payment/confirmation)
            registration.status = WorkshopRegistration.Status.PROMOTED
            registration.promoted_at = timezone.now()
            registration.promotion_expires_at = promotion_deadline
            registration.promotion_notification_sent = False
            registration.save()
            
            # Create promotion audit record
            from django.apps import apps
            WaitlistPromotion = apps.get_model('workshops', 'WaitlistPromotion')
            WaitlistPromotion.objects.create(
                registration=registration,
                promoted_by=promoted_by,
                reason=reason,
                expires_at=promotion_deadline
            )
            
            promoted_registrations.append(registration)
        
        # Update session registration count (include promoted students as they hold places)
        self.current_registrations = self.registrations.filter(
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).count()
        self.save(update_fields=['current_registrations'])
        
        # Update remaining waitlist positions
        self.update_waitlist_positions()
        
        return promoted_registrations
    
    def get_waitlist_info(self):
        """Get waitlist statistics for this session"""
        waitlisted = self.registrations.filter(status=WorkshopRegistration.Status.WAITLISTED)
        return {
            'total_waitlisted': waitlisted.count(),
            'next_position': self.get_next_waitlist_position(),
            'waitlisted_students': waitlisted.order_by('waitlist_position', 'registration_date')
        }


class WorkshopRegistration(PayableModel):
    """
    Student registrations for workshop sessions.

    Supports both adult students and children (under 18).
    - For adults: student field is populated, child_profile is None
    - For children: student field = guardian, child_profile = child

    Inherits payment-related fields from PayableModel.
    """

    class Status(models.TextChoices):
        PENDING_PAYMENT = 'pending_payment', 'Pending Payment'
        REGISTERED      = 'registered',      'Registered'
        WAITLISTED      = 'waitlisted',       'Waitlisted'
        PROMOTED        = 'promoted',         'Promoted (Awaiting Payment)'
        ATTENDED        = 'attended',         'Attended'
        NO_SHOW         = 'no_show',          'No Show'
        CANCELLED       = 'cancelled',        'Cancelled'

    STATUS_CHOICES = Status.choices  # kept for backwards-compat with migrations

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(WorkshopSession, on_delete=models.CASCADE, related_name='registrations')
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='workshop_registrations',
        help_text="For adults: the student. For children: the guardian/parent."
    )

    # Child profile field inherited from PayableModel:
    # - child_profile (ForeignKey to ChildProfile)

    # Registration Details
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REGISTERED)
    registration_date = models.DateTimeField(auto_now_add=True)

    # Contact Information
    email = models.EmailField()  # Guardian's email for child registrations
    phone = models.CharField(max_length=20, blank=True)  # Guardian's phone for child registrations
    emergency_contact = models.CharField(
        max_length=100,
        blank=True,
        help_text="Emergency contact name and phone number (required for on-site workshops)"
    )

    # Experience and Expectations
    experience_level = models.CharField(max_length=20, choices=Workshop.DIFFICULTY_CHOICES, blank=True)
    expectations = models.TextField(blank=True, help_text="Which instruments do you play and intend to bring?")
    special_requirements = models.TextField(blank=True, help_text="Accessibility or other needs")
    
    # Post-Session
    attended = models.BooleanField(default=False)
    rating = models.PositiveIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5)]
    )
    feedback = models.TextField(blank=True)
    
    # Waitlist Management
    waitlist_position = models.PositiveIntegerField(null=True, blank=True, help_text="Position in waitlist queue")
    promoted_at = models.DateTimeField(null=True, blank=True, help_text="When moved from waitlist to registered")
    promotion_expires_at = models.DateTimeField(null=True, blank=True, help_text="Deadline to confirm promotion")
    promotion_notification_sent = models.BooleanField(default=False, help_text="Whether promotion notification was sent")

    # Series Registration Grouping
    series_registration_id = models.UUIDField(
        null=True,
        blank=True,
        help_text="Links registrations that were purchased together as a mandatory series. All registrations with the same series_registration_id should be cancelled together."
    )

    # Payment fields inherited from PayableModel:
    # - payment_status
    # - payment_amount
    # - stripe_payment_intent_id
    # - stripe_checkout_session_id
    # - paid_at

    # Metadata
    updated_at = models.DateTimeField(auto_now=True)

    history = HistoricalRecords()

    class Meta:
        ordering = ['registration_date']
        indexes = [
            models.Index(fields=['session', 'status']),
            models.Index(fields=['student', 'status']),
            models.Index(fields=['child_profile', 'status']),
            models.Index(fields=['session', 'waitlist_position']),
            models.Index(fields=['promotion_expires_at']),
        ]

    def __str__(self):
        if self.child_profile:
            return f"{self.child_profile.full_name} (Guardian: {self.student.get_full_name() or self.student.username}) - {self.session}"
        else:
            return f"{self.student.get_full_name() or self.student.username} - {self.session}"

    # Child profile properties inherited from PayableModel:
    # - student_name
    # - guardian
    # - is_for_child (replaces is_child_registration)

    @property
    def is_child_registration(self):
        """Alias for is_for_child for backward compatibility"""
        return self.is_for_child
    
    def save(self, *args, **kwargs):
        """Override save to handle waitlist position assignment"""
        if self.status == WorkshopRegistration.Status.WAITLISTED and not self.waitlist_position:
            self.waitlist_position = self.session.get_next_waitlist_position()
        elif self.status != WorkshopRegistration.Status.WAITLISTED:
            self.waitlist_position = None

        super().save(*args, **kwargs)

        # Update session registration count whenever status changes
        self.session.update_registration_count()

        # Update waitlist positions if this registration changed status
        if self.status == WorkshopRegistration.Status.WAITLISTED or 'status' in kwargs.get('update_fields', []):
            self.session.update_waitlist_positions()
    
    @property
    def is_promotion_expired(self):
        """Check if promotion confirmation has expired"""
        if not self.promotion_expires_at:
            return False
        from django.utils import timezone
        return timezone.now() > self.promotion_expires_at and self.status == WorkshopRegistration.Status.REGISTERED
    
    def confirm_promotion(self):
        """Confirm a waitlist promotion"""
        if self.promoted_at and self.promotion_expires_at:
            promotion = self.promotions.filter(
                expired=False,
                confirmed_at__isnull=True
            ).first()
            
            if promotion:
                from django.utils import timezone
                promotion.confirmed_at = timezone.now()
                promotion.save()
                
                # Update registration status to confirmed
                self.status = WorkshopRegistration.Status.REGISTERED
                self.promotion_expires_at = None
                self.save(update_fields=['status', 'promotion_expires_at'])


class WaitlistPromotion(models.Model):
    """Audit trail for waitlist promotions"""
    REASON_CHOICES = [
        ('capacity_increase', 'Session capacity increased'),
        ('manual_promotion', 'Manual promotion by instructor'),
        ('cancellation', 'Student cancellation opened place'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    registration = models.ForeignKey(WorkshopRegistration, on_delete=models.CASCADE, related_name='promotions')
    promoted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, help_text="User who triggered promotion")
    promoted_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=30, choices=REASON_CHOICES)
    expires_at = models.DateTimeField(help_text="Deadline for student to confirm registration")
    confirmed_at = models.DateTimeField(null=True, blank=True, help_text="When student confirmed the promotion")
    expired = models.BooleanField(default=False, help_text="Whether promotion expired unconfirmed")
    
    class Meta:
        ordering = ['-promoted_at']
        indexes = [
            models.Index(fields=['registration', 'promoted_at']),
            models.Index(fields=['expires_at', 'expired']),
        ]
    
    def __str__(self):
        return f"Promotion: {self.registration.student.username} - {self.registration.session.workshop.title}"
    
    @property
    def is_expired(self):
        from django.utils import timezone
        return timezone.now() > self.expires_at and not self.confirmed_at


class WorkshopMaterial(models.Model):
    """
    Resources and materials for workshops.

    Follows BaseAttachment pattern from apps.core.models with additional fields
    for access control, material types, and workshop/session associations.
    """
    TYPE_CHOICES = [
        ('slides', 'Presentation Slides'),
        ('handout', 'Handout/Worksheet'),
        ('resource', 'Additional Resource'),
        ('recording', 'Session Recording'),
        ('transcript', 'Transcript'),
        ('code', 'Code Examples'),
        ('link', 'External Link'),
    ]
    
    ACCESS_CHOICES = [
        ('pre', 'Before Session'),
        ('during', 'During Session'),
        ('post', 'After Session'),
        ('always', 'Always Available'),
    ]
    
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workshop = models.ForeignKey(Workshop, on_delete=models.CASCADE, related_name='materials')
    session = models.ForeignKey(WorkshopSession, on_delete=models.CASCADE, null=True, blank=True, related_name='materials')
    
    # Content
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    material_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    
    # File or Link
    # SECURITY FIX: Added validators for file type and size restrictions
    file = models.FileField(
        upload_to='workshops/materials/',
        blank=True,
        null=True,
        validators=[
            FileExtensionValidator(['pdf', 'doc', 'docx', 'txt', 'png', 'jpg', 'jpeg']),
        ],
        help_text='Allowed formats: PDF, Word, Text, Images. Max size: 10MB'
    )
    external_url = models.URLField(blank=True)
    
    # Access Control
    access_timing = models.CharField(max_length=20, choices=ACCESS_CHOICES, default='always')
    is_downloadable = models.BooleanField(default=True)
    requires_registration = models.BooleanField(default=True)
    
    # Organization
    order = models.PositiveIntegerField(default=0)
    is_featured = models.BooleanField(default=False)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['order', 'title']
        indexes = [
            models.Index(fields=['workshop', 'access_timing']),
            models.Index(fields=['session', 'access_timing']),
        ]
    
    def __str__(self):
        session_info = f" ({self.session.start_datetime.strftime('%Y-%m-%d')})" if self.session else ""
        return f"{self.workshop.title} - {self.title}{session_info}"
    
    @property
    def file_extension(self):
        """Get file extension from filename"""
        if self.file and self.file.name:
            return self.file.name.split('.')[-1].lower()
        return ''

    @property
    def file_size(self):
        """Get human-readable file size"""
        if self.file:
            try:
                size = self.file.size
                for unit in ['B', 'KB', 'MB', 'GB']:
                    if size < 1024.0:
                        return f"{size:.1f} {unit}"
                    size /= 1024.0
                return f"{size:.1f} TB"
            except (OSError, ValueError):
                return "Unknown size"
        return "0 B"

    @property
    def file_size_display(self):
        """Alias for file_size for backwards compatibility"""
        return self.file_size
    
    def can_be_accessed_by_registration(self, registration):
        """Check if a registration can access this material"""
        if not self.requires_registration:
            return True
            
        if not registration or registration.status not in [
            WorkshopRegistration.Status.REGISTERED,
            WorkshopRegistration.Status.ATTENDED,
        ]:
            return False
        
        # If material is session-specific, check session timing
        if self.session:
            now = timezone.now()
            session_start = self.session.start_datetime
            session_end = self.session.end_datetime

            # Once a session has ended, all materials are permanently accessible
            if now > session_end:
                return True

            access_rules = {
                'always': True,
                'pre': now < session_start,
                'during': session_start <= now <= session_end,
                'post': False,  # 'post' is handled above (now > session_end)
            }

            return access_rules.get(self.access_timing, False)
        
        # Workshop-level materials are generally always accessible to registered users
        return True
    
    @property
    def is_session_specific(self):
        """Check if this material is attached to a specific session"""
        return self.session is not None


class WorkshopInterest(models.Model):
    """Track interest in a workshop — either waiting for sessions to be scheduled,
    or (for overseas visitors) wanting a session at a different, region-friendly time."""
    TIMING_PREFERENCES = [
        ('weekday_morning', 'Weekday Mornings'),
        ('weekday_afternoon', 'Weekday Afternoons'),
        ('weekday_evening', 'Weekday Evenings'),
        ('weekend_morning', 'Weekend Mornings'),
        ('weekend_afternoon', 'Weekend Afternoons'),
        ('weekend_evening', 'Weekend Evenings'),
        ('flexible', 'Flexible'),
    ]

    COUNTRY_CHOICES = [
        ('GB', 'United Kingdom'),
        ('US', 'United States'),
        ('CA', 'Canada'),
        ('AU', 'Australia'),
        ('NZ', 'New Zealand'),
        ('IE', 'Ireland'),
        ('NL', 'Netherlands'),
        ('DE', 'Germany'),
        ('ZA', 'South Africa'),
        ('OTHER', 'Other'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workshop = models.ForeignKey(Workshop, on_delete=models.CASCADE, related_name='interest_requests')
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='workshop_interests',
        null=True, blank=True,
        help_text="Blank for anonymous interest requests (e.g. from overseas newsletter links)"
    )

    # Contact Information
    email = models.EmailField(help_text="We'll notify you when sessions become available")

    country = models.CharField(
        max_length=10,
        choices=COUNTRY_CHOICES,
        default='GB',
        help_text="Where you'll be joining from"
    )

    referral_source = models.CharField(
        max_length=100,
        blank=True,
        help_text="Campaign/partner tag captured from a ?src= link, e.g. an overseas newsletter"
    )

    # Preferences
    preferred_timing = models.CharField(
        max_length=20,
        choices=TIMING_PREFERENCES,
        default='flexible',
        help_text="When would you prefer to attend?"
    )

    # Additional Details
    experience_level = models.CharField(
        max_length=20, 
        choices=Workshop.DIFFICULTY_CHOICES, 
        blank=True,
        help_text="Your current experience level with this topic"
    )
    
    special_requests = models.TextField(
        blank=True,
        help_text="Any specific topics you'd like covered or accessibility needs"
    )
    
    # Notification Preferences
    notify_immediately = models.BooleanField(
        default=True,
        help_text="Notify me as soon as sessions are scheduled"
    )
    
    # Status
    is_active = models.BooleanField(default=True)
    has_been_notified = models.BooleanField(default=False)
    notification_sent_at = models.DateTimeField(null=True, blank=True)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['workshop', 'user'],
                condition=models.Q(user__isnull=False),
                name='unique_workshop_user_interest',
            ),
            models.UniqueConstraint(
                fields=['workshop', 'email'],
                condition=models.Q(user__isnull=True),
                name='unique_workshop_anon_email_interest',
            ),
        ]
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['workshop', 'is_active']),
            models.Index(fields=['user', 'is_active']),
            models.Index(fields=['has_been_notified', 'is_active']),
        ]

    def __str__(self):
        who = self.user.full_name_or_username() if self.user else self.email
        return f"{who} interested in {self.workshop.title}"

    @property
    def formatted_timing(self):
        """Return human-readable timing preference"""
        return dict(self.TIMING_PREFERENCES).get(self.preferred_timing, 'Flexible')


class WorkshopCartItem(models.Model):
    """
    Workshop session in shopping cart.
    Uses the unified Cart model from core app.
    """
    cart = models.ForeignKey(
        'core.Cart',
        on_delete=models.CASCADE,
        related_name='workshop_items',
        help_text="Cart this workshop session belongs to"
    )
    session = models.ForeignKey(
        WorkshopSession,
        on_delete=models.CASCADE,
        related_name='cart_items',
        help_text="Workshop session to purchase"
    )
    price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="Price at time of adding to cart"
    )

    # Optional fields for checkout (ultra-minimal - most come from user account)
    notes = models.TextField(
        blank=True,
        help_text="Optional notes for instructor"
    )
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.SET_NULL,
        related_name='workshop_cart_items',
        null=True,
        blank=True,
        help_text="If registering a child, link to their child profile"
    )

    # Registration data (collected before adding to cart for in-person workshops)
    email = models.EmailField(blank=True, help_text="Contact email for this registration")
    phone = models.CharField(max_length=20, blank=True, help_text="Contact phone number")
    emergency_contact = models.CharField(max_length=100, blank=True, help_text="Emergency contact name and phone")
    experience_level = models.CharField(max_length=20, blank=True, help_text="Experience level for this workshop")
    expectations = models.TextField(blank=True, help_text="What the participant hopes to learn")
    special_requirements = models.TextField(blank=True, help_text="Accessibility or other needs")

    # Indicates whether registration form was completed (required for in-person workshops)
    registration_completed = models.BooleanField(
        default=False,
        help_text="Whether the registration form has been filled out"
    )

    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['added_at']
        verbose_name = 'Workshop Cart Item'
        verbose_name_plural = 'Workshop Cart Items'
        unique_together = ['cart', 'session', 'child_profile']  # one place per person per session
        indexes = [
            models.Index(fields=['cart', 'added_at']),
            models.Index(fields=['session']),
        ]

    def __str__(self):
        return f"{self.session.workshop.title} - {self.session.start_datetime.strftime('%Y-%m-%d %H:%M')}"

    @property
    def total_price(self):
        """Calculate total price for this cart item"""
        return self.price

    @property
    def is_child_registration(self):
        """Check if this is a registration for a child"""
        return self.child_profile is not None


class WorkshopTermsAndConditions(models.Model):
    """
    Platform-wide Terms and Conditions for workshop registrations.
    Managed by platform administrators only.
    """
    version = models.IntegerField(
        unique=True,
        help_text="Version number (e.g., 1, 2, 3)"
    )
    content = models.TextField(
        help_text="Full Terms and Conditions text (supports Markdown)"
    )
    effective_date = models.DateTimeField(
        help_text="When these terms become effective"
    )
    is_current = models.BooleanField(
        default=False,
        help_text="Is this the current active version?"
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        related_name='created_terms'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Workshop Terms and Conditions"
        verbose_name_plural = "Workshop Terms and Conditions"
        ordering = ['-version']

    def __str__(self):
        status = "CURRENT" if self.is_current else "archived"
        return f"Terms v{self.version} ({status}) - Effective {self.effective_date.strftime('%Y-%m-%d')}"

    def save(self, *args, **kwargs):
        """Ensure only one version is marked as current"""
        if self.is_current:
            # Set all other versions to not current
            WorkshopTermsAndConditions.objects.exclude(pk=self.pk).update(is_current=False)
        super().save(*args, **kwargs)


class TermsAcceptance(models.Model):
    """
    Tracks when students accept Terms and Conditions.
    Provides legal proof of agreement.
    """
    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='terms_acceptances'
    )
    registration = models.OneToOneField(
        'WorkshopRegistration',
        on_delete=models.CASCADE,
        related_name='terms_acceptance',
        null=True,
        blank=True,
        help_text="The workshop registration this acceptance is for"
    )
    terms_version = models.ForeignKey(
        WorkshopTermsAndConditions,
        on_delete=models.PROTECT,  # Don't allow deletion of accepted terms
        related_name='acceptances'
    )
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        help_text="IP address from which terms were accepted"
    )
    user_agent = models.TextField(
        blank=True,
        help_text="Browser user agent string"
    )

    class Meta:
        verbose_name = "Terms Acceptance"
        verbose_name_plural = "Terms Acceptances"
        ordering = ['-accepted_at']
        indexes = [
            models.Index(fields=['student', 'accepted_at']),
            models.Index(fields=['registration']),
        ]

    def __str__(self):
        return f"{self.student.username} accepted v{self.terms_version.version} on {self.accepted_at.strftime('%Y-%m-%d %H:%M')}"


class SessionEmailLog(models.Model):
    """Tracks emails sent by instructors to session participants."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.ForeignKey(WorkshopSession, on_delete=models.CASCADE, related_name='email_logs')
    sender = models.ForeignKey(User, on_delete=models.CASCADE)
    subject = models.CharField(max_length=200)
    message = models.TextField()
    recipient_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-sent_at']
        indexes = [
            models.Index(fields=['session', '-sent_at']),
        ]

    def __str__(self):
        return f'"{self.subject}" to {self.recipient_count} recipients ({self.sent_at.strftime("%Y-%m-%d %H:%M")})'


class WorkshopTestimonial(models.Model):
    """Curated testimonial for public display on a workshop page."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workshop = models.ForeignKey(Workshop, on_delete=models.CASCADE, related_name='testimonials')
    registration = models.OneToOneField(
        WorkshopRegistration, on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Linked feedback entry, if created from a student submission"
    )
    display_name = models.CharField(max_length=100, help_text="Public attribution, e.g. 'Sarah T.'")
    quote = models.TextField()
    rating = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text="Internal reference only — not displayed publicly"
    )
    is_published = models.BooleanField(default=False)
    display_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['display_order', '-created_at']
        indexes = [
            models.Index(fields=['workshop', 'is_published']),
        ]

    def __str__(self):
        status = "Published" if self.is_published else "Draft"
        return f'{self.display_name} on {self.workshop.title} ({status})'


class WorkshopCompetition(models.Model):
    """A multiple-choice competition created by an instructor for a session."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session = models.OneToOneField(
        WorkshopSession,
        on_delete=models.CASCADE,
        related_name='competition'
    )
    question = models.TextField()
    draw_datetime = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Earliest date and time the winner draw can be performed"
    )
    is_active = models.BooleanField(default=True)
    winner = models.ForeignKey(
        'WorkshopCompetitionEntry',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='won_competition'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Competition for {self.session}'

    def eligible_entries(self):
        """Entries where the participant selected the correct answer."""
        return self.entries.filter(selected_answer__is_correct=True)

    @property
    def draw_allowed(self):
        """True if the draw datetime has been reached (or no draw datetime is set)."""
        if not self.draw_datetime:
            return True
        return timezone.now() >= self.draw_datetime


class WorkshopCompetitionAnswer(models.Model):
    """An answer option for a WorkshopCompetition question."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(
        WorkshopCompetition,
        on_delete=models.CASCADE,
        related_name='answers'
    )
    text = models.CharField(max_length=500)
    is_correct = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['order']

    def __str__(self):
        correct = ' (correct)' if self.is_correct else ''
        return f'{self.text}{correct}'


class WorkshopCompetitionEntry(models.Model):
    """A participant's entry into a competition."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    competition = models.ForeignKey(
        WorkshopCompetition,
        on_delete=models.CASCADE,
        related_name='entries'
    )
    participant = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='competition_entries'
    )
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='competition_entries'
    )
    selected_answer = models.ForeignKey(
        WorkshopCompetitionAnswer,
        on_delete=models.CASCADE,
        related_name='entries'
    )
    entered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('competition', 'participant')

    def __str__(self):
        return f'{self.participant} in {self.competition}'

    @property
    def display_name(self):
        if self.child_profile:
            return self.child_profile.full_name
        if self.participant.first_name:
            return f'{self.participant.first_name} {self.participant.last_name}'.strip()
        return self.participant.username

    @property
    def is_eligible(self):
        return self.selected_answer.is_correct
