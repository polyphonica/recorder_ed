"""
XML Sitemap configuration for SEO
Helps search engines discover and index all public pages
"""
from django.contrib.sitemaps import Sitemap
from django.urls import reverse
from apps.workshops.models import Workshop
from apps.courses.models import Course
from django.db.models import Q
from apps.audioplayer.models import Composer, Piece, PieceCollection, library_is_open


class StaticViewSitemap(Sitemap):
    """Static pages sitemap"""
    priority = 1.0
    changefreq = 'monthly'

    def items(self):
        return [
            'domain_selector',  # Homepage
            'workshops:list',
            'courses:list',
            'private_teaching:home',
            'playalongs:home',
        ] + (['playalongs:library', 'playalongs:editions'] if library_is_open() else [])

    def location(self, item):
        return reverse(item)


class WorkshopSitemap(Sitemap):
    """Workshop pages sitemap"""
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        from apps.teacher_applications.standing import SUSPENDED_INSTRUCTOR
        return Workshop.objects.filter(status='published').exclude(**SUSPENDED_INSTRUCTOR)

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return reverse('workshops:detail', kwargs={'slug': obj.slug})


class CourseSitemap(Sitemap):
    """Course pages sitemap"""
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        from apps.teacher_applications.standing import SUSPENDED_INSTRUCTOR
        return Course.objects.filter(status='published').exclude(**SUSPENDED_INSTRUCTOR)

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return reverse('courses:detail', kwargs={'slug': obj.slug})


class PlayalongPieceSitemap(Sitemap):
    """Public play-along pieces listed in the library"""
    changefreq = 'monthly'
    priority = 0.7

    def items(self):
        if not library_is_open():
            return []
        return Piece.objects.filter(is_public=True, show_in_library=True).order_by('pk')

    def lastmod(self, obj):
        return obj.updated_at


class PlayalongCollectionSitemap(Sitemap):
    """Public play-along collections"""
    changefreq = 'monthly'
    priority = 0.7

    def items(self):
        if not library_is_open():
            return []
        return PieceCollection.objects.filter(is_public=True).order_by('pk')

    def lastmod(self, obj):
        return obj.updated_at


class PlayalongComposerSitemap(Sitemap):
    """Composers with something public in the library"""
    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        if not library_is_open():
            return []
        return Composer.objects.filter(
            Q(pieces__is_public=True, pieces__show_in_library=True) |
            Q(pieces__collection_memberships__collection__is_public=True)
        ).distinct().order_by('pk')

    def lastmod(self, obj):
        return obj.updated_at


class HelpCategorySitemap(Sitemap):
    """Help centre categories that have published articles"""
    changefreq = 'monthly'
    priority = 0.5

    def items(self):
        from django.db.models import Count
        from apps.help_center.models import Category
        return (Category.objects.filter(is_active=True)
                .annotate(n=Count('articles', filter=Q(articles__status='published'))).filter(n__gt=0))

    def lastmod(self, obj):
        return obj.updated_at


class HelpArticleSitemap(Sitemap):
    """Published help centre articles"""
    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        from apps.help_center.models import Article
        return Article.objects.published()

    def lastmod(self, obj):
        return obj.updated_at


# Dictionary of all sitemaps
sitemaps = {
    'help_categories': HelpCategorySitemap,
    'help_articles': HelpArticleSitemap,
    'static': StaticViewSitemap,
    'workshops': WorkshopSitemap,
    'courses': CourseSitemap,
    'playalong_pieces': PlayalongPieceSitemap,
    'playalong_collections': PlayalongCollectionSitemap,
    'playalong_composers': PlayalongComposerSitemap,
}
