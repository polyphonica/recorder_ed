import os
import uuid

from django.conf import settings
from django.db import models

from apps.audioplayer.storage import protected_storage
from apps.practice.models import private_storage


def _ext(filename, default='.bin'):
    return os.path.splitext(filename)[1].lower()[:8] or default


def score_upload_path(instance, filename):
    # MIDI and MusicXML are only read on the server: plain private storage
    return f'memory_trainer/{instance.pk}/{uuid.uuid4().hex}{_ext(filename)}'


def part_original_path(instance, filename):
    # Uploaded AIFF/WAV, deleted once converted. Not under audioplayer/, so
    # no signed link can ever reach it.
    return f'memory_trainer/{instance.piece_id}/originals/{uuid.uuid4().hex}{_ext(filename)}'


def part_audio_path(instance, filename):
    # Served to the browser through ProtectedPlayalongStorage's signed links,
    # which only reach files under audioplayer/.
    return f'audioplayer/memory_trainer/{instance.piece_id}/{uuid.uuid4().hex}.m4a'


class MemoryPiece(models.Model):
    """A piece set up for the Memory Trainer. Belongs to one teacher (R29)."""

    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processing'
        INCOMPLETE = 'incomplete', 'Needs part audio'
        READY = 'ready', 'Ready'
        ERROR = 'error', 'Needs attention'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='memory_pieces')
    title = models.CharField(max_length=200)
    composer = models.ForeignKey('audioplayer.Composer', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='memory_pieces')
    notes = models.TextField(blank=True, help_text='Private notes (only you see these)')

    midi_file = models.FileField(storage=private_storage, upload_to=score_upload_path, max_length=255)
    musicxml_file = models.FileField(storage=private_storage, upload_to=score_upload_path, max_length=255)
    midi_filename = models.CharField(max_length=255, blank=True)
    musicxml_filename = models.CharField(max_length=255, blank=True)

    # Which MusicXML parts are the pupil's and the click. Blank = guess from the names.
    pupil_score_part = models.CharField(max_length=50, blank=True)
    click_score_part = models.CharField(max_length=50, blank=True)

    last_section_first = models.BooleanField(
        default=False,
        help_text='Pupils learn the final section first and work backwards (stages 1–3).')
    landmark_names = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    structure = models.JSONField(null=True, blank=True)
    import_report = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['title']
        indexes = [models.Index(fields=['teacher', 'title'])]

    def __str__(self):
        return self.title

    @property
    def is_ready(self):
        return self.status == self.Status.READY and self.structure is not None

    def landmark_name(self, key, default=''):
        return (self.landmark_names or {}).get(key) or default

    def landmarks(self):
        """Landmarks from the import, with the teacher's names applied."""
        out = []
        for lm in (self.structure or {}).get('landmarks', []):
            item = dict(lm)
            item['name'] = self.landmark_name(lm['key'], lm['default_name'])
            out.append(item)
        return out


class MemoryPart(models.Model):
    """One exported part (stem). Exactly one pupil part and at most one click per piece (R2)."""

    class Role(models.TextChoices):
        PUPIL = 'pupil', "Pupil's part"
        ACCOMPANIMENT = 'accompaniment', 'Accompaniment'
        CLICK = 'click', 'Click (metronome)'

    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processing'
        READY = 'ready', 'Ready'
        FAILED = 'failed', 'Failed'

    piece = models.ForeignKey(MemoryPiece, on_delete=models.CASCADE, related_name='parts')
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=20, choices=Role.choices)
    original_file = models.FileField(storage=private_storage, upload_to=part_original_path,
                                     max_length=255, blank=True)
    audio_file = models.FileField(storage=protected_storage, upload_to=part_audio_path,
                                  max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    failure_reason = models.CharField(max_length=255, blank=True)
    duration = models.FloatField(null=True, blank=True, help_text='Length of the uploaded file in seconds')
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    ROLE_ORDER = {'pupil': 0, 'accompaniment': 1, 'click': 2}

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f'{self.piece.title}: {self.name}'


class MemoryAssignment(models.Model):
    """A piece given to one pupil (or one child of a guardian), with their stage."""

    class Metronome(models.TextChoices):
        THROUGHOUT = 'throughout', 'Throughout'
        GAPS = 'gaps', 'Only during gaps'
        OFF = 'off', 'Off'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    piece = models.ForeignKey(MemoryPiece, on_delete=models.CASCADE, related_name='assignments')
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='memory_assignments_given')
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='memory_assignments')
    child_profile = models.ForeignKey('accounts.ChildProfile', on_delete=models.CASCADE, null=True, blank=True,
                                      related_name='memory_assignments')
    stage = models.PositiveSmallIntegerField(default=1)
    # The teacher's free settings instead of the named stage (R16): {gaps, start, lead_in}
    custom_settings = models.JSONField(null=True, blank=True)
    metronome = models.CharField(max_length=12, choices=Metronome.choices, default=Metronome.THROUGHOUT)
    # Last section first (R24): how many section starts, counted back from the
    # end in played order, stage 1 runs from. Grows as spans are solid.
    span_sections = models.PositiveSmallIntegerField(default=1)
    notes = models.TextField(blank=True, help_text='A note for the pupil')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['student', 'is_active']),
            models.Index(fields=['teacher', 'is_active']),
        ]

    def __str__(self):
        return f'{self.piece.title} → {self.student_display}'

    @property
    def student_display(self):
        if self.child_profile_id:
            return self.child_profile.full_name
        profile = getattr(self.student, 'profile', None)
        return (getattr(profile, 'full_name', '') or self.student.get_full_name() or self.student.username)

    def run_settings(self):
        from .runplan import stage_settings
        return dict(self.custom_settings) if self.custom_settings else stage_settings(self.stage)

    @property
    def stage_name(self):
        from .runplan import STAGES
        if self.custom_settings:
            return 'Your teacher\'s settings'
        return STAGES.get(self.stage, {}).get('name', '')

    @property
    def stage_label(self):
        """For the teacher: 'Stage 4: Section starts', or the free settings spelt out."""
        from .runplan import STAGES, describe_settings
        if self.custom_settings:
            return f'Own settings ({describe_settings(self.custom_settings)})'
        return f'Stage {self.stage}: {STAGES.get(self.stage, {}).get("name", "")}'

    @property
    def stage_help(self):
        from .runplan import STAGE_HELP
        if self.custom_settings:
            return ''
        return STAGE_HELP.get(self.stage, '')


class MemoryRun(models.Model):
    """One run in the practice log (R25-R27)."""

    class Mode(models.TextChoices):
        RUN_THROUGH = 'run_through', 'Run-through'
        SECTION_START = 'section_start', 'Section start'
        COLD_START = 'cold_start', 'Cold start'

    class Rating(models.TextChoices):
        SOLID = 'solid', 'Solid'
        SHAKY = 'shaky', 'Shaky'
        LOST = 'lost', 'Lost'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    assignment = models.ForeignKey(MemoryAssignment, on_delete=models.CASCADE, related_name='runs')
    started_at = models.DateTimeField(auto_now_add=True)
    rated_at = models.DateTimeField(null=True, blank=True)
    stage = models.PositiveSmallIntegerField(null=True, blank=True, help_text='Blank for custom settings')
    settings = models.JSONField(default=dict)
    mode = models.CharField(max_length=20, choices=Mode.choices)
    start_landmark = models.CharField(max_length=200, blank=True, help_text='Label, e.g. "C, second time"')
    plan_seed = models.BigIntegerField(null=True, blank=True)
    piece_revision = models.PositiveIntegerField(default=0)
    share = models.FloatField(default=0)
    # Last section first: the span this run played (span_sections), else blank
    span = models.PositiveSmallIntegerField(null=True, blank=True)
    rating = models.CharField(max_length=10, choices=Rating.choices, blank=True)

    class Meta:
        ordering = ['-started_at']
        indexes = [models.Index(fields=['assignment', '-started_at'])]

    def __str__(self):
        return f'{self.assignment} {self.started_at:%Y-%m-%d %H:%M} {self.rating or "unrated"}'


class MemoryStageChange(models.Model):
    """Stage history. to_stage is blank when the teacher set free settings."""

    class By(models.TextChoices):
        PUPIL = 'pupil', 'Pupil'
        TEACHER = 'teacher', 'Teacher'

    class Reason(models.TextChoices):
        STARTED = 'started', 'Assigned'
        TEACHER = 'teacher', 'Set by the teacher'
        SUGGESTED_UP = 'suggested_up', 'Suggested move up'
        SUGGESTED_DOWN = 'suggested_down', 'Suggested move back'
        STAYED = 'stayed', 'Chose to stay'
        SPAN = 'span', 'Added a section (last section first)'
        SPAN_RESET = 'span_reset', 'Back to the last section (last section first)'

    assignment = models.ForeignKey(MemoryAssignment, on_delete=models.CASCADE, related_name='stage_changes')
    from_stage = models.PositiveSmallIntegerField(null=True, blank=True)
    to_stage = models.PositiveSmallIntegerField(null=True, blank=True)
    settings = models.JSONField(null=True, blank=True)
    changed_by = models.CharField(max_length=10, choices=By.choices)
    reason = models.CharField(max_length=20, choices=Reason.choices)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-at']
