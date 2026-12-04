from datetime import date

from django.test import SimpleTestCase

from apps.practice.forms import PracticeEntryForm


class PracticeDateWidgetTests(SimpleTestCase):
    def test_date_renders_in_iso_format_for_the_date_picker(self):
        """type="date" inputs only accept YYYY-MM-DD; anything else shows blank."""
        html = PracticeEntryForm().fields['practice_date'].widget.render('practice_date', date(2026, 12, 4))
        self.assertIn('value="2026-12-04"', html)
