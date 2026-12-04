import os

from django import forms

from apps.audioplayer.models import Composer

from .models import MemoryPart, MemoryPiece

INPUT = 'input input-bordered w-full'
FILE = 'file-input file-input-bordered w-full'
SELECT = 'select select-bordered w-full'

MIDI_EXTENSIONS = ('.mid', '.midi')
MUSICXML_EXTENSIONS = ('.musicxml', '.xml', '.mxl')
AUDIO_EXTENSIONS = ('.aif', '.aiff', '.wav', '.mp3', '.m4a', '.flac')
MAX_MIDI_SIZE = 2 * 1024 * 1024
MAX_MUSICXML_SIZE = 20 * 1024 * 1024
# One part per request, and nginx allows 100 MB a request
MAX_PART_SIZE = 95 * 1024 * 1024


def _check_file(f, extensions, max_size, label):
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in extensions:
        raise forms.ValidationError(f"Please upload a {label} file ({', '.join(extensions)}).")
    if f.size > max_size:
        raise forms.ValidationError(f"The file is too large (limit {max_size // (1024 * 1024)} MB).")


class MemoryPieceForm(forms.ModelForm):
    composer = forms.ModelChoiceField(
        queryset=Composer.objects.order_by('name'), required=False,
        widget=forms.Select(attrs={'class': SELECT}), empty_label='—')

    class Meta:
        model = MemoryPiece
        fields = ['title', 'composer', 'notes', 'midi_file', 'musicxml_file',
                  'pupil_score_part', 'click_score_part', 'last_section_first']
        widgets = {
            'title': forms.TextInput(attrs={'class': INPUT}),
            'notes': forms.Textarea(attrs={'class': 'textarea textarea-bordered w-full', 'rows': 3}),
            'midi_file': forms.ClearableFileInput(attrs={'class': FILE, 'accept': '.mid,.midi'}),
            'musicxml_file': forms.ClearableFileInput(attrs={'class': FILE, 'accept': '.musicxml,.xml,.mxl'}),
            'last_section_first': forms.CheckboxInput(attrs={'class': 'checkbox checkbox-primary'}),
        }
        labels = {
            'midi_file': 'MIDI file',
            'musicxml_file': 'MusicXML file',
            'pupil_score_part': "Pupil's part in the score",
            'click_score_part': 'Click part in the score',
            'last_section_first': 'Learn the last section first',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        score_parts = (self.instance.import_report or {}).get('score_parts') if self.instance.pk else None
        if score_parts:
            choices = [('', 'Work it out from the part names')] + [(p['id'], p['name']) for p in score_parts]
            for name in ('pupil_score_part', 'click_score_part'):
                self.fields[name] = forms.ChoiceField(
                    choices=choices, required=False, label=self.fields[name].label,
                    widget=forms.Select(attrs={'class': SELECT}))
        else:
            # Chosen on the edit page, once the score has been read
            del self.fields['pupil_score_part']
            del self.fields['click_score_part']

    def clean_midi_file(self):
        f = self.cleaned_data.get('midi_file')
        if f and 'midi_file' in self.files:
            _check_file(f, MIDI_EXTENSIONS, MAX_MIDI_SIZE, 'MIDI')
            head = f.read(4)
            f.seek(0)
            if head != b'MThd':
                raise forms.ValidationError("This doesn't look like a MIDI file.")
        return f

    def clean_musicxml_file(self):
        f = self.cleaned_data.get('musicxml_file')
        if f and 'musicxml_file' in self.files:
            _check_file(f, MUSICXML_EXTENSIONS, MAX_MUSICXML_SIZE, 'MusicXML')
        return f

    def score_files_changed(self):
        return bool({'midi_file', 'musicxml_file', 'pupil_score_part', 'click_score_part'} & set(self.changed_data))


class MemoryPartForm(forms.ModelForm):
    audio = forms.FileField(
        label='Audio file', required=False,
        widget=forms.ClearableFileInput(attrs={'class': FILE, 'accept': ','.join(AUDIO_EXTENSIONS)}),
        help_text='The part exported from Sibelius (AIFF or WAV), up to 95 MB.')
    role = forms.ChoiceField(
        choices=[('', 'Work it out from the name')] + list(MemoryPart.Role.choices), required=False,
        widget=forms.Select(attrs={'class': SELECT}))

    class Meta:
        model = MemoryPart
        fields = ['name', 'role']
        widgets = {'name': forms.TextInput(attrs={'class': INPUT, 'placeholder': 'Taken from the file name'})}

    def __init__(self, *args, piece, **kwargs):
        self.piece = piece
        super().__init__(*args, **kwargs)
        self.fields['name'].required = False
        if self.instance.pk:
            self.fields['role'].choices = list(MemoryPart.Role.choices)
            self.fields['role'].required = True
            self.fields['audio'].help_text = 'Upload a new file only to replace the current audio.'

    def clean_audio(self):
        f = self.cleaned_data.get('audio')
        if f:
            _check_file(f, AUDIO_EXTENSIONS, MAX_PART_SIZE, 'audio')
        elif not self.instance.pk:
            raise forms.ValidationError('Please choose the audio file for this part.')
        return f

    def clean(self):
        from .services import guess_role, part_name_from_filename

        data = super().clean()
        audio = data.get('audio')
        if not data.get('name'):
            if audio:
                data['name'] = part_name_from_filename(audio.name)
            elif self.instance.pk:
                data['name'] = self.instance.name
        if not data.get('role') and data.get('name'):
            data['role'] = guess_role(data['name'], self.piece)
        role = data.get('role')
        if role in (MemoryPart.Role.PUPIL, MemoryPart.Role.CLICK):
            others = self.piece.parts.filter(role=role).exclude(pk=self.instance.pk)
            if others.exists():
                label = "the pupil's part" if role == MemoryPart.Role.PUPIL else 'the click'
                self.add_error('role', f"{others.first().name} is already {label}.")
        return data

    def save(self, commit=True):
        part = super().save(commit=False)
        part.name = self.cleaned_data['name']
        part.role = self.cleaned_data['role']
        part.piece = self.piece
        audio = self.cleaned_data.get('audio')
        if audio:
            part.original_file = audio
            part.status = MemoryPart.Status.PROCESSING
            part.failure_reason = ''
        if not part.pk:
            part.order = MemoryPart.ROLE_ORDER.get(part.role, 1) * 100 + self.piece.parts.count()
        if commit:
            part.save()
        return part


class LandmarkNamesForm(forms.Form):
    """One text box per landmark; blank keeps the name from the score."""

    def __init__(self, *args, piece, **kwargs):
        super().__init__(*args, **kwargs)
        self.landmarks = piece.landmarks()
        for i, lm in enumerate(self.landmarks):
            self.fields[f'lm_{i}'] = forms.CharField(
                required=False, max_length=60, initial=piece.landmark_names.get(lm['key'], ''),
                widget=forms.TextInput(attrs={'class': 'input input-bordered input-sm w-full',
                                              'placeholder': lm['default_name']}))
            lm['field'] = f'lm_{i}'

    def names(self):
        out = {}
        for lm in self.landmarks:
            value = self.cleaned_data.get(lm['field'], '').strip()
            if value and value != lm['default_name']:
                out[lm['key']] = value
        return out


# ---------------------------------------------------------------------------
# Assignments (milestone 4)
# ---------------------------------------------------------------------------

def _stage_choices():
    from .runplan import STAGES
    return [(n, f'{n}. {s["name"]}') for n, s in STAGES.items()]


class AssignForm(forms.Form):
    pupil = forms.ChoiceField(widget=forms.Select(attrs={'class': SELECT}))
    stage = forms.TypedChoiceField(coerce=int, initial=1, widget=forms.Select(attrs={'class': SELECT}),
                                   help_text='Most pupils start at stage 1. You can change it at any time.')
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={
        'class': 'textarea textarea-bordered w-full', 'rows': 2,
        'placeholder': 'Optional note the pupil sees with the piece'}))

    def __init__(self, *args, piece, teacher, **kwargs):
        super().__init__(*args, **kwargs)
        from .services import pupil_choices
        self.piece, self.teacher = piece, teacher
        self.fields['pupil'].choices = [('', '— Choose a pupil —')] + pupil_choices(teacher)
        self.fields['stage'].choices = _stage_choices()

    def clean(self):
        from .models import MemoryAssignment
        from .services import parse_pupil_key
        data = super().clean()
        key = data.get('pupil')
        if not key:
            return data
        parsed = parse_pupil_key(self.teacher, key)
        if parsed is None:
            raise forms.ValidationError('You can only assign pieces to pupils you are teaching.')
        student, child = parsed
        if MemoryAssignment.objects.filter(piece=self.piece, student=student, child_profile=child,
                                           is_active=True).exists():
            raise forms.ValidationError('This pupil already has this piece.')
        data['student'], data['child_profile'] = student, child
        return data


class StageForm(forms.Form):
    """A named stage, or free settings (R16)."""
    kind = forms.ChoiceField(choices=[('stage', 'A named stage'), ('custom', 'My own settings')],
                             widget=forms.RadioSelect)
    stage = forms.TypedChoiceField(coerce=int, required=False, widget=forms.Select(attrs={'class': SELECT}))
    gaps = forms.ChoiceField(required=False, widget=forms.Select(attrs={'class': SELECT}), choices=[
        ('G1', 'Short gaps (1–2 bars) at phrase starts'),
        ('G2', 'Gaps of 2–4 bars at phrase starts'),
        ('G3', 'Gaps of 2–4 bars, may start mid-phrase'),
        ('G4', 'Gaps of 4–8 bars, audio only as anchors'),
        ('full', 'The whole part silent'),
    ])
    start = forms.ChoiceField(required=False, widget=forms.Select(attrs={'class': SELECT}), choices=[
        ('beginning', 'The beginning'),
        ('section', 'A random section'),
        ('landmark', 'Any landmark'),
    ])
    lead_in = forms.ChoiceField(required=False, widget=forms.Select(attrs={'class': SELECT}), choices=[
        ('4', '4 bars'), ('1', '1 bar'), ('', 'Count-in only'),
    ], help_text='Ignored when starting from the beginning.')

    def __init__(self, *args, assignment=None, **kwargs):
        initial = kwargs.pop('initial', None) or {}
        if assignment is not None:
            s = assignment.run_settings()
            initial.update({'kind': 'custom' if assignment.custom_settings else 'stage',
                            'stage': assignment.stage, 'gaps': s['gaps'], 'start': s['start'],
                            'lead_in': str(s['lead_in'] or '')})
        super().__init__(*args, initial=initial, **kwargs)
        self.fields['stage'].choices = _stage_choices()

    def clean(self):
        from .runplan import PlanError, clean_settings
        data = super().clean()
        if data.get('kind') == 'stage':
            if not data.get('stage'):
                raise forms.ValidationError('Please choose a stage.')
            data['settings'] = None
        else:
            try:
                data['settings'] = clean_settings({
                    'gaps': data.get('gaps'), 'start': data.get('start'),
                    'lead_in': int(data['lead_in']) if data.get('lead_in') else None})
            except PlanError as exc:
                raise forms.ValidationError(str(exc))
        return data
