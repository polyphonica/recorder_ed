"""
Help Centre in the Admin Portal: review, publish and unpublish articles, and
see what readers couldn't find (not-helpful feedback, searches with no results).

Article text is written in docs/help/ and loaded with sync_help_articles; the
portal deliberately has no editor.
"""
from datetime import timedelta

from django.contrib import messages
from django.db.models import Count, Max, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.help_center.models import Article, ArticleFeedback, Category, SearchLog

from .decorators import admin_required

STALE_AFTER_DAYS = 365
FEEDBACK_DAYS = 90
SEARCH_DAYS = 90
STATUS_FILTERS = [('all', 'All'), ('published', 'Published'), ('draft', 'Drafts'), ('archived', 'Archived'),
                  ('stale', 'Not checked for a year')]


@admin_required
def help_dashboard(request):
    now = timezone.now()
    stale_before = timezone.localdate() - timedelta(days=STALE_AFTER_DAYS)
    stale_q = Q(last_reviewed__lt=stale_before) | Q(last_reviewed__isnull=True)

    status = request.GET.get('status', 'all')
    if status not in dict(STATUS_FILTERS):
        status = 'all'
    category = request.GET.get('category', '')

    articles = Article.objects.select_related('category').order_by('category__order', 'order', 'title')
    if status == 'stale':
        articles = articles.filter(stale_q, status='published')
    elif status != 'all':
        articles = articles.filter(status=status)
    if category:
        articles = articles.filter(category__slug=category)

    since_feedback = now - timedelta(days=FEEDBACK_DAYS)
    votes = ArticleFeedback.objects.filter(created_at__gte=since_feedback).aggregate(
        yes=Count('pk', filter=Q(helpful=True)), no=Count('pk', filter=Q(helpful=False)))
    total_votes = votes['yes'] + votes['no']

    missing_searches = (SearchLog.objects.filter(results=0, created_at__gte=now - timedelta(days=SEARCH_DAYS))
                        .annotate(q=Lower('query')).values('q')
                        .annotate(times=Count('pk'), last=Max('created_at')).order_by('-times', '-last')[:20])

    return render(request, 'admin_portal/help/dashboard.html', {
        'articles': articles,
        'status_filter': status,
        'status_choices': STATUS_FILTERS,
        'category_filter': category,
        'categories': Category.objects.order_by('order', 'name'),
        'counts': Article.objects.aggregate(
            published=Count('pk', filter=Q(status='published')),
            draft=Count('pk', filter=Q(status='draft')),
            stale=Count('pk', filter=Q(stale_q, status='published'))),
        'votes': votes,
        'helpful_percent': round(100 * votes['yes'] / total_votes) if total_votes else None,
        'feedback_days': FEEDBACK_DAYS,
        'not_helpful': (ArticleFeedback.objects.filter(helpful=False).select_related('article')
                        .order_by('-created_at')[:25]),
        'missing_searches': missing_searches,
        'search_days': SEARCH_DAYS,
        'stale_before': stale_before,
    })


@admin_required
@require_POST
def help_article_status(request, article_id):
    """Publish, unpublish (back to draft) or archive one article."""
    article = get_object_or_404(Article, pk=article_id)
    new_status = request.POST.get('status')
    if new_status not in ('published', 'draft', 'archived'):
        messages.error(request, 'Unknown status.')
    elif new_status != article.status:
        article.status = new_status
        article.save(update_fields=['status', 'published_at', 'updated_at'])
        words = {'published': 'is now published', 'draft': 'is now a draft (hidden from the public)',
                 'archived': 'is archived (hidden from the public)'}
        messages.success(request, f'"{article.title}" {words[new_status]}.')
    back = request.POST.get('next', '')
    if not back.startswith(reverse('admin_portal:help_dashboard')):
        back = reverse('admin_portal:help_dashboard')
    return redirect(back)
