"""
Views for Help Center.
"""

from django.contrib import messages
from django.db import connection
from django.db.models import Count, F, Prefetch, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from .models import Article, ArticleFeedback, Category, SearchLog

BOT_MARKERS = ('bot', 'crawl', 'spider', 'slurp', 'preview', 'monitor', 'curl', 'wget', 'python-requests')


def _can_preview(user):
    """Staff (or help editors) can read drafts and archived articles on the site."""
    return user.is_authenticated and (user.is_staff or user.has_perm('help_center.change_article'))


def _published_categories():
    return (Category.objects.filter(is_active=True)
            .annotate(published_count=Count('articles', filter=Q(articles__status='published')))
            .prefetch_related(Prefetch('articles', queryset=Article.objects.published(),
                                       to_attr='published_articles'))
            .order_by('order', 'name'))


def home(request):
    """
    Help center homepage with category grid and promoted articles.
    """
    categories = _published_categories()
    promoted_articles = (Article.objects.published().filter(is_promoted=True).select_related('category')
                        .order_by('order', 'category__order', 'title')[:9])
    return render(request, 'help_center/home.html', {
        'categories': categories,
        'promoted_articles': promoted_articles,
    })


class CategoryDetailView(DetailView):
    """
    Display all articles in a category.
    """
    model = Category
    template_name = 'help_center/category_detail.html'
    context_object_name = 'category'

    def get_queryset(self):
        return Category.objects.filter(is_active=True)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['articles'] = Article.objects.published().filter(category=self.object).order_by('order', '-created_at')
        return context


class ArticleDetailView(DetailView):
    """
    Display article content and count the view.
    Staff can open drafts (with a banner) to review them before publishing.
    """
    model = Article
    template_name = 'help_center/article_detail.html'
    context_object_name = 'article'

    def get_queryset(self):
        if _can_preview(self.request.user):
            return Article.objects.select_related('category')
        return Article.objects.published().select_related('category')

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        agent = self.request.META.get('HTTP_USER_AGENT', '').lower()
        if obj.status == 'published' and not self.request.user.is_staff and not any(m in agent for m in BOT_MARKERS):
            obj.increment_view_count()
        return obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        article = self.object
        context['related_articles'] = (Article.objects.published().filter(category=article.category)
                                       .exclude(pk=article.pk)[:5])
        context['is_preview'] = article.status != 'published'
        context['already_voted'] = str(article.pk) in self.request.session.get('help_votes', [])
        return context


@require_POST
def article_feedback(request, slug):
    """'Was this article helpful?' One answer per article per session."""
    article = get_object_or_404(Article.objects.published(), slug=slug)
    wants_json = request.headers.get('x-requested-with') == 'fetch'
    # Honeypot: bots fill every field. Pretend it worked.
    if request.POST.get('website'):
        return JsonResponse({'ok': True}) if wants_json else redirect(article)

    helpful = request.POST.get('helpful')
    voted = request.session.get('help_votes', [])
    key = str(article.pk)
    comment = request.POST.get('comment', '').strip()[:2000]

    if helpful in ('yes', 'no') and key not in voted:
        is_helpful = helpful == 'yes'
        feedback = ArticleFeedback.objects.create(article=article, helpful=is_helpful, comment=comment)
        field = 'helpful_count' if is_helpful else 'not_helpful_count'
        Article.objects.filter(pk=article.pk).update(**{field: F(field) + 1})
        request.session['help_votes'] = voted + [key]
        if not is_helpful:
            request.session['help_no_vote'] = {key: feedback.pk}
    elif comment:
        # The "What was missing?" box, sent after this visitor's own No
        feedback_pk = request.session.get('help_no_vote', {}).get(key)
        if feedback_pk:
            ArticleFeedback.objects.filter(pk=feedback_pk, article=article).update(comment=comment)
            request.session['help_no_vote'] = {}

    if wants_json:
        return JsonResponse({'ok': True})
    messages.success(request, 'Thank you for your feedback.')
    return redirect(article)


def _search(query):
    """Ranked full-text search on PostgreSQL; a plain match elsewhere (local SQLite)."""
    articles = Article.objects.published().select_related('category')
    if connection.vendor == 'postgresql':
        from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector
        vector = (SearchVector('title', weight='A', config='english')
                  + SearchVector('summary', weight='B', config='english')
                  + SearchVector('content', weight='C', config='english'))
        search = SearchQuery(query, search_type='websearch', config='english')
        # Filter on a real match: PostgreSQL ranks non-matches 1e-20, not 0
        ranked = (articles.annotate(document=vector, rank=SearchRank(vector, search))
                  .filter(document=search).order_by('-rank', 'title'))
        if ranked.exists():
            return ranked
    return articles.filter(Q(title__icontains=query) | Q(summary__icontains=query)
                           | Q(content__icontains=query)).order_by('order', 'title')


class SearchView(ListView):
    """
    Search published articles; logs each search so ones with no results show what's missing.
    """
    model = Article
    template_name = 'help_center/search_results.html'
    context_object_name = 'articles'
    paginate_by = 20

    def get_queryset(self):
        query = self.request.GET.get('q', '').strip()[:200]
        if not query:
            return Article.objects.none()
        results = _search(query)
        if self.request.GET.get('page', '1') == '1':
            SearchLog.objects.create(query=query, results=results.count())
        return results

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['query'] = self.request.GET.get('q', '')
        return context
