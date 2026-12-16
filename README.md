# minicut-assets

Public asset catalogue for **MiniCut**.

## Layout

```text
assets/
├── effects/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           └── <version>/
│               ├── thumbnail.png        # (or thumbnail.jpeg)
│               ├── preview.gif          # (optional, or preview.png)
│               └── package.zip          # effects.json + assets/ (+ runtime files)
├── stickers/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           └── <version>/
│               ├── thumbnail.png        # (or thumbnail.jpeg)
│               ├── preview.gif          # (optional, or preview.png)
│               └── package.zip          # sticker.json + assets/ (+ runtime files)
└── shapes/
    ├── manifest.json
    └── packages/
        └── <id>/
            └── <version>/
                ├── thumbnail.png        # (or thumbnail.jpeg)
                ├── preview.gif          # (optional, or preview.png)
                └── package.zip          # shape.json + optional assets/
```

## Endpoints

- **Effects manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/manifest.json
  - Supported `type` values: `effect`, `filter`, `motion-in`, `motion-out`, `motion-combo`, `transition`, `stroke`, `blend`, `background`, `voice-changer`, `caption`.
  - Every effect entry includes a required `"scope"`: `"video"` (default — video, image, compound, project clips, filters, general effects, transitions, blends, strokes, backgrounds, voice changers), `"text"` (text clips and captions), or `"shape"` (shared for shape and sticker clips).
- **Per-effect files (resolved relative to `assets/effects/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/<version>/thumbnail.png`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/<version>/preview.gif`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/<version>/package.zip`
- **Stickers manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/manifest.json
- **Per-sticker files (resolved relative to `assets/stickers/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/<version>/thumbnail.png`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/<version>/preview.gif`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/<version>/package.zip`
- **Shapes manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/manifest.json
- **Per-shape files (resolved relative to `assets/shapes/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/<version>/thumbnail.png`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/<version>/preview.gif`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/<version>/package.zip`
