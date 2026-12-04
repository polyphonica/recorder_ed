from django.shortcuts import render, get_object_or_404, redirect
from django.views.generic import ListView, DetailView, CreateView, UpdateView, TemplateView, RedirectView, DeleteView, View
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib import messages
from django.conf import settings
from django.db.models import Q, Count, Avg, F, Min, Max, Sum, Exists, OuterRef, Value
from django.db.models.functions import Coalesce
from decimal import Decimal
from django.utils import timezone
from django.urls import reverse_lazy, reverse
from django.http import JsonResponse
from django.core.paginator import Paginator

from apps.core.views import (
    BaseCheckoutSuccessView, BaseCheckoutCancelView, SearchableListViewMixin,
    SuccessMessageMixin, SetUserFieldMixin, UserFilterMixin
)
from .models import (
    Workshop, WorkshopCategory, WorkshopSession,
    WorkshopRegistration, WorkshopMaterial, WorkshopInterest,
    WorkshopTermsAndConditions, TermsAcceptance, SessionEmailLog,
    WorkshopTestimonial, WorkshopCompetition, WorkshopCompetitionEntry, Venue,
)
from .forms import (
    WorkshopRegistrationForm, WorkshopForm, WorkshopSessionForm,
    BatchSessionForm, WorkshopFilterForm, WorkshopInterestForm,
    WorkshopMaterialForm, FeedbackForm, TestimonialForm,
    WorkshopCompetitionForm, CompetitionAnswerFormSet, VenueForm,
)
from .mixins import InstructorRequiredMixin
from .notifications import WorkshopInterestNotificationService
from apps.payments.voucher_service import VoucherService, VoucherValidationError
import logging

logger = logging.getLogger(__name__)


def create_terms_acceptance(registration, request_or_session_data):
    """
    Create a TermsAcceptance record for a workshop registration.

    Args:
        registration: WorkshopRegistration object
        request_or_session_data: Either a Django request object or a dict with session data
                                  containing 'terms_accepted' with version, ip_address, user_agent

    Returns:
        TermsAcceptance object or None if terms data not found
    """
    # Extract terms acceptance data
    if hasattr(request_or_session_data, 'session'):
        # It's a request object
        terms_data = request_or_session_data.session.get('terms_accepted')
        ip_address = request_or_session_data.META.get('REMOTE_ADDR', '')
        user_agent = request_or_session_data.META.get('HTTP_USER_AGENT', '')
    else:
        # It's a dict with session data
        terms_data = request_or_session_data.get('terms_accepted')
        ip_address = terms_data.get('ip_address', '') if terms_data else ''
        user_agent = terms_data.get('user_agent', '') if terms_data else ''

    if not terms_data:
        return None

    # Get the terms version
    version_number = terms_data.get('version')
    if not version_number:
        return None

    try:
        terms_version = WorkshopTermsAndConditions.objects.get(version=version_number)
    except WorkshopTermsAndConditions.DoesNotExist:
        # If specific version not found, use current version
        terms_version = WorkshopTermsAndConditions.objects.filter(is_current=True).first()
        if not terms_version:
            return None

    # Create TermsAcceptance record
    terms_acceptance = TermsAcceptance.objects.create(
        student=registration.student,
        registration=registration,
        terms_version=terms_version,
        ip_address=ip_address,
        user_agent=user_agent
    )

    return terms_acceptance


def published_workshops_queryset():
    """Base queryset of published workshops, annotated with next_session_date.

    Used by WorkshopListView; keeps the "which workshops are publicly listed,
    and when do they next run" logic in one place.
    """
    from apps.teacher_applications.standing import SUSPENDED_INSTRUCTOR
    return Workshop.objects.filter(status=Workshop.Status.PUBLISHED).exclude(**SUSPENDED_INSTRUCTOR).select_related(
        'instructor', 'category'
    ).prefetch_related('sessions').annotate(
        next_session_date=Min(
            'sessions__start_datetime',
            filter=Q(
                sessions__start_datetime__gte=timezone.now(),
                sessions__is_active=True,
                sessions__is_cancelled=False
            )
        )
    )


class WorkshopListView(SearchableListViewMixin, ListView):
    """Display list of workshops with filtering and search"""
    model = Workshop
    template_name = 'workshops/workshop_list.html'
    context_object_name = 'workshops'
    paginate_by = 12

    # Configure SearchableListViewMixin
    search_fields = ['title', 'description', 'tags']
    filter_mappings = {
        'category': 'category_id',
        'difficulty': 'difficulty_level',
        'delivery_method': 'delivery_method',
        'price': lambda qs, val: qs.filter(is_free=True) if val == 'free' else qs.filter(is_free=False) if val == 'paid' else qs,
    }
    sort_options = {
        'featured': ('-is_featured', 'next_session_date', '-created_at'),
        'next_session': ('next_session_date', '-created_at'),
        'newest': '-created_at',
        'title': 'title',
        'price_low': 'price',
        'price_high': '-price',
        'rating': '-average_rating',
    }
    default_sort = 'featured'

    def get_queryset(self):
        queryset = published_workshops_queryset()

        # Category filtering from URL kwargs
        category_slug = self.kwargs.get('category_slug')
        if category_slug:
            queryset = queryset.filter(category__slug=category_slug)

        # Apply search, filters, and sorting from mixin
        queryset = self.filter_queryset(queryset)

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Initialize filter form with GET parameters
        filter_form = WorkshopFilterForm(data=self.request.GET or None)

        context.update({
            'categories': WorkshopCategory.objects.filter(is_active=True),
            'current_category': self.kwargs.get('category_slug'),
            'search_query': self.request.GET.get('search', ''),
            'current_difficulty': self.request.GET.get('difficulty', ''),
            'current_price': self.request.GET.get('price', ''),
            'current_sort': self.request.GET.get('sort', 'featured'),
            'difficulty_choices': Workshop.DIFFICULTY_CHOICES,
            'filter_form': filter_form,
        })
        return context


class WorkshopDetailView(DetailView):
    """Detailed view of a workshop with sessions and registration info"""
    model = Workshop
    template_name = 'workshops/workshop_detail.html'
    context_object_name = 'workshop'
    
    def get_queryset(self):
        qs = Workshop.objects.select_related(
            'instructor', 'category'
        ).prefetch_related('sessions', 'materials')
        if self.request.user.is_authenticated:
            return qs.filter(
                Q(status=Workshop.Status.PUBLISHED) | Q(instructor=self.request.user)
            )
        return qs.filter(status=Workshop.Status.PUBLISHED)
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workshop = self.object
        
        # Get upcoming sessions
        upcoming_sessions = workshop.sessions.filter(
            start_datetime__gte=timezone.now(),
            is_active=True,
            is_cancelled=False
        ).order_by('start_datetime')
        
        # Add user registration info to sessions
        if self.request.user.is_authenticated:
            registrations = WorkshopRegistration.objects.filter(
                student=self.request.user,
                session__workshop=workshop,
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.WAITLISTED,
            ]  # Exclude cancelled
            ).select_related('session', 'child_profile')
            
            # The user's own booking per session, and (for parents) which children are
            # booked or already in the cart, so another child can still be booked
            reg_map = {reg.session.id: reg for reg in registrations if reg.child_profile_id is None}
            child_regs = {}
            for reg in registrations:
                if reg.child_profile_id:
                    child_regs.setdefault(reg.session.id, []).append(reg)
            children = list(self.request.user.children.all()) if self.request.user.profile.is_guardian else []
            in_cart = {}
            if children:
                from .cart import WorkshopCartManager
                cart = WorkshopCartManager(self.request).get_cart()
                if cart:
                    for item in cart.workshop_items.filter(session__workshop=workshop, child_profile__isnull=False):
                        in_cart.setdefault(item.session_id, set()).add(item.child_profile_id)

            for session in upcoming_sessions:
                session.user_registration = reg_map.get(session.id)
                session.child_registrations = child_regs.get(session.id, [])
                taken = {r.child_profile_id for r in session.child_registrations} | in_cart.get(session.id, set())
                session.unavailable_child_ids = ','.join(str(i) for i in taken)
                session.children_in_cart = [c for c in children if c.id in in_cart.get(session.id, set())]
                session.can_book_another_child = any(c.id not in taken for c in children)
        
        # Get materials accessible before session (exclude session-specific materials)
        pre_materials = workshop.materials.filter(
            access_timing__in=['pre', 'always'],
            session__isnull=True  # Only workshop-level materials, not session-specific
        ).order_by('order')
        
        # Get session-specific materials for registered user
        session_materials = []
        if self.request.user.is_authenticated:
            user_sessions = WorkshopSession.objects.filter(
                workshop=workshop,
                registrations__student=self.request.user,
                registrations__status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
            ).prefetch_related('materials', 'registrations')
            
            for session in user_sessions:
                # Get materials accessible for this session based on timing
                now = timezone.now()
                session_start = session.start_datetime
                session_end = session.end_datetime
                
                accessible_materials = []
                session_ended = now > session_end
                for material in session.materials.all():
                    # Once a session has ended, all materials are permanently accessible
                    if session_ended:
                        accessible_materials.append(material)
                        continue
                    access_rules = {
                        'always': True,
                        'pre': now < session_start,
                        'during': session_start <= now <= session_end,
                        'post': False,
                    }
                    if access_rules.get(material.access_timing, False):
                        accessible_materials.append(material)
                
                if accessible_materials:
                    session_materials.append({
                        'session': session,
                        'materials': accessible_materials
                    })
        
        # Get related workshops
        related_workshops = Workshop.objects.filter(
            category=workshop.category,
            status=Workshop.Status.PUBLISHED
        ).exclude(id=workshop.id).select_related('instructor', 'category')[:3]
        
        # If current workshop has no available sessions, prioritize similar workshops with sessions
        similar_workshops_with_sessions = []
        if not workshop.has_available_sessions:
            similar_workshops_with_sessions = Workshop.objects.filter(
                Q(category=workshop.category) | 
                Q(difficulty_level=workshop.difficulty_level) |
                Q(tags__icontains=workshop.tags.split(',')[0] if workshop.tags else ''),
                status=Workshop.Status.PUBLISHED
            ).exclude(
                id=workshop.id
            ).annotate(
                has_sessions=Count('sessions', filter=Q(
                    sessions__start_datetime__gte=timezone.now(),
                    sessions__is_active=True,
                    sessions__current_registrations__lt=F('sessions__max_participants')
                ))
            ).filter(
                has_sessions__gt=0
            ).select_related('instructor', 'category').distinct()[:4]
        
        # Check if user is registered for this workshop (for messaging button)
        user_is_registered = False
        if self.request.user.is_authenticated:
            user_is_registered = WorkshopRegistration.objects.filter(
                student=self.request.user,
                session__workshop=workshop,
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
            ).exists()

        # Get current terms for T&Cs modal
        from .models import WorkshopTermsAndConditions
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()

        # Published testimonials
        testimonials = workshop.testimonials.filter(is_published=True)

        # Campaign tag from marketing links (e.g. ?src=ars-newsletter) and a signed
        # timestamp for the interest-request form's spam check (see WorkshopInterestView.post)
        from django.core import signing
        import time
        referral_source = self.request.GET.get('src', '')
        interest_form_token = signing.dumps(time.time())

        context.update({
            'upcoming_sessions': upcoming_sessions,
            'pre_materials': pre_materials,
            'session_materials': session_materials,
            'related_workshops': related_workshops,
            'similar_workshops_with_sessions': similar_workshops_with_sessions,
            'user_is_registered': user_is_registered,
            'current_terms': current_terms,
            'testimonials': testimonials,
            'referral_source': referral_source,
            'interest_form_token': interest_form_token,
        })

        # Add cart session IDs for logged-in users
        if self.request.user.is_authenticated:
            from .cart import WorkshopCartManager
            cart_manager = WorkshopCartManager(self.request)
            cart = cart_manager.get_cart()
            if cart:
                context['cart_session_ids'] = list(
                    cart.workshop_items.values_list('session_id', flat=True)
                )
            else:
                context['cart_session_ids'] = []
        else:
            context['cart_session_ids'] = []

        return context


class WorkshopRegistrationView(LoginRequiredMixin, CreateView):
    """Register for a workshop session"""
    model = WorkshopRegistration
    form_class = WorkshopRegistrationForm
    template_name = 'workshops/workshop_register.html'
    
    def dispatch(self, request, *args, **kwargs):
        # Ensure user is authenticated FIRST
        if not request.user.is_authenticated:
            return self.handle_no_permission()
            
        self.workshop = get_object_or_404(
            Workshop, 
            slug=kwargs['workshop_slug'], 
            status=Workshop.Status.PUBLISHED
        )
        self.session = get_object_or_404(
            WorkshopSession,
            id=kwargs['session_id'],
            workshop=self.workshop,
            is_active=True
        )
        
        # Check if user already registered (now safe since user is authenticated).
        # Parents book a place per child, so for them this is checked per child in form_valid.
        self.books_for_children = request.user.profile.is_guardian and request.user.children.exists()
        existing_registration = None if self.books_for_children else WorkshopRegistration.objects.filter(
            student=request.user,
            session=self.session,
            child_profile__isnull=True,
        ).exclude(status=WorkshopRegistration.Status.CANCELLED).first()

        if existing_registration:
            if existing_registration.status == WorkshopRegistration.Status.PROMOTED:
                # Redirect promoted users to complete their payment
                messages.warning(request, 'Complete your payment to secure your workshop place.')
                return redirect('workshops:registration_confirm', registration_id=existing_registration.id)
            else:
                messages.info(request, f'You are already {existing_registration.status} for this session.')
                return redirect('workshops:detail', slug=self.workshop.slug)
        
        return super().dispatch(request, *args, **kwargs)
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['session'] = self.session
        kwargs['user'] = self.request.user
        return kwargs
    
    def form_valid(self, form):
        # Double-check user is authenticated
        if not self.request.user.is_authenticated:
            return self.handle_no_permission()

        # Create registration object
        registration = form.save(commit=False)
        registration.student = self.request.user
        registration.session = self.session
        registration.email = registration.email or getattr(self.request.user, 'email', '')

        # Handle child profile if guardian
        if self.request.user.profile.is_guardian:
            child_id = form.cleaned_data.get('child_profile')
            if child_id:
                from apps.accounts.models import ChildProfile
                try:
                    child = ChildProfile.objects.get(id=child_id, guardian=self.request.user)
                    registration.child_profile = child
                except ChildProfile.DoesNotExist:
                    messages.error(self.request, 'Invalid child selected.')
                    return redirect('workshops:detail', slug=self.workshop.slug)
                existing = WorkshopRegistration.objects.filter(
                    session=self.session, student=self.request.user, child_profile=child,
                ).exclude(status=WorkshopRegistration.Status.CANCELLED).first()
                if existing and existing.status == WorkshopRegistration.Status.PROMOTED:
                    messages.warning(self.request, 'Complete your payment to secure the workshop place.')
                    return redirect('workshops:registration_confirm', registration_id=existing.id)
                if existing:
                    messages.info(self.request, f'{child.first_name} is already {existing.get_status_display().lower()} for this session.')
                    return redirect('workshops:detail', slug=self.workshop.slug)

        # WAITLIST FLOW: If session is full, add to waitlist directly (no payment)
        if self.session.is_full:
            if self.session.waitlist_enabled:
                registration.status = WorkshopRegistration.Status.WAITLISTED
                registration.payment_status = 'not_required'  # Payment only required when promoted
                registration.save()

                student_name = registration.child_profile.full_name if registration.child_profile else 'You'
                messages.success(
                    self.request,
                    f'{student_name} {"has" if registration.child_profile else "have"} been added to the waitlist for this workshop.'
                )
                return redirect('workshops:registration_confirm', registration_id=registration.id)
            else:
                messages.error(
                    self.request,
                    'Sorry, this workshop session is full and waitlist is not available.'
                )
                return redirect('workshops:detail', slug=self.workshop.slug)

        # NORMAL FLOW: Session has capacity - use cart for payment flow
        # Store terms acceptance in session for later tracking
        from .models import WorkshopTermsAndConditions
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()
        if current_terms:
            # Store terms version and user agent for later acceptance tracking
            self.request.session['terms_accepted'] = {
                'version': current_terms.version,
                'user_agent': self.request.META.get('HTTP_USER_AGENT', ''),
                'ip_address': self.request.META.get('REMOTE_ADDR', ''),
            }

        # Get child profile ID if guardian
        child_profile_id = None
        if registration.child_profile:
            child_profile_id = str(registration.child_profile.id)

        # Add to cart with registration data
        from .cart import WorkshopCartManager
        cart_manager = WorkshopCartManager(self.request)

        # Prepare registration data
        registration_data = {
            'email': registration.email,
            'phone': registration.phone or '',
            'emergency_contact': registration.emergency_contact or '',
            'experience_level': registration.experience_level or '',
            'expectations': registration.expectations or '',
            'special_requirements': registration.special_requirements or '',
        }

        success, message = cart_manager.add_session(
            str(self.session.id),
            child_profile_id=child_profile_id,
            registration_data=registration_data
        )

        if success:
            messages.success(self.request, message)
            return redirect('workshops:cart')
        else:
            messages.error(self.request, message)
            return redirect('workshops:detail', slug=self.workshop.slug)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import WorkshopTermsAndConditions

        # Get current terms for display in modal
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()

        context.update({
            'workshop': self.workshop,
            'session': self.session,
            'is_waitlist': self.session.is_full,
            'current_terms': current_terms,
        })
        return context


class RegistrationConfirmView(LoginRequiredMixin, DetailView):
    """Confirmation page after registration"""
    model = WorkshopRegistration
    template_name = 'workshops/registration_confirm.html'
    context_object_name = 'registration'
    pk_url_kwarg = 'registration_id'
    
    def get_queryset(self):
        return WorkshopRegistration.objects.filter(
            student=self.request.user
        ).select_related('session__workshop')
    
    def post(self, request, *args, **kwargs):
        """Handle payment initiation for promoted registrations"""
        registration = self.get_object()

        if registration.status == WorkshopRegistration.Status.PROMOTED:
            # Check if workshop requires payment
            if registration.session.workshop.price > 0:
                # Set payment fields
                registration.payment_amount = registration.session.workshop.price
                registration.payment_status = 'pending'
                registration.save(update_fields=['payment_amount', 'payment_status'])

                # Create Stripe checkout session
                from apps.payments.stripe_service import create_checkout_session
                from decimal import Decimal

                try:
                    # Build success and cancel URLs
                    success_url = request.build_absolute_uri(
                        reverse('workshops:checkout_success', kwargs={'registration_id': registration.id})
                    ) + '?session_id={CHECKOUT_SESSION_ID}'
                    cancel_url = request.build_absolute_uri(
                        reverse('workshops:checkout_cancel', kwargs={'registration_id': registration.id})
                    )

                    # Prepare item details
                    session_date_str = registration.session.start_datetime.strftime("%B %d, %Y at %I:%M %p")
                    item_name = registration.session.workshop.title
                    item_description = f'Promoted from waitlist - Session on {session_date_str}'

                    # Create Stripe checkout session
                    checkout_session = create_checkout_session(
                        amount=registration.session.workshop.price,
                        student=request.user,
                        teacher=registration.session.workshop.instructor,
                        domain='workshops',
                        success_url=success_url,
                        cancel_url=cancel_url,
                        item_name=item_name,
                        item_description=item_description,
                        metadata={
                            'registration_id': str(registration.id),
                            'workshop_id': str(registration.session.workshop.id),
                            'session_id': str(registration.session.id),
                            'user_id': str(request.user.id),
                            'type': 'workshop_promotion',
                        }
                    )

                    # Save Stripe checkout session ID
                    registration.stripe_checkout_session_id = checkout_session.id
                    registration.save(update_fields=['stripe_checkout_session_id'])

                    # Redirect to Stripe checkout
                    return redirect(checkout_session.url)

                except Exception as e:
                    messages.error(request, f'Payment processing error: {str(e)}')
                    return redirect('workshops:registration_confirm', registration_id=registration.id)
            else:
                # Free workshop - complete immediately
                registration.status = WorkshopRegistration.Status.REGISTERED
                registration.payment_status = 'not_required'
                registration.save()

                # Mark the promotion as confirmed
                from django.apps import apps
                WaitlistPromotion = apps.get_model('workshops', 'WaitlistPromotion')
                promotion = WaitlistPromotion.objects.filter(
                    registration=registration,
                    confirmed_at__isnull=True
                ).first()

                if promotion:
                    promotion.confirmed_at = timezone.now()
                    promotion.save()

                # Update session registration count
                registration.session.current_registrations = registration.session.registrations.filter(
                    status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
                ).count()
                registration.session.save(update_fields=['current_registrations'])

                messages.success(request, 'Registration completed! You are now registered for the workshop.')

                # Send confirmation notification to student
                try:
                    from .notifications import WaitlistNotificationService
                    WaitlistNotificationService.send_registration_confirmed_notification(registration)
                except Exception as e:
                    print(f"Failed to send student confirmation: {e}")

                # Send notification to instructor
                try:
                    from .notifications import InstructorNotificationService
                    InstructorNotificationService.send_new_registration_notification(registration)
                except Exception as e:
                    print(f"Failed to send instructor notification: {e}")

        else:
            messages.warning(request, 'This registration cannot be completed.')

        return redirect('workshops:registration_confirm', registration_id=registration.id)


class WorkshopCheckoutSuccessView(BaseCheckoutSuccessView):
    """Handle return from Stripe after successful checkout"""
    template_name = 'workshops/checkout_success.html'

    def get_object_model(self):
        return WorkshopRegistration

    def get_object_id_kwarg(self):
        return 'registration_id'

    def get_redirect_url_name(self):
        return 'workshops:list'

    def get_object_queryset(self):
        return WorkshopRegistration.objects.select_related('session__workshop')

    def perform_post_checkout_actions(self, obj):
        """Handle promotion confirmation for waitlist promotions"""
        registration = obj

        # Check if this is a promoted registration that needs confirmation
        if registration.status == WorkshopRegistration.Status.PROMOTED and registration.payment_status == 'completed':
            # Update status to registered
            registration.status = WorkshopRegistration.Status.REGISTERED
            registration.save(update_fields=['status'])

            # Mark the promotion as confirmed
            from django.apps import apps
            WaitlistPromotion = apps.get_model('workshops', 'WaitlistPromotion')
            promotion = WaitlistPromotion.objects.filter(
                registration=registration,
                confirmed_at__isnull=True
            ).first()

            if promotion:
                promotion.confirmed_at = timezone.now()
                promotion.save()

            # Update session registration count
            registration.session.current_registrations = registration.session.registrations.filter(
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
            ).count()
            registration.session.save(update_fields=['current_registrations'])

            # Send confirmation notification to student
            try:
                from .notifications import WaitlistNotificationService
                WaitlistNotificationService.send_registration_confirmed_notification(registration)
            except Exception as e:
                print(f"Failed to send student confirmation: {e}")

            # Send notification to instructor
            try:
                from .notifications import InstructorNotificationService
                InstructorNotificationService.send_new_registration_notification(registration)
            except Exception as e:
                print(f"Failed to send instructor notification: {e}")

    def get_context_extras(self, obj):
        from apps.payments.models import VoucherRedemption
        redemption = VoucherRedemption.objects.filter(
            workshop_registration=obj
        ).select_related('voucher').first()
        return {
            'registration': obj,
            'workshop': obj.session.workshop,
            'session': obj.session,
            'voucher_code': redemption.voucher.code if redemption else '',
        }


class WorkshopCheckoutCancelView(BaseCheckoutCancelView):
    """Handle cancelled checkout"""
    template_name = 'workshops/checkout_cancel.html'

    def get_object_model(self):
        return WorkshopRegistration

    def get_object_id_kwarg(self):
        return 'registration_id'

    def get_redirect_url_name(self):
        return 'workshops:list'

    def get_object_queryset(self):
        return WorkshopRegistration.objects.select_related('session__workshop')

    def get_cancel_message(self):
        return 'Payment was cancelled. You can try again from your registrations page.'

    def get_context_extras(self, obj):
        return {
            'registration': obj,
            'workshop': obj.session.workshop,
            'session': obj.session,
        }


class SubmitFeedbackView(LoginRequiredMixin, View):
    """Allow students to submit private ratings and feedback after attending a session."""

    def post(self, request, registration_id):
        registration = get_object_or_404(
            WorkshopRegistration.objects.select_related('session__workshop'),
            id=registration_id,
            student=request.user,
        )

        if not registration.attended:
            messages.error(request, 'You can only leave feedback for sessions you have attended.')
            return redirect('workshops:my_registrations')

        form = FeedbackForm(request.POST)
        if not form.is_valid():
            messages.error(request, 'Please select a rating (1-5 stars).')
            return redirect('workshops:my_registrations')

        registration.rating = form.cleaned_data['rating']
        registration.feedback = form.cleaned_data['feedback']
        registration.save(update_fields=['rating', 'feedback'])

        # Recalculate workshop average rating
        workshop = registration.session.workshop
        avg = WorkshopRegistration.objects.filter(
            session__workshop=workshop, rating__isnull=False
        ).aggregate(avg=Avg('rating'))['avg'] or 0
        workshop.average_rating = round(avg, 2)
        workshop.save(update_fields=['average_rating'])

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'ok': True, 'rating': registration.rating})

        messages.success(request, 'Thank you for your feedback!')
        return redirect('workshops:my_registrations')


def payment_to_refund(registration):
    """
    The card payment behind a booking. Bookings paid in one checkout share a payment,
    so it may already be marked refunded by an earlier cancellation from that checkout.
    """
    from apps.payments.models import StripePayment
    if not registration.stripe_payment_intent_id:
        return None
    return StripePayment.objects.filter(
        stripe_payment_intent_id=registration.stripe_payment_intent_id,
        status__in=['completed', 'refunded'],
    ).first()


def record_refund(payment, amount, refund_id):
    """Mark the payment refunded, adding to anything already refunded from it."""
    already = payment.refund_amount if payment.status == 'refunded' and payment.refund_amount else 0
    payment.mark_refunded(refund_amount=already + amount, stripe_refund_id=refund_id)


def offer_place_to_waitlisted(registration):
    """
    A place has opened up: give it to the first person on the waitlist.

    For a free workshop they are simply registered. For a paid one they are
    promoted and emailed a link to pay within WAITLIST_PROMOTION_HOURS, the same
    as when a teacher promotes them, so nobody gets a paid place without paying.
    """
    from datetime import timedelta
    from .models import WaitlistPromotion
    from .notifications import InstructorNotificationService, WaitlistNotificationService

    if registration.session.workshop.price <= 0:
        registration.status = WorkshopRegistration.Status.REGISTERED
        registration.save(update_fields=['status'])
        try:
            WaitlistNotificationService.send_registration_confirmed_notification(registration)
            InstructorNotificationService.send_new_registration_notification(registration)
        except Exception:
            logger.exception('Failed to send waitlist registration emails for %s', registration.pk)
        return

    deadline = timezone.now() + timedelta(hours=settings.WAITLIST_PROMOTION_HOURS)
    registration.status = WorkshopRegistration.Status.PROMOTED
    registration.promoted_at = timezone.now()
    registration.promotion_expires_at = deadline
    registration.save(update_fields=['status', 'promoted_at', 'promotion_expires_at'])
    promotion = WaitlistPromotion.objects.create(registration=registration, reason='cancellation', expires_at=deadline)
    try:
        WaitlistNotificationService.send_promotion_notification(registration, promotion)
    except Exception:
        logger.exception('Failed to send waitlist promotion email for %s', registration.pk)


class RegistrationCancelView(LoginRequiredMixin, View):
    """Cancel a workshop registration"""

    def get(self, request, *args, **kwargs):
        """Handle GET request - process cancellation immediately"""
        return self._cancel_registration(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        """Handle POST request - process cancellation"""
        return self._cancel_registration(request, *args, **kwargs)

    def _cancel_registration(self, request, *args, **kwargs):
        """Common cancellation logic"""
        registration_id = kwargs.get('registration_id')

        try:
            registration = WorkshopRegistration.objects.select_related(
                'session__workshop'
            ).get(
                id=registration_id,
                student=request.user
            )
        except WorkshopRegistration.DoesNotExist:
            messages.error(request, 'Registration not found.')
            return redirect('workshops:my_registrations')

        # REFACTORING NOTE: This cancellation logic handles both individual and series cancellations.
        # Consider splitting into separate methods: _cancel_single_registration() and _cancel_series_registrations()
        # to improve readability and testability.

        # Check if this is part of a mandatory series
        is_series_cancellation = False
        series_registrations = []
        total_refund_amount = 0

        if registration.series_registration_id:
            # Get all registrations in this series
            series_registrations = list(WorkshopRegistration.objects.filter(
                series_registration_id=registration.series_registration_id,
                student=request.user
            ).select_related('session__workshop'))

            # Check if this is a mandatory series
            if series_registrations and series_registrations[0].session.workshop.require_full_series_registration:
                is_series_cancellation = True
                # Calculate total refund for the series
                for reg in series_registrations:
                    if reg.payment_status in ['paid', 'completed']:
                        total_refund_amount += reg.payment_amount

        # Determine which registrations to cancel
        registrations_to_cancel = series_registrations if is_series_cancellation else [registration]

        if registration.status in [WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.WAITLISTED]:
            # Cancel all registrations (either single or entire series)
            for reg in registrations_to_cancel:
                if reg.status == WorkshopRegistration.Status.REGISTERED:
                    # Free up a place
                    session = reg.session
                    session.current_registrations = max(0, session.current_registrations - 1)
                    session.save()

                    # Promote someone from waitlist
                    waitlisted = WorkshopRegistration.objects.filter(
                        session=session,
                        status=WorkshopRegistration.Status.WAITLISTED
                    ).order_by('registration_date').first()

                    if waitlisted:
                        offer_place_to_waitlisted(waitlisted)
                        session.current_registrations += 1
                        session.save()

                reg.status = WorkshopRegistration.Status.CANCELLED
                reg.save()

                # Send cancellation notification to instructor for each session
                try:
                    from .notifications import InstructorNotificationService
                    InstructorNotificationService.send_registration_cancelled_notification(reg)
                except Exception as e:
                    print(f"Failed to send instructor cancellation notification: {e}")

            # Check if eligible for refund (7+ days before workshop)
            from django.utils import timezone
            from datetime import timedelta

            # For series cancellations, use the earliest session date
            # For single cancellations, use the registration's session date
            earliest_session_date = min(reg.session.start_datetime for reg in registrations_to_cancel)
            days_until_workshop = (earliest_session_date - timezone.now()).days
            refund_processed = False

            print(f"[REFUND DEBUG] Days until workshop: {days_until_workshop}", flush=True)
            print(f"[REFUND DEBUG] Is series cancellation: {is_series_cancellation}", flush=True)
            print(f"[REFUND DEBUG] Total refund amount: {total_refund_amount if is_series_cancellation else registration.payment_amount}", flush=True)

            # Determine refund amount (series total or single registration). When the pupil
            # cancels, the platform fee is kept (workshop terms 3.1); a teacher cancelling
            # refunds everything (CancelSessionView).
            from apps.payments.utils import calculate_commission
            paid_amount = total_refund_amount if is_series_cancellation else (registration.payment_amount or 0)
            platform_fee, refund_amount = calculate_commission(paid_amount) if paid_amount else (0, 0)
            has_payment = registration.payment_status in ['paid', 'completed']

            if days_until_workshop >= settings.WORKSHOP_REFUND_DAYS and has_payment and refund_amount > 0:
                # Eligible for refund - process it automatically
                try:
                    from apps.payments.models import StripePayment
                    from apps.payments.stripe_service import create_refund

                    # Find the StripePayment record using payment_intent_id from registration
                    print(f"[REFUND DEBUG] Looking for StripePayment: student={request.user.email}, payment_intent={registration.stripe_payment_intent_id}", flush=True)

                    stripe_payment = None
                    if registration.stripe_payment_intent_id:
                        stripe_payment = payment_to_refund(registration)

                    print(f"[REFUND DEBUG] StripePayment found: {stripe_payment is not None}", flush=True)

                    if stripe_payment:
                        print(f"[REFUND DEBUG] Processing Stripe refund for payment_intent: {stripe_payment.stripe_payment_intent_id}", flush=True)
                        # Process refund via centralized Stripe service
                        refund = create_refund(
                            payment_intent_id=stripe_payment.stripe_payment_intent_id,
                            amount=refund_amount,
                            reason='requested_by_customer'
                        )

                        record_refund(stripe_payment, refund_amount, refund.id)

                        refund_processed = True
                        if is_series_cancellation:
                            session_count = len(registrations_to_cancel)
                            messages.success(
                                request,
                                f'You have cancelled the entire {session_count}-session series with 7 or more days notice. All sessions have been cancelled and £{refund_amount:.2f} will be refunded (the £{platform_fee:.2f} platform fee is non-refundable).'
                            )
                        else:
                            messages.success(
                                request,
                                f'You have cancelled with 7 or more days notice. Your registration has been cancelled and £{refund_amount:.2f} will be refunded (the £{platform_fee:.2f} platform fee is non-refundable).'
                            )
                    else:
                        logger.error('No payment found to refund for workshop registration %s', registration.pk)
                        messages.warning(
                            request,
                            'Your registration has been cancelled. Please contact support regarding your refund.'
                        )

                except Exception as e:
                    print(f"Failed to process automatic refund: {e}")
                    messages.warning(
                        request,
                        'Your registration has been cancelled. Please contact support regarding your refund.'
                    )
            else:
                # Not eligible for refund
                if days_until_workshop < 7:
                    if is_series_cancellation:
                        session_count = len(registrations_to_cancel)
                        messages.warning(
                            request,
                            f'Unfortunately, you have not given at least 7 days notice. The entire {session_count}-session series has been cancelled but no refund is possible.'
                        )
                    else:
                        messages.warning(
                            request,
                            'Unfortunately, you have not given at least 7 days notice to cancel your registration. Your registration has been cancelled but no refund is possible.'
                        )
                else:
                    cancel_msg = f'Your {len(registrations_to_cancel)}-session series has been cancelled.' if is_series_cancellation else 'Your registration has been cancelled.'
                    messages.success(request, cancel_msg)
        else:
            messages.error(request, 'Cannot cancel this registration.')

        return redirect('workshops:my_registrations')


class PromotionConfirmView(TemplateView):
    """Confirm waitlist promotion"""
    template_name = 'workshops/promotion_confirm.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        # Get the registration
        registration_id = kwargs.get('registration_id')
        try:
            registration = WorkshopRegistration.objects.select_related(
                'session__workshop'
            ).get(
                id=registration_id,
                promoted_at__isnull=False,
                promotion_expires_at__isnull=False
            )
            
            # Get the active promotion
            promotion = registration.promotions.filter(
                expired=False,
                confirmed_at__isnull=True
            ).first()
            
            context.update({
                'registration': registration,
                'session': registration.session,
                'workshop': registration.session.workshop,
                'promotion': promotion,
                'is_expired': registration.is_promotion_expired,
            })
            
        except WorkshopRegistration.DoesNotExist:
            context['error'] = 'Invalid or expired promotion link.'
        
        return context
    
    def post(self, request, *args, **kwargs):
        registration_id = kwargs.get('registration_id')
        
        try:
            registration = WorkshopRegistration.objects.select_related(
                'session__workshop'
            ).get(
                id=registration_id,
                promoted_at__isnull=False,
                promotion_expires_at__isnull=False
            )
            
            # Check if expired
            if registration.is_promotion_expired:
                messages.error(request, 'This promotion has expired.')
                return redirect('workshops:detail', slug=registration.session.workshop.slug)
            
            # Check if already confirmed
            promotion = registration.promotions.filter(
                expired=False,
                confirmed_at__isnull=True
            ).first()
            
            if not promotion:
                messages.info(request, 'This promotion has already been processed.')
                return redirect('workshops:detail', slug=registration.session.workshop.slug)
            
            # Confirm the promotion
            registration.confirm_promotion()
            
            # Send confirmation email
            from .notifications import WaitlistNotificationService
            WaitlistNotificationService.send_registration_confirmed_notification(registration)
            
            messages.success(
                request, 
                f'Your registration for "{registration.session.workshop.title}" has been confirmed!'
            )
            
            return redirect('workshops:registration_confirm', registration_id=registration.id)
            
        except WorkshopRegistration.DoesNotExist:
            messages.error(request, 'Invalid promotion link.')
            return redirect('workshops:list')


class DashboardRedirectView(LoginRequiredMixin, RedirectView):
    """Smart dashboard that redirects users based on their role"""
    permanent = False
    
    def get_redirect_url(self, *args, **kwargs):
        user = self.request.user
        
        # Check if user has instructor status
        if user.is_instructor():
            return reverse('workshops:instructor_dashboard')
        else:
            return reverse('workshops:student_dashboard')


class StudentDashboardView(LoginRequiredMixin, TemplateView):
    """Student dashboard showing upcoming workshops and progress"""
    template_name = 'workshops/student_dashboard.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        
        now = timezone.now()

        # Upcoming workshops - include registered and promoted (awaiting payment)
        upcoming_registrations = WorkshopRegistration.objects.filter(
            student=user,
            status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.PROMOTED],
            session__start_datetime__gte=now
        ).select_related(
            'session__workshop',
            'session__workshop__instructor'
        ).order_by('session__start_datetime')[:5]

        # Past workshops - registered or attended, session already ended
        past_registrations = WorkshopRegistration.objects.filter(
            student=user,
            status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED],
            session__start_datetime__lt=now
        ).select_related(
            'session__workshop',
            'session__workshop__instructor'
        ).order_by('-session__start_datetime')
        
        # Recent activity
        recent_registrations = WorkshopRegistration.objects.filter(
            student=user
        ).select_related('session__workshop').order_by('-registration_date')[:10]
        
        # Statistics
        total_registered = WorkshopRegistration.objects.filter(
            student=user, 
            status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
        ).count()
        
        attended = WorkshopRegistration.objects.filter(
            student=user, 
            attended=True
        ).count()
        
        context.update({
            'upcoming_registrations': upcoming_registrations,
            'past_registrations': past_registrations,
            'recent_registrations': recent_registrations,
            'now': now,
            'stats': {
                'total_registered': total_registered,
                'attended': attended,
                'completion_rate': (attended / total_registered * 100) if total_registered > 0 else 0,
            }
        })
        return context


class MyRegistrationsView(UserFilterMixin, LoginRequiredMixin, ListView):
    """List of user's workshop registrations. Uses UserFilterMixin."""
    model = WorkshopRegistration
    template_name = 'workshops/my_registrations.html'
    context_object_name = 'registrations'
    paginate_by = 20
    user_field_name = 'student'

    def get_queryset(self):
        # UserFilterMixin automatically filters by student=self.request.user
        # Show all registrations except those with pending payment
        # Cart-based registrations have payment_status='completed' after webhook processes
        return super().get_queryset().filter(
            Q(payment_status='completed') |
            Q(payment_status='not_required') |
            Q(payment_status__isnull=True)  # Legacy registrations without payment_status
        ).select_related(
            'session__workshop__instructor',
            'session__workshop__category',
            'child_profile'
        ).order_by('-paid_at', '-registration_date')  # Most recently paid first

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Add current time for date comparisons in template
        from django.utils import timezone
        context['now'] = timezone.now()

        # Calculate registration counts by status
        # PERFORMANCE FIX: Use single aggregate query instead of 3 separate counts
        from django.db.models import Count, Q
        all_registrations = self.get_queryset()
        counts = all_registrations.aggregate(
            confirmed=Count('id', filter=Q(status=WorkshopRegistration.Status.REGISTERED)),
            waitlisted=Count('id', filter=Q(status=WorkshopRegistration.Status.WAITLISTED)),
            attended=Count('id', filter=Q(attended=True))
        )
        context['confirmed_count'] = counts['confirmed']
        context['waitlisted_count'] = counts['waitlisted']
        context['attended_count'] = counts['attended']

        # REFACTORING NOTE: This grouping logic could be moved to a model manager method
        # or a separate utility function for better testability and reusability.

        # Group registrations: if they have a series_registration_id and belong to a mandatory series,
        # group them together. Otherwise, show individually.
        # PERFORMANCE FIX: Use dictionary grouping to avoid O(n²) complexity
        from collections import defaultdict

        # First pass: group by series_registration_id using dictionary (O(n))
        series_groups = defaultdict(list)
        individual_registrations = []

        for registration in context['registrations']:
            if (registration.series_registration_id and
                registration.session.workshop.is_series and
                registration.session.workshop.require_full_series_registration):
                # Add to series group
                series_groups[registration.series_registration_id].append(registration)
            else:
                # Individual registration
                individual_registrations.append(registration)

        # Second pass: create grouped structure (O(k) where k = number of series)
        grouped_registrations = []

        for series_id, series_regs in series_groups.items():
            # Sort registrations by session start time
            series_regs.sort(key=lambda r: r.session.start_datetime)
            first_reg = series_regs[0]

            series_group = {
                'is_series': True,
                'workshop': first_reg.session.workshop,
                'registrations': series_regs,
                'status': first_reg.status,
                'payment_status': first_reg.payment_status,
                'series_registration_id': series_id,
                'child_profile': first_reg.child_profile,
                'earliest_session': min((r.session for r in series_regs), key=lambda s: s.start_datetime),
                'total_paid': sum(r.payment_amount for r in series_regs if r.payment_status in ['paid', 'completed']),
            }
            grouped_registrations.append(series_group)

        # Add individual registrations
        for registration in individual_registrations:
            grouped_registrations.append({
                'is_series': False,
                'registration': registration,
            })

        context['grouped_registrations'] = grouped_registrations

        # Competition context: for each session, check for an active competition
        session_ids = [r.session_id for r in context['registrations']]
        competitions = WorkshopCompetition.objects.filter(
            session_id__in=session_ids
        ).select_related('winner')
        # Keyed by session UUID for easy template lookup via get_item filter
        competition_by_session = {c.session_id: c for c in competitions}
        context['competition_by_session'] = competition_by_session

        # Which competitions has this user already entered? Dict for template get_item lookup.
        entered_competition_ids = dict.fromkeys(
            WorkshopCompetitionEntry.objects.filter(
                competition__in=competitions,
                participant=self.request.user,
            ).values_list('competition_id', flat=True),
            True
        )
        context['entered_competition_ids'] = entered_competition_ids

        return context


class InstructorDashboardView(InstructorRequiredMixin, TemplateView):
    """Instructor dashboard with workshop management overview"""
    template_name = 'workshops/instructor_dashboard.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        
        # Workshop statistics with prefetched sessions
        from django.db.models import Prefetch, Count, Q

        workshops = Workshop.objects.filter(instructor=user).annotate(
            interest_count=Count('interest_requests', filter=Q(interest_requests__is_active=True), distinct=True)
        ).prefetch_related(
            Prefetch('sessions',
                     queryset=WorkshopSession.objects.filter(
                         start_datetime__gte=timezone.now(),
                         is_active=True
                     ).order_by('start_datetime')[:3],
                     to_attr='upcoming_sessions_list')
        ).order_by('-created_at')[:6]
        
        upcoming_sessions = WorkshopSession.objects.filter(
            workshop__instructor=user,
            start_datetime__gte=timezone.now(),
            is_active=True
        ).select_related('workshop').order_by('start_datetime')[:5]
        
        recent_registrations = WorkshopRegistration.objects.filter(
            session__workshop__instructor=user
        ).select_related('session__workshop', 'student').order_by('-registration_date')[:10]

        # Get interest requests for instructor's workshops
        interest_requests = WorkshopInterest.objects.filter(
            workshop__instructor=user,
            is_active=True
        ).select_related('workshop', 'user').order_by('-created_at')[:10]

        # Get workshop interest summary (count per workshop)
        from django.db.models import Count
        workshop_interest_summary_qs = WorkshopInterest.objects.filter(
            workshop__instructor=user,
            is_active=True
        ).values('workshop__id', 'workshop__title', 'workshop__slug').annotate(
            total_interested=Count('id'),
            waiting_notification=Count('id', filter=Q(has_been_notified=False))
        ).order_by('-waiting_notification', '-total_interested')[:5]

        # Convert to list and attach timing preferences per workshop
        workshop_interest_summary = list(workshop_interest_summary_qs)
        if workshop_interest_summary:
            workshop_ids = [s['workshop__id'] for s in workshop_interest_summary]
            timing_qs = WorkshopInterest.objects.filter(
                workshop_id__in=workshop_ids,
                is_active=True
            ).values('workshop_id', 'preferred_timing').annotate(
                count=Count('id')
            ).order_by('workshop_id', '-count')
            timing_map = {}
            timing_labels = dict(WorkshopInterest.TIMING_PREFERENCES)
            for row in timing_qs:
                wid = row['workshop_id']
                if wid not in timing_map:
                    timing_map[wid] = []
                timing_map[wid].append({
                    'label': timing_labels.get(row['preferred_timing'], row['preferred_timing']),
                    'count': row['count'],
                })

            country_qs = WorkshopInterest.objects.filter(
                workshop_id__in=workshop_ids,
                is_active=True
            ).values('workshop_id', 'country').annotate(
                count=Count('id')
            ).order_by('workshop_id', '-count')
            country_map = {}
            country_labels = dict(WorkshopInterest.COUNTRY_CHOICES)
            for row in country_qs:
                wid = row['workshop_id']
                if wid not in country_map:
                    country_map[wid] = []
                country_map[wid].append({
                    'label': country_labels.get(row['country'], row['country']),
                    'count': row['count'],
                })

            for summary in workshop_interest_summary:
                summary['timing_preferences'] = timing_map.get(summary['workshop__id'], [])
                summary['country_breakdown'] = country_map.get(summary['workshop__id'], [])

        # Simple direct counts - only count active sessions
        total_sessions = WorkshopSession.objects.filter(workshop__instructor=user, is_active=True).count()
        total_registrations = WorkshopRegistration.objects.filter(session__workshop__instructor=user).count()

        # Revenue summary
        from django.db.models import Sum
        from decimal import Decimal
        paid_registrations = WorkshopRegistration.objects.filter(
            session__workshop__instructor=user,
            payment_amount__gt=0,
        ).filter(
            Q(payment_status='paid') | Q(payment_status='completed')
        )
        total_revenue = paid_registrations.aggregate(
            total=Sum('payment_amount')
        )['total'] or Decimal('0.00')

        # This month's revenue
        month_start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        month_revenue = paid_registrations.filter(
            paid_at__gte=month_start
        ).aggregate(
            total=Sum('payment_amount')
        )['total'] or Decimal('0.00')

        # Recent feedback from students
        recent_feedback = WorkshopRegistration.objects.filter(
            session__workshop__instructor=user,
            rating__isnull=False,
        ).select_related('student', 'session__workshop').order_by('-registration_date')[:10]

        context.update({
            'workshops': workshops,
            'upcoming_sessions': upcoming_sessions,
            'recent_registrations': recent_registrations,
            'recent_feedback': recent_feedback,
            'interest_requests': interest_requests,
            'workshop_interest_summary': workshop_interest_summary,
            'stats': {
                'total_workshops': len(workshops),
                'published_workshops': len([w for w in workshops if w.status == Workshop.Status.PUBLISHED]),
                'total_sessions': total_sessions,
                'total_registrations': total_registrations,
                'total_interest_requests': sum(getattr(w, 'interest_count', 0) for w in workshops),
                'total_revenue': total_revenue,
                'month_revenue': month_revenue,
            }
        })
        return context


class InstructorWorkshopsView(UserFilterMixin, InstructorRequiredMixin, ListView):
    """List of instructor's workshops. Uses UserFilterMixin."""
    model = Workshop
    template_name = 'workshops/instructor_workshops.html'
    context_object_name = 'workshops'
    paginate_by = 12
    user_field_name = 'instructor'

    def get_queryset(self):
        # UserFilterMixin automatically filters by instructor=self.request.user
        return super().get_queryset().select_related('category').prefetch_related('sessions').order_by('-created_at')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Calculate total sessions and registrations across ALL workshops
        # PERFORMANCE FIX: Use aggregate instead of sum() over queryset
        from django.db.models import Count, Q
        stats = Workshop.objects.filter(
            instructor=self.request.user
        ).aggregate(
            total_sessions=Count('sessions'),
            total_registrations=Count('sessions__registrations', filter=Q(
                sessions__registrations__status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.WAITLISTED,
            ]
            ))
        )

        context['total_sessions'] = stats['total_sessions'] or 0
        context['total_registrations'] = stats['total_registrations'] or 0

        return context


class WorkshopAIAssistView(LoginRequiredMixin, View):
    """AI assistant: extract workshop fields from a natural language description."""

    def post(self, request, *args, **kwargs):
        import json
        from anthropic import Anthropic

        description = request.POST.get('description', '').strip()
        if not description:
            return JsonResponse({'error': 'No description provided.'}, status=400)

        api_key = settings.ANTHROPIC_API_KEY
        if not api_key:
            return JsonResponse({'error': 'AI assistant is not configured.'}, status=503)

        client = Anthropic(api_key=api_key)

        prompt = f"""You are an assistant helping a recorder music teacher create a workshop listing on their education platform.

The teacher has provided some notes below. Your job is to:
1. Extract any explicit details (dates, prices, capacity, location, difficulty, delivery method)
2. Generate engaging, professional content for ALL text fields — even if the notes are brief. The teacher will review and edit before publishing.

Teacher's notes: {description}

Return a JSON object with ALL of these fields. IMPORTANT: description, short_description, learning_objectives, prerequisites, materials_needed and tags must NEVER be null — always write something appropriate for a recorder music workshop:

- title: string — a clear workshop title
- short_description: string — 1–2 sentence summary for listing cards, max 300 characters
- description: string — write 2–3 paragraphs of engaging, professional copy for the workshop listing page. Base it on the title, topic, difficulty level, and learning objectives. This field is required.
- difficulty_level: one of "beginner", "intermediate", "advanced", "mixed" — or null if impossible to infer
- duration_value: integer — or null if not mentioned
- duration_unit: one of "minutes", "hours", "days", "weeks" — or null if not mentioned
- delivery_method: one of "online", "in_person", "hybrid" — or null if not mentioned
- price: decimal number (e.g. 85.00) — or null if unspecified
- is_free: true only if explicitly stated as free; false if a price is given; null if unknown
- learning_objectives: string — 3–4 bullet points of what participants will learn
- prerequisites: string — what participants need to know or bring beforehand
- materials_needed: string — practical list of what to bring (recorder, music stand, printed parts, pencil, etc.)
- tags: string — comma-separated relevant tags (topic, style period, difficulty, instrument)
- venue_name: string — or null if not mentioned
- venue_address: string — or null if not mentioned
- venue_city: string — or null if not mentioned
- venue_postcode: string — or null if not mentioned
- max_venue_capacity: integer — or null if not mentioned
- filled_fields: array of field names you populated
- missing_fields: array of field names left as null
- summary: one sentence describing what was filled and what the teacher still needs to add

Return ONLY valid JSON with no markdown fences or explanation."""

        message = client.messages.create(
            model='claude-haiku-4-5-20251001',
            max_tokens=2500,
            messages=[{'role': 'user', 'content': prompt}],
        )

        response_text = message.content[0].text.strip()
        # Strip markdown fences if the model wrapped the JSON despite instructions
        if response_text.startswith('```'):
            response_text = response_text.split('```')[1]
            if response_text.startswith('json'):
                response_text = response_text[4:]
            response_text = response_text.strip()

        try:
            data = json.loads(response_text)
        except json.JSONDecodeError:
            return JsonResponse({'error': 'Could not parse AI response. Please try again.'}, status=500)

        return JsonResponse(data)


class SavedVenuesMixin:
    """Wizard support for saved venues: offers them in the Venue step, and saves the
    workshop's venue to the instructor's venues when "Save this venue" is ticked."""

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['saved_venues'] = [
            {'id': str(v.pk), 'label': str(v), **v.as_workshop_fields()}
            for v in Venue.objects.filter(instructor=self.request.user)
        ]
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        if form.cleaned_data.get('save_venue') and self.object.delivery_method in ('in_person', 'hybrid'):
            venue = Venue.save_from_workshop(self.object)
            if venue:
                messages.info(self.request, f'Saved "{venue.name}" to My Venues.')
        return response


class CreateWorkshopView(SavedVenuesMixin, SuccessMessageMixin, SetUserFieldMixin, LoginRequiredMixin, CreateView):
    """Create new workshop. Uses SuccessMessageMixin and SetUserFieldMixin."""
    model = Workshop
    form_class = WorkshopForm
    template_name = 'workshops/workshop_form.html'
    success_message = 'Workshop created successfully! Now add sessions to schedule when it will run.'
    user_field_name = 'instructor'

    def get_success_url(self):
        # Redirect to session management for the newly created workshop
        return reverse('workshops:manage_sessions', kwargs={'slug': self.object.slug})


class EditWorkshopView(SavedVenuesMixin, SuccessMessageMixin, UserFilterMixin, LoginRequiredMixin, UpdateView):
    """Edit existing workshop. Uses SuccessMessageMixin and UserFilterMixin."""
    model = Workshop
    form_class = WorkshopForm
    template_name = 'workshops/workshop_form.html'
    success_message = 'Workshop updated successfully!'
    user_field_name = 'instructor'

    def get_success_url(self):
        return reverse('workshops:instructor_workshops')


class VenueListView(InstructorRequiredMixin, ListView):
    """An instructor's saved venues ("My Venues")."""
    template_name = 'workshops/venue_list.html'
    context_object_name = 'venues'

    def get_queryset(self):
        return Venue.objects.filter(instructor=self.request.user)


class VenueFormViewMixin(InstructorRequiredMixin):
    model = Venue
    form_class = VenueForm
    template_name = 'workshops/venue_form.html'

    def get_queryset(self):
        return Venue.objects.filter(instructor=self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['instructor'] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.instructor = self.request.user
        messages.success(self.request, f'Saved "{form.instance.name}".')
        return super().form_valid(form)

    def get_success_url(self):
        return reverse('workshops:venue_list')


class VenueCreateView(VenueFormViewMixin, CreateView):
    pass


class VenueUpdateView(VenueFormViewMixin, UpdateView):
    pk_url_kwarg = 'venue_id'


class VenueDeleteView(InstructorRequiredMixin, View):
    def post(self, request, venue_id):
        venue = get_object_or_404(Venue, pk=venue_id, instructor=request.user)
        venue.delete()
        messages.success(request, f'Removed "{venue.name}" from My Venues. Workshops using it are unchanged.')
        return redirect('workshops:venue_list')


class DuplicateWorkshopView(LoginRequiredMixin, View):
    """Duplicate an existing workshop as a new draft, optionally with sessions and materials.

    The options come from the Duplicate dialog on the instructor's workshop list;
    the copying itself lives in duplication.py.
    """

    def post(self, request, slug):
        from .duplication import duplicate_workshop
        from .forms import DuplicateWorkshopForm

        original = get_object_or_404(Workshop, slug=slug, instructor=request.user)
        form = DuplicateWorkshopForm(request.POST)
        if not form.is_valid():
            errors = '; '.join(e for errs in form.errors.values() for e in errs)
            messages.error(request, f'Could not duplicate "{original.title}": {errors}')
            return redirect('workshops:instructor_workshops')

        data = form.cleaned_data
        new_workshop = duplicate_workshop(
            original,
            title=data['title'],
            first_session_date=data['first_session_date'],
            copy_materials=data['copy_materials'],
        )

        session_count = new_workshop.sessions.count()
        if session_count:
            detail = f' with {session_count} session{"s" if session_count != 1 else ""}'
            next_step = "Check the dates (meeting links aren't copied), then publish when ready."
            redirect_to = 'workshops:manage_sessions'
        else:
            detail = ''
            next_step = 'Review the details and add sessions, then publish when ready.'
            redirect_to = 'workshops:edit_workshop'
        messages.success(request, f'Created draft "{new_workshop.title}"{detail}. {next_step}')
        return redirect(redirect_to, slug=new_workshop.slug)


class TogglePublishView(LoginRequiredMixin, View):
    """Toggle a workshop between draft and published status."""

    def post(self, request, slug):
        workshop = get_object_or_404(Workshop, slug=slug, instructor=request.user)

        if workshop.status == Workshop.Status.PUBLISHED:
            workshop.status = Workshop.Status.DRAFT
            workshop.save(update_fields=['status'])
            messages.success(request, f'"{workshop.title}" has been unpublished.')
        else:
            workshop.status = Workshop.Status.PUBLISHED
            if not workshop.published_at:
                workshop.published_at = timezone.now()
            workshop.save(update_fields=['status', 'published_at'])
            messages.success(request, f'"{workshop.title}" is now published and visible to students.')

        return redirect('workshops:instructor_workshops')


class WorkshopDeleteView(UserFilterMixin, LoginRequiredMixin, DeleteView):
    """
    Delete a workshop. Uses UserFilterMixin for ownership verification.
    For paid workshops: Prevents deletion if sessions have registered participants (must cancel first for refunds).
    For free workshops: Allows deletion but sends cancellation notifications to participants.
    """
    model = Workshop
    template_name = 'workshops/workshop_confirm_delete.html'
    user_field_name = 'instructor'
    slug_url_kwarg = 'slug'
    slug_field = 'slug'

    def get_success_url(self):
        return reverse('workshops:instructor_workshops')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Get all sessions with their registration counts
        sessions = self.object.sessions.all()
        sessions_with_registrations = []
        paid_registrations_exist = False

        for session in sessions:
            registrations = session.registrations.filter(
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.PROMOTED,
            ]
            )
            registered_count = registrations.count()

            if registered_count > 0:
                # Check if any registrations require refund (paid registrations)
                has_paid = registrations.filter(payment_status='completed').exists()
                if has_paid:
                    paid_registrations_exist = True

                sessions_with_registrations.append({
                    'session': session,
                    'registered_count': registered_count,
                    'has_paid': has_paid
                })

        # Can only delete if workshop is free OR has no paid registrations
        context['sessions_with_registrations'] = sessions_with_registrations
        context['paid_registrations_exist'] = paid_registrations_exist
        context['is_free_workshop'] = self.object.is_free
        context['can_delete'] = not paid_registrations_exist

        return context

    def post(self, request, *args, **kwargs):
        """Override post to handle deletion with our custom logic"""
        # Get the object first (this sets self.object)
        self.object = self.get_object()

        # Call our custom delete method directly
        return self.delete(request, *args, **kwargs)

    def delete(self, request, *args, **kwargs):
        """Handle workshop deletion with registration validation and notifications"""
        self.object = self.get_object()

        # Check if any sessions have paid registrations
        paid_registrations = WorkshopRegistration.objects.filter(
            session__workshop=self.object,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.PROMOTED,
            ],
            payment_status='completed'  # PayableModel uses 'completed' not 'paid'
        )

        if paid_registrations.exists():
            messages.error(
                request,
                f'Cannot delete workshop "{self.object.title}". '
                'Please cancel all sessions with paid registrations first to ensure refunds are processed.'
            )
            return redirect('workshops:instructor_workshops')

        # Send cancellation notifications to all participants (free or unpaid registrations)
        # IMPORTANT: Convert to list() to fetch data before workshop deletion cascades
        all_registrations_query = WorkshopRegistration.objects.filter(
            session__workshop=self.object,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.PROMOTED,
            ]
        ).select_related('student', 'session', 'child_profile')

        total_reg_count = all_registrations_query.count()

        # Convert to list BEFORE filtering to preserve the data before deletion
        all_registrations = list(all_registrations_query.exclude(payment_status='completed'))

        if all_registrations:
            # Send cancellation notification to each participant
            from .notifications import StudentNotificationService

            notification_count = 0
            failed_count = 0

            for registration in all_registrations:
                try:
                    recipient_email = registration.email or registration.student.email

                    if not recipient_email:
                        failed_count += 1
                        continue

                    browse_url = StudentNotificationService.build_absolute_url('workshops:list')
                    success = StudentNotificationService.send_templated_email(
                        template_path='workshops/emails/workshop_cancelled_by_deletion.txt',
                        context={
                            'registration': registration,
                            'session': registration.session,
                            'workshop': self.object,
                            'student_name': registration.student_name,
                            'browse_url': browse_url,
                        },
                        recipient_list=[recipient_email],
                        default_subject=f'Workshop Cancelled - {self.object.title}',
                        fail_silently=True,
                        log_description=f"Workshop deletion notification to {registration.student.username}"
                    )

                    if success:
                        notification_count += 1
                    else:
                        failed_count += 1

                except Exception:
                    failed_count += 1

            if notification_count > 0:
                messages.info(
                    request,
                    f'Sent cancellation notifications to {notification_count} participant(s).'
                )

            if failed_count > 0:
                messages.warning(
                    request,
                    f'Failed to send notifications to {failed_count} participant(s). Check logs for details.'
                )

        workshop_title = self.object.title

        # Add success message before deleting
        messages.success(request, f'Workshop "{workshop_title}" has been deleted.')

        return super().delete(request, *args, **kwargs)


class ManageSessionsView(LoginRequiredMixin, TemplateView):
    """Manage workshop sessions"""
    template_name = 'workshops/manage_sessions.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self.workshop = get_object_or_404(
            Workshop, 
            slug=kwargs['slug'],
            instructor=self.request.user
        )
        
        # PERFORMANCE FIX: Annotate sessions with registration counts to avoid N+1 queries
        from django.db.models import Count, Q
        sessions = self.workshop.sessions.annotate(
            total_registrations=Count('registrations'),
            registered_count=Count('registrations', filter=Q(registrations__status=WorkshopRegistration.Status.REGISTERED)),
            waitlisted_count=Count('registrations', filter=Q(registrations__status=WorkshopRegistration.Status.WAITLISTED)),
            attended_count=Count('registrations', filter=Q(registrations__status=WorkshopRegistration.Status.ATTENDED)),
            materials_count=Count('materials', distinct=True),
        ).order_by('start_datetime')

        # Add registration statistics for each session using annotated values
        for session in sessions:
            session.registration_stats = {
                'total': session.total_registrations,
                'registered': session.registered_count,
                'waitlisted': session.waitlisted_count,
                'attended': session.attended_count,
            }
        
        # Use provided form with errors, or create a new one
        session_form = kwargs.get('session_form', WorkshopSessionForm())
        batch_form = kwargs.get('batch_form', BatchSessionForm(workshop=self.workshop))

        context.update({
            'workshop': self.workshop,
            'sessions': sessions,
            'session_form': session_form,
            'batch_form': batch_form,
        })
        return context

    def post(self, request, *args, **kwargs):
        workshop = get_object_or_404(
            Workshop,
            slug=kwargs['slug'],
            instructor=request.user
        )

        action = request.POST.get('action')

        if action == 'create_batch':
            return self._handle_batch_create(request, workshop, **kwargs)

        # Default: single session creation
        form = WorkshopSessionForm(request.POST)
        if form.is_valid():
            session = form.save(commit=False)
            session.workshop = workshop
            session.save()
            messages.success(request, 'Session created successfully!')
            return redirect('workshops:manage_sessions', slug=workshop.slug)
        else:
            messages.error(request, 'Please correct the errors below.')
            return self.render_to_response(self.get_context_data(session_form=form, **kwargs))

    def _handle_batch_create(self, request, workshop, **kwargs):
        form = BatchSessionForm(request.POST, workshop=workshop)
        if not form.is_valid():
            messages.error(request, 'Please correct the errors below.')
            return self.render_to_response(self.get_context_data(batch_form=form, **kwargs))

        session_dicts = form.generate_sessions()
        sessions = [
            WorkshopSession(workshop=workshop, **s)
            for s in session_dicts
        ]
        WorkshopSession.objects.bulk_create(sessions)
        # bulk_create skips post_save, so trigger interest emails explicitly (one per person)
        from .signals import queue_interest_notifications
        queue_interest_notifications(workshop.pk)
        messages.success(request, f'{len(sessions)} sessions created successfully!')
        return redirect('workshops:manage_sessions', slug=workshop.slug)


class DeleteSessionView(LoginRequiredMixin, View):
    """Delete a workshop session permanently. Only allowed if no registrations exist."""

    def post(self, request, session_id):
        session = get_object_or_404(
            WorkshopSession.objects.select_related('workshop'),
            id=session_id,
            workshop__instructor=request.user,
        )
        workshop = session.workshop

        # Block deletion if there are any registrations
        reg_count = session.registrations.filter(
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).count()
        if reg_count > 0:
            messages.error(
                request,
                f'Cannot delete this session — it has {reg_count} registration(s). '
                'Cancel the session instead to notify participants and process refunds.'
            )
            return redirect('workshops:manage_sessions', slug=workshop.slug)

        session_label = session.session_title or session.start_datetime.strftime('%b %d, %Y')
        session.delete()
        messages.success(request, f'Session "{session_label}" has been deleted.')
        return redirect('workshops:manage_sessions', slug=workshop.slug)


class EditSessionView(SuccessMessageMixin, LoginRequiredMixin, UpdateView):
    """Edit an existing workshop session. Uses SuccessMessageMixin."""
    model = WorkshopSession
    form_class = WorkshopSessionForm
    template_name = 'workshops/edit_session.html'
    pk_url_kwarg = 'session_id'
    success_message = 'Session updated successfully!'

    def get_queryset(self):
        # Ensure instructor can only edit their own workshop sessions
        return WorkshopSession.objects.filter(
            workshop__instructor=self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['workshop'] = self.object.workshop
        return context

    def form_valid(self, form):
        # Check if max_participants was changed
        old_max_participants = self.object.max_participants if self.object.pk else None
        response = super().form_valid(form)

        # If max_participants increased, trigger waitlist processing
        if (old_max_participants is not None and
            self.object.max_participants > old_max_participants):
            # Manually trigger the signal with update_fields
            from django.db.models.signals import post_save
            post_save.send(
                sender=WorkshopSession,
                instance=self.object,
                created=False,
                update_fields=['max_participants']
            )

        return response
    
    def get_success_url(self):
        return reverse('workshops:manage_sessions', kwargs={'slug': self.object.workshop.slug})


class CancelSessionView(LoginRequiredMixin, View):
    """Cancel a workshop session with refund processing and participant notifications."""

    def get_session(self, session_id, user):
        return get_object_or_404(
            WorkshopSession.objects.select_related('workshop'),
            id=session_id,
            workshop__instructor=user,
        )

    def _check_cancellable(self, session):
        if session.is_cancelled:
            messages.info(self.request, 'This session has already been cancelled.')
            return redirect('workshops:manage_sessions', slug=session.workshop.slug)
        if session.is_past:
            messages.error(self.request, 'Past sessions cannot be cancelled.')
            return redirect('workshops:manage_sessions', slug=session.workshop.slug)
        return None

    def get(self, request, session_id):
        session = self.get_session(session_id, request.user)

        redirect_response = self._check_cancellable(session)
        if redirect_response:
            return redirect_response

        active_registrations = session.registrations.filter(
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
            ]
        ).select_related('student', 'child_profile')

        paid_registrations = active_registrations.filter(payment_status='completed')
        total_refund = paid_registrations.aggregate(
            total=Coalesce(Sum('payment_amount'), Decimal('0.00'))
        )['total']

        return render(request, 'workshops/session_cancel_confirm.html', {
            'session': session,
            'workshop': session.workshop,
            'active_registration_count': active_registrations.count(),
            'paid_registration_count': paid_registrations.count(),
            'total_refund_amount': total_refund,
        })

    def post(self, request, session_id):
        session = self.get_session(session_id, request.user)

        redirect_response = self._check_cancellable(session)
        if redirect_response:
            return redirect_response

        cancellation_reason = request.POST.get('cancellation_reason', '').strip()
        workshop = session.workshop

        # Fetch active registrations before updating anything
        active_registrations = list(
            session.registrations.filter(
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
            ]
            ).select_related('student', 'session__workshop', 'child_profile')
        )

        # Process refunds for paid registrations
        refund_count = 0
        refund_failed_count = 0
        total_refunded = Decimal('0.00')

        for registration in active_registrations:
            if registration.payment_status in ['paid', 'completed'] and registration.payment_amount and registration.payment_amount > 0:
                try:
                    from apps.payments.models import StripePayment
                    from apps.payments.stripe_service import create_refund

                    stripe_payment = None
                    if registration.stripe_payment_intent_id:
                        stripe_payment = payment_to_refund(registration)

                    if stripe_payment:
                        refund = create_refund(
                            payment_intent_id=stripe_payment.stripe_payment_intent_id,
                            amount=registration.payment_amount,
                            reason='requested_by_customer'
                        )
                        record_refund(stripe_payment, registration.payment_amount, refund.id)
                        total_refunded += registration.payment_amount
                        refund_count += 1
                    else:
                        refund_failed_count += 1
                except Exception as e:
                    import logging
                    logger = logging.getLogger(__name__)
                    logger.error(f"Failed to refund registration {registration.id}: {e}")
                    refund_failed_count += 1

        # Cancel all active registrations
        for registration in active_registrations:
            registration.status = WorkshopRegistration.Status.CANCELLED
            registration.save(update_fields=['status'])

        # Mark session as cancelled
        session.is_cancelled = True
        session.is_active = False
        session.cancellation_reason = cancellation_reason
        session.save(update_fields=['is_cancelled', 'is_active', 'cancellation_reason'])

        # Send notification emails to all affected participants
        from .notifications import StudentNotificationService
        notification_count = 0
        notification_failed = 0

        for registration in active_registrations:
            try:
                recipient_email = registration.email or registration.student.email
                if not recipient_email:
                    notification_failed += 1
                    continue

                browse_url = StudentNotificationService.build_absolute_url('workshops:list')
                my_registrations_url = StudentNotificationService.build_absolute_url('workshops:my_registrations')

                context = {
                    'registration': registration,
                    'session': session,
                    'workshop': workshop,
                    'student_name': registration.student_name,
                    'cancellation_reason': cancellation_reason,
                    'has_refund': registration.payment_status in ['paid', 'completed'] and registration.payment_amount and registration.payment_amount > 0,
                    'refund_amount': registration.payment_amount if registration.payment_status in ['paid', 'completed'] else Decimal('0.00'),
                    'browse_workshops_url': browse_url,
                    'my_registrations_url': my_registrations_url,
                }

                success = StudentNotificationService.send_templated_email(
                    template_path='workshops/emails/session_cancelled.txt',
                    context=context,
                    recipient_list=[recipient_email],
                    default_subject=f'Session Cancelled - {workshop.title}',
                    fail_silently=True,
                    log_description=f"Session cancellation notification to {registration.student.username}"
                )

                if success:
                    notification_count += 1
                else:
                    notification_failed += 1
            except Exception:
                notification_failed += 1

        # Build user-facing messages
        session_label = session.session_title or session.start_datetime.strftime('%B %d, %Y')
        messages.success(request, f'Session "{session_label}" has been cancelled.')

        if notification_count > 0:
            messages.info(request, f'Sent cancellation notifications to {notification_count} participant(s).')
        if notification_failed > 0:
            messages.warning(request, f'Failed to notify {notification_failed} participant(s). Check logs for details.')
        if refund_count > 0:
            messages.info(request, f'Processed {refund_count} refund(s) totalling £{total_refunded:.2f}.')
        if refund_failed_count > 0:
            messages.warning(request, f'Failed to process {refund_failed_count} refund(s). These may need manual processing.')

        return redirect('workshops:manage_sessions', slug=workshop.slug)


class SessionRegistrationsView(LoginRequiredMixin, ListView):
    """View registrations for a specific session with participant management"""
    model = WorkshopRegistration
    template_name = 'workshops/session_registrations.html'
    context_object_name = 'registrations'
    paginate_by = 50
    
    def get_queryset(self):
        self.session = get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )
        
        queryset = WorkshopRegistration.objects.filter(
            session=self.session
        ).select_related('student', 'child_profile').order_by('registration_date')
        
        # Filter by status if requested
        status_filter = self.request.GET.get('status')
        if status_filter and status_filter != 'all':
            queryset = queryset.filter(status=status_filter)
            
        # Search by student name or email
        search = self.request.GET.get('search')
        if search:
            queryset = queryset.filter(
                Q(student__first_name__icontains=search) |
                Q(student__last_name__icontains=search) |
                Q(student__username__icontains=search) |
                Q(email__icontains=search)
            )
        
        return queryset
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        # Get registration statistics
        # PERFORMANCE FIX: Use single aggregate query instead of 6 separate counts
        from django.db.models import Count, Q
        stats_aggregate = WorkshopRegistration.objects.filter(session=self.session).aggregate(
            total=Count('id'),
            registered=Count('id', filter=Q(status=WorkshopRegistration.Status.REGISTERED)),
            waitlisted=Count('id', filter=Q(status=WorkshopRegistration.Status.WAITLISTED)),
            attended=Count('id', filter=Q(status=WorkshopRegistration.Status.ATTENDED)),
            no_show=Count('id', filter=Q(status=WorkshopRegistration.Status.NO_SHOW)),
            cancelled=Count('id', filter=Q(status=WorkshopRegistration.Status.CANCELLED))
        )
        stats = {
            'total': stats_aggregate['total'] or 0,
            'registered': stats_aggregate['registered'] or 0,
            'waitlisted': stats_aggregate['waitlisted'] or 0,
            'attended': stats_aggregate['attended'] or 0,
            'no_show': stats_aggregate['no_show'] or 0,
            'cancelled': stats_aggregate['cancelled'] or 0,
        }
        
        # Fetch competition for this session if it exists
        try:
            session_competition = self.session.competition
        except WorkshopCompetition.DoesNotExist:
            session_competition = None

        context.update({
            'session': self.session,
            'workshop': self.session.workshop,
            'stats': stats,
            'current_status_filter': self.request.GET.get('status', 'all'),
            'current_search': self.request.GET.get('search', ''),
            'status_choices': WorkshopRegistration.STATUS_CHOICES,
            'waitlist_info': self.session.get_waitlist_info(),
            'session_competition': session_competition,
        })
        return context
    
    def post(self, request, *args, **kwargs):
        """Handle participant status updates"""
        # Get the session object for POST requests
        self.session = get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )
        
        action = request.POST.get('bulk_action') or request.POST.get('action')  # Support both parameter names
        registration_ids = request.POST.getlist('registration_ids')
        
        if not registration_ids:
            messages.warning(request, 'No participants selected.')
            return self.get(request, *args, **kwargs)
        
        registrations = WorkshopRegistration.objects.filter(
            id__in=registration_ids,
            session__workshop__instructor=request.user
        )
        
        if action == 'mark_attended':
            count = registrations.update(status=WorkshopRegistration.Status.ATTENDED, attended=True)
            messages.success(request, f'Marked {count} participants as attended.')
        elif action == 'mark_no_show':
            count = registrations.update(status=WorkshopRegistration.Status.NO_SHOW, attended=False)
            messages.success(request, f'Marked {count} participants as no-show.')
        elif action == 'move_to_registered':
            count = registrations.update(status=WorkshopRegistration.Status.REGISTERED)
            messages.success(request, f'Moved {count} participants to registered status.')
        elif action == 'cancel_registration':
            # Process cancellations with automatic refunds
            from django.utils import timezone
            from apps.payments.models import StripePayment
            from apps.payments.stripe_service import create_refund

            cancelled_count = 0
            refunded_count = 0
            refund_errors = []

            for registration in registrations:
                # Cancel the registration
                registration.status = WorkshopRegistration.Status.CANCELLED
                registration.save()
                cancelled_count += 1

                # Check if eligible for automatic refund
                days_until_workshop = (registration.session.start_datetime - timezone.now()).days

                if days_until_workshop >= settings.WORKSHOP_REFUND_DAYS and registration.payment_status == 'completed':
                    # Eligible for refund - process it automatically
                    try:
                        if registration.stripe_payment_intent_id:
                            # Find the StripePayment record
                            stripe_payment = payment_to_refund(registration)

                            if stripe_payment:
                                # Create refund metadata
                                refund_metadata = {
                                    'registration_id': str(registration.id),
                                    'session_id': str(registration.session.id),
                                    'workshop_id': str(registration.session.workshop.id),
                                    'student_id': str(registration.student.id),
                                    'refund_type': 'instructor_cancellation',
                                }

                                # Process refund via Stripe
                                refund = create_refund(
                                    payment_intent_id=stripe_payment.stripe_payment_intent_id,
                                    amount=registration.payment_amount,
                                    reason='requested_by_customer',
                                    metadata=refund_metadata
                                )

                                # Update our record
                                record_refund(stripe_payment, registration.payment_amount, refund.id)

                                refunded_count += 1

                                # Send refund notification to student
                                try:
                                    from .notifications import StudentNotificationService
                                    StudentNotificationService.send_cancellation_with_refund_notification(
                                        registration=registration,
                                        refund_amount=registration.payment_amount
                                    )
                                except Exception as e:
                                    print(f"Failed to send refund notification: {e}")
                            else:
                                refund_errors.append(f"{registration.student.get_full_name() or registration.student.username} (no payment record)")
                        else:
                            refund_errors.append(f"{registration.student.get_full_name() or registration.student.username} (no payment intent)")

                    except Exception as e:
                        import logging
                        logger = logging.getLogger(__name__)
                        logger.error(f"Error processing refund for registration {registration.id}: {e}")
                        refund_errors.append(f"{registration.student.get_full_name() or registration.student.username} ({str(e)})")
                elif registration.payment_status == 'completed' and days_until_workshop < 7:
                    # Paid but not eligible for refund (less than 7 days notice)
                    try:
                        from .notifications import StudentNotificationService
                        StudentNotificationService.send_cancellation_no_refund_notification(
                            registration=registration,
                            reason='less_than_7_days'
                        )
                    except Exception as e:
                        print(f"Failed to send cancellation notification: {e}")
                else:
                    # Free or unpaid registration - just send cancellation notice
                    try:
                        from .notifications import StudentNotificationService
                        StudentNotificationService.send_cancellation_notification(registration)
                    except Exception as e:
                        print(f"Failed to send cancellation notification: {e}")

            # Show appropriate messages
            if cancelled_count > 0:
                messages.success(request, f'Cancelled {cancelled_count} registration(s).')

            if refunded_count > 0:
                messages.success(request, f'Processed {refunded_count} automatic refund(s).')

            if refund_errors:
                messages.warning(
                    request,
                    f'Some refunds could not be processed automatically: {", ".join(refund_errors)}. Please process manually in Stripe.'
                )
        elif action == 'promote_from_waitlist':
            # Manual promotion from waitlist - only promote selected waitlisted registrations
            waitlisted_registrations = registrations.filter(status=WorkshopRegistration.Status.WAITLISTED)
            
            if not waitlisted_registrations.exists():
                messages.warning(request, 'No waitlisted participants were selected.')
                return redirect('workshops:session_registrations', session_id=self.kwargs['session_id'])
            
            promoted_count = 0
            available_places = self.session.max_participants - self.session.registrations.filter(
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
            ).count()
            
            if available_places <= 0:
                messages.warning(request, 'No places available for promotion.')
                return redirect('workshops:session_registrations', session_id=self.kwargs['session_id'])
            
            # Promote selected waitlisted students up to available spots
            to_promote = waitlisted_registrations.order_by('waitlist_position', 'registration_date')[:available_places]
            
            for registration in to_promote:
                from django.utils import timezone
                from datetime import timedelta

                # Update registration status
                promotion_deadline = timezone.now() + timedelta(hours=settings.WAITLIST_PROMOTION_HOURS)
                registration.status = WorkshopRegistration.Status.PROMOTED
                registration.promoted_at = timezone.now()
                registration.promotion_expires_at = promotion_deadline
                registration.save()
                
                # Create promotion audit record
                from django.apps import apps
                WaitlistPromotion = apps.get_model('workshops', 'WaitlistPromotion')
                WaitlistPromotion.objects.create(
                    registration=registration,
                    promoted_by=request.user,
                    reason='manual_promotion',
                    expires_at=promotion_deadline
                )
                
                promoted_count += 1
                
                # Send notification
                from .notifications import WaitlistNotificationService
                promotion = registration.promotions.filter(
                    expired=False,
                    confirmed_at__isnull=True
                ).first()
                if promotion:
                    WaitlistNotificationService.send_promotion_notification(registration, promotion)
            
            # Update session registration count
            self.session.current_registrations = self.session.registrations.filter(
                status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.WAITLISTED,
            ]
            ).count()
            self.session.save(update_fields=['current_registrations'])
            
            if promoted_count > 0:
                messages.success(request, f'Promoted {promoted_count} participants from waitlist.')
            else:
                messages.warning(request, 'No participants could be promoted.')
                
        elif action == 'update_status':
            # Handle individual status updates (for AJAX requests)
            registration_id = request.POST.get('registration_id')
            status = request.POST.get('status')
            
            if registration_id and status:
                try:
                    registration = WorkshopRegistration.objects.get(
                        id=registration_id,
                        session__workshop__instructor=request.user
                    )
                    registration.status = status
                    if status == WorkshopRegistration.Status.ATTENDED:
                        registration.attended = True
                    elif status == WorkshopRegistration.Status.NO_SHOW:
                        registration.attended = False
                    registration.save()
                    
                    return JsonResponse({'success': True})
                except WorkshopRegistration.DoesNotExist:
                    return JsonResponse({'success': False, 'error': 'Registration not found'})
            
            return JsonResponse({'success': False, 'error': 'Invalid parameters'})
        
        return redirect('workshops:session_registrations', session_id=self.kwargs['session_id'])


class AttendanceSheetView(LoginRequiredMixin, TemplateView):
    """Generate printable attendance sheet for workshop session"""
    template_name = 'workshops/attendance_sheet.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Get session and verify instructor access
        session = get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )

        # Get all registered and attended participants (not cancelled/no-show)
        registrations = WorkshopRegistration.objects.filter(
            session=session,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.PROMOTED,
            ]
        ).select_related(
            'student',
            'student__profile',
            'child_profile'
        ).order_by('student__last_name', 'student__first_name')

        context['session'] = session
        context['registrations'] = registrations

        return context


class TakeAttendanceView(LoginRequiredMixin, View):
    """Interactive attendance check-in optimised for mobile/tablet use."""

    def _get_session(self, session_id, user):
        return get_object_or_404(
            WorkshopSession.objects.select_related('workshop'),
            id=session_id,
            workshop__instructor=user,
        )

    def _get_registrations(self, session):
        return WorkshopRegistration.objects.filter(
            session=session,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.ATTENDED,
                WorkshopRegistration.Status.PROMOTED,
            ],
        ).select_related(
            'student', 'student__profile', 'child_profile',
        ).order_by('student__last_name', 'student__first_name')

    def get(self, request, session_id):
        session = self._get_session(session_id, request.user)
        registrations = self._get_registrations(session)
        attended_count = registrations.filter(status=WorkshopRegistration.Status.ATTENDED).count()
        return render(request, 'workshops/take_attendance.html', {
            'session': session,
            'workshop': session.workshop,
            'registrations': registrations,
            'attended_count': attended_count,
            'total_count': registrations.count(),
        })

    def post(self, request, session_id):
        session = self._get_session(session_id, request.user)
        registration_id = request.POST.get('registration_id')
        new_status = request.POST.get('new_status')

        if registration_id and new_status in (
            WorkshopRegistration.Status.ATTENDED,
            WorkshopRegistration.Status.REGISTERED,
        ):
            reg = get_object_or_404(
                WorkshopRegistration,
                id=registration_id,
                session=session,
            )
            reg.status = new_status
            reg.attended = (new_status == WorkshopRegistration.Status.ATTENDED)
            reg.save(update_fields=['status', 'attended', 'updated_at'])

        # For AJAX calls return a minimal JSON response
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            from django.http import JsonResponse
            registrations = self._get_registrations(session)
            attended_count = registrations.filter(status=WorkshopRegistration.Status.ATTENDED).count()
            return JsonResponse({
                'ok': True,
                'attended_count': attended_count,
                'total_count': registrations.count(),
            })

        return redirect('workshops:take_attendance', session_id=session_id)


class WorkshopInterestView(CreateView):
    """Handle workshop interest requests — either waiting for sessions to be scheduled,
    or (anonymous, from overseas newsletter links) wanting a session at a different time."""
    model = WorkshopInterest
    form_class = WorkshopInterestForm
    template_name = 'workshops/workshop_detail.html'

    GENERIC_SUCCESS_MESSAGE = (
        'Great! We\'ve recorded your interest in this workshop. '
        'Check your email for confirmation.'
    )

    def dispatch(self, request, *args, **kwargs):
        self.workshop = get_object_or_404(Workshop, slug=kwargs['slug'], status=Workshop.Status.PUBLISHED)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        # Honeypot: bots fill the hidden website field, humans don't
        if request.POST.get('website'):
            messages.success(request, self.GENERIC_SUCCESS_MESSAGE)
            return redirect('workshops:detail', slug=self.workshop.slug)

        # Time check: reject submissions that arrive under 5 seconds after page load
        from django.core import signing
        import time
        try:
            load_time = signing.loads(request.POST.get('form_loaded_at', ''), max_age=3600)
            too_fast = (time.time() - load_time) < 5
        except signing.BadSignature:
            too_fast = True

        if too_fast:
            messages.success(request, self.GENERIC_SUCCESS_MESSAGE)
            return redirect('workshops:detail', slug=self.workshop.slug)

        return super().post(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['workshop'] = self.workshop
        kwargs['user'] = self.request.user if self.request.user.is_authenticated else None
        return kwargs

    def form_valid(self, form):
        # Check if this person already has an interest request for this workshop —
        # by account when signed in, otherwise by the email they entered.
        if self.request.user.is_authenticated:
            existing_interest = WorkshopInterest.objects.filter(
                workshop=self.workshop,
                user=self.request.user,
                is_active=True
            ).first()
        else:
            existing_interest = WorkshopInterest.objects.filter(
                workshop=self.workshop,
                user__isnull=True,
                email=form.cleaned_data['email'],
                is_active=True
            ).first()

        if existing_interest:
            messages.info(
                self.request,
                'You have already requested to be notified about this workshop. '
                'We\'ll update your preferences.'
            )
            # Update existing interest with new data
            for field in ['email', 'country', 'preferred_timing', 'experience_level',
                          'special_requests', 'notify_immediately', 'referral_source']:
                setattr(existing_interest, field, form.cleaned_data[field])
            existing_interest.save()

            # Send confirmation email for updated interest
            try:
                WorkshopInterestNotificationService.send_interest_confirmation(existing_interest)
            except Exception as e:
                # Log error but don't fail the request
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Failed to send interest confirmation email: {str(e)}")

            messages.success(
                self.request,
                'Your workshop request has been updated! Check your email for confirmation.'
            )
            return redirect('workshops:detail', slug=self.workshop.slug)

        # Create new interest request
        interest = form.save()

        # Send confirmation email for new interest
        try:
            WorkshopInterestNotificationService.send_interest_confirmation(interest)
        except Exception as e:
            # Log error but don't fail the request
            import logging
            logger = logging.getLogger(__name__)
            logger.error(f"Failed to send interest confirmation email: {str(e)}")

        messages.success(
            self.request,
            'Great! We\'ve recorded your interest in this workshop. '
            'Check your email for confirmation.'
        )
        return redirect('workshops:detail', slug=self.workshop.slug)
    
    def form_invalid(self, form):
        messages.error(
            self.request,
            'There was an error with your request. Please check the form and try again.'
        )
        return redirect('workshops:detail', slug=self.workshop.slug)
    
    def get_success_url(self):
        return reverse('workshops:detail', kwargs={'slug': self.workshop.slug})


class SessionMaterialsView(LoginRequiredMixin, TemplateView):
    """Manage materials for a specific session"""
    template_name = 'workshops/session_materials.html'
    
    def get_object(self):
        return get_object_or_404(
            WorkshopSession, 
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        session = self.get_object()
        context['session'] = session
        context['workshop'] = session.workshop
        context['materials'] = session.materials.all().order_by('order', 'title')
        
        # Add material type choices for JavaScript
        context['material_types'] = WorkshopMaterial.TYPE_CHOICES
        context['access_timings'] = WorkshopMaterial.ACCESS_CHOICES
        
        return context


class MaterialDownloadView(LoginRequiredMixin, RedirectView):
    """Handle secure material downloads for registered participants"""
    
    def get_redirect_url(self, *args, **kwargs):
        material = get_object_or_404(WorkshopMaterial, id=kwargs['material_id'])

        # Instructors always have access to their own materials
        if material.workshop.instructor == self.request.user:
            if material.file:
                return material.file.url
            elif material.external_url:
                return material.external_url
            else:
                messages.error(self.request, 'Material file not found.')
                return reverse('workshops:detail', kwargs={'slug': material.workshop.slug})

        # Check if user has access to this material
        if material.session:
            # Session-specific material - check registration
            registration = WorkshopRegistration.objects.filter(
                session=material.session,
                student=self.request.user,
                status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
            ).first()
            
            if not material.can_be_accessed_by_registration(registration):
                messages.error(self.request, 'You do not have access to this material.')
                return reverse('workshops:detail', kwargs={'slug': material.workshop.slug})
        else:
            # Workshop-level material - check if user has any registration for this workshop
            has_registration = WorkshopRegistration.objects.filter(
                session__workshop=material.workshop,
                student=self.request.user,
                status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
            ).exists()
            
            if material.requires_registration and not has_registration:
                messages.error(self.request, 'You must be registered for this workshop to access materials.')
                return reverse('workshops:detail', kwargs={'slug': material.workshop.slug})
        
        # Return file URL if accessible
        if material.file:
            return material.file.url
        elif material.external_url:
            return material.external_url
        else:
            messages.error(self.request, 'Material file not found.')
            return reverse('workshops:detail', kwargs={'slug': material.workshop.slug})


class CreateSessionMaterialView(SuccessMessageMixin, InstructorRequiredMixin, CreateView):
    """Create a new material for a session. Uses SuccessMessageMixin."""
    model = WorkshopMaterial
    form_class = WorkshopMaterialForm
    template_name = 'workshops/create_material.html'
    success_message = 'Material "{title}" has been uploaded successfully!'

    def get_session(self):
        return get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        # Set initial values for checkboxes and order
        if not kwargs.get('instance'):
            kwargs['initial'] = {
                'is_downloadable': True,
                'requires_registration': True,
                'access_timing': 'always',
                'order': 0,
            }
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        session = self.get_session()
        context['session'] = session
        context['workshop'] = session.workshop
        return context

    def form_valid(self, form):
        session = self.get_session()
        form.instance.workshop = session.workshop
        form.instance.session = session
        return super().form_valid(form)

    def form_invalid(self, form):
        """Add debugging for form errors"""
        import logging
        logger = logging.getLogger(__name__)
        logger.error(f"Material upload form errors: {form.errors}")
        messages.error(self.request, 'Please correct the errors below.')
        return super().form_invalid(form)

    def get_success_url(self):
        return reverse('workshops:session_materials', kwargs={'session_id': self.kwargs['session_id']})


class EditSessionMaterialView(SuccessMessageMixin, InstructorRequiredMixin, UpdateView):
    """Edit an existing session material. Uses SuccessMessageMixin."""
    model = WorkshopMaterial
    form_class = WorkshopMaterialForm
    template_name = 'workshops/edit_material.html'
    pk_url_kwarg = 'material_id'
    context_object_name = 'material'
    success_message = 'Material "{title}" has been updated successfully!'

    def get_queryset(self):
        return WorkshopMaterial.objects.select_related(
            'session', 'session__workshop'
        ).filter(
            session__workshop__instructor=self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['session'] = self.object.session
        context['workshop'] = self.object.workshop
        return context

    def get_success_url(self):
        return reverse('workshops:session_materials', kwargs={'session_id': self.object.session.id})


class DeleteSessionMaterialView(InstructorRequiredMixin, DeleteView):
    """Delete a session material"""
    model = WorkshopMaterial
    pk_url_kwarg = 'material_id'
    template_name = 'workshops/delete_material.html'
    
    def get_queryset(self):
        return WorkshopMaterial.objects.filter(
            session__workshop__instructor=self.request.user
        )
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['session'] = self.object.session
        context['workshop'] = self.object.workshop
        return context
    
    def delete(self, request, *args, **kwargs):
        material = self.get_object()
        session_id = material.session.id
        material_title = material.title

        # Delete the file if it exists
        if material.file:
            material.file.delete()

        # Add success message before deleting
        messages.success(
            request,
            f'Material "{material_title}" has been deleted successfully!'
        )

        return super().delete(request, *args, **kwargs)
    
    def get_success_url(self):
        return reverse('workshops:session_materials', kwargs={'session_id': self.kwargs['session_id']})


class ParticipantMaterialsView(LoginRequiredMixin, TemplateView):
    """View materials for a specific session from participant perspective"""
    template_name = 'workshops/participant_materials.html'
    
    def get_object(self):
        return get_object_or_404(
            WorkshopSession, 
            id=self.kwargs['session_id']
        )
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        session = self.get_object()
        
        # Check if user is registered for this session
        registration = WorkshopRegistration.objects.filter(
            session=session,
            student=self.request.user,
            status__in=[WorkshopRegistration.Status.REGISTERED, WorkshopRegistration.Status.ATTENDED]
        ).first()
        
        if not registration:
            messages.error(self.request, 'You are not registered for this session.')
            return context
        
        # Get accessible materials based on timing
        now = timezone.now()
        session_start = session.start_datetime
        session_end = session.end_datetime
        
        accessible_materials = []
        for material in session.materials.all().order_by('order', 'title'):
            if material.can_be_accessed_by_registration(registration):
                accessible_materials.append(material)
        
        context.update({
            'session': session,
            'workshop': session.workshop,
            'registration': registration,
            'materials': accessible_materials,
            'now': now,
            'session_start': session_start,
            'session_end': session_end,
        })

        return context


# ==================== Cart Views ====================

from django.views.generic import TemplateView, View
from .cart import WorkshopCartManager


class WorkshopCartView(LoginRequiredMixin, TemplateView):
    """Display workshop cart"""
    template_name = 'workshops/cart.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        cart_manager = WorkshopCartManager(self.request)
        context.update(cart_manager.get_cart_context())
        return context


class AddToCartView(LoginRequiredMixin, View):
    """Add workshop session to cart"""

    def post(self, request, *args, **kwargs):
        # Check if terms have been accepted (checkbox with value="true")
        # When checkbox is checked, POST will contain 'terms_accepted': 'true'
        # When unchecked, 'terms_accepted' won't be in POST at all
        terms_accepted = request.POST.get('terms_accepted')
        if not terms_accepted:
            messages.error(request, 'Please accept the Terms and Conditions before adding items to your cart.')
            next_url = request.POST.get('next', request.META.get('HTTP_REFERER', '/workshops/'))
            return redirect(next_url)

        session_id = kwargs.get('session_id')
        child_profile_id = request.POST.get('child_profile_id')
        notes = request.POST.get('notes', '')

        # Store terms acceptance in session for later tracking
        from .models import WorkshopTermsAndConditions
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()
        if current_terms:
            request.session['terms_accepted'] = {
                'version': current_terms.version,
                'user_agent': request.META.get('HTTP_USER_AGENT', ''),
                'ip_address': request.META.get('REMOTE_ADDR', ''),
            }

        cart_manager = WorkshopCartManager(request)
        success, message = cart_manager.add_session(
            session_id,
            child_profile_id=child_profile_id,
            notes=notes
        )

        if success:
            messages.success(request, message)
        else:
            messages.error(request, message)

        # Redirect back to workshop detail or cart
        next_url = request.POST.get('next', request.META.get('HTTP_REFERER', '/workshops/'))
        return redirect(next_url)


class AddSeriesToCartView(LoginRequiredMixin, View):
    """Add all sessions from a workshop series to cart at once"""

    def post(self, request, *args, **kwargs):
        # Check if terms have been accepted (checkbox with value="true")
        # When checkbox is checked, POST will contain 'terms_accepted': 'true'
        # When unchecked, 'terms_accepted' won't be in POST at all
        terms_accepted = request.POST.get('terms_accepted')
        if not terms_accepted:
            messages.error(request, 'Please accept the Terms and Conditions before adding items to your cart.')
            return redirect(request.META.get('HTTP_REFERER', '/workshops/'))

        workshop_id = kwargs.get('workshop_id')
        child_profile_id = request.POST.get('child_profile_id')
        notes = request.POST.get('notes', '')

        try:
            workshop = Workshop.objects.get(id=workshop_id, is_series=True, status=Workshop.Status.PUBLISHED)
        except Workshop.DoesNotExist:
            messages.error(request, 'Workshop series not found or not available.')
            return redirect('workshops:list')

        # Get all active upcoming sessions for this series
        sessions = workshop.series_sessions

        if not sessions.exists():
            messages.error(request, 'No sessions available for this series.')
            return redirect('workshops:detail', slug=workshop.slug)

        # Store terms acceptance in session
        from .models import WorkshopTermsAndConditions
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()
        if current_terms:
            request.session['terms_accepted'] = {
                'version': current_terms.version,
                'user_agent': request.META.get('HTTP_USER_AGENT', ''),
                'ip_address': request.META.get('REMOTE_ADDR', ''),
            }

        cart_manager = WorkshopCartManager(request)
        added_count = 0
        errors = []

        # Add each session to cart
        for session in sessions:
            success, message = cart_manager.add_session(
                str(session.id),
                child_profile_id=child_profile_id,
                notes=notes,
                is_series_purchase=True,
                series_price=workshop.series_price
            )
            if success:
                added_count += 1
            else:
                errors.append(f"{session.start_datetime.strftime('%b %d')}: {message}")

        # Show appropriate message
        if added_count == sessions.count():
            savings_msg = ""
            if workshop.has_series_discount:
                savings_msg = f" (Save £{workshop.series_savings:.2f}!)"
            messages.success(
                request,
                f'All {added_count} sessions added to cart{savings_msg}'
            )
        elif added_count > 0:
            messages.warning(
                request,
                f'{added_count} of {sessions.count()} sessions added. Some sessions could not be added: {"; ".join(errors)}'
            )
        else:
            messages.error(
                request,
                f'Could not add series to cart: {"; ".join(errors)}'
            )

        # Redirect to cart to review
        return redirect('workshops:cart')


class RemoveFromCartView(LoginRequiredMixin, View):
    """Remove workshop session from cart"""

    def post(self, request, *args, **kwargs):
        session_id = kwargs.get('session_id')
        cart_manager = WorkshopCartManager(request)

        success, message = cart_manager.remove_session(session_id, request.POST.get('child_profile_id'))

        if success:
            messages.success(request, message)
        else:
            messages.error(request, message)

        return redirect('workshops:cart')


class ClearWorkshopCartView(LoginRequiredMixin, View):
    """Clear all workshop items from cart"""

    def post(self, request, *args, **kwargs):
        cart_manager = WorkshopCartManager(request)

        success, message = cart_manager.clear_workshop_cart()

        if success:
            messages.success(request, message)
        else:
            messages.error(request, message)

        return redirect('workshops:cart')


class CheckoutSuccessView(LoginRequiredMixin, TemplateView):
    """Stripe payment successful for cart checkout.

    Includes fallback processing if webhook hasn't processed the payment yet.
    This handles race conditions and local development without webhook forwarding.
    """
    template_name = 'workshops/cart_checkout_success.html'

    def get(self, request, *args, **kwargs):
        session_id = request.GET.get('session_id')

        if session_id:
            # Check if webhook has already processed this payment
            from apps.payments.models import StripePayment
            existing_payment = StripePayment.objects.filter(
                stripe_checkout_session_id=session_id
            ).first()

            if not existing_payment:
                # Webhook hasn't processed yet - do it here as fallback
                self._process_payment_fallback(request, session_id)

        return super().get(request, *args, **kwargs)

    def _process_payment_fallback(self, request, session_id):
        """Process payment if webhook hasn't done so yet."""
        import stripe
        from decimal import Decimal
        from django.conf import settings
        from apps.payments.models import StripePayment
        from .models import WorkshopCartItem
        from .cart import WorkshopCartManager
        import uuid
        import logging

        logger = logging.getLogger(__name__)
        stripe.api_key = settings.STRIPE_SECRET_KEY

        try:
            # Retrieve the Stripe session
            session = stripe.checkout.Session.retrieve(session_id)

            # Only process if payment succeeded
            if session.payment_status != 'paid':
                logger.warning(f"Checkout session {session_id} not paid: {session.payment_status}")
                return

            metadata = session.get('metadata', {})
            cart_item_ids = metadata.get('cart_item_ids', '')

            if not cart_item_ids:
                logger.warning(f"No cart_item_ids in session {session_id} metadata")
                return

            item_ids = [id.strip() for id in cart_item_ids.split(',')]

            # Check if cart items still exist (not yet processed)
            cart_items = WorkshopCartItem.objects.filter(id__in=item_ids)
            if not cart_items.exists():
                logger.info(f"Cart items already processed for session {session_id}")
                return

            logger.info(f"Processing payment fallback for session {session_id}")

            # Calculate totals - use discounted amount if voucher was applied
            total_amount = Decimal(metadata.get('total_amount', '0'))
            original_amount = Decimal(metadata.get('original_amount', '0')) or total_amount
            platform_commission = Decimal(metadata.get('platform_commission', '0'))
            teacher_share = Decimal(metadata.get('teacher_share', '0'))

            # Calculate discount ratio for proportional pricing
            if original_amount > 0:
                discount_ratio = total_amount / original_amount
            else:
                discount_ratio = Decimal('1')

            # Create StripePayment record
            stripe_payment = StripePayment.objects.create(
                stripe_checkout_session_id=session_id,
                stripe_payment_intent_id=session.payment_intent,
                domain='workshops',
                student=request.user,
                teacher_id=metadata.get('teacher_id'),
                total_amount=total_amount,
                platform_commission=platform_commission,
                teacher_share=teacher_share,
                currency='gbp',
                status='completed',
                metadata=metadata,
            )

            # Detect mandatory series purchase
            is_mandatory_series = False
            series_registration_id = None

            if len(item_ids) > 1:
                workshops = set(item.session.workshop for item in cart_items)
                if len(workshops) == 1:
                    workshop = list(workshops)[0]
                    if workshop.is_series and workshop.require_full_series_registration:
                        is_mandatory_series = True
                        series_registration_id = uuid.uuid4()
                        series_ids = {}

            # Process each cart item
            created_registrations = []
            for cart_item in cart_items:
                # Calculate proportional discounted price for this item
                discounted_price = (cart_item.price * discount_ratio).quantize(Decimal('0.01'))

                registration = WorkshopRegistration.objects.create(
                    session=cart_item.session,
                    student=request.user,
                    email=cart_item.email or request.user.email,
                    phone=cart_item.phone or '',
                    emergency_contact=cart_item.emergency_contact or '',
                    experience_level=cart_item.experience_level or '',
                    expectations=cart_item.expectations or '',
                    special_requirements=cart_item.special_requirements or '',
                    child_profile=cart_item.child_profile,
                    status=WorkshopRegistration.Status.REGISTERED,
                    payment_status='completed',
                    payment_amount=discounted_price,
                    stripe_payment_intent_id=stripe_payment.stripe_payment_intent_id,
                    stripe_checkout_session_id=session_id,
                    paid_at=timezone.now(),
                    # One series per person: two children on the same series cancel separately
                    series_registration_id=series_ids.setdefault(cart_item.child_profile_id, uuid.uuid4()) if series_registration_id else None
                )

                # Update session registration count
                session_obj = cart_item.session
                session_obj.current_registrations = session_obj.registrations.filter(
                    status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
                ).count()
                session_obj.save(update_fields=['current_registrations'])

                created_registrations.append(registration)

                # Delete cart item
                cart_item.delete()

            # Handle voucher redemption if applicable
            voucher_id = metadata.get('voucher_id')
            if voucher_id and created_registrations:
                try:
                    from apps.payments.models import Voucher
                    voucher = Voucher.objects.get(id=voucher_id)
                    original_amount = Decimal(metadata.get('original_amount', '0'))
                    discount_amount = Decimal(metadata.get('discount_amount', '0'))
                    voucher_domain = 'workshop_series' if is_mandatory_series else 'workshops'

                    VoucherService.create_redemption(
                        voucher=voucher,
                        student=request.user,
                        domain=voucher_domain,
                        original_amount=original_amount,
                        discount_amount=discount_amount,
                        final_amount=stripe_payment.total_amount,
                        workshop_registration=created_registrations[0],
                        stripe_payment=stripe_payment
                    )
                    logger.info(f"Created VoucherRedemption for voucher {voucher.code}")
                except Exception as e:
                    logger.error(f"Error creating voucher redemption: {e}")

            # Send confirmation email
            if created_registrations and request.user.email:
                try:
                    from .notifications import StudentNotificationService
                    StudentNotificationService.send_cart_registration_confirmation(
                        request.user, created_registrations, stripe_payment.total_amount
                    )
                except Exception as e:
                    logger.error(f"Error sending confirmation email: {e}")

            logger.info(f"Successfully processed {len(created_registrations)} registrations via fallback")

        except stripe.error.StripeError as e:
            logger.error(f"Stripe error in payment fallback: {e}")
        except Exception as e:
            logger.error(f"Error in payment fallback processing: {e}")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        session_id = self.request.GET.get('session_id')
        context['session_id'] = session_id

        # Get recent registrations for this user
        recent_registrations = list(WorkshopRegistration.objects.filter(
            student=self.request.user,
            payment_status='completed'
        ).select_related('session__workshop').order_by('-paid_at')[:5])

        from apps.payments.models import VoucherRedemption
        redemptions = VoucherRedemption.objects.filter(
            workshop_registration__in=recent_registrations
        ).select_related('voucher')
        code_by_registration_id = {
            redemption.workshop_registration_id: redemption.voucher.code
            for redemption in redemptions
        }
        for registration in recent_registrations:
            registration.voucher_code = code_by_registration_id.get(registration.id, '')

        context['registrations'] = recent_registrations
        return context


class CheckoutCancelView(LoginRequiredMixin, View):
    """Stripe payment cancelled for cart checkout"""

    def get(self, request):
        messages.warning(request, 'Payment was cancelled. Your cart items are still saved.')
        return redirect('workshops:cart')


class ProcessCartPaymentView(LoginRequiredMixin, View):
    """Process workshop cart payment - create Stripe checkout session, with voucher support"""

    def post(self, request, *args, **kwargs):
        """Handle checkout submission - create Stripe checkout session"""
        from apps.payments.stripe_service import create_checkout_session
        from decimal import Decimal
        import uuid

        cart_manager = WorkshopCartManager(request)
        cart = cart_manager.get_cart()

        if not cart or cart.workshop_items.count() == 0:
            messages.error(request, 'Your cart is empty')
            return redirect('workshops:cart')

        # Get cart items
        workshop_items = cart.workshop_items.select_related(
            'session__workshop__instructor'
        ).all()

        # Calculate original total
        original_total = sum(item.total_price for item in workshop_items)

        # Get first instructor (for voucher validation and commission)
        first_teacher = workshop_items[0].session.workshop.instructor if workshop_items else None

        # Get first workshop (for voucher restriction check)
        first_workshop = workshop_items[0].session.workshop if workshop_items else None

        # Handle voucher code if provided
        voucher_code = request.POST.get('voucher_code', '').strip()
        applied_voucher = None
        discount_amount = Decimal('0.00')
        final_total = original_total

        if voucher_code:
            try:
                # Determine domain - workshop_series if all items are from same series
                domain = 'workshops'
                if workshop_items.count() > 1:
                    workshops = set(item.session.workshop for item in workshop_items)
                    if len(workshops) == 1 and first_workshop.is_series:
                        domain = 'workshop_series'

                applied_voucher = VoucherService.validate_voucher(
                    code=voucher_code,
                    student=request.user,
                    domain=domain,
                    cart_total=original_total,
                    workshop=first_workshop,
                    teacher=first_teacher
                )
                discount_amount, final_total = VoucherService.calculate_discount(
                    applied_voucher, original_total
                )
            except VoucherValidationError as e:
                messages.error(request, str(e))
                return redirect('workshops:cart')

        # Check if this is a mandatory series purchase
        is_mandatory_series = False
        series_registration_id = None

        if workshop_items.count() > 1:
            workshops = set(item.session.workshop for item in workshop_items)
            if len(workshops) == 1:
                workshop = list(workshops)[0]
                if workshop.is_series and workshop.require_full_series_registration:
                    is_mandatory_series = True
                    series_registration_id = uuid.uuid4()
                    series_ids = {}

        # Handle FREE checkout (either naturally free or 100% voucher discount)
        if final_total == Decimal('0.00'):
            # Determine voucher domain for redemption
            voucher_domain = 'workshops'
            if is_mandatory_series or (first_workshop and first_workshop.is_series):
                voucher_domain = 'workshop_series'

            # Free workshops - create registrations directly
            first_registration = None
            for item in workshop_items:
                registration = WorkshopRegistration.objects.create(
                    session=item.session,
                    student=request.user,
                    email=request.user.email,
                    child_profile=item.child_profile,
                    status=WorkshopRegistration.Status.REGISTERED,
                    payment_status='not_required' if not applied_voucher else 'completed',
                    payment_amount=0,
                    series_registration_id=series_ids.setdefault(item.child_profile_id, uuid.uuid4()) if series_registration_id else None
                )

                # Create terms acceptance record
                create_terms_acceptance(registration, request)

                if not first_registration:
                    first_registration = registration

            # Create voucher redemption if voucher was used
            if applied_voucher:
                VoucherService.create_redemption(
                    voucher=applied_voucher,
                    student=request.user,
                    domain=voucher_domain,
                    original_amount=original_total,
                    discount_amount=discount_amount,
                    final_amount=final_total,
                    request=request,
                    workshop_registration=first_registration
                )
                messages.success(request, f'Voucher {applied_voucher.code} applied! Successfully registered for workshop sessions.')
            else:
                messages.success(request, 'Successfully registered for workshop sessions!')

            # Clear cart
            cart.workshop_items.all().delete()

            return redirect('workshops:student_dashboard')

        # Paid workshops - use Stripe checkout
        try:
            # Build line items for Stripe (each workshop as separate line item)
            line_items = []
            for item in workshop_items:
                line_items.append({
                    'name': item.session.workshop.title,
                    'description': item.session.start_datetime.strftime('%b %d, %Y at %I:%M %p'),
                    'amount': item.price
                })

            # Store cart item IDs in metadata for webhook processing
            cart_item_ids = [str(item.id) for item in workshop_items]

            # Prepare metadata including terms acceptance
            metadata = {
                'cart_item_ids': ','.join(cart_item_ids),
                'item_count': len(cart_item_ids),
            }

            # Add voucher info to metadata if applied
            if applied_voucher:
                metadata['voucher_id'] = str(applied_voucher.id)
                metadata['voucher_code'] = applied_voucher.code
                metadata['original_amount'] = str(original_total)
                metadata['discount_amount'] = str(discount_amount)
                # Override total_amount with discounted amount for correct finance reporting
                metadata['total_amount'] = str(final_total)
                # Recalculate commission on discounted amount
                from apps.payments.utils import calculate_commission
                platform_commission, teacher_share = calculate_commission(final_total)
                metadata['platform_commission'] = str(platform_commission)
                metadata['teacher_share'] = str(teacher_share)

            # Include terms acceptance data if available
            terms_data = request.session.get('terms_accepted')
            if terms_data:
                metadata['terms_version'] = terms_data.get('version')
                metadata['terms_ip_address'] = terms_data.get('ip_address', '')
                metadata['terms_user_agent'] = terms_data.get('user_agent', '')

            # Get Stripe coupon ID if voucher provides partial discount
            coupon_id = None
            if applied_voucher and final_total > Decimal('0.00'):
                coupon_id = VoucherService.create_or_get_stripe_coupon(applied_voucher)

            # Create Stripe checkout session with multiple line items
            from apps.payments.stripe_service import create_checkout_session_with_items
            checkout_session = create_checkout_session_with_items(
                line_items=line_items,
                student=request.user,
                teacher=first_teacher,
                domain='workshops',
                success_url=request.build_absolute_uri(
                    reverse('workshops:cart_checkout_success')
                ) + '?session_id={CHECKOUT_SESSION_ID}',
                cancel_url=request.build_absolute_uri(
                    reverse('workshops:cart_checkout_cancel')
                ),
                metadata=metadata,
                coupon_id=coupon_id
            )

            # Redirect to Stripe
            return redirect(checkout_session.url)

        except Exception as e:
            messages.error(request, f'Payment error: {str(e)}. Please try again or contact support.')
            return redirect('workshops:cart')


class WorkshopTermsView(TemplateView):
    """Display current Workshop Terms and Conditions"""
    template_name = 'workshops/terms_and_conditions.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from .models import WorkshopTermsAndConditions

        # Get current terms
        current_terms = WorkshopTermsAndConditions.objects.filter(is_current=True).first()
        context['terms'] = current_terms

        return context


class EmailParticipantsView(LoginRequiredMixin, TemplateView):
    """Allow instructors to email participants of a workshop session"""
    template_name = 'workshops/email_participants.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Get the session
        session = get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )

        # Get all registrations for this session
        registrations = WorkshopRegistration.objects.filter(
            session=session,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).select_related('student', 'student__profile').order_by('registration_date')

        # Filter to only include students who haven't opted out
        opted_in_registrations = [
            reg for reg in registrations
            if reg.student.profile.workshop_email_notifications
        ]

        email_history = SessionEmailLog.objects.filter(session=session).order_by('-sent_at')[:20]

        context.update({
            'session': session,
            'workshop': session.workshop,
            'registrations': opted_in_registrations,
            'total_participants': len(registrations),
            'opted_in_count': len(opted_in_registrations),
            'opted_out_count': len(registrations) - len(opted_in_registrations),
            'email_history': email_history,
        })

        return context

    def post(self, request, *args, **kwargs):
        """Send email to selected participants"""
        from apps.core.notifications import BaseNotificationService
        from apps.accounts.email_utils import generate_unsubscribe_url

        # Get the session
        session = get_object_or_404(
            WorkshopSession,
            id=self.kwargs['session_id'],
            workshop__instructor=self.request.user
        )

        # Get form data
        subject = request.POST.get('subject', '').strip()
        message_body = request.POST.get('message', '').strip()
        recipient_type = request.POST.get('recipient_type', 'all')

        if not subject or not message_body:
            messages.error(request, 'Please provide both a subject and message.')
            return redirect('workshops:email_participants', session_id=session.id)

        # Get registrations to email
        registrations = WorkshopRegistration.objects.filter(
            session=session,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        ).select_related('student', 'student__profile')

        # Filter based on opt-in status
        opted_in_registrations = [
            reg for reg in registrations
            if reg.student.profile.workshop_email_notifications
        ]

        if not opted_in_registrations:
            messages.warning(request, 'No participants are opted in to receive emails.')
            return redirect('workshops:email_participants', session_id=session.id)

        # Send emails
        sent_count = 0
        failed_count = 0

        for registration in opted_in_registrations:
            try:
                recipient_email = registration.email or registration.student.email

                if not recipient_email:
                    failed_count += 1
                    continue

                # Generate unsubscribe URL
                unsubscribe_url = generate_unsubscribe_url(registration.student, request)

                # Prepare context
                context = {
                    'subject': subject,
                    'message': message_body,
                    'student_name': registration.student_name,
                    'workshop': session.workshop,
                    'session': session,
                    'instructor': request.user,
                    'instructor_name': request.user.get_full_name() or request.user.username,
                    'unsubscribe_url': unsubscribe_url,
                }

                # Send email
                success = BaseNotificationService.send_templated_email(
                    template_path='workshops/emails/instructor_message.txt',
                    context=context,
                    recipient_list=[recipient_email],
                    default_subject=subject,
                    fail_silently=False
                )

                if success:
                    sent_count += 1
                else:
                    failed_count += 1

            except Exception as e:
                import logging
                logger = logging.getLogger(__name__)
                logger.error(f"Failed to send email to {registration.student.username}: {e}")
                failed_count += 1

        # Send a copy to the instructor for their records
        if sent_count > 0 and request.user.email:
            try:
                copy_context = {
                    'subject': subject,
                    'message': message_body,
                    'student_name': 'Participant',  # Generic for the copy
                    'workshop': session.workshop,
                    'session': session,
                    'instructor': request.user,
                    'instructor_name': request.user.get_full_name() or request.user.username,
                    'unsubscribe_url': '',  # No unsubscribe for instructor copy
                    'is_instructor_copy': True,
                    'sent_count': sent_count,
                }
                BaseNotificationService.send_templated_email(
                    template_path='workshops/emails/instructor_message_copy.txt',
                    context=copy_context,
                    recipient_list=[request.user.email],
                    default_subject=f'[Copy] {subject}',
                    fail_silently=True  # Don't fail the whole operation if copy fails
                )
            except Exception:
                pass  # Silently ignore copy failures

        # Log the sent email
        if sent_count > 0:
            SessionEmailLog.objects.create(
                session=session,
                sender=request.user,
                subject=subject,
                message=message_body,
                recipient_count=sent_count,
                failed_count=failed_count,
            )

        # Show success message
        if sent_count > 0:
            messages.success(
                request,
                f'Email sent to {sent_count} participant{"s" if sent_count != 1 else ""}.'
            )
        if failed_count > 0:
            messages.warning(
                request,
                f'Failed to send to {failed_count} participant{"s" if failed_count != 1 else ""}.'
            )

        return redirect('workshops:session_registrations', session_id=session.id)


class EmailInterestedView(LoginRequiredMixin, TemplateView):
    """Allow instructors to email students who expressed interest in a workshop"""
    template_name = 'workshops/email_interested.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workshop = get_object_or_404(
            Workshop, slug=self.kwargs['slug'], instructor=self.request.user
        )
        interests = WorkshopInterest.objects.filter(
            workshop=workshop, is_active=True
        ).select_related('user').order_by('-created_at')

        # Timing preference breakdown
        from django.db.models import Count
        timing_breakdown = interests.values('preferred_timing').annotate(
            count=Count('id')
        ).order_by('-count')
        timing_labels = dict(WorkshopInterest.TIMING_PREFERENCES)
        timing_summary = [
            {'label': timing_labels.get(t['preferred_timing'], t['preferred_timing']), 'count': t['count']}
            for t in timing_breakdown
        ]

        # Country breakdown — which markets are interested in this workshop
        country_breakdown = interests.values('country').annotate(
            count=Count('id')
        ).order_by('-count')
        country_labels = dict(WorkshopInterest.COUNTRY_CHOICES)
        country_summary = [
            {'label': country_labels.get(c['country'], c['country']), 'count': c['count']}
            for c in country_breakdown
        ]

        # Referral source breakdown — which newsletter/partner link is converting
        referral_breakdown = interests.exclude(referral_source='').values('referral_source').annotate(
            count=Count('id')
        ).order_by('-count')
        referral_summary = [
            {'label': r['referral_source'], 'count': r['count']}
            for r in referral_breakdown
        ]

        context.update({
            'workshop': workshop,
            'interests': interests,
            'total_count': interests.count(),
            'timing_summary': timing_summary,
            'country_summary': country_summary,
            'referral_summary': referral_summary,
        })
        return context

    def post(self, request, *args, **kwargs):
        from apps.core.notifications import BaseNotificationService

        workshop = get_object_or_404(
            Workshop, slug=self.kwargs['slug'], instructor=request.user
        )
        subject = request.POST.get('subject', '').strip()
        message_body = request.POST.get('message', '').strip()

        if not subject or not message_body:
            messages.error(request, 'Please provide both a subject and message.')
            return redirect('workshops:email_interested', slug=workshop.slug)

        interests = WorkshopInterest.objects.filter(
            workshop=workshop, is_active=True
        ).select_related('user')

        if not interests.exists():
            messages.warning(request, 'No interested students to email.')
            return redirect('workshops:email_interested', slug=workshop.slug)

        sent_count = 0
        failed_count = 0
        seen_emails = set()

        for interest in interests:
            email = interest.email
            if not email or email in seen_emails:
                continue
            seen_emails.add(email)

            try:
                student_name = interest.user.get_full_name() if interest.user else ''
                context = {
                    'subject': subject,
                    'message': message_body,
                    'student_name': student_name or email,
                    'workshop': workshop,
                    'instructor': request.user,
                    'instructor_name': request.user.get_full_name() or request.user.username,
                    'unsubscribe_url': '',
                }
                success = BaseNotificationService.send_templated_email(
                    template_path='workshops/emails/instructor_message.txt',
                    context=context,
                    recipient_list=[email],
                    default_subject=subject,
                    fail_silently=False
                )
                if success:
                    sent_count += 1
                else:
                    failed_count += 1
            except Exception as e:
                import logging
                logging.getLogger(__name__).error(f"Failed to email interested user {email}: {e}")
                failed_count += 1

        if sent_count > 0:
            messages.success(request, f'Email sent to {sent_count} interested student{"s" if sent_count != 1 else ""}.')
        if failed_count > 0:
            messages.warning(request, f'Failed to send to {failed_count} student{"s" if failed_count != 1 else ""}.')

        return redirect('workshops:email_interested', slug=workshop.slug)


class ManageTestimonialsView(LoginRequiredMixin, TemplateView):
    """Instructor page to manage testimonials and view private feedback for a workshop."""
    template_name = 'workshops/manage_testimonials.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        workshop = get_object_or_404(Workshop, slug=self.kwargs['slug'], instructor=self.request.user)

        # All feedback (rated registrations) for this workshop
        feedback = WorkshopRegistration.objects.filter(
            session__workshop=workshop,
            rating__isnull=False,
        ).select_related('student', 'session').order_by('-registration_date')

        # Existing testimonials
        testimonials = WorkshopTestimonial.objects.filter(workshop=workshop)

        # IDs of registrations already linked to testimonials
        linked_reg_ids = set(
            testimonials.filter(registration__isnull=False).values_list('registration_id', flat=True)
        )

        context.update({
            'workshop': workshop,
            'feedback': feedback,
            'testimonials': testimonials,
            'linked_reg_ids': linked_reg_ids,
            'testimonial_form': TestimonialForm(),
        })
        return context

    def post(self, request, *args, **kwargs):
        workshop = get_object_or_404(Workshop, slug=self.kwargs['slug'], instructor=request.user)
        action = request.POST.get('action')

        if action == 'create_from_feedback':
            reg_id = request.POST.get('registration_id')
            registration = get_object_or_404(
                WorkshopRegistration, id=reg_id, session__workshop=workshop, rating__isnull=False
            )
            # Check if already linked
            if WorkshopTestimonial.objects.filter(registration=registration).exists():
                messages.info(request, 'A testimonial already exists for this feedback.')
            else:
                display_name = request.POST.get('display_name', '').strip()
                if not display_name:
                    name = registration.student.get_full_name() or registration.student.username
                    parts = name.split()
                    display_name = f'{parts[0]} {parts[-1][0]}.' if len(parts) > 1 else parts[0]

                WorkshopTestimonial.objects.create(
                    workshop=workshop,
                    registration=registration,
                    display_name=display_name,
                    quote=registration.feedback,
                    rating=registration.rating,
                )
                messages.success(request, 'Testimonial created. You can now edit and publish it.')

        elif action == 'create_manual':
            form = TestimonialForm(request.POST)
            if form.is_valid():
                testimonial = form.save(commit=False)
                testimonial.workshop = workshop
                testimonial.save()
                messages.success(request, 'Testimonial created.')
            else:
                messages.error(request, 'Please fill in all required fields.')
                return self.render_to_response(self.get_context_data(testimonial_form=form, **kwargs))

        elif action == 'delete':
            testimonial_id = request.POST.get('testimonial_id')
            testimonial = get_object_or_404(WorkshopTestimonial, id=testimonial_id, workshop=workshop)
            testimonial.delete()
            messages.success(request, 'Testimonial deleted.')

        return redirect('workshops:manage_testimonials', slug=workshop.slug)


class ToggleTestimonialView(LoginRequiredMixin, View):
    """Toggle a testimonial's published status."""

    def post(self, request, testimonial_id):
        testimonial = get_object_or_404(
            WorkshopTestimonial.objects.select_related('workshop'),
            id=testimonial_id,
            workshop__instructor=request.user,
        )
        testimonial.is_published = not testimonial.is_published
        if testimonial.is_published and not testimonial.published_at:
            testimonial.published_at = timezone.now()
        testimonial.save(update_fields=['is_published', 'published_at'])

        status = 'published' if testimonial.is_published else 'unpublished'
        messages.success(request, f'Testimonial {status}.')
        return redirect('workshops:manage_testimonials', slug=testimonial.workshop.slug)


class InstructorParticipantsView(LoginRequiredMixin, ListView):
    """
    Unified view of ALL participants across ALL instructor's workshops.
    Shows aggregated stats per participant with filtering and bulk email capabilities.
    """
    template_name = 'workshops/instructor_participants.html'
    context_object_name = 'participants'
    paginate_by = 50

    def get_queryset(self):
        """
        Aggregate participant data by unique student email.
        Returns dict-like objects with participant stats.
        """
        from apps.payments.models import VoucherRedemption

        # Base queryset: all registrations for instructor's workshops with active statuses
        base_qs = WorkshopRegistration.objects.filter(
            session__workshop__instructor=self.request.user,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        )

        # Subquery to check if student has any voucher redemptions for this instructor's workshops
        voucher_subquery = VoucherRedemption.objects.filter(
            student_id=OuterRef('student__id'),
            workshop_registration__session__workshop__instructor=self.request.user
        )

        # Aggregate by student
        queryset = base_qs.values(
            'student__id',
            'student__email',
            'student__first_name',
            'student__last_name',
            'student__username',
        ).annotate(
            total_sessions=Count('id', distinct=True),
            unique_workshops=Count('session__workshop', distinct=True),
            total_spent=Coalesce(
                Sum('payment_amount', filter=Q(payment_status='completed')),
                Value(Decimal('0.00'))
            ),
            last_session_date=Max('session__start_datetime'),
            first_registration_date=Min('registration_date'),
            has_used_voucher=Exists(voucher_subquery),
        ).order_by('-last_session_date')

        # Apply filters
        queryset = self._apply_filters(queryset)

        return queryset

    def _apply_filters(self, queryset):
        """Apply GET parameter filters to the queryset."""
        # Filter by specific workshop
        workshop_id = self.request.GET.get('workshop')
        if workshop_id:
            queryset = queryset.filter(session__workshop__id=workshop_id)

        # Filter by minimum session count
        min_sessions = self.request.GET.get('min_sessions')
        if min_sessions:
            try:
                queryset = queryset.filter(total_sessions__gte=int(min_sessions))
            except ValueError:
                pass

        # Filter by date range
        date_from = self.request.GET.get('date_from')
        date_to = self.request.GET.get('date_to')
        if date_from:
            queryset = queryset.filter(first_registration_date__gte=date_from)
        if date_to:
            queryset = queryset.filter(last_session_date__lte=date_to)

        # Filter by voucher usage
        voucher_filter = self.request.GET.get('voucher_usage')
        if voucher_filter == 'yes':
            queryset = queryset.filter(has_used_voucher=True)
        elif voucher_filter == 'no':
            queryset = queryset.filter(has_used_voucher=False)

        # Search by name or email
        search = self.request.GET.get('search', '').strip()
        if search:
            queryset = queryset.filter(
                Q(student__first_name__icontains=search) |
                Q(student__last_name__icontains=search) |
                Q(student__email__icontains=search) |
                Q(student__username__icontains=search)
            )

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Get all instructor's workshops for filter dropdown
        workshops = Workshop.objects.filter(
            instructor=self.request.user
        ).order_by('title')

        # Summary statistics (before filters)
        all_registrations = WorkshopRegistration.objects.filter(
            session__workshop__instructor=self.request.user,
            status__in=[
                WorkshopRegistration.Status.REGISTERED,
                WorkshopRegistration.Status.WAITLISTED,
                WorkshopRegistration.Status.PROMOTED,
                WorkshopRegistration.Status.ATTENDED,
            ]
        )

        stats = all_registrations.aggregate(
            total_unique_participants=Count('student', distinct=True),
            total_sessions=Count('id'),
            total_revenue=Coalesce(
                Sum('payment_amount', filter=Q(payment_status='completed')),
                Value(Decimal('0.00'))
            ),
        )

        # Count opted-in participants for email
        # This requires checking each participant's profile, done separately
        context.update({
            'workshops': workshops,
            'stats': stats,
            # Preserve filter values for UI
            'current_workshop': self.request.GET.get('workshop', ''),
            'current_min_sessions': self.request.GET.get('min_sessions', ''),
            'current_date_from': self.request.GET.get('date_from', ''),
            'current_date_to': self.request.GET.get('date_to', ''),
            'current_voucher_usage': self.request.GET.get('voucher_usage', ''),
            'current_search': self.request.GET.get('search', ''),
            # Session count options for dropdown
            'session_count_options': [1, 2, 3, 5, 10],
        })

        return context

    def post(self, request, *args, **kwargs):
        """Send bulk email to filtered participants (de-duplicated by email)."""
        from apps.core.notifications import BaseNotificationService
        from apps.accounts.email_utils import generate_unsubscribe_url
        from django.contrib.auth import get_user_model
        import logging

        logger = logging.getLogger(__name__)
        User = get_user_model()

        # Get form data
        subject = request.POST.get('subject', '').strip()
        message_body = request.POST.get('message', '').strip()

        if not subject or not message_body:
            messages.error(request, 'Please provide both a subject and message.')
            return redirect('workshops:instructor_participants')

        # Get filtered participant queryset
        participants = self.get_queryset()

        # De-duplicate by email and check opt-in status
        seen_emails = set()
        recipients = []
        opted_out_count = 0

        for participant in participants:
            email = participant.get('student__email')
            student_id = participant.get('student__id')

            if not email or email in seen_emails:
                continue

            seen_emails.add(email)

            # Get student object to check opt-in
            try:
                student = User.objects.select_related('profile').get(id=student_id)
                if hasattr(student, 'profile') and student.profile.workshop_email_notifications:
                    name = student.get_full_name() or student.username
                    recipients.append({
                        'email': email,
                        'student': student,
                        'name': name,
                    })
                else:
                    opted_out_count += 1
            except User.DoesNotExist:
                continue

        if not recipients:
            if opted_out_count > 0:
                messages.warning(request, f'No participants are opted in to receive emails. {opted_out_count} participant(s) have opted out.')
            else:
                messages.warning(request, 'No participants found matching your filters.')
            return redirect('workshops:instructor_participants')

        # Send emails
        sent_count = 0
        failed_count = 0

        for recipient in recipients:
            try:
                # Generate unsubscribe URL
                unsubscribe_url = generate_unsubscribe_url(recipient['student'], request)

                # Prepare context
                context = {
                    'subject': subject,
                    'message': message_body,
                    'student_name': recipient['name'],
                    'instructor': request.user,
                    'instructor_name': request.user.get_full_name() or request.user.username,
                    'unsubscribe_url': unsubscribe_url,
                }

                # Send email using bulk message template
                success = BaseNotificationService.send_templated_email(
                    template_path='workshops/emails/instructor_bulk_message.txt',
                    context=context,
                    recipient_list=[recipient['email']],
                    default_subject=subject,
                    fail_silently=False
                )

                if success:
                    sent_count += 1
                else:
                    failed_count += 1

            except Exception as e:
                logger.error(f"Failed to send email to {recipient['email']}: {e}")
                failed_count += 1

        # Send copy to instructor
        if sent_count > 0 and request.user.email:
            try:
                copy_context = {
                    'subject': subject,
                    'message': message_body,
                    'instructor_name': request.user.get_full_name() or request.user.username,
                    'is_instructor_copy': True,
                    'sent_count': sent_count,
                    'opted_out_count': opted_out_count,
                }
                BaseNotificationService.send_templated_email(
                    template_path='workshops/emails/instructor_bulk_message_copy.txt',
                    context=copy_context,
                    recipient_list=[request.user.email],
                    default_subject=f'[Copy] {subject}',
                    fail_silently=True
                )
            except Exception:
                pass  # Silently ignore copy failures

        # Show success message
        if sent_count > 0:
            msg = f'Email sent to {sent_count} participant{"s" if sent_count != 1 else ""}.'
            if opted_out_count > 0:
                msg += f' ({opted_out_count} opted out)'
            messages.success(request, msg)
        if failed_count > 0:
            messages.warning(
                request,
                f'Failed to send to {failed_count} participant{"s" if failed_count != 1 else ""}.'
            )

        return redirect('workshops:instructor_participants')


# ---------------------------------------------------------------------------
# Competition Views
# ---------------------------------------------------------------------------

class CreateCompetitionView(InstructorRequiredMixin, View):
    """Instructor creates a multiple-choice competition for a session."""
    template_name = 'workshops/competition_create.html'

    def _get_session(self, session_id, request):
        session = get_object_or_404(WorkshopSession, id=session_id)
        if session.workshop.instructor != request.user:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        return session

    def get(self, request, session_id):
        session = self._get_session(session_id, request)
        if hasattr(session, 'competition'):
            return redirect('workshops:manage_competition', competition_id=session.competition.id)
        form = WorkshopCompetitionForm()
        formset = CompetitionAnswerFormSet()
        return render(request, self.template_name, {
            'session': session,
            'form': form,
            'formset': formset,
        })

    def post(self, request, session_id):
        session = self._get_session(session_id, request)
        if hasattr(session, 'competition'):
            return redirect('workshops:manage_competition', competition_id=session.competition.id)
        form = WorkshopCompetitionForm(request.POST)
        formset = CompetitionAnswerFormSet(request.POST)
        if form.is_valid() and formset.is_valid():
            correct_count = sum(
                1 for f in formset.forms
                if f.cleaned_data.get('is_correct') and not f.cleaned_data.get('DELETE')
            )
            if correct_count != 1:
                form.add_error(None, 'Please mark exactly one answer as correct.')
            else:
                competition = form.save(commit=False)
                competition.session = session
                competition.save()
                for i, answer_form in enumerate(formset.forms):
                    if answer_form.cleaned_data and not answer_form.cleaned_data.get('DELETE'):
                        answer = answer_form.save(commit=False)
                        answer.competition = competition
                        if answer.order == 0:
                            answer.order = i
                        answer.save()
                emailed_count = 0
                try:
                    from .notifications import WorkshopCompetitionNotificationService
                    emailed_count = WorkshopCompetitionNotificationService.send_competition_announcement(competition)
                except Exception:
                    logger.exception(f'Failed to send competition announcement for competition {competition.id}')
                if emailed_count:
                    messages.success(
                        request,
                        f'Competition created and emailed to {emailed_count} '
                        f'participant{"s" if emailed_count != 1 else ""}.'
                    )
                else:
                    messages.success(request, 'Competition created successfully.')
                return redirect('workshops:manage_competition', competition_id=competition.id)
        return render(request, self.template_name, {
            'session': session,
            'form': form,
            'formset': formset,
        })


class ManageCompetitionView(InstructorRequiredMixin, View):
    """Instructor views entrants and triggers the winner draw."""
    template_name = 'workshops/competition_manage.html'

    def _get_competition(self, competition_id, request):
        competition = get_object_or_404(
            WorkshopCompetition.objects.select_related('session__workshop', 'winner__participant'),
            id=competition_id
        )
        if competition.session.workshop.instructor != request.user:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        return competition

    def get(self, request, competition_id):
        competition = self._get_competition(competition_id, request)
        entries = competition.entries.select_related(
            'participant', 'selected_answer', 'child_profile'
        ).order_by('entered_at')
        eligible_count = entries.filter(selected_answer__is_correct=True).count()
        return render(request, self.template_name, {
            'competition': competition,
            'entries': entries,
            'eligible_count': eligible_count,
        })


class DrawWinnerView(InstructorRequiredMixin, View):
    """POST endpoint — picks a random winner from eligible entries and returns JSON."""

    def post(self, request, competition_id):
        import random as _random
        competition = get_object_or_404(WorkshopCompetition, id=competition_id)
        if competition.session.workshop.instructor != request.user:
            return JsonResponse({'error': 'Permission denied'}, status=403)
        if competition.winner_id:
            return JsonResponse({'error': 'Winner already drawn'}, status=409)
        if not competition.draw_allowed:
            return JsonResponse({'error': 'Draw not yet allowed'}, status=403)
        eligible = list(
            competition.entries.filter(selected_answer__is_correct=True)
            .select_related('participant', 'child_profile')
        )
        if not eligible:
            return JsonResponse({'error': 'No eligible entrants'}, status=400)
        winner_entry = _random.choice(eligible)
        competition.winner = winner_entry
        competition.is_active = False
        competition.save(update_fields=['winner', 'is_active'])
        try:
            from .notifications import WorkshopCompetitionNotificationService
            WorkshopCompetitionNotificationService.send_winner_notification(competition)
        except Exception:
            logger.exception(f'Failed to send winner notification for competition {competition.id}')
        eligible_names = [e.display_name for e in eligible]
        return JsonResponse({
            'winner_name': winner_entry.display_name,
            'eligible_names': eligible_names,
        })


class EnterCompetitionView(LoginRequiredMixin, View):
    """Participant reads the question and submits their answer to enter."""
    template_name = 'workshops/competition_enter.html'

    def _get_competition_and_check(self, competition_id, request):
        competition = get_object_or_404(
            WorkshopCompetition.objects.select_related('session__workshop').prefetch_related('answers'),
            id=competition_id
        )
        if not competition.is_active:
            messages.info(request, 'This competition is no longer accepting entries.')
            return competition, False
        valid_statuses = ['registered', 'promoted', 'attended']
        has_registration = WorkshopRegistration.objects.filter(
            session=competition.session,
            student=request.user,
            status__in=valid_statuses,
        ).exists()
        if not has_registration:
            messages.error(request, 'You must be registered for this session to enter the competition.')
            return competition, False
        return competition, True

    def get(self, request, competition_id):
        competition, eligible = self._get_competition_and_check(competition_id, request)
        if not eligible:
            return redirect('workshops:my_registrations')
        if WorkshopCompetitionEntry.objects.filter(competition=competition, participant=request.user).exists():
            messages.info(request, 'You have already entered this competition.')
            return redirect('workshops:my_registrations')
        return render(request, self.template_name, {'competition': competition})

    def post(self, request, competition_id):
        competition, eligible = self._get_competition_and_check(competition_id, request)
        if not eligible:
            return redirect('workshops:my_registrations')
        if WorkshopCompetitionEntry.objects.filter(competition=competition, participant=request.user).exists():
            messages.info(request, 'You have already entered this competition.')
            return redirect('workshops:my_registrations')
        answer_id = request.POST.get('answer')
        answer = competition.answers.filter(id=answer_id).first()
        if not answer:
            messages.error(request, 'Please select an answer.')
            return render(request, self.template_name, {'competition': competition})
        WorkshopCompetitionEntry.objects.create(
            competition=competition,
            participant=request.user,
            selected_answer=answer,
        )
        messages.success(request, 'You have entered the competition!')
        return redirect('workshops:my_registrations')
