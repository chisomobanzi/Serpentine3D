# Serpentine3D website

The marketing pages in `website/` use static HTML, CSS and JavaScript. The
Desktop download cards in `website/index.html` are the source of the installer
URLs. The primary button selects the matching card. Keep the release number
and package sizes current when cutting a release.

The business example uses eight pre-rendered models. The values in
`business/studio.js` correspond to `img/teams/ring-0.jpg` through
`ring-7.jpg`. Enquiries open an email draft locally. The Live page plays a
recording and has no dependency on a room server.

## Build and preview

From the repository root with the docs dependencies installed, run

```sh
rtk python3 packaging/website/build.py
rtk npx serve build/website --listen tcp://127.0.0.1:8717
```

Use a static server with HTTP byte range support so video chapters can seek.
Run the link checks with `rtk pytest tests/test_website.py tests/test_release.py`.
For a domain rehearsal, pass `--base-url https://preview.example` to the build.

## Vercel

The Vercel project is `chisomobanzis-projects/serpentine3d-website`. The site
uses `https://serpentine3d.com/` as its canonical address. The project domain
settings redirect `www.serpentine3d.com` to the apex. Keep the registrar DNS
records in sync with the values from `rtk vercel domains verify serpentine3d.com`
and `rtk vercel domains verify www.serpentine3d.com`.

`vercel.json` builds the marketing pages and manual together, using only
`packaging/website/requirements.txt`. Only `build/website` is served. Keep
`trailingSlash` enabled for relative links inside directory pages. The
`.vercelignore` allowlist keeps unrelated desktop files and local QA out of
CLI uploads.

The project connects to `chisomobanzi/Serpentine3D`. Vercel treats `main` as
production and other branches as previews. The project's ignored build step
skips revisions that predate `vercel.json`. Once present, that file tells
Vercel to skip builds when only desktop code has changed. If the previous
deployment commit is unavailable, the build proceeds.

For a manual preview
from a linked checkout, run `rtk vercel deploy`. Use `rtk vercel deploy --prod`
to release a reviewed checkout. Check the homepage, `/business/`, a gallery
download, `/live/` video playback and `/docs/` after a release.

## GitHub Pages

The separate Pages workflow builds on relevant changes to `main`. It uses
the base URL supplied by GitHub Pages for canonical links and sitemaps.
Relative navigation and asset paths support the original project subpath.
The custom domain belongs to the Vercel project.
