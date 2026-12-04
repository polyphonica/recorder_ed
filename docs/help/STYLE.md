# Help article style guide

How RECORDER-ED help articles are written. Articles live in `docs/help/<category>/<slug>.md` and are loaded with `python manage.py sync_help_articles` (see the command's docstring for the file format).

## Voice

- UK English: *practise* (verb), *practice* (noun), *enrol*, *colour*, *cancelled*.
- Talk to the reader as **you**. For parents, say "your child".
- Plain, warm and calm. RECORDER-ED is academic and premium, not a marketplace: no exclamation marks, no hype, no emoji.
- Say **RECORDER-ED** for the platform, and **teacher** (not instructor) for the person teaching.

## Shape

- One task per article. The title says the task: "Pay for a lesson", "Record a practice clip". Questions are fine for policies: "Can I get a refund?".
- Open with one or two sentences: what this is and when you'd do it.
- Then **numbered steps**, one action each. Put on-screen labels in **bold**, spelled exactly as on the screen: **My Lessons**, **Pay now**.
- Add a screenshot after a step when the screen changes, never more than one per step.
- Use `##` headings to split longer articles (they get anchors, so other articles can link to a section).
- Put extra information in a callout instead of a long paragraph:
  - `!!! tip "Good to know"` for helpful extras
  - `!!! note` for conditions ("Only if your teacher has turned this on")
  - `!!! warning` for things that can't be undone or cost money
- 150–500 words. If it's longer, it's probably two articles.
- End with `related:` in the front matter (2–4 articles), not a "Related" section in the text.

## Facts

- Every step must match the live site: read the view and template before writing, and check the screenshot.
- **Policies** (refunds, cancellation windows, trial periods, fees) come only from the code or the published terms. If something isn't certain, mark it `TODO(check):` in the text and keep the article as `status: draft`; it is raised in the review.
- Don't promise features that don't exist, and don't describe teacher-only screens in pupil articles.
- Set `last_reviewed:` to the date you checked the article against the site.

## Screenshots

- Reference them as `![What the screen shows](shot:<id>)`, or `shot-mobile:<id>` for a phone-sized one. The alt text describes the screen for people who can't see it.
- Each id is defined in `docs/help/screenshots.yml` (role, URL, what to crop to) and captured from staging by `scripts/help_screenshots.py`. Images land in `static/help/screens/<id>.png`.
- Show demo accounts only, never real pupils.

## Linking

- To another article: `[Pay for a lesson](article:pay-for-a-lesson)`, optionally with a section: `(article:pay-for-a-lesson#refunds)`.
- To a page on the site: a normal relative link, `[My Lessons](/private-teaching/my-lessons/)`.
