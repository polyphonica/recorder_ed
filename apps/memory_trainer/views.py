from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, JsonResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import ListView

from apps.private_teaching.mixins import StudentProfileCompletedMixin, TeacherProfileCompletedMixin

from .forms import AssignForm, LandmarkNamesForm, MemoryPartForm, MemoryPieceForm, StageForm
from .models import MemoryAssignment, MemoryPart, MemoryPiece, MemoryRun, MemoryStageChange
from .notifications import send_piece_assigned
from .progress import answer_suggestion, grow_span_if_solid, reset_span, span_info, suggestion
from .runplan import STAGE_HELP, STAGES, PlanError, landmark_occurrences, make_plan, stage_settings
from .services import (
    delete_files_on_commit, is_playable, practice_summary, request_import, request_part_processing,
    set_stage, start_run,
)


def _teacher_piece(request, pk):
    return get_object_or_404(MemoryPiece, pk=pk, teacher=request.user)


def _player_parts(parts):
    """Parts for the player. The URL checks access and then redirects to a
    fresh signed link, so a page left open for hours still plays."""
    return [{'name': p.name, 'role': p.role, 'url': reverse('memory_trainer:part_audio', kwargs={'part_pk': p.pk})}
            for p in ready_parts_list(parts)]


def ready_parts_list(parts):
    return [p for p in parts if p.status == MemoryPart.Status.READY and p.audio_file]


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------

class PieceListView(TeacherProfileCompletedMixin, ListView):
    template_name = 'memory_trainer/piece_list.html'
    context_object_name = 'pieces'

    def get_queryset(self):
        return (MemoryPiece.objects.filter(teacher=self.request.user)
                .select_related('composer')
                .annotate(part_count=Count('parts', distinct=True),
                          pupil_count=Count('assignments', filter=Q(assignments__is_active=True), distinct=True)))


class PieceCreateView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/piece_form.html'

    def get(self, request):
        return render(request, self.template_name, {'form': MemoryPieceForm()})

    def post(self, request):
        form = MemoryPieceForm(request.POST, request.FILES)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form})
        with transaction.atomic():
            piece = form.save(commit=False)
            piece.teacher = request.user
            piece.midi_filename = request.FILES['midi_file'].name[:255]
            piece.musicxml_filename = request.FILES['musicxml_file'].name[:255]
            piece.save()
            request_import(piece)
        messages.success(request, f'"{piece.title}" added. Now add the part audio files.')
        return redirect('memory_trainer:piece_detail', pk=piece.pk)


class PieceEditView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/piece_form.html'

    def get(self, request, pk):
        piece = _teacher_piece(request, pk)
        return render(request, self.template_name, {'form': MemoryPieceForm(instance=piece), 'piece': piece})

    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        old_midi, old_xml = piece.midi_file.name, piece.musicxml_file.name
        form = MemoryPieceForm(request.POST, request.FILES, instance=piece)
        if not form.is_valid():
            return render(request, self.template_name, {'form': form, 'piece': piece})
        with transaction.atomic():
            piece = form.save(commit=False)
            stale = []
            if 'midi_file' in request.FILES:
                piece.midi_filename = request.FILES['midi_file'].name[:255]
                stale.append(old_midi)
            if 'musicxml_file' in request.FILES:
                piece.musicxml_filename = request.FILES['musicxml_file'].name[:255]
                stale.append(old_xml)
            piece.save()
            if stale:
                storage = piece.midi_file.storage
                transaction.on_commit(lambda: [storage.delete(n) for n in stale if n and storage.exists(n)])
            if form.score_files_changed():
                request_import(piece)
        messages.success(request, 'Piece updated.' + (' Checking the score again…' if form.score_files_changed() else ''))
        return redirect('memory_trainer:piece_detail', pk=piece.pk)


class PieceDetailView(TeacherProfileCompletedMixin, View):
    """The check page: what the import found, the parts, and the landmarks."""
    template_name = 'memory_trainer/piece_detail.html'

    def get(self, request, pk):
        piece = _teacher_piece(request, pk)
        return render(request, self.template_name, self.context(piece))

    @staticmethod
    def context(piece, part_form=None, landmark_form=None):
        structure = piece.structure or {}
        report = piece.import_report or {}
        parts = list(piece.parts.all())
        listen_parts = _player_parts(parts) if structure else []
        start_points = landmark_occurrences(structure, piece.landmark_names) if structure else []
        player_config = {
            'parts': listen_parts,
            'clickFirstOnset': structure.get('click_first_onset'),
            'duration': structure.get('duration'),
            # Score times plus this give the time in the part audio
            'audioOffset': (report.get('click_offset_ms') or 0) / 1000,
            'planUrl': reverse('memory_trainer:preview_plan', kwargs={'pk': piece.pk}),
            'landmarks': [[o['time'], o['label']] for o in start_points],
            'bars': [[b['start'], b['n'], b['written']] for b in structure.get('bars', [])],
        } if listen_parts else None
        return {
            'piece': piece,
            'report': report,
            'parts': parts,
            'part_form': part_form or MemoryPartForm(piece=piece),
            'landmark_form': landmark_form or (LandmarkNamesForm(piece=piece) if structure else None),
            'phrases': structure.get('phrases', []),
            'listen_parts': listen_parts,
            'player_config': player_config,
            'stages': [{'n': n, 'name': s['name'], **s} for n, s in STAGES.items()],
            'start_points': start_points,
            'start_options': [{'value': f"{o['key']}|{o['pass']}", 'label': o['label'], 'kind': o['kind']}
                              for o in start_points],
            'assignments': (piece.assignments.select_related('student__profile', 'child_profile')
                            .annotate(last_run=Max('runs__started_at')).order_by('-is_active', '-created_at')),
            'playable': is_playable(piece),
            'bars': structure.get('bars', []),
            'processing': piece.status == MemoryPiece.Status.PROCESSING
            or any(p.status == MemoryPart.Status.PROCESSING for p in parts),
        }


class PreviewPlanView(TeacherProfileCompletedMixin, View):
    """A run plan for the teacher to try a stage (R20). Not logged."""

    def get(self, request, pk):
        piece = _teacher_piece(request, pk)
        if not piece.structure:
            return JsonResponse({'error': "This piece hasn't been read yet."}, status=400)
        start_at = None
        key, _, pass_no = request.GET.get('start', '').rpartition('|')
        if key and pass_no.isdigit():
            start_at = (key, int(pass_no))
        seed = request.GET.get('seed', '')
        try:
            plan = make_plan(
                piece.structure, stage_settings(request.GET.get('stage')),
                names=piece.landmark_names, start_at=start_at,
                metronome=request.GET.get('metronome', 'throughout'),
                seed=int(seed) if seed.isdigit() else None,
                audio_offset=((piece.import_report or {}).get('click_offset_ms') or 0) / 1000,
                teacher=True)
        except PlanError as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        return JsonResponse(plan)


class PieceDeleteView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/piece_confirm_delete.html'

    def get(self, request, pk):
        return render(request, self.template_name, {'piece': _teacher_piece(request, pk)})

    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        title = piece.title
        with transaction.atomic():
            for part in piece.parts.all():
                part.delete()  # each part's signal removes its files
            piece.delete()
        messages.success(request, f'"{title}" deleted.')
        return redirect('memory_trainer:piece_list')


class PieceReimportView(TeacherProfileCompletedMixin, View):
    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        with transaction.atomic():
            request_import(piece)
        messages.info(request, 'Checking the piece again…')
        return redirect('memory_trainer:piece_detail', pk=piece.pk)


class LandmarkNamesView(TeacherProfileCompletedMixin, View):
    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        if not piece.structure:
            return redirect('memory_trainer:piece_detail', pk=piece.pk)
        form = LandmarkNamesForm(request.POST, piece=piece)
        if not form.is_valid():
            return render(request, PieceDetailView.template_name,
                          PieceDetailView.context(piece, landmark_form=form))
        # Keep names for landmarks a later import no longer has, in case they come back
        names = {k: v for k, v in (piece.landmark_names or {}).items()
                 if k not in {lm['key'] for lm in form.landmarks}}
        names.update(form.names())
        piece.landmark_names = names
        piece.save(update_fields=['landmark_names', 'updated_at'])
        messages.success(request, 'Landmark names saved.')
        return redirect(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}) + '#landmarks')


# ---------------------------------------------------------------------------
# Parts
# ---------------------------------------------------------------------------

class PartCreateView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/part_form.html'

    def get(self, request, pk):
        piece = _teacher_piece(request, pk)
        return render(request, self.template_name, {'piece': piece, 'form': MemoryPartForm(piece=piece)})

    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        form = MemoryPartForm(request.POST, request.FILES, piece=piece)
        if not form.is_valid():
            return render(request, self.template_name, {'piece': piece, 'form': form})
        with transaction.atomic():
            part = form.save()
            request_part_processing(part)
        messages.success(request, f'{part.name} uploaded. It takes a moment to process.')
        return redirect(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}) + '#parts')


class PartEditView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/part_form.html'

    def _part(self, request, pk, part_pk):
        piece = _teacher_piece(request, pk)
        return piece, get_object_or_404(MemoryPart, pk=part_pk, piece=piece)

    def get(self, request, pk, part_pk):
        piece, part = self._part(request, pk, part_pk)
        return render(request, self.template_name,
                      {'piece': piece, 'part': part, 'form': MemoryPartForm(instance=part, piece=piece)})

    def post(self, request, pk, part_pk):
        piece, part = self._part(request, pk, part_pk)
        old_role = part.role
        form = MemoryPartForm(request.POST, request.FILES, instance=part, piece=piece)
        if not form.is_valid():
            return render(request, self.template_name, {'piece': piece, 'part': part, 'form': form})
        with transaction.atomic():
            part = form.save()
            if form.cleaned_data.get('audio'):
                request_part_processing(part)
            elif part.role != old_role:
                request_import(piece)
        messages.success(request, f'{part.name} updated.')
        return redirect(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}) + '#parts')


class PartDeleteView(TeacherProfileCompletedMixin, View):
    def post(self, request, pk, part_pk):
        piece = _teacher_piece(request, pk)
        part = get_object_or_404(MemoryPart, pk=part_pk, piece=piece)
        with transaction.atomic():
            part.delete()
            request_import(piece)
        messages.success(request, f'{part.name} removed.')
        return redirect(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}) + '#parts')


# ---------------------------------------------------------------------------
# Part audio (teacher or assigned pupil)
# ---------------------------------------------------------------------------

class PartAudioView(View):
    def get(self, request, part_pk):
        part = get_object_or_404(MemoryPart.objects.select_related('piece'), pk=part_pk,
                                 status=MemoryPart.Status.READY)
        user = request.user
        if not user.is_authenticated:
            raise Http404
        allowed = part.piece.teacher_id == user.id or MemoryAssignment.objects.filter(
            piece_id=part.piece_id, student=user, is_active=True).exists()
        if not allowed or not part.audio_file:
            raise Http404
        response = redirect(part.audio_file.url)
        response['Cache-Control'] = 'private, no-store'
        return response


# ---------------------------------------------------------------------------
# Teacher: assigning and progress
# ---------------------------------------------------------------------------

class AssignView(TeacherProfileCompletedMixin, View):
    template_name = 'memory_trainer/assign.html'

    def get(self, request, pk):
        piece = _teacher_piece(request, pk)
        return render(request, self.template_name, self.context(piece, AssignForm(piece=piece, teacher=request.user)))

    def post(self, request, pk):
        piece = _teacher_piece(request, pk)
        form = AssignForm(request.POST, piece=piece, teacher=request.user)
        if not is_playable(piece):
            messages.error(request, "Pupils can't practise this piece yet: finish setting it up first.")
            return redirect('memory_trainer:piece_detail', pk=piece.pk)
        if not form.is_valid():
            return render(request, self.template_name, self.context(piece, form))
        with transaction.atomic():
            assignment = MemoryAssignment.objects.create(
                piece=piece, teacher=request.user, student=form.cleaned_data['student'],
                child_profile=form.cleaned_data['child_profile'], stage=form.cleaned_data['stage'],
                notes=form.cleaned_data['notes'])
            MemoryStageChange.objects.create(assignment=assignment, to_stage=assignment.stage,
                                             changed_by='teacher', reason='started')
            transaction.on_commit(lambda: send_piece_assigned(assignment))
        messages.success(request, f'"{piece.title}" assigned to {assignment.student_display}.')
        return redirect(reverse('memory_trainer:piece_detail', kwargs={'pk': piece.pk}) + '#pupils')

    @staticmethod
    def context(piece, form):
        return {'piece': piece, 'form': form, 'playable': is_playable(piece),
                'stages': [{'n': n, 'name': s['name'], 'help': STAGE_HELP[n]} for n, s in STAGES.items()]}


def _teacher_assignment(request, pk):
    return get_object_or_404(
        MemoryAssignment.objects.select_related('piece', 'student__profile', 'child_profile'),
        pk=pk, teacher=request.user)


class AssignmentDetailView(TeacherProfileCompletedMixin, View):
    """The pupil's progress: stage, stage history and practice log (R27)."""
    template_name = 'memory_trainer/assignment_detail.html'

    def get(self, request, pk):
        assignment = _teacher_assignment(request, pk)
        return render(request, self.template_name, self.context(assignment, StageForm(assignment=assignment)))

    def post(self, request, pk):
        assignment = _teacher_assignment(request, pk)
        form = StageForm(request.POST)
        if not form.is_valid():
            return render(request, self.template_name, self.context(assignment, form))
        before = (assignment.stage, assignment.custom_settings)
        if form.cleaned_data['settings'] is not None:
            set_stage(assignment, settings=form.cleaned_data['settings'])
        else:
            set_stage(assignment, stage=form.cleaned_data['stage'])
        if (assignment.stage, assignment.custom_settings) != before:
            messages.success(request, f'{assignment.student_display} is now on: {assignment.stage_label}.')
        return redirect('memory_trainer:assignment_detail', pk=assignment.pk)

    @staticmethod
    def context(assignment, form):
        return {
            'assignment': assignment,
            'piece': assignment.piece,
            'form': form,
            'runs': assignment.runs.all()[:100],
            'summary': practice_summary(assignment),
            'span': span_info(assignment),
            'suggestion': suggestion(assignment),
            'changes': assignment.stage_changes.all()[:50],
            'stages': [{'n': n, 'name': s['name'], 'help': STAGE_HELP[n]} for n, s in STAGES.items()],
        }


class AssignmentActiveView(TeacherProfileCompletedMixin, View):
    """Stop (or restart) a pupil's access. The practice log is kept."""

    def post(self, request, pk):
        assignment = _teacher_assignment(request, pk)
        assignment.is_active = request.POST.get('active') == '1'
        assignment.save(update_fields=['is_active', 'updated_at'])
        messages.success(request, f'{assignment.student_display} can {"now" if assignment.is_active else "no longer"} '
                                  f'practise "{assignment.piece.title}".')
        return redirect('memory_trainer:assignment_detail', pk=assignment.pk)


# ---------------------------------------------------------------------------
# Pupil
# ---------------------------------------------------------------------------

def _pupil_assignment(request, pk):
    return get_object_or_404(
        MemoryAssignment.objects.select_related('piece__composer', 'teacher__profile', 'child_profile'),
        pk=pk, student=request.user, is_active=True)


class MyPiecesView(StudentProfileCompletedMixin, ListView):
    template_name = 'memory_trainer/my_pieces.html'
    context_object_name = 'assignments'

    def get_queryset(self):
        return (MemoryAssignment.objects.filter(student=self.request.user, is_active=True)
                .select_related('piece__composer', 'teacher__profile', 'child_profile')
                .annotate(last_run=Max('runs__started_at'))
                .order_by('piece__title'))


class PupilPlayerView(StudentProfileCompletedMixin, View):
    template_name = 'memory_trainer/pupil_player.html'

    def get(self, request, pk):
        assignment = _pupil_assignment(request, pk)
        piece = assignment.piece
        parts = list(piece.parts.all())
        playable = is_playable(piece)
        return render(request, self.template_name, {
            'assignment': assignment,
            'piece': piece,
            'playable': playable,
            'runs': assignment.runs.all()[:10],
            'span': span_info(assignment),
            'suggestion': suggestion(assignment),
            'answer_url': reverse('memory_trainer:suggestion_answer', kwargs={'pk': assignment.pk}),
            'player_config': {
                'parts': _player_parts(parts),
                'clickFirstOnset': piece.structure.get('click_first_onset'),
                'duration': piece.structure.get('duration'),
                'startUrl': reverse('memory_trainer:run_start', kwargs={'pk': assignment.pk}),
                'metronomeUrl': reverse('memory_trainer:pupil_metronome', kwargs={'pk': assignment.pk}),
                'metronome': assignment.metronome,
                'answerUrl': reverse('memory_trainer:suggestion_answer', kwargs={'pk': assignment.pk}),
            } if playable else None,
        })


class PupilMetronomeView(StudentProfileCompletedMixin, View):
    def post(self, request, pk):
        assignment = _pupil_assignment(request, pk)
        value = request.POST.get('metronome')
        if value not in MemoryAssignment.Metronome.values:
            return JsonResponse({'error': 'Unknown setting.'}, status=400)
        assignment.metronome = value
        assignment.save(update_fields=['metronome', 'updated_at'])
        return JsonResponse({'metronome': value})


class RunStartView(StudentProfileCompletedMixin, View):
    """Log a new run and return its plan (no bar numbers: R32)."""

    def post(self, request, pk):
        assignment = _pupil_assignment(request, pk)
        if not is_playable(assignment.piece):
            return JsonResponse({'error': "This piece isn't ready yet."}, status=400)
        try:
            _, plan = start_run(assignment)
        except PlanError as exc:
            return JsonResponse({'error': str(exc)}, status=400)
        plan['rate_url'] = reverse('memory_trainer:run_rate', kwargs={'run_pk': plan['run_id']})
        return JsonResponse(plan)


class RunRateView(StudentProfileCompletedMixin, View):
    def post(self, request, run_pk):
        run = get_object_or_404(MemoryRun.objects.select_related('assignment'), pk=run_pk,
                                assignment__student=request.user, assignment__is_active=True)
        rating = request.POST.get('rating')
        if rating not in MemoryRun.Rating.values:
            return JsonResponse({'error': 'Unknown rating.'}, status=400)
        run.rating = rating
        run.rated_at = timezone.now()
        run.save(update_fields=['rating', 'rated_at'])
        assignment = run.assignment
        span_grew = grow_span_if_solid(assignment)
        assignment.refresh_from_db()
        return JsonResponse({
            'rating': rating,
            'label': run.get_rating_display(),
            # last section first: where the next run starts, if it moved back
            'span_grew': span_grew,
            'suggestion': suggestion(assignment),
        })


class SuggestionAnswerView(StudentProfileCompletedMixin, View):
    """The pupil moves up (or back) as suggested, or stays where they are."""

    def post(self, request, pk):
        assignment = _pupil_assignment(request, pk)
        accept = request.POST.get('answer') == 'move'
        if answer_suggestion(assignment, accept) and accept:
            assignment.refresh_from_db()
            messages.success(request, f'You are now on: {assignment.stage_name}.')
        return redirect('memory_trainer:pupil_player', pk=assignment.pk)


class SpanResetView(TeacherProfileCompletedMixin, View):
    """Last section first: start stage 1 from the final section again."""

    def post(self, request, pk):
        assignment = _teacher_assignment(request, pk)
        reset_span(assignment)
        messages.success(request, f'{assignment.student_display} will start again from the last section.')
        return redirect('memory_trainer:assignment_detail', pk=assignment.pk)
