# Help centre articles

The source of the articles at https://www.recorder-ed.com/help/.

- `categories.yml`: the categories (folder name = category slug).
- `<category>/<slug>.md`: one article each. Front matter plus Markdown; see `STYLE.md`.
- `screenshots.yml`: the screenshots articles use, captured from staging.

## Workflow

1. Write or edit the `.md` file (and add any new screenshots to `screenshots.yml`).
2. Recapture the screenshots on staging if screens changed: `python scripts/help_screenshots.py`.
3. Load into staging as drafts: `python manage.py sync_help_articles` (`--dry-run` first to see the changes).
4. Review in the browser while logged in as staff: drafts show with a banner.
5. Publish on production: `python manage.py sync_help_articles --publish` (or `--only slug1,slug2 --publish`).

The admin warns on articles that come from here: edits made in the admin are overwritten by the next sync.
