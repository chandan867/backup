# OVO Painting Mirror

Static mirror of the OVO Painting site for local reference and screenshot capture.

## Local preview

Run the mirror server:

```bash
python3 serve_mirror.py
```

Then open:

```text
http://127.0.0.1:8000
```

## Host on Vercel

This repo is best hosted as a static site.

Recommended approach:

1. Deploy the mirrored files as a static project.
2. Use `index.html` as the entry page.
3. Keep `serve_mirror.py` only for local preview and asset mirroring.

If you want the mirror server behavior on Vercel, convert it into a Node/Edge-friendly setup first. For a plain static deploy, no server code is needed.

## Notes

- The mirror includes copied site assets and pages.
- The Python server handles local asset fallback and external image proxying for screenshots.
