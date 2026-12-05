"""
Help centre: visibility and staff preview, feedback, search, sitemap,
help links, and loading articles from docs/help (sync_help_articles).
"""
import shutil
import tempfile
import textwrap
from datetime import date
from io import StringIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse

from apps.help_center.models import Article, ArticleFeedback, Category, SearchLog

User = get_user_model()


def make_staff(client):
    user = User.objects.create_user('staffer', 'staff@example.com', 'pw', is_staff=True)
    user.profile.profile_completed = True
    user.profile.email_verified = True
    user.profile.save()
    client.force_login(user)
    return user


class HelpTestBase(TestCase):
    def setUp(self):
        self.category = Category.objects.create(name='Private Lessons', slug='private-lessons', description='Lessons')
        self.published = Article.objects.create(category=self.category, title='Pay for lessons', slug='pay-for-lessons',
                                                summary='Paying by card', content='<p>Use Pay now.</p>',
                                                status='published')
        self.draft = Article.objects.create(category=self.category, title='Cancel a lesson', slug='cancel-a-lesson',
                                            content='<p>Cancelling.</p>', status='draft')

    def staff(self):
        return make_staff(self.client)


class VisibilityTests(HelpTestBase):
    def test_public_sees_published_only(self):
        self.assertEqual(self.client.get(self.published.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 404)
        response = self.client.get(self.category.get_absolute_url())
        self.assertContains(response, 'Pay for lessons')
        self.assertNotContains(response, 'Cancel a lesson')

    def test_staff_preview_draft_with_banner(self):
        self.staff()
        response = self.client.get(self.draft.get_absolute_url())
        self.assertContains(response, 'not visible to the public')
        self.assertContains(response, '<meta name="robots" content="noindex">', html=False)
        self.assertNotContains(response, 'Was this article helpful?')
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.view_count, 0)

    def test_inactive_category_hides_articles(self):
        self.category.is_active = False
        self.category.save()
        self.assertEqual(self.client.get(self.published.get_absolute_url()).status_code, 404)

    def test_views_counted_but_not_staff_or_bots(self):
        self.client.get(self.published.get_absolute_url())
        self.client.get(self.published.get_absolute_url(), HTTP_USER_AGENT='Googlebot/2.1')
        self.staff()
        self.client.get(self.published.get_absolute_url())
        self.published.refresh_from_db()
        self.assertEqual(self.published.view_count, 1)

    def test_home_hides_empty_categories(self):
        Category.objects.create(name='Payments', slug='payments', description='Money')
        response = self.client.get(reverse('help_center:home'))
        self.assertContains(response, 'Private Lessons')
        self.assertContains(response, '1 article')
        self.assertNotContains(response, '>Payments<')

    def test_home_categories_follow_order(self):
        self.category.order = 2
        self.category.save()
        first = Category.objects.create(name='Zebra first', slug='zebra', description='x', order=0)
        Article.objects.create(category=first, title='Z', slug='z', content='x', status='published')
        categories = list(self.client.get(reverse('help_center:home')).context['categories'])
        self.assertEqual([c.slug for c in categories], ['zebra', 'private-lessons'])

    def test_promoted_ties_follow_category_order(self):
        self.category.order = 2
        self.category.save()
        welcome_cat = Category.objects.create(name='Getting Started', slug='getting-started', description='x', order=0)
        Article.objects.create(category=welcome_cat, title='Welcome', slug='welcome', content='x',
                               status='published', is_promoted=True, order=0)
        Article.objects.create(category=self.category, title='Newer article', slug='newer', content='x',
                               status='published', is_promoted=True, order=0)
        promoted = list(self.client.get(reverse('help_center:home')).context['promoted_articles'])
        self.assertEqual([a.slug for a in promoted], ['welcome', 'newer'])


class FeedbackTests(HelpTestBase):
    def url(self):
        return reverse('help_center:article_feedback', kwargs={'slug': self.published.slug})

    def test_one_vote_per_session(self):
        self.client.post(self.url(), {'helpful': 'yes'})
        self.client.post(self.url(), {'helpful': 'yes'})
        self.published.refresh_from_db()
        self.assertEqual((self.published.helpful_count, self.published.not_helpful_count), (1, 0))
        self.assertEqual(ArticleFeedback.objects.count(), 1)
        response = self.client.get(self.published.get_absolute_url())
        self.assertContains(response, "state: 'done'")

    def test_no_then_what_was_missing(self):
        self.client.post(self.url(), {'helpful': 'no'}, HTTP_X_REQUESTED_WITH='fetch')
        self.client.post(self.url(), {'comment': 'How do I pay by bank transfer?'}, HTTP_X_REQUESTED_WITH='fetch')
        feedback = ArticleFeedback.objects.get()
        self.assertEqual((feedback.helpful, feedback.comment), (False, 'How do I pay by bank transfer?'))
        self.published.refresh_from_db()
        self.assertEqual(self.published.not_helpful_count, 1)

    def test_comment_only_goes_on_your_own_vote(self):
        other = self.client_class()
        other.post(self.url(), {'helpful': 'no'})
        self.client.post(self.url(), {'comment': 'spam'})
        self.assertEqual(ArticleFeedback.objects.get().comment, '')

    def test_honeypot_and_drafts(self):
        self.client.post(self.url(), {'helpful': 'no', 'website': 'http://spam'})
        self.assertFalse(ArticleFeedback.objects.exists())
        draft_url = reverse('help_center:article_feedback', kwargs={'slug': self.draft.slug})
        self.assertEqual(self.client.post(draft_url, {'helpful': 'yes'}).status_code, 404)
        self.assertEqual(self.client.get(self.url()).status_code, 405)


class SearchTests(HelpTestBase):
    def test_finds_published_and_logs(self):
        response = self.client.get(reverse('help_center:search'), {'q': 'card'})
        self.assertContains(response, 'Pay for lessons')
        response = self.client.get(reverse('help_center:search'), {'q': 'Cancelling'})
        self.assertNotContains(response, 'Cancel a lesson')
        self.assertEqual(list(SearchLog.objects.order_by('created_at').values_list('query', 'results')),
                         [('card', 1), ('Cancelling', 0)])

    def test_empty_search_not_logged(self):
        self.client.get(reverse('help_center:search'), {'q': '  '})
        self.assertFalse(SearchLog.objects.exists())


class SitemapAndLinkTests(HelpTestBase):
    def test_sitemap_lists_published_help(self):
        response = self.client.get('/sitemap.xml')
        content = response.content.decode()
        if 'sitemap-' in content and '<sitemapindex' in content:  # an index: fetch the help section
            response = self.client.get('/sitemap-help_articles.xml')
            content = response.content.decode()
        self.assertIn('/help/article/pay-for-lessons/', content)
        self.assertNotIn('cancel-a-lesson', content)

    def test_help_link(self):
        html = Template('{% load help_tags %}{% help_link "pay-for-lessons" %}|{% help_link "cancel-a-lesson" %}|'
                        '{% help_link "nope" %}').render(Context())
        first, second, third = html.split('|')
        self.assertIn('href="/help/article/pay-for-lessons/"', first)
        self.assertIn('Help with this page', first)
        self.assertEqual((second, third), ('', ''))


class SyncTests(TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / 'docs' / 'help'
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root.parent.parent, ignore_errors=True)
        self.write('categories.yml', """
            - slug: private-lessons
              name: Private Lessons
              description: Booking and paying for lessons
              icon: fa-solid fa-chalkboard-user
              order: 3
        """)
        self.write('private-lessons/pay-for-lessons.md', """
            ---
            title: Pay for lessons
            summary: Paying for lessons by card
            order: 2
            related: [cancel-a-lesson]
            last_reviewed: 2026-12-04
            ---
            Pay as soon as your teacher accepts.

            ## Paying

            1. Open **My Lessons**.
            2. Click **Pay now**.

            ![The My Lessons page](shot:no-such-test-shot)

            !!! tip "Good to know"
                You get a receipt by email.

            Read [how to cancel](article:cancel-a-lesson).
        """)
        self.write('private-lessons/cancel-a-lesson.md', """
            ---
            title: Cancel a lesson
            status: draft
            ---
            Cancelling.
        """)

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip(), encoding='utf-8')

    def sync(self, *args):
        out = StringIO()
        call_command('sync_help_articles', '--root', str(self.root), *args, stdout=out)
        return out.getvalue()

    def test_creates_drafts_with_rendered_content(self):
        output = self.sync()
        self.assertIn('2 created', output)
        self.assertIn('screenshot "no-such-test-shot" has no image yet', output)
        a = Article.objects.get(slug='pay-for-lessons')
        self.assertEqual((a.status, a.category.slug, a.order, a.last_reviewed), ('draft', 'private-lessons', 2,
                                                                                 date(2026, 12, 4)))
        self.assertEqual(a.source_path, 'docs/help/private-lessons/pay-for-lessons.md')
        self.assertIn('<h2 id="paying">Paying</h2>', a.content)
        self.assertIn('<strong>Pay now</strong>', a.content)
        self.assertIn('help/screens/no-such-test-shot.png', a.content)
        self.assertIn('class="help-shot"', a.content)
        self.assertIn('class="admonition tip"', a.content)
        self.assertIn('href="/help/article/cancel-a-lesson/"', a.content)
        self.assertIn('See also', a.content)
        self.assertEqual(Category.objects.get(slug='private-lessons').icon, 'fa-solid fa-chalkboard-user')

    def test_rerun_changes_nothing(self):
        self.sync()
        self.assertIn('0 created, 0 updated, 2 unchanged', self.sync())

    def test_publish_but_explicit_draft_stays_draft(self):
        self.sync('--publish')
        self.assertEqual(Article.objects.get(slug='pay-for-lessons').status, 'published')
        self.assertEqual(Article.objects.get(slug='cancel-a-lesson').status, 'draft')

    def test_published_article_stays_published_on_resync(self):
        self.sync('--publish')
        self.write('private-lessons/pay-for-lessons.md',
                   (self.root / 'private-lessons/pay-for-lessons.md').read_text().replace('Pay as soon', 'Pay when'))
        self.assertIn('1 updated', self.sync())
        a = Article.objects.get(slug='pay-for-lessons')
        self.assertEqual(a.status, 'published')
        self.assertIn('Pay when', a.content)

    def test_portal_decisions_survive_a_sync(self):
        self.sync('--publish')
        Article.objects.filter(slug='pay-for-lessons').update(status='draft')  # unpublished in the portal
        Article.objects.filter(slug='cancel-a-lesson').update(status='published')  # published in the portal
        self.sync()
        self.sync('--publish')
        self.assertEqual(Article.objects.get(slug='cancel-a-lesson').status, 'published')
        self.assertEqual(Article.objects.get(slug='pay-for-lessons').status, 'published', '--publish publishes')
        Article.objects.filter(slug='pay-for-lessons').update(status='draft')
        self.sync()
        self.assertEqual(Article.objects.get(slug='pay-for-lessons').status, 'draft')

    def test_takes_over_placeholder_by_slug(self):
        category = Category.objects.create(name='Old', slug='private-lessons', description='x')
        placeholder = Article.objects.create(category=category, slug='pay-for-lessons', title='Pay',
                                             content='<h1>Coming soon</h1>', status='draft', view_count=600)
        self.sync()
        placeholder.refresh_from_db()
        self.assertEqual((placeholder.title, placeholder.view_count), ('Pay for lessons', 600))
        self.assertNotIn('Coming soon', placeholder.content)
        self.assertEqual(Category.objects.get(slug='private-lessons').name, 'Private Lessons')

    def test_dry_run_and_only(self):
        self.assertIn('Dry run: would have 2 created', self.sync('--dry-run'))
        self.assertFalse(Article.objects.exists())
        self.sync('--only', 'cancel-a-lesson')
        self.assertEqual(list(Article.objects.values_list('slug', flat=True)), ['cancel-a-lesson'])

    def test_never_deletes_and_reports_unmanaged(self):
        category = Category.objects.create(name='Misc', slug='misc', description='x')
        Article.objects.create(category=category, slug='hand-written', title='Hand written', content='x',
                               status='published')
        output = self.sync()
        self.assertIn('"hand-written" has no file in docs/help', output)
        self.assertTrue(Article.objects.filter(slug='hand-written').exists())

    def test_bad_files_are_refused(self):
        self.write('nowhere/lost.md', '---\ntitle: Lost\n---\nx')
        with self.assertRaisesMessage(CommandError, 'is not a category'):
            self.sync()
        (self.root / 'nowhere/lost.md').unlink()
        self.write('private-lessons/untitled.md', '---\nsummary: x\n---\nx')
        with self.assertRaisesMessage(CommandError, 'needs a title'):
            self.sync()

    def test_synced_article_preview_shows_source(self):
        self.sync()
        make_staff(self.client)
        response = self.client.get(reverse('help_center:article', kwargs={'slug': 'pay-for-lessons'}))
        self.assertContains(response, 'docs/help/private-lessons/pay-for-lessons.md')
        self.assertContains(response, 'help-article')


class AdminPortalHelpTests(HelpTestBase):
    def test_staff_only(self):
        url = reverse('admin_portal:help_dashboard')
        self.assertRedirects(self.client.get(url), reverse('accounts:login'), fetch_redirect_response=False)
        pupil = User.objects.create_user('pupil', 'pupil@example.com', 'pw')
        pupil.profile.profile_completed = True
        pupil.profile.save()
        self.client.force_login(pupil)
        self.assertEqual(self.client.get(url).status_code, 302)
        response = self.client.post(reverse('admin_portal:help_article_status', args=[self.draft.pk]),
                                    {'status': 'published'})
        self.assertEqual(response.status_code, 302)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, 'draft')

    def test_dashboard_lists_articles_feedback_and_missing_searches(self):
        ArticleFeedback.objects.create(article=self.published, helpful=False, comment='Can I pay by bank transfer?')
        ArticleFeedback.objects.create(article=self.published, helpful=True)
        for q in ('Bank Transfer', 'bank transfer', 'ukulele'):
            SearchLog.objects.create(query=q, results=0)
        SearchLog.objects.create(query='pay', results=3)
        self.staff()
        response = self.client.get(reverse('admin_portal:help_dashboard'))
        self.assertContains(response, 'Pay for lessons')
        self.assertContains(response, 'Cancel a lesson')
        self.assertContains(response, 'Can I pay by bank transfer?')
        self.assertContains(response, '50%')
        searches = list(response.context['missing_searches'])
        self.assertEqual([(s['q'], s['times']) for s in searches], [('bank transfer', 2), ('ukulele', 1)])
        response = self.client.get(reverse('admin_portal:help_dashboard'), {'status': 'draft'})
        self.assertEqual([a.slug for a in response.context['articles']], ['cancel-a-lesson'])

    def test_publish_and_unpublish(self):
        self.staff()
        url = reverse('admin_portal:help_article_status', args=[self.draft.pk])
        response = self.client.post(url, {'status': 'published', 'next': '/admin-portal/help/?status=draft'})
        self.assertRedirects(response, '/admin-portal/help/?status=draft', fetch_redirect_response=False)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, 'published')
        self.assertIsNotNone(self.draft.published_at)
        self.assertEqual(self.client.get(self.draft.get_absolute_url()).status_code, 200)
        self.client.post(url, {'status': 'draft', 'next': 'https://evil.example/'})
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, 'draft')

    def test_stale_filter(self):
        Article.objects.filter(pk=self.published.pk).update(last_reviewed=date(2024, 1, 1))
        self.staff()
        response = self.client.get(reverse('admin_portal:help_dashboard'), {'status': 'stale'})
        self.assertEqual([a.slug for a in response.context['articles']], ['pay-for-lessons'])
        self.assertEqual(response.context['counts']['stale'], 1)


class DemoDataTests(TestCase):
    def test_refuses_on_production_settings(self):
        with self.settings(DEBUG=False, SETTINGS_MODULE='recordered.settings'):
            with self.assertRaisesMessage(CommandError, 'only for staging'):
                call_command('seed_help_demo', stdout=StringIO())
            with self.assertRaisesMessage(CommandError, 'only for staging'):
                call_command('help_demo_sessions', stdout=StringIO())

    def test_seed_is_repeatable_and_removable(self):
        import json
        from apps.memory_trainer.models import MemoryAssignment
        from apps.private_teaching.models import TeacherStudentApplication
        from lessons.models import Lesson
        with self.settings(DEBUG=True):
            call_command('seed_help_demo', stdout=StringIO())
            call_command('seed_help_demo', stdout=StringIO())  # again: replaced, not doubled
            pupil = User.objects.get(username='help-demo-pupil')
            self.assertFalse(pupil.has_usable_password())
            self.assertEqual(Lesson.objects.filter(student=pupil).count(), 4)
            self.assertEqual(TeacherStudentApplication.objects.filter(status='accepted').count(), 2)
            self.assertTrue(User.objects.get(username='help-demo-parent').profile.is_guardian)
            out = StringIO()
            call_command('help_demo_sessions', stdout=out)
            data = json.loads(out.getvalue())
            sessions = data['sessions']
            self.assertEqual(set(sessions), {'teacher', 'pupil', 'parent'})
            # No Memory Trainer piece to copy in tests; the teacher and next lesson are there
            self.assertEqual(set(data['placeholders']), {'demo_teacher', 'demo_pupil', 'pupil_next_lesson', 'pupil_lesson_notes', 'pupil_workshop_session'})
            self.client.cookies['sessionid'] = sessions['pupil']
            response = self.client.get(reverse('private_teaching:student_dashboard'))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.wsgi_request.user.username, 'help-demo-pupil')
            self.assertEqual(response.context['upcoming_lessons'].count(), 2)
            # The guardian dashboard counts the child's bookings (they used to render blank)
            self.client.cookies['sessionid'] = sessions['parent']
            response = self.client.get(reverse('accounts:guardian_dashboard'))
            self.assertContains(response, 'Workshops: 1')
            self.assertContains(response, 'Lesson Requests: 4')
            call_command('seed_help_demo', '--remove', stdout=StringIO())
            self.assertFalse(User.objects.filter(username__startswith='help-demo-').exists())
            self.assertFalse(MemoryAssignment.objects.exists())


class HelpLinksForVisitorsTests(TestCase):
    """Signed-out visitors can reach the help centre from the homepage and the footer."""

    def test_homepage_links_to_help_centre(self):
        response = self.client.get(reverse('domain_selector'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{reverse("help_center:home")}"', count=2)

    def test_footer_on_other_pages_links_to_help_centre(self):
        response = self.client.get(reverse('core:about'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '>Help Center</a>')
