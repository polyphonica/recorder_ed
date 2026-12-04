from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from . import stripe_service


@patch('stripe.checkout.Session.create')
class StripeReceiptTests(TestCase):
    """Every checkout asks Stripe to email the payer a receipt."""

    def setUp(self):
        self.pupil = User.objects.create_user('pupil', 'pupil@example.com', 'pw')
        self.teacher = User.objects.create_user('teacher', 'teacher@example.com', 'pw')

    def test_single_item_checkout_sends_a_receipt(self, create):
        stripe_service.create_checkout_session(Decimal('25'), self.pupil, self.teacher, 'workshops',
                                               'https://x/ok', 'https://x/cancel', item_name='Workshop')
        self.assertEqual(create.call_args.kwargs['payment_intent_data'], {'receipt_email': 'pupil@example.com'})

    def test_cart_checkout_sends_a_receipt(self, create):
        stripe_service.create_checkout_session_with_items(
            [{'name': 'Lesson', 'amount': Decimal('22.50')}], self.pupil, self.teacher, 'private_teaching',
            'https://x/ok', 'https://x/cancel')
        self.assertEqual(create.call_args.kwargs['payment_intent_data'], {'receipt_email': 'pupil@example.com'})
