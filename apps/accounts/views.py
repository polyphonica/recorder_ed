import time

from django.core import signing
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.urls import reverse_lazy, reverse
from django.views.generic import CreateView, DetailView
from django.contrib.auth.views import LoginView
from .forms import CustomUserCreationForm, TeacherSignupForm, UserProfileForm, ChildProfileForm, AccountTransferForm
from .models import UserProfile, ChildProfile
from .email_verification import send_verification_email
from apps.core.turnstile import ERROR_MESSAGE as TURNSTILE_ERROR_MESSAGE, verify_turnstile
from django.db import transaction
from apps.teacher_applications.models import TeacherApplication, TeacherOnboarding
from apps.teacher_applications.notifications import teacher_signup_token
from django.contrib.auth.tokens import default_token_generator
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode, url_has_allowed_host_and_scheme
from django.utils.encoding import force_bytes


def safe_next_url(request, url):
    """url if it is a safe place on this site to send the user, else None."""
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return url
    return None


class CustomLoginView(LoginView):
    """
    Custom login view that redirects users based on their role:
    - Staff members → Admin Portal Dashboard
    - Instructors → Domain Selector
    - Students → Domain Selector
    """
    def dispatch(self, request, *args, **kwargs):
        # If user is already authenticated, redirect them away from login page
        if request.user.is_authenticated:
            return redirect(self.get_redirect_url() or self.get_redirect_url_for_authenticated_user())
        return super().dispatch(request, *args, **kwargs)

    def get_redirect_url_for_authenticated_user(self):
        """Determine where to redirect already-authenticated users"""
        if self.request.user.is_staff:
            return reverse('admin_portal:dashboard')

        # Redirect all non-staff users to domain selector
        return reverse('domain_selector')

    def get_success_url(self):
        # Check if user is staff
        if self.request.user.is_staff:
            return reverse('admin_portal:dashboard')

        # Back to the page that asked them to log in (e.g. a play-along)
        next_url = self.get_redirect_url()
        if next_url:
            return next_url

        # Redirect all non-staff users to domain selector
        return reverse('domain_selector')


class SignUpView(CreateView):
    form_class = CustomUserCreationForm
    template_name = 'registration/signup.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['form_token'] = signing.dumps(time.time())
        return context

    def post(self, request, *args, **kwargs):
        # Honeypot: bots fill the hidden website field, humans don't
        if request.POST.get('website'):
            return self._fake_success()

        # Time check: reject submissions that arrive under 5 seconds after page load
        try:
            load_time = signing.loads(request.POST.get('form_loaded_at', ''), max_age=3600)
            too_fast = (time.time() - load_time) < 5
        except signing.BadSignature:
            too_fast = True
        if too_fast:
            return self._fake_success()

        return super().post(request, *args, **kwargs)

    def _fake_success(self):
        """Show bots the normal success screen without creating an account"""
        messages.success(
            self.request,
            'Account created successfully! We sent a verification email. '
            'Please check your inbox and click the verification link to complete your registration.',
            extra_tags='signup_success'
        )
        return redirect(self.get_success_url())

    def get_success_url(self):
        # Redirect back to signup page to show success message
        return reverse_lazy('accounts:signup')

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.object

        # Get account type
        account_type = form.cleaned_data.get('account_type')

        # Update user model with name
        user.first_name = form.cleaned_data.get('first_name', '')
        user.last_name = form.cleaned_data.get('last_name', '')
        user.save()

        # Update profile with personal information
        profile = user.profile
        profile.first_name = form.cleaned_data.get('first_name', '')
        profile.last_name = form.cleaned_data.get('last_name', '')
        profile.phone = form.cleaned_data.get('phone', '')

        # Set role flags based on account type
        if account_type == 'parent_guardian':
            # Parent/guardian account
            profile.is_guardian = True
            profile.is_student = False

            # Save address information
            profile.address_line_1 = form.cleaned_data.get('address_line_1', '')
            profile.address_line_2 = form.cleaned_data.get('address_line_2', '')
            profile.city = form.cleaned_data.get('city', '')
            profile.state_province = form.cleaned_data.get('state_province', '')
            profile.postal_code = form.cleaned_data.get('postal_code', '')
            profile.country = form.cleaned_data.get('country', '')

            profile.save()

            # Create child profile
            ChildProfile.objects.create(
                guardian=user,
                first_name=form.cleaned_data['child_first_name'],
                last_name=form.cleaned_data['child_last_name'],
                date_of_birth=form.cleaned_data['child_date_of_birth']
            )
        else:
            # Adult student account
            profile.is_guardian = False
            profile.is_student = True
            profile.save()

        # Store email in session for resend functionality
        self.request.session['pending_verification_email'] = user.email

        # Remember where they signed up from, to send them back after verifying
        next_url = safe_next_url(self.request, self.request.POST.get('next'))
        if next_url:
            self.request.session['signup_next'] = next_url
            if next_url.startswith('/playalongs/'):
                profile.signup_source = 'playalongs'
                profile.save(update_fields=['signup_source'])

        # Send verification email
        email_sent = False
        error_message = None
        try:
            send_verification_email(self.request, user)
            email_sent = True
        except Exception as e:
            # Log error and capture message
            error_message = str(e)
            print(f"Failed to send verification email: {e}")
            import traceback
            print(traceback.format_exc())

        # Show success message with email verification instructions
        if email_sent:
            messages.success(
                self.request,
                f'Account created successfully! We sent a verification email to {user.email}. '
                f'Please check your inbox and click the verification link to complete your registration.',
                extra_tags='signup_success'
            )
        else:
            messages.warning(
                self.request,
                f'Account created, but there was an issue sending the verification email: {error_message}. '
                f'You can try resending it below or contact support.',
                extra_tags='signup_success'
            )

        # Don't log the user in - they need to verify email first
        return response

@login_required
def profile_setup_view(request):
    """Initial profile setup after registration"""
    profile = request.user.profile

    if request.method == 'POST':
        form = UserProfileForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            profile = form.save(commit=False)
            profile.profile_completed = True
            profile.save()

            # Also update the User model with first_name and last_name
            user = request.user
            user.first_name = profile.first_name
            user.last_name = profile.last_name
            user.save()

            messages.success(request, 'Profile completed successfully!')
            if profile.is_teacher and profile.profile_approved_at is None:
                from apps.teacher_applications.standing import PROFILE_AWAITING_APPROVAL_MESSAGE
                messages.info(request, PROFILE_AWAITING_APPROVAL_MESSAGE)

            # Check for stored 'next' URL from signup
            next_url = safe_next_url(request, request.session.pop('signup_next', None))
            if next_url:
                return redirect(next_url)
            if profile.is_teacher:
                # New teachers carry on to the setup checklist (subjects, link, availability)
                return redirect('private_teaching:teacher_setup')
            if profile.signup_source == 'playalongs':
                # Verified in a different browser: still take them back to the library
                return redirect('playalongs:library')

            # Redirect to domain selector to choose which domain to explore
            return redirect('domain_selector')
    else:
        form = UserProfileForm(instance=profile)

    return render(request, 'accounts/profile_setup.html', {
        'form': form,
        'is_setup': True
    })

@login_required
def profile_edit_view(request):
    """Edit existing profile"""
    profile = request.user.profile
    
    if request.method == 'POST':
        form = UserProfileForm(request.POST, request.FILES, instance=profile)
        if form.is_valid():
            profile = form.save()
            
            # Also update the User model with first_name and last_name
            user = request.user
            user.first_name = profile.first_name
            user.last_name = profile.last_name
            user.save()
            
            messages.success(request, 'Profile updated successfully!')
            return redirect('accounts:profile_edit')
    else:
        form = UserProfileForm(instance=profile)
    
    return render(request, 'accounts/profile_setup.html', {
        'form': form,
        'is_setup': False
    })


class TeacherPublicProfileView(DetailView):
    """
    Public teacher profile page - no login required.
    Shows teacher bio, experience, courses, workshops, etc.
    """
    model = User
    template_name = 'accounts/teacher_profile.html'
    context_object_name = 'teacher'
    pk_url_kwarg = 'teacher_id'

    def get_queryset(self):
        # Only teachers listed publicly: completed, approved, not hidden or suspended
        from apps.teacher_applications.standing import public_teachers
        return public_teachers()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        teacher = self.object

        # Get teacher's courses (published only)
        # PERFORMANCE FIX: Add select_related and prefetch_related to avoid N+1
        try:
            from apps.courses.models import Course
            courses = Course.objects.filter(
                instructor=teacher,
                status='published'
            ).select_related('instructor').prefetch_related('topics')[:6]
            context['courses'] = courses
        except Exception:
            context['courses'] = []

        # Get teacher's workshops (published only)
        try:
            from apps.workshops.models import Workshop
            workshops = Workshop.objects.filter(
                instructor=teacher,
                status='published'
            ).select_related('category').prefetch_related('sessions')[:6]
            context['workshops'] = workshops
        except Exception:
            context['workshops'] = []

        # Check if teacher offers private lessons
        context['offers_private_lessons'] = teacher.profile.is_teacher
        from apps.private_teaching.models import TeacherStudentApplication
        user = self.request.user
        context['is_my_teacher'] = user.is_authenticated and TeacherStudentApplication.objects.filter(
            applicant=user, teacher=teacher, child_profile=None, status=TeacherStudentApplication.Status.ACCEPTED,
        ).exists()

        # For search engines: what this teacher teaches, from their Instruments Taught list
        name = teacher.get_full_name() or teacher.username
        taught = [line.strip(' •-*').split(':')[0].strip()
                  for line in (teacher.profile.instruments_taught or '').splitlines() if line.strip(' •-*')]
        context['meta_title'] = f"{name} - " + (f"{', '.join(taught[:4])} Teacher" if taught else "Music Teacher") + " | Recorder-ed"
        context['meta_description'] = (
            f"{name} teaches {', '.join(taught)}. Book lessons online or in person on RECORDER-ED."
            if taught else f"{name} is a music teacher on RECORDER-ED. Book lessons online or in person.")
        context['meta_keywords'] = ', '.join(t.lower() + ' teacher' for t in taught) + (', ' if taught else '') + 'music lessons'

        return context


@login_required
def guardian_dashboard_view(request):
    """Dashboard for guardians to manage their children"""
    if not request.user.profile.is_guardian:
        messages.error(request, 'This page is only accessible to guardian accounts.')
        return redirect('workshops:student_dashboard')

    children = request.user.children.all().order_by('first_name')

    context = {
        'children': children,
    }
    return render(request, 'accounts/guardian_dashboard.html', context)


@login_required
def add_child_view(request):
    """Add a new child to guardian account"""
    if not request.user.profile.is_guardian:
        messages.error(request, 'This page is only accessible to guardian accounts.')
        return redirect('workshops:student_dashboard')

    if request.method == 'POST':
        form = ChildProfileForm(request.POST)
        if form.is_valid():
            child = form.save(commit=False)
            child.guardian = request.user
            child.save()
            messages.success(request, f'Child profile created for {child.full_name}!')
            return redirect('accounts:guardian_dashboard')
    else:
        form = ChildProfileForm()

    return render(request, 'accounts/child_form.html', {
        'form': form,
        'title': 'Add Child Profile',
        'is_edit': False
    })


@login_required
def edit_child_view(request, child_id):
    """Edit an existing child profile"""
    child = get_object_or_404(ChildProfile, id=child_id, guardian=request.user)

    if request.method == 'POST':
        form = ChildProfileForm(request.POST, instance=child)
        if form.is_valid():
            child = form.save()
            messages.success(request, f'Child profile updated for {child.full_name}!')
            return redirect('accounts:guardian_dashboard')
    else:
        form = ChildProfileForm(instance=child)

    return render(request, 'accounts/child_form.html', {
        'form': form,
        'child': child,
        'title': f'Edit {child.full_name}',
        'is_edit': True
    })


@login_required
def delete_child_view(request, child_id):
    """Delete a child profile"""
    child = get_object_or_404(ChildProfile, id=child_id, guardian=request.user)

    if request.method == 'POST':
        child_name = child.full_name
        child.delete()
        messages.success(request, f'Child profile for {child_name} has been deleted.')
        return redirect('accounts:guardian_dashboard')

    return render(request, 'accounts/child_confirm_delete.html', {
        'child': child
    })


def transfer_account_view(request, child_id):
    """
    Transfer a child account to an adult account when they turn 18.
    Only accessible via a special link provided to guardians for 18+ children.
    """
    # SECURITY FIX: Verify guardian ownership to prevent IDOR vulnerability
    # Get the child profile and verify the logged-in user is the guardian
    child = get_object_or_404(ChildProfile, id=child_id, guardian=request.user)

    # Verify the child is 18 or older
    if not child.is_adult:
        messages.error(request, 'Account transfer is only available for students who are 18 years or older.')
        return redirect('domain_selector')

    if request.method == 'POST':
        form = AccountTransferForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                # Create new adult user account
                new_user = User.objects.create_user(
                    username=form.cleaned_data['email'],
                    email=form.cleaned_data['email'],
                    password=form.cleaned_data['password1'],
                    first_name=child.first_name,
                    last_name=child.last_name
                )

                # Update profile
                new_user.profile.phone = form.cleaned_data.get('phone', '')
                new_user.profile.is_student = True
                new_user.profile.profile_completed = True
                new_user.profile.save()

                # Move all the child's records to their own account (apps/accounts/transfer.py)
                from apps.accounts.transfer import transfer_child_records
                transfer_child_records(child, new_user)

                # Delete the child profile
                guardian_user = child.guardian
                child.delete()

                # Log the new user in
                login(request, new_user, backend='apps.core.backends.EmailBackend')

                messages.success(
                    request,
                    f'Account successfully transferred! Welcome, {new_user.first_name}. '
                    'Your account is now independent and all your learning history has been preserved.'
                )
                return redirect('workshops:student_dashboard')
    else:
        form = AccountTransferForm()

    return render(request, 'accounts/transfer_account.html', {
        'form': form,
        'child': child
    })


def signup_complete_view(request):
    """
    Page shown after successful registration.
    Tells user to check their email for verification.
    """
    return render(request, 'accounts/signup_complete.html')


def verify_email_view(request, uidb64, token):
    """
    Verify user's email address using the token sent via email.
    """
    from .email_verification import verify_token
    from django.utils import timezone

    user = verify_token(uidb64, token)

    if user is not None:
        first_verification = not user.profile.email_verified

        # Mark email as verified
        user.profile.email_verified = True
        user.profile.email_verified_at = timezone.now()
        user.profile.save()

        # Log the user in after successful verification
        login(request, user, backend='apps.core.backends.EmailBackend')

        if first_verification and user.profile.signup_source == 'playalongs':
            from apps.audioplayer.notifications import PlayalongNotificationService
            PlayalongNotificationService.send_library_welcome(user)

        messages.success(
            request,
            'Email verified successfully! Please complete your profile to get started.'
        )

        # Redirect to profile setup
        return redirect('accounts:profile_setup')
    else:
        messages.error(
            request,
            'Email verification link is invalid or has expired. Please request a new verification email.'
        )
        return redirect('accounts:login')


@login_required
def resend_verification_view(request):
    """
    Resend verification email to the logged-in user.
    """
    user = request.user

    # Check if already verified
    if user.profile.email_verified:
        messages.info(request, 'Your email is already verified.')
        return redirect('workshops:student_dashboard')

    if request.method == 'POST':
        try:
            send_verification_email(request, user)
            messages.success(
                request,
                'Verification email sent! Please check your inbox and spam folder.'
            )
        except Exception as e:
            messages.error(
                request,
                'Failed to send verification email. Please try again later or contact support.'
            )

        return redirect('workshops:student_dashboard')

    return render(request, 'accounts/resend_verification.html')


def resend_verification_public_view(request):
    """
    Public view to resend verification email (no login required).
    User provides their email address.
    """
    if request.method == 'POST':
        if not verify_turnstile(request):
            messages.error(request, TURNSTILE_ERROR_MESSAGE)
            return redirect('accounts:resend_verification_public')

        email = request.POST.get('email', '').strip()

        if not email:
            messages.error(request, 'Please provide your email address.')
            return redirect('accounts:resend_verification_public')

        try:
            user = User.objects.get(email=email)

            # Check if already verified
            if user.profile.email_verified:
                messages.info(request, 'Your email is already verified. You can log in now.')
                return redirect('accounts:login')

            # Send verification email
            send_verification_email(request, user)
            messages.success(
                request,
                f'Verification email sent to {email}! Please check your inbox and spam folder.'
            )
            return redirect('accounts:signup_complete')

        except User.DoesNotExist:
            # Don't reveal if email exists or not (security)
            messages.success(
                request,
                f'If an account exists with {email}, a verification email has been sent.'
            )
            return redirect('accounts:signup_complete')
        except Exception as e:
            messages.error(
                request,
                'Failed to send verification email. Please try again later or contact support.'
            )
            return redirect('accounts:resend_verification_public')

    return render(request, 'accounts/resend_verification_public.html')


def resend_verification_quick_view(request):
    """
    Quick resend view that uses email from session (after signup).
    Redirects back to signup page with message.
    """
    # Get email from session (stored after signup)
    email = request.session.get('pending_verification_email')

    if not email:
        messages.error(request, 'No pending verification found. Please enter your email to resend.')
        return redirect('accounts:resend_verification_public')

    try:
        user = User.objects.get(email=email)

        # Check if already verified
        if user.profile.email_verified:
            messages.info(request, 'Your email is already verified. You can log in now.')
            # Clear session
            request.session.pop('pending_verification_email', None)
            return redirect('accounts:login')

        # Send verification email
        send_verification_email(request, user)
        messages.success(
            request,
            f'Verification email resent to {email}! Please check your inbox and spam folder.',
            extra_tags='signup_success'
        )

    except User.DoesNotExist:
        messages.error(request, 'Account not found. Please sign up again.')
        request.session.pop('pending_verification_email', None)
        return redirect('accounts:signup')
    except Exception as e:
        error_message = str(e)
        messages.error(
            request,
            f'Failed to send verification email: {error_message}. Please contact support if this persists.',
            extra_tags='signup_success'
        )
        print(f"Resend verification email failed: {e}")
        import traceback
        print(traceback.format_exc())

    # Redirect back to signup page
    return redirect('accounts:signup')


def teacher_signup_view(request, token):
    """
    Teacher signup view with token validation.
    Validates signup token from approved application and creates account.
    """
    # Validate token
    token_data = teacher_signup_token.check_token(token)

    if not token_data:
        messages.error(
            request,
            'This signup link is invalid or has expired. Please contact support for assistance.'
        )
        return redirect('accounts:signup')

    # Get the application
    try:
        application = TeacherApplication.objects.get(
            id=token_data['application_id'],
            email=token_data['email'],
            status='approved'
        )
    except TeacherApplication.DoesNotExist:
        messages.error(
            request,
            'Application not found or not approved. Please contact support.'
        )
        return redirect('accounts:signup')

    # Check if user already exists with this email
    if User.objects.filter(email=application.email).exists():
        messages.warning(
            request,
            'An account with this email already exists. Please log in instead.'
        )
        return redirect('accounts:login')

    if request.method == 'POST':
        form = TeacherSignupForm(request.POST, application=application)

        if not form.is_valid():
            # Form validation failed - show errors
            messages.error(request, 'Please correct the errors below.')
        else:
            try:
                # Email, username and name come from the application
                user = form.save(commit=False)

                try:
                    with transaction.atomic():
                        # Save user
                        user.save()

                        # Link application to user
                        application.user = user
                        application.save(update_fields=['user'])

                        # Grant teacher status (refresh user to get profile created by signal)
                        user.refresh_from_db()
                        user.profile.is_teacher = True
                        if application.phone and not user.profile.phone:
                            user.profile.phone = application.phone
                        from apps.private_teaching.setup import lesson_formats_from_application
                        user.profile.lesson_formats = lesson_formats_from_application(application)
                        user.profile.save()

                except Exception as e:
                    messages.error(request, f'Error creating account: {str(e)}')
                    raise

                # Send verification email
                try:
                    send_verification_email(request, user)
                except Exception as e:
                    # Log error but don't block signup
                    print(f"Failed to send verification email: {e}")

                # Log the user in
                try:
                    # Set backend attribute for login (required when multiple backends exist)
                    user.backend = 'django.contrib.auth.backends.ModelBackend'
                    login(request, user)
                except Exception as e:
                    messages.error(request, f'Account created but login failed: {str(e)}')
                    return redirect('accounts:login')

                messages.success(
                    request,
                    f'Welcome, {user.first_name}! Your teacher account has been created. '
                    f'Please complete your profile to start creating workshops and courses. '
                    f'A verification email has been sent to {user.email}.'
                )

                # Redirect to profile setup
                return redirect('accounts:profile_setup')

            except Exception as e:
                messages.error(request, f'An unexpected error occurred: {str(e)}')
                import traceback
                print(f"Teacher signup error: {traceback.format_exc()}")
    else:
        form = TeacherSignupForm(application=application)

    context = {
        'form': form,
        'application': application,
        'email_locked': True,  # Signal to template that email shouldn't be editable
    }

    return render(request, 'accounts/teacher_signup.html', context)


def unsubscribe_workshop_emails_view(request, uidb64, token):
    """
    Unsubscribe from workshop email notifications.
    Accessible via link in emails without requiring login.
    """
    try:
        # Decode user ID
        uid = urlsafe_base64_decode(uidb64).decode()
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is not None and default_token_generator.check_token(user, token):
        # Toggle off workshop notifications
        user.profile.workshop_email_notifications = False
        user.profile.save()

        messages.success(
            request,
            'You have been unsubscribed from workshop email notifications. '
            'You can re-enable them anytime in your account settings.'
        )
    else:
        messages.error(
            request,
            'Unsubscribe link is invalid or has expired. '
            'Please log in to manage your email preferences in settings.'
        )

    # Redirect to home or login page
    if request.user.is_authenticated:
        return redirect('accounts:profile_edit')
    else:
        return redirect('domain_selector')


@login_required
def email_preferences_view(request):
    """
    Manage email notification preferences.
    """
    profile = request.user.profile

    if request.method == 'POST':
        # Update preferences
        profile.email_on_new_message = request.POST.get('email_on_new_message') == 'on'
        profile.workshop_email_notifications = request.POST.get('workshop_email_notifications') == 'on'
        profile.lesson_reminder_notifications = request.POST.get('lesson_reminder_notifications') == 'on'
        profile.save()

        messages.success(request, 'Email preferences updated successfully!')
        return redirect('accounts:email_preferences')

    context = {
        'profile': profile,
    }
    return render(request, 'accounts/email_preferences.html', context)