from django.contrib import messages
from django.db import transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views import View
from django.views.generic import ListView

from apps.private_teaching.mixins import TeacherProfileCompletedMixin

from .forms import LandmarkNamesForm, MemoryPartForm, MemoryPieceForm
from .models import MemoryPart, MemoryPiece
from .runplan import STAGES, PlanError, landmark_occurrences, make_plan, stage_settings
from .services import delete_files_on_commit, request_import, request_part_processing


def _teacher_piece(request, pk):
    return get_object_or_404(MemoryPiece, pk=pk, teacher=request.user)


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------

class PieceListView(TeacherProfileCompletedMixin, ListView):
    template_name = 'memory_trainer/piece_list.html'
    context_object_name = 'pieces'

    def get_queryset(self):
        return (MemoryPiece.objects.filter(teacher=self.request.user)
                .select_related('composer').annotate(part_count=Count('parts')))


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
        listen_parts = [
            {'name': p.name, 'role': p.role, 'url': p.audio_file.url}
            for p in parts if p.status == MemoryPart.Status.READY and p.audio_file
        ] if structure else []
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
