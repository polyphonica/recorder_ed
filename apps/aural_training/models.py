from django.db import models
from django.contrib.auth import get_user_model
from django.core.validators import MinValueValidator, MaxValueValidator
import uuid

from .melody_levels import skill_choices as melody_skill_choices
from .rhythm_levels import skill_choices as rhythm_skill_choices

User = get_user_model()


class StudentIntervalProgress(models.Model):
    """
    Tracks progress for each interval for a student.
    """
    INTERVAL_CHOICES = [
        ('m2', 'Minor 2nd'),
        ('M2', 'Major 2nd'),
        ('m3', 'Minor 3rd'),
        ('M3', 'Major 3rd'),
        ('P4', 'Perfect 4th'),
        ('P5', 'Perfect 5th'),
        ('m6', 'Minor 6th'),
        ('M6', 'Major 6th'),
        ('m7', 'Minor 7th'),
        ('M7', 'Major 7th'),
        ('P8', 'Octave'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='interval_progress',
        help_text="Student tracking progress"
    )
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='interval_progress',
        help_text="If progress is for a child"
    )

    interval = models.CharField(
        max_length=3,
        choices=INTERVAL_CHOICES,
        help_text="The interval being tracked"
    )

    attempts = models.PositiveIntegerField(default=0)
    correct = models.PositiveIntegerField(default=0)
    unlocked = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def accuracy(self):
        """Calculate accuracy percentage"""
        if self.attempts == 0:
            return 0
        return round((self.correct / self.attempts) * 100)

    @property
    def is_mastered(self):
        """Check if interval is mastered (80%+ with 5+ attempts)"""
        return self.accuracy >= 80 and self.attempts >= 5

    class Meta:
        verbose_name = 'Student Interval Progress'
        verbose_name_plural = 'Student Interval Progress'
        unique_together = ['student', 'child_profile', 'interval']
        indexes = [
            models.Index(fields=['student', 'interval']),
            models.Index(fields=['child_profile', 'interval']),
        ]

    def __str__(self):
        student_name = self.child_profile.full_name if self.child_profile else self.student.get_full_name()
        return f"{student_name} - {self.get_interval_display()} ({self.accuracy}%)"


class AuralTrainingSession(models.Model):
    """
    Records individual training sessions.
    Allows teachers to see when students practiced and their performance.
    """
    MODE_CHOICES = [
        ('training', 'Training Mode'),
        ('drill', 'Drill Mode'),
        ('explore', 'Explore Mode'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    student = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='aural_training_sessions',
        help_text="Student who completed the session"
    )
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='aural_training_sessions',
        help_text="If session is for a child"
    )

    mode = models.CharField(
        max_length=10,
        choices=MODE_CHOICES,
        default='training'
    )

    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    questions_attempted = models.PositiveIntegerField(default=0)
    questions_correct = models.PositiveIntegerField(default=0)
    highest_streak = models.PositiveIntegerField(default=0)
    current_level = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(9)]
    )

    @property
    def duration_minutes(self):
        """Calculate session duration in minutes"""
        if not self.ended_at:
            return None
        delta = self.ended_at - self.started_at
        return round(delta.total_seconds() / 60)

    @property
    def accuracy(self):
        """Calculate session accuracy percentage"""
        if self.questions_attempted == 0:
            return 0
        return round((self.questions_correct / self.questions_attempted) * 100)

    class Meta:
        verbose_name = 'Aural Training Session'
        verbose_name_plural = 'Aural Training Sessions'
        ordering = ['-started_at']
        indexes = [
            models.Index(fields=['student', '-started_at']),
            models.Index(fields=['child_profile', '-started_at']),
        ]

    def __str__(self):
        student_name = self.child_profile.full_name if self.child_profile else self.student.get_full_name()
        return f"{student_name} - {self.get_mode_display()} - {self.started_at.strftime('%Y-%m-%d %H:%M')}"


class AuralTestSet(models.Model):
    """
    A named collection of aural tests grouped by grade/syllabus (e.g. "Grade 1 ABRSM").
    Created by a teacher; optionally shared across the whole platform.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='aural_test_sets'
    )
    is_shared = models.BooleanField(
        default=False,
        help_text="If true, all students on the platform can access this set; otherwise only this teacher's students."
    )
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'Aural Test Set'
        verbose_name_plural = 'Aural Test Sets'

    def __str__(self):
        return self.name


GRADE_CHOICES = [(i, f'Grade {i}') for i in range(1, 9)]


class GlossaryTerm(models.Model):
    """
    A musical term and its definition, optionally tied to an exam grade.
    Teacher-created; students can hide definitions to self-test.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    term = models.CharField(max_length=100)
    definition = models.TextField()
    grade = models.PositiveSmallIntegerField(
        choices=GRADE_CHOICES,
        null=True,
        blank=True,
        help_text="Leave blank if not grade-specific."
    )
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='glossary_terms'
    )
    is_shared = models.BooleanField(
        default=False,
        help_text="If true, all students on the platform can see this term."
    )
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first within a grade.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['grade', 'order', 'term']
        verbose_name = 'Glossary Term'
        verbose_name_plural = 'Glossary Terms'

    def __str__(self):
        grade_str = f' (Grade {self.grade})' if self.grade else ''
        return f'{self.term}{grade_str}'


class AuralTest(models.Model):
    """
    A single exam-preparation exercise within a test set.
    The teacher uploads an audio file; the student listens and responds aloud.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    test_set = models.ForeignKey(AuralTestSet, on_delete=models.CASCADE, related_name='tests')
    title = models.CharField(max_length=200)
    instructions = models.TextField(help_text="What the student should do after listening.")
    audio_file = models.FileField(upload_to='aural_tests/')
    audio_file_2 = models.FileField(upload_to='aural_tests/', null=True, blank=True)
    audio_file_3 = models.FileField(upload_to='aural_tests/', null=True, blank=True)
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['order', 'title']
        verbose_name = 'Aural Test'
        verbose_name_plural = 'Aural Tests'

    def __str__(self):
        return f"{self.test_set.name} — {self.title}"


# ---------------------------------------------------------------------------
# Scale singing
# ---------------------------------------------------------------------------

VOICE_TYPE_CHOICES = [
    ('child', 'Child / unchanged voice'),
    ('higher', 'Higher voice'),
    ('lower', 'Lower voice'),
    ('changing', 'Changing voice'),
]

# Suggested doh (MIDI note number) for each voice type. Students can move it
# up or down a semitone at a time to find a comfortable key.
DEFAULT_TONIC_MIDI = {
    'child': 60,     # C4
    'higher': 62,    # D4
    'lower': 45,     # A2
    'changing': 43,  # G2
}

PLAYBACK_SPEED_CHOICES = [
    ('slow', 'Slow'),
    ('steady', 'Steady'),
    ('quick', 'Quick'),
]

# Lowest and highest doh a student can choose (G2 to G4).
MIN_TONIC_MIDI = 43
MAX_TONIC_MIDI = 67


class VoiceSettings(models.Model):
    """
    The key a student sings in: their voice type and the pitch of doh.
    One row per student, or per child profile for guardians' children.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='aural_voice_settings')
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='aural_voice_settings',
    )
    voice_type = models.CharField(max_length=10, choices=VOICE_TYPE_CHOICES, default='child')
    tonic_midi = models.PositiveSmallIntegerField(
        default=60,
        validators=[MinValueValidator(MIN_TONIC_MIDI), MaxValueValidator(MAX_TONIC_MIDI)],
        help_text="MIDI note number of doh (60 = middle C)",
    )
    five_note_mode = models.BooleanField(
        default=False,
        help_text="Sing only doh to soh (for narrow or changing voices)",
    )
    playback_speed = models.CharField(
        max_length=10, choices=PLAYBACK_SPEED_CHOICES, default='steady',
        help_text="How fast the app plays the scale",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Voice Settings'
        verbose_name_plural = 'Voice Settings'
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'child_profile'], name='unique_voice_settings_per_learner',
            ),
            models.UniqueConstraint(
                fields=['student'], condition=models.Q(child_profile__isnull=True),
                name='unique_voice_settings_per_student_self',
            ),
        ]

    def __str__(self):
        name = self.child_profile.full_name if self.child_profile else self.student.get_full_name()
        return f"{name} - {self.get_voice_type_display()} (doh {self.tonic_midi})"


# ---------------------------------------------------------------------------
# Interval training settings
# ---------------------------------------------------------------------------

CLEF_CHOICES = [
    ('treble', 'Treble clef'),
    ('bass', 'Bass clef'),
    ('mixed', 'Mixed (treble and bass)'),
]

START_NOTE_CHOICES = [
    ('natural', 'Natural notes only'),
    ('any', 'Any note'),
]


class IntervalSettings(models.Model):
    """
    How a learner wants intervals: which clef, which starting notes, and which
    directions. Not tied to their singing voice. One row per student, or per
    child profile for guardians' children.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='aural_interval_settings')
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='aural_interval_settings',
    )
    clef = models.CharField(max_length=10, choices=CLEF_CHOICES, default='treble')
    start_notes = models.CharField(max_length=10, choices=START_NOTE_CHOICES, default='natural')
    play_up = models.BooleanField(default=True, help_text="Play intervals going up")
    play_down = models.BooleanField(default=True, help_text="Play intervals going down")
    play_together = models.BooleanField(default=False, help_text="Play both notes at once")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Interval Settings'
        verbose_name_plural = 'Interval Settings'
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'child_profile'], name='unique_interval_settings_per_learner',
            ),
            models.UniqueConstraint(
                fields=['student'], condition=models.Q(child_profile__isnull=True),
                name='unique_interval_settings_per_student_self',
            ),
        ]

    def __str__(self):
        name = self.child_profile.full_name if self.child_profile else self.student.get_full_name()
        return f"{name} - {self.get_clef_display()}, {self.get_start_notes_display()}"

    def directions(self):
        """The directions to play, e.g. ['ascending', 'harmonic']."""
        chosen = [name for name, on in (
            ('ascending', self.play_up), ('descending', self.play_down), ('harmonic', self.play_together),
        ) if on]
        return chosen or ['ascending']


SKILL_CHOICES = [
    ('scale.listen', 'Scale: listen and sing along'),
    ('scale.up', 'Scale: sing going up'),
    ('scale.down', 'Scale: sing going down'),
    ('scale.doh_up', 'Scale: doh and back, going up'),
    ('scale.doh_down', 'Scale: doh and back, going down'),
    ('scale.top_doh', 'Scale: from top doh'),
    ('scale.jump', 'Scale: jump to a note'),
    ('cadence.level1', 'Cadences: level 1 (perfect, imperfect)'),
    ('cadence.level2', 'Cadences: level 2 (adds plagal)'),
    ('cadence.level3', 'Cadences: level 3 (adds interrupted)'),
    ('cadence.level4', 'Cadences: level 4 (end of a phrase)'),
    # Minor keys: Stage 2 (moved there 9 Dec 2026; the skill names stay).
    ('cadence.level5', 'Cadences: stage 2, level 1 (minor: perfect, imperfect)'),
    ('cadence.level6', 'Cadences: stage 2, level 2 (minor: adds plagal)'),
    ('cadence.level7', 'Cadences: stage 2, level 3 (minor: adds interrupted)'),
    ('cadence.level8', 'Cadences: stage 2, level 4 (minor: end of a phrase)'),
    ('interval.level1', 'Intervals: level 1 (perfect 5th, octave)'),
    ('interval.level2', 'Intervals: level 2 (adds perfect 4th)'),
    ('interval.level3', 'Intervals: level 3 (adds major 3rd)'),
    ('interval.level4', 'Intervals: level 4 (adds minor 3rd)'),
    ('interval.level5', 'Intervals: level 5 (adds major 6th)'),
    ('interval.level6', 'Intervals: level 6 (adds major 2nd)'),
    ('interval.level7', 'Intervals: level 7 (adds minor 6th)'),
    ('interval.level8', 'Intervals: level 8 (adds minor 2nd)'),
    ('interval.level9', 'Intervals: level 9 (adds major 7th)'),
    ('interval.level10', 'Intervals: level 10 (adds minor 7th)'),
    ('chord.level1', 'Chords: level 1 (I, IV, V)'),
    ('chord.level2', 'Chords: level 2 (adds VI)'),
    ('chord.level3', 'Chords: level 3 (adds II)'),
    ('chord.level4', 'Chords: level 4 (adds V7)'),
    # Stage 2: inversions in a major key, with figured bass.
    ('chord.s2.level1', 'Chords: stage 2, level 1 (Ia, Ib)'),
    ('chord.s2.level2', 'Chords: stage 2, level 2 (adds Va, Vb)'),
    ('chord.s2.level3', 'Chords: stage 2, level 3 (adds IVa, IVb)'),
    ('chord.s2.level4', 'Chords: stage 2, level 4 (adds Ic before V-I)'),
    # Stage 2: minor keys in root position (10 Dec 2026).
    ('chord.s2.level5', 'Chords: stage 2, level 5 (minor: I, V)'),
    ('chord.s2.level6', 'Chords: stage 2, level 6 (minor: adds IV)'),
    ('chord.s2.level7', 'Chords: stage 2, level 7 (minor: adds VI)'),
    ('chord.s2.level8', 'Chords: stage 2, level 8 (minor: adds V7)'),
    # Stage 2: minor inversions (10 Dec 2026).
    ('chord.s2.level9', 'Chords: stage 2, level 9 (minor inversions: Ia, Ib)'),
    ('chord.s2.level10', 'Chords: stage 2, level 10 (minor inversions: adds Va, Vb)'),
    ('chord.s2.level11', 'Chords: stage 2, level 11 (minor inversions: adds IVa, IVb)'),
    ('chord.s2.level12', 'Chords: stage 2, level 12 (minor inversions: Ic before V-I)'),
    ('chord.s2.level13', 'Chords: stage 2, level 13 (minor inversions: adds IIb before V-I)'),
    # Melodies (12 Dec 2026): Which line?, Spot the change, Sing or play it back;
    # seven levels each, Stage 1 (major) and Stage 2 (minor).
    # Rhythm (12 Dec 2026): Tap it back, Which rhythm?, Spot the change (seven
    # levels each) and Feel the beat (four); the same in both stages.
] + melody_skill_choices() + rhythm_skill_choices()


class SkillProgress(models.Model):
    """
    A student's progress on one aural skill. Only scores are stored, never audio.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='aural_skill_progress')
    child_profile = models.ForeignKey(
        'accounts.ChildProfile',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='aural_skill_progress',
    )
    skill = models.CharField(max_length=40, choices=SKILL_CHOICES)
    attempts = models.PositiveIntegerField(default=0)
    best_score = models.PositiveSmallIntegerField(default=0)
    last_score = models.PositiveSmallIntegerField(default=0)
    max_score = models.PositiveSmallIntegerField(default=0)
    passed = models.BooleanField(default=False)
    # When it was last passed: Interval levels ask for a re-test some time after this.
    passed_at = models.DateTimeField(null=True, blank=True)
    last_practised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = 'Skill Progress'
        verbose_name_plural = 'Skill Progress'
        constraints = [
            models.UniqueConstraint(
                fields=['student', 'child_profile', 'skill'], name='unique_skill_progress_per_learner',
            ),
            models.UniqueConstraint(
                fields=['student', 'skill'], condition=models.Q(child_profile__isnull=True),
                name='unique_skill_progress_per_student_self',
            ),
        ]

    def __str__(self):
        name = self.child_profile.full_name if self.child_profile else self.student.get_full_name()
        return f"{name} - {self.get_skill_display()} ({self.best_score}/{self.max_score})"


def suggest_voice_type(child_profile=None):
    """
    Suggest a voice type from the child's age. Returns None when we shouldn't
    guess (adults, or children old enough that their voice may have changed).
    """
    if child_profile is None or not child_profile.date_of_birth:
        return None
    if child_profile.age < 12:
        return 'child'
    return None


class AuralPracticeDay(models.Model):
    """
    A day on which a learner practised aural training (any part), so teachers
    can see how often, not only when they last practised. One row per day.
    """
    student = models.ForeignKey(User, on_delete=models.CASCADE, related_name='aural_practice_days')
    child_profile = models.ForeignKey(
        'accounts.ChildProfile', on_delete=models.CASCADE, null=True, blank=True,
        related_name='aural_practice_days',
    )
    date = models.DateField()

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(fields=['student', 'child_profile', 'date'], name='unique_aural_day_per_learner'),
            models.UniqueConstraint(
                fields=['student', 'date'], condition=models.Q(child_profile__isnull=True),
                name='unique_aural_day_per_student_self',
            ),
        ]

    def __str__(self):
        return f'{self.student} {self.child_profile or ""} {self.date}'

    @classmethod
    def mark(cls, student, child_profile=None):
        from django.utils import timezone
        cls.objects.get_or_create(student=student, child_profile=child_profile, date=timezone.localdate())
