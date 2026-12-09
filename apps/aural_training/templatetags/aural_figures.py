"""
Figured bass written the proper way: the figures stacked, one above the other,
with no line between them (6 over 3, not "6/3").

    {% load aural_figures %}
    {{ row.label|figures }}     "Ib (6/3)"  ->  Ib (6 over 3)

The same markup is made by figuresHtml() in static/js/aural/chord-trainer.js
and by {6/3} in help articles (sync_help_articles).
"""
import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

FIGURE_RE = re.compile(r'\b(\d)/(\d)\b')
FIGURE_STYLE = ('display:inline-flex;flex-direction:column;line-height:1;font-size:.8em;'
                'vertical-align:middle;text-align:center;margin:0 .1em')


def figure_html(top, bottom):
    return f'<span class="fig" style="{FIGURE_STYLE}"><span>{top}</span><span>{bottom}</span></span>'


@register.filter
def figures(text):
    """Escape the text and stack any figures in it (5/3, 6/3, 6/4)."""
    return mark_safe(FIGURE_RE.sub(lambda m: figure_html(m.group(1), m.group(2)), escape(str(text))))
