# wordboundgames-site

The website for **Wordbound Games** and its first game, **The Last Lexicon**
(served by GitHub Pages from `main`, repository root; final domain wordboundgames.com).
Plain static HTML/CSS with one small vanilla script. No build step, no trackers, no cookies,
no third-party requests: fonts (Cinzel and EB Garamond, SIL OFL) are self-hosted.

## Pages

| File | What |
|---|---|
| `index.html` | Home: The Last Lexicon hero, trailer, story, how it plays, realms, characters, features, FAQ |
| `press.html` | Press kit: fact sheet, descriptions, trailer and asset downloads (`press-kit/`) |
| `support.html` | Help: restoring The Full Book, refunds, saves, contact |
| `privacy.html` | Privacy policy (linked from the app and both store listings; keep this URL) |
| `terms.html` | Terms of use (draft: have it reviewed by counsel) |
| `404.html`, `robots.txt`, `sitemap.xml` | the usual |

## Launch switch

Store buttons read one config object at the top of `assets/js/site.js`:

```js
window.WORDBOUND_SITE = { live: false, stores: { play: "https://play.google.com/...", appStore: "" }, ... }
```

Set `live: true` and each store with a URL becomes a real link; a store with an empty URL
keeps saying "Coming soon". Fill in `appStore` once Apple assigns the app ID. (The press-kit
"Release date" row is plain text: update it by hand on launch day.)

## "Get notified" signups

Every "Get notified" button opens a name + email modal (`#notify-dialog` in `index.html`,
script in `assets/js/site.js`). It posts to a small Cloudflare Worker, `notify-worker/`,
served at `https://api.wordboundgames.com/notify`, which saves each signup in the D1
database `wordbound-notify` (table `signups`; schema in `notify-worker/schema.sql`).
Signing up twice with the same email keeps one row. There's a honeypot field and a
5-per-minute-per-IP limit. Without JavaScript the buttons fall back to the old `mailto:` link.

```sh
cd notify-worker
wrangler deploy                                   # after editing src/index.js
wrangler d1 execute wordbound-notify --remote --command "SELECT COUNT(*) FROM signups"
wrangler d1 execute wordbound-notify --remote --json \
  --command "SELECT name, email, created_at FROM signups WHERE notified_at IS NULL ORDER BY id" > signups.json
wrangler d1 execute wordbound-notify --remote \
  --command "UPDATE signups SET notified_at = strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE notified_at IS NULL"
wrangler d1 execute wordbound-notify --remote --command "DELETE FROM signups WHERE email = 'someone@example.com'"
```

Don't commit exported lists. The privacy policy (`privacy.html#launch-list`) promises the
list is used only for The Last Lexicon news and that every email says how to stop getting them.

## Rebuilding assets

Images, fonts and trailers are generated from the game repository (read-only):

```sh
WORDBOUND=/path/to/wordbound python3 tools/build_site_assets.py      # images, fonts, icons, press-kit/
WORDBOUND=/path/to/wordbound python3 tools/trailer/render.py wide      # 16:9 story trailer
WORDBOUND=/path/to/wordbound python3 tools/trailer/render.py vertical  # 9:16 teaser
```

Needs Python 3 with Pillow (plus fontTools and brotli for the font subsets) and ffmpeg.
`favicon.png`, `favicon.ico`, `apple-touch-icon.png` and `icon-512.png` are an interim crop of game art;
replace them with the final app icon (same file names).
