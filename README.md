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
