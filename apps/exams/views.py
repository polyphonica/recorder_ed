from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, View
from django.contrib import messages
from django.urls import reverse
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
import mimetypes

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.template.loader import render_to_string

from apps.core.views import BaseCheckoutSuccessView, BaseCheckoutCancelView, UserFilterMixin
from apps.private_teaching.mixins import (
    PrivateTeachingLoginRequiredMixin,
    TeacherProfileCompletedMixin,
    StudentProfileCompletedMixin,
)
from lessons.models import Lesson
from .models import ExamBoard, ExamRegistration, ExamPiece
from .forms import ExamRegistrationForm, ExamPieceFormSet, ExamResultsForm
from .notifications import ExamNotificationService

# Fields visible to the student/guardian — changes to these trigger re-notification
_STUDENT_VISIBLE_REGISTRATION_FIELDS = frozenset([
    'student', 'child_profile', 'exam_board', 'subject',
    'grade_type', 'grade_level', 'exam_date', 'submission_deadline',
    'venue', 'registration_number',
    'scales', 'arpeggios', 'sight_reading', 'aural_tests',
])
_STUDENT_VISIBLE_PIECE_FIELDS = frozenset(['piece_number', 'title', 'composer', 'syllabus_list'])


def _student_visible_changed(form, piece_formset):
    """Return True if any student-visible field has changed in the form or piece formset."""
    if _STUDENT_VISIBLE_REGISTRATION_FIELDS & set(form.changed_data):
        return True
    for pform in piece_formset.forms:
        if pform in piece_formset.deleted_forms:
            return True  # a piece was removed
        if _STUDENT_VISIBLE_PIECE_FIELDS & set(pform.changed_data):
            return True  # a piece was added or its visible fields changed
    return False


class ExamRegistrationListView(UserFilterMixin, PrivateTeachingLoginRequiredMixin, TeacherProfileCompletedMixin, ListView):
    """List all exam registrations for a teacher."""
    model = ExamRegistration
    template_name = 'exams/list.html'
    context_object_name = 'exams'
    paginate_by = 20
    user_field_name = 'teacher'

    def get_queryset(self):
        queryset = super().get_queryset().select_related(
            'student', 'child_profile', 'subject', 'exam_board'
        ).prefetch_related('pieces')

        status_filter = self.request.GET.get('status')
        if status_filter:
            queryset = queryset.filter(status=status_filter)

        return queryset.order_by('-exam_date', '-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        status_filter = self.request.GET.get('status')
        if status_filter:
            context['status_filter'] = status_filter

        all_exams = ExamRegistration.objects.filter(
            teacher=self.request.user
        ).select_related('student', 'child_profile', 'subject', 'exam_board').prefetch_related('pieces')

        context['upcoming_exams'] = all_exams.filter(
            exam_date__gte=timezone.now().date(),
            status=ExamRegistration.REGISTERED
        ).order_by('exam_date')[:5]

        context['pending_results'] = all_exams.filter(
            status=ExamRegistration.SUBMITTED
        ).order_by('-exam_date')[:5]

        context['draft_count'] = all_exams.filter(status=ExamRegistration.DRAFT).count()

        return context


class ExamRegistrationCreateView(PrivateTeachingLoginRequiredMixin, TeacherProfileCompletedMixin, View):
    """Create a new exam registration"""
    template_name = 'exams/create.html'

    def get(self, request):
        student_id = request.GET.get('student')
        form = ExamRegistrationForm(teacher=request.user, student=student_id)
        piece_formset = ExamPieceFormSet()

        return render(request, self.template_name, {
            'form': form,
            'piece_formset': piece_formset,
        })

    def post(self, request):
        form = ExamRegistrationForm(request.POST, teacher=request.user)
        piece_formset = ExamPieceFormSet(request.POST)
        action = request.POST.get('action', 'draft')

        if form.is_valid() and piece_formset.is_valid():
            with transaction.atomic():
                exam = form.save()

                if action == 'register':
                    exam.status = ExamRegistration.REGISTERED
                else:
                    exam.status = ExamRegistration.DRAFT
                exam.save(update_fields=['status'])

                pieces = piece_formset.save(commit=False)
                for piece in pieces:
                    piece.exam_registration = exam
                    piece.save()

                for obj in piece_formset.deleted_objects:
                    obj.delete()

                if action == 'register':
                    messages.success(request, f'Exam registration created for {exam.student_name}!')
                    ExamNotificationService.send_exam_registration_notification(exam)
                else:
                    messages.success(request, f'Draft exam programme saved for {exam.student_name}. Notification sent for review.')
                    ExamNotificationService.send_exam_draft_notification(exam)

                return redirect('exams:exam_detail', pk=exam.id)

        return render(request, self.template_name, {
            'form': form,
            'piece_formset': piece_formset,
        })


class ExamRegistrationDetailView(PrivateTeachingLoginRequiredMixin, View):
    """View exam registration details"""
    template_name = 'exams/detail.html'

    def get(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk)

        if request.user == exam.teacher:
            is_teacher = True
        elif request.user == exam.student or (exam.child_profile and request.user == exam.child_profile.guardian):
            is_teacher = False
        else:
            messages.error(request, 'You do not have permission to view this exam.')
            return redirect('private_teaching:home')

        pieces = exam.pieces.all().order_by('piece_number')
        preparation_lessons = exam.preparation_lessons.all().order_by('-lesson_date')[:10] if is_teacher else None

        can_approve = (
            not is_teacher
            and exam.status == ExamRegistration.DRAFT
            and not exam.programme_approved
        )

        return render(request, self.template_name, {
            'exam': exam,
            'pieces': pieces,
            'preparation_lessons': preparation_lessons,
            'is_teacher': is_teacher,
            'can_approve': can_approve,
        })


class ExamRegistrationUpdateView(PrivateTeachingLoginRequiredMixin, TeacherProfileCompletedMixin, View):
    """Update exam registration"""
    template_name = 'exams/edit.html'

    def get(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk, teacher=request.user)
        form = ExamRegistrationForm(instance=exam, teacher=request.user)
        piece_formset = ExamPieceFormSet(instance=exam)

        return render(request, self.template_name, {
            'exam': exam,
            'form': form,
            'piece_formset': piece_formset,
        })

    def post(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk, teacher=request.user)
        was_approved = exam.programme_approved
        is_draft = exam.status == ExamRegistration.DRAFT
        action = request.POST.get('action', 'save')

        form = ExamRegistrationForm(request.POST, instance=exam, teacher=request.user)
        piece_formset = ExamPieceFormSet(request.POST, instance=exam)

        if form.is_valid() and piece_formset.is_valid():

            # For draft saves, check what (if anything) changed before writing to DB
            any_changed = form.has_changed() or piece_formset.has_changed()

            if is_draft and action != 'register' and not any_changed:
                messages.info(request, 'No changes made. Student has not been notified.')
                return redirect('exams:exam_detail', pk=exam.id)

            student_changed = _student_visible_changed(form, piece_formset) if any_changed else False

            with transaction.atomic():
                exam = form.save()

                if is_draft and action == 'register':
                    exam.status = ExamRegistration.REGISTERED

                # Only reset approval when student-visible content actually changed
                if was_approved and student_changed:
                    exam.programme_approved = False
                    exam.programme_approved_at = None

                exam.save(update_fields=['status', 'programme_approved', 'programme_approved_at'])

                pieces = piece_formset.save(commit=False)
                for piece in pieces:
                    piece.exam_registration = exam
                    piece.save()

                for obj in piece_formset.deleted_objects:
                    obj.delete()

            if action == 'register' and is_draft:
                messages.success(request, f'Exam registered for {exam.student_name}!')
                ExamNotificationService.send_exam_registration_notification(exam)
            elif is_draft:
                if student_changed:
                    if was_approved:
                        messages.success(request, f'Draft saved. {exam.student_name} has been notified of the changes. Approval has been reset.')
                    else:
                        messages.success(request, f'Draft saved. {exam.student_name} has been notified.')
                    ExamNotificationService.send_exam_draft_notification(exam)
                else:
                    messages.success(request, 'Draft saved. Student has not been notified (no programme changes).')
            else:
                messages.success(request, 'Exam registration updated!')

            return redirect('exams:exam_detail', pk=exam.id)

        return render(request, self.template_name, {
            'exam': exam,
            'form': form,
            'piece_formset': piece_formset,
        })


class ExamProgrammeApproveView(PrivateTeachingLoginRequiredMixin, View):
    """Student/guardian one-click approval of exam programme"""

    def post(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk)

        # Only student or guardian may approve
        if not (request.user == exam.student or
                (exam.child_profile and request.user == exam.child_profile.guardian)):
            messages.error(request, 'You do not have permission to approve this programme.')
            return redirect('private_teaching:home')

        if exam.status != ExamRegistration.DRAFT:
            messages.info(request, 'This exam programme is no longer in draft status.')
            return redirect('exams:exam_detail', pk=exam.id)

        exam.programme_approved = True
        exam.programme_approved_at = timezone.now()
        exam.save(update_fields=['programme_approved', 'programme_approved_at'])

        messages.success(request, 'You have approved the exam programme. Your teacher has been notified.')
        ExamNotificationService.send_programme_approved_notification(exam)

        return redirect('exams:exam_detail', pk=exam.id)


class ExamRegistrationDeleteView(PrivateTeachingLoginRequiredMixin, TeacherProfileCompletedMixin, View):
    """Delete exam registration"""

    def post(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk, teacher=request.user)
        student_name = exam.student_name
        exam.delete()
        messages.success(request, f'Exam registration for {student_name} has been deleted.')
        return redirect('exams:exam_list')


class ExamResultsUpdateView(PrivateTeachingLoginRequiredMixin, TeacherProfileCompletedMixin, View):
    """Update exam results"""
    template_name = 'exams/results.html'

    def get(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk, teacher=request.user)
        form = ExamResultsForm(instance=exam)
        return render(request, self.template_name, {'exam': exam, 'form': form})

    def post(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk, teacher=request.user)
        form = ExamResultsForm(request.POST, request.FILES, instance=exam)

        if form.is_valid():
            exam = form.save()
            messages.success(request, 'Exam results updated!')
            ExamNotificationService.send_exam_results_notification(exam)
            return redirect('exams:exam_detail', pk=exam.id)

        return render(request, self.template_name, {'exam': exam, 'form': form})


class ExamCertificateView(PrivateTeachingLoginRequiredMixin, View):
    """Serve the uploaded certificate to the teacher, student or guardian only."""

    def get(self, request, pk):
        exam = get_object_or_404(ExamRegistration.objects.select_related('child_profile'), pk=pk)
        allowed = (
            request.user == exam.teacher
            or request.user == exam.student
            or (exam.child_profile and request.user == exam.child_profile.guardian)
        )
        if not allowed or not exam.certificate_file:
            raise Http404

        name = exam.certificate_file.name
        content_type = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        if settings.PRIVATE_MEDIA_X_ACCEL:
            response = HttpResponse(content_type=content_type)
            response['X-Accel-Redirect'] = '/protected/' + name
        else:
            try:
                response = FileResponse(exam.certificate_file.open('rb'), content_type=content_type)
            except FileNotFoundError:
                raise Http404
        ext = mimetypes.guess_extension(content_type) or ''
        response['Content-Disposition'] = f'inline; filename="exam-certificate{ext}"'
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response


class ExamProgrammePDFView(PrivateTeachingLoginRequiredMixin, View):
    """Generate and download exam programme as PDF"""

    def get(self, request, pk):
        from weasyprint import HTML

        exam = get_object_or_404(ExamRegistration, pk=pk)

        # Access check: teacher or student/guardian
        if request.user == exam.teacher:
            pass
        elif request.user == exam.student or (exam.child_profile and request.user == exam.child_profile.guardian):
            pass
        else:
            messages.error(request, 'You do not have permission to download this document.')
            return redirect('private_teaching:home')

        pieces = exam.pieces.all().order_by('piece_number')

        context = {
            'exam': exam,
            'pieces': pieces,
            'generated_date': timezone.now().date(),
        }

        html_string = render_to_string('exams/exam_programme_pdf.html', context, request=request)
        pdf_file = HTML(string=html_string, base_url=request.build_absolute_uri('/')).write_pdf()

        student_slug = exam.student_name.replace(' ', '_')
        board_slug = str(exam.exam_board).replace(' ', '_').replace('(', '').replace(')', '')
        filename = f"{board_slug}_{exam.get_grade_type_display()}_Grade{exam.grade_level}_{student_slug}.pdf"

        response = HttpResponse(pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class StudentExamListView(PrivateTeachingLoginRequiredMixin, StudentProfileCompletedMixin, ListView):
    """List all exams for a student"""
    model = ExamRegistration
    template_name = 'exams/student_list.html'
    context_object_name = 'exams'
    paginate_by = 20

    def get_queryset(self):
        user = self.request.user
        return ExamRegistration.objects.filter(
            Q(student=user) | Q(child_profile__guardian=user)
        ).select_related(
            'teacher', 'subject', 'exam_board', 'child_profile'
        ).prefetch_related('pieces').order_by('-exam_date', '-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        all_exams = ExamRegistration.objects.filter(
            Q(student=user) | Q(child_profile__guardian=user)
        ).select_related('teacher', 'subject', 'exam_board', 'child_profile').prefetch_related('pieces')

        context['draft_exams'] = all_exams.filter(
            status=ExamRegistration.DRAFT
        ).order_by('-created_at')

        context['upcoming_exams'] = all_exams.filter(
            exam_date__gte=timezone.now().date(),
            status__in=[ExamRegistration.REGISTERED, ExamRegistration.SUBMITTED]
        ).order_by('exam_date')

        context['completed_exams'] = all_exams.filter(
            status=ExamRegistration.RESULTS_RECEIVED
        ).order_by('-exam_date')

        context['unpaid_exams'] = all_exams.filter(
            payment_status='pending',
            status=ExamRegistration.REGISTERED,
        ).order_by('exam_date')

        return context


class ExamPaymentView(PrivateTeachingLoginRequiredMixin, View):
    """Handle exam payment via Stripe"""

    def post(self, request, pk):
        exam = get_object_or_404(ExamRegistration, pk=pk)

        if not (request.user == exam.student or
                (exam.child_profile and request.user == exam.child_profile.guardian)):
            messages.error(request, 'You do not have permission to pay for this exam.')
            return redirect('private_teaching:home')

        if exam.is_paid:
            messages.info(request, 'This exam has already been paid for.')
            return redirect('exams:exam_detail', pk=exam.id)

        if not exam.requires_payment or exam.payment_amount <= 0:
            messages.error(request, 'No payment is required for this exam.')
            return redirect('exams:exam_detail', pk=exam.id)

        from apps.payments.stripe_service import create_checkout_session

        try:
            success_url = request.build_absolute_uri(
                reverse('exams:exam_payment_success', kwargs={'pk': exam.id})
            )
            cancel_url = request.build_absolute_uri(
                reverse('exams:exam_payment_cancel', kwargs={'pk': exam.id})
            )

            metadata = {
                'exam_id': str(exam.id),
                'student_id': str(exam.student.id),
                'teacher_id': str(exam.teacher.id),
            }

            checkout_session = create_checkout_session(
                amount=exam.payment_amount,
                student=exam.student,
                teacher=exam.teacher,
                domain='private_teaching',
                success_url=success_url,
                cancel_url=cancel_url,
                metadata=metadata,
                item_name=f'Exam Registration: {exam.display_name}',
                item_description=f'{exam.student_name} - {exam.exam_board} {exam.get_grade_type_display()} Grade {exam.grade_level}'
            )

            exam.stripe_checkout_session_id = checkout_session.id
            exam.payment_status = 'pending'
            exam.save()

            return redirect(checkout_session.url)

        except Exception as e:
            messages.error(request, f'Error creating payment session: {str(e)}')
            return redirect('exams:exam_detail', pk=exam.id)


class ExamPaymentSuccessView(BaseCheckoutSuccessView):
    """Handle successful exam payment"""
    template_name = 'core/checkout_success.html'

    def get_object_model(self):
        return ExamRegistration

    def get_object_id_kwarg(self):
        return 'pk'

    def get_redirect_url_name(self):
        return 'exams:student_exams'

    def perform_post_checkout_actions(self, exam):
        if exam.payment_status != 'completed':
            exam.payment_status = 'completed'
            exam.paid_at = timezone.now()
            exam.save(update_fields=['payment_status', 'paid_at'])

    def get_context_extras(self, exam):
        return {
            'exam': exam,
            'student_name': exam.student_name,
            'success_message': f'Payment successful! Your exam registration for {exam.display_name} is confirmed.',
            'detail_url': reverse('exams:exam_detail', kwargs={'pk': exam.id}),
            'detail_button_text': 'View Exam Details',
        }


class ExamPaymentCancelView(BaseCheckoutCancelView):
    """Handle cancelled exam payment"""
    template_name = 'core/checkout_cancel.html'

    def get_object_model(self):
        return ExamRegistration

    def get_object_id_kwarg(self):
        return 'pk'

    def get_redirect_url_name(self):
        return 'exams:exam_detail'
