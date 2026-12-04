"""
{% load help_tags %}{% help_link "pay-for-lessons" %}

A small "?" link to a help article, for screens people find hard. Renders
nothing if the article doesn't exist or isn't published yet, so links can be
placed before their articles are written.
"""
import logging

from django import template
from django.utils.html import format_html

from apps.help_center.models import Article

logger = logging.getLogger(__name__)
register = template.Library()


@register.simple_tag
def help_link(slug, text='Help with this page'):
    article = Article.objects.published().filter(slug=slug).only('slug', 'title').first()
    if article is None:
        logger.warning('help_link: no published help article %r', slug)
        return ''
    return format_html(
        '<a href="{}" class="btn btn-ghost btn-xs gap-1 text-base-content/70" target="_blank" rel="noopener" '
        'title="{}"><i class="fas fa-circle-question" aria-hidden="true"></i><span>{}</span></a>',
        article.get_absolute_url(), article.title, text)
