"""
Load help centre articles from docs/help/ into the database.

    docs/help/categories.yml            categories (slug, name, description, icon, order)
    docs/help/<category>/<slug>.md      one article: YAML front matter + Markdown

Front matter:
    title: How to pay for lessons          (required)
    summary: One line for listings and search results
    order: 10                              (within the category)
    promoted: false                        (show on the help home page)
    related: [cancel-a-lesson, receipts]   (slugs: a "See also" list at the end)
    last_reviewed: 2026-12-04              (shown as "Updated ...")
    status: published | draft | archived  (optional, see below)

The slug is the file name. In the Markdown:
    ![Alt text](shot:pupil-my-lessons)         screenshot static/help/screens/pupil-my-lessons.png
    ![Alt text](shot-mobile:pupil-player)      the same, shown phone-sized
    [Paying for lessons](article:pay-for-lessons)   link to another article
    {6/3}                                       figured bass, stacked: 6 over 3, no line
    !!! tip "Good to know"                     a callout (tip, note or warning), body indented 4 spaces

Status: new articles are drafts (staff can preview them on the site) unless
--publish is given. After that, publishing and unpublishing happen in the
Admin Portal (/admin-portal/help/), and a sync keeps whatever status an article
has. `status: draft` in a file keeps an unfinished article out of a bulk
--publish; `status:` otherwise only applies when the article is first created.

Nothing is ever deleted: articles in the database with no file are listed.
"""
import re
from datetime import date
from pathlib import Path

import markdown
import yaml
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.templatetags.static import static
from django.urls import reverse
from django.utils.html import escape

from apps.help_center.models import Article, Category

SHOT_RE = re.compile(r'!\[([^\]]*)\]\((shot|shot-mobile):([a-z0-9][a-z0-9-]*)\)')
LINK_RE = re.compile(r'\]\(article:([a-z0-9][a-z0-9-]*)(#[\w-]+)?\)')
FIGURE_RE = re.compile(r'\{(\d)/(\d)\}')
FRONT_MATTER_RE = re.compile(r'\A---\s*\n(.*?)\n---\s*\n', re.S)
STATUSES = {'published', 'draft', 'archived'}


def default_root():
    return Path(settings.BASE_DIR) / 'docs' / 'help'


def shot_path(shot_id):
    return f'help/screens/{shot_id}.png'


def shot_url(shot_id):
    """The static URL (hashed on production, after collectstatic)."""
    try:
        return static(shot_path(shot_id))
    except ValueError:  # not collected yet (manifest storage)
        return settings.STATIC_URL + shot_path(shot_id)


class ArticleFile:
    def __init__(self, path, root):
        self.path = path
        self.rel = path.relative_to(root.parent.parent).as_posix()  # docs/help/...
        self.slug = path.stem
        self.category_slug = path.parent.name
        text = path.read_text(encoding='utf-8')
        match = FRONT_MATTER_RE.match(text)
        if not match:
            raise CommandError(f'{self.rel}: no front matter (start the file with --- ... ---)')
        self.meta = yaml.safe_load(match.group(1)) or {}
        self.body = text[match.end():]
        if not self.meta.get('title'):
            raise CommandError(f'{self.rel}: front matter needs a title')
        status = self.meta.get('status')
        if status is not None and status not in STATUSES:
            raise CommandError(f'{self.rel}: status must be one of {", ".join(sorted(STATUSES))}')
        reviewed = self.meta.get('last_reviewed')
        if reviewed is not None and not isinstance(reviewed, date):
            raise CommandError(f'{self.rel}: last_reviewed must be a date like 2026-12-04')


def render(body, related_titles):
    """Markdown to the HTML stored in Article.content."""
    def shot(m):
        alt, kind, shot_id = m.groups()
        css = 'help-shot help-shot-mobile' if kind == 'shot-mobile' else 'help-shot'
        return f'![{alt}]({shot_url(shot_id)}){{: .{" .".join(css.split())} loading="lazy" }}'

    def link(m):
        slug, anchor = m.group(1), m.group(2) or ''
        return f'](' + reverse('help_center:article', kwargs={'slug': slug}) + anchor + ')'

    body = SHOT_RE.sub(shot, body)
    body = LINK_RE.sub(link, body)
    # Figured bass: the same stacked figures as the aural trainer (aural_figures).
    from apps.aural_training.templatetags.aural_figures import figure_html
    body = FIGURE_RE.sub(lambda m: figure_html(m.group(1), m.group(2)), body)
    html = markdown.markdown(body, extensions=['toc', 'attr_list', 'admonition', 'tables', 'sane_lists'],
                             extension_configs={'toc': {'toc_depth': '2-3'}}, output_format='html')
    if related_titles:
        items = ''.join(f'<li><a href="{reverse("help_center:article", kwargs={"slug": slug})}">{escape(title)}</a></li>'
                        for slug, title in related_titles)
        html += f'\n<h2 id="see-also">See also</h2>\n<ul>{items}</ul>'
    return html


class Command(BaseCommand):
    help = 'Load help centre articles from docs/help/ (Markdown) into the database.'

    def add_arguments(self, parser):
        parser.add_argument('--root', default=None, help='Folder to read (default docs/help)')
        parser.add_argument('--publish', action='store_true', help='Publish the articles synced')
        parser.add_argument('--only', default='', help='Comma-separated slugs to sync (default: all)')
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, change nothing')

    def handle(self, *args, root=None, publish=False, only='', dry_run=False, **options):
        root = Path(root) if root else default_root()
        if not root.is_dir():
            raise CommandError(f'{root} does not exist')
        only = {s.strip() for s in only.split(',') if s.strip()}
        warnings = []

        categories = self.load_categories(root)
        files = [ArticleFile(p, root) for p in sorted(root.glob('*/*.md'))]
        seen = {}
        for f in files:
            if f.category_slug not in categories:
                raise CommandError(f'{f.rel}: folder "{f.category_slug}" is not a category in categories.yml')
            if f.slug in seen:
                raise CommandError(f'{f.rel}: slug "{f.slug}" is also used by {seen[f.slug].rel}')
            seen[f.slug] = f
        if only - set(seen):
            raise CommandError(f'--only: no file for {", ".join(sorted(only - set(seen)))}')
        selected = [f for f in files if not only or f.slug in only]

        # Titles for "See also" lists and link checks: files first, then the database
        titles = dict(Article.objects.values_list('slug', 'title'))
        titles.update({f.slug: f.meta['title'] for f in files})

        counts = {'created': 0, 'updated': 0, 'unchanged': 0}
        with transaction.atomic():
            category_objs = self.sync_categories(categories)
            for f in selected:
                for shot_id in {m.group(3) for m in SHOT_RE.finditer(f.body)}:
                    if not (Path(settings.BASE_DIR) / 'static' / shot_path(shot_id)).exists():
                        warnings.append(f'{f.rel}: screenshot "{shot_id}" has no image yet ({shot_path(shot_id)})')
                for m in LINK_RE.finditer(f.body):
                    if m.group(1) not in titles:
                        warnings.append(f'{f.rel}: links to article "{m.group(1)}", which doesn\'t exist')
                related = []
                for slug in f.meta.get('related') or []:
                    if slug in titles:
                        related.append((slug, titles[slug]))
                    else:
                        warnings.append(f'{f.rel}: related article "{slug}" doesn\'t exist')
                self.sync_article(f, category_objs.get(f.category_slug), render(f.body, related),
                                  publish, dry_run, counts)
            if dry_run:
                transaction.set_rollback(True)

        unmanaged = (Article.objects.exclude(slug__in=list(seen)).filter(status='published')
                     .values_list('slug', flat=True))
        for slug in unmanaged:
            warnings.append(f'published article "{slug}" has no file in docs/help (left as it is)')
        for w in warnings:
            self.stdout.write(self.style.WARNING(f'  ! {w}'))
        prefix = 'Dry run: would have ' if dry_run else ''
        self.stdout.write(self.style.SUCCESS(
            f'{prefix}{counts["created"]} created, {counts["updated"]} updated, {counts["unchanged"]} unchanged'
            f' ({len(selected)} article files, {len(categories)} categories).'))

    def load_categories(self, root):
        path = root / 'categories.yml'
        if not path.exists():
            raise CommandError(f'{path} is missing')
        data = yaml.safe_load(path.read_text(encoding='utf-8')) or []
        categories = {}
        for i, c in enumerate(data):
            if not c.get('slug') or not c.get('name'):
                raise CommandError(f'categories.yml entry {i + 1} needs a slug and a name')
            categories[c['slug']] = c
        return categories

    def sync_categories(self, categories):
        objs = {}
        for slug, c in categories.items():
            values = {'name': c['name'], 'description': c.get('description', ''),
                      'icon': c.get('icon', 'fa-solid fa-book-open-reader'), 'order': c.get('order', 0)}
            obj = Category.objects.filter(slug=slug).first()
            if obj is None:
                obj = Category.objects.create(slug=slug, **values)
                self.stdout.write(f'  + category {slug}')
            elif any(getattr(obj, k) != v for k, v in values.items()):
                for k, v in values.items():
                    setattr(obj, k, v)
                obj.save()
                self.stdout.write(f'  ~ category {slug}')
            objs[slug] = obj
        return objs

    def sync_article(self, f, category, html, publish, dry_run, counts):
        meta = f.meta
        values = {
            'category': category,
            'title': meta['title'],
            'summary': meta.get('summary', ''),
            'content': html,
            'order': meta.get('order', 0),
            'is_promoted': bool(meta.get('promoted', False)),
            'last_reviewed': meta.get('last_reviewed'),
            'meta_description': (meta.get('summary') or '')[:160],
            'source_path': f.rel,
        }
        article = Article.objects.filter(slug=f.slug).first()
        if article is None:
            status = meta.get('status') or ('published' if publish else 'draft')
        elif publish and not meta.get('status'):
            status = 'published'
        else:
            # Publishing happens in the Admin Portal: a sync never undoes it
            status = article.status
        values['status'] = status

        if article is None:
            Article.objects.create(slug=f.slug, **values)
            counts['created'] += 1
            self.stdout.write(f'  + {f.slug} ({status})')
            return
        changed = [k for k, v in values.items() if getattr(article, k) != v]
        if not changed:
            counts['unchanged'] += 1
            return
        for k in changed:
            setattr(article, k, values[k])
        article.save()
        counts['updated'] += 1
        self.stdout.write(f'  ~ {f.slug} ({status}; {", ".join(changed)})')
