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
5. Load into production the same way (as drafts), then publish each article from the Admin Portal (**Help Centre**, `/admin-portal/help/`). `--publish` publishes everything synced at once.

The admin warns on articles that come from here: edits made in the admin are overwritten by the next sync.
