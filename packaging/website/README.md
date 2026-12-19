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

## Publish

The Pages workflow builds the static pages and manual together. It uses the
base URL supplied by GitHub Pages to set canonical links, social images and
sitemaps. Navigation and asset paths are relative. After connecting a custom
domain in GitHub Pages and configuring DNS, rerun the workflow and check the
home page, docs, sample links and video playback at the new address.
