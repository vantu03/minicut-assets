# minicut-assets

Public asset catalogue for **MiniCut**.

## Layout

```text
assets/
├── effects/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           ├── thumbnail.webp
│           ├── preview.webp         # (optional, animated or static WebP)
│           └── package.zip          # effects.json + assets/ (+ runtime files)
├── stickers/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           ├── thumbnail.webp
│           ├── preview.webp         # (optional, animated or static WebP)
│           └── package.zip          # sticker.json + assets/ (+ runtime files)
├── shapes/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           ├── thumbnail.webp
│           ├── preview.webp         # (optional, animated or static WebP)
│           └── package.zip          # shape.json + optional assets/
├── mattes/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           ├── thumbnail.webp
│           ├── preview.webp         # (optional, animated or static WebP)
│           └── package.zip          # matte.json + optional assets/
├── brushes/
│   ├── manifest.json
│   └── packages/
│       └── <id>/
│           ├── thumbnail.webp
│           ├── preview.webp         # (optional, animated or static WebP)
│           └── package.zip          # brush.json + optional assets/
└── fonts/
    ├── manifest.json
    └── packages/
        └── <id>/
            ├── thumbnail.webp
            └── package.zip          # font.json + .ttf/.otf face files (+ OFL.txt)
```

Manifests intentionally omit `thumbnail`, `preview`, and `package.path` fields;
clients resolve all three files directly by convention under `packages/<id>/`
and use the numeric `version` field for cache invalidation.

### Localized names

Every catalogue entry has a `names` map keyed by MiniCut's supported locale codes
`en`, `de`, `es`, `fr`, `ja`, `ko`, `pt`, `ru`, `vi`, and `zh`. The original
`name` remains the fallback and a searchable alias. Use the official family name
for font entries across locales.

### Shape names

Use a short English object name in title case for the public `name` field.
Distinguish variants by visible features, such as `Red Heart` or `Gold Folding Fan`.
Leave out collection names, series titles and intended video genres. Keep existing
IDs and package paths stable when editing display names.

### Brushes

`brush.json` has exactly three root keys: `control`, `sequence` and `stroke`.

- `control` names the drawing tool that uses the brush: `pen` or `freehand`.
- `sequence` is the design canvas that `stroke` lengths and gradient points
  refer to. Its center is (0, 0).
- `stroke` follows the Shape stroke schema of the MC engine without `keyframes`.
  `type` is `solid` or `gradient`, and only the payload with that name is present.

`scripts/pack_brushes.py` rejects any other field, type or value.

## Endpoints

- **Effects manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/manifest.json
  - Supported `type` values: `effect`, `filter`, `motion-in`, `motion-out`, `motion-combo`, `transition`, `motion-text`, `stroke`, `blend`, `background`, `voice-changer`, `caption`.
  - Every effect entry includes a required `"scope"`: `"video"` (default — video, image, compound, project clips, filters, general effects, transitions, blends, strokes, backgrounds, voice changers), `"text"` (text clips and captions), or `"shape"` (shared for shape and sticker clips).
- **Per-effect files (resolved by convention relative to `assets/effects/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/thumbnail.webp`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/preview.webp`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/effects/packages/<id>/package.zip`
- **Stickers manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/manifest.json
- **Per-sticker files (resolved by convention relative to `assets/stickers/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/thumbnail.webp`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/preview.webp`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/stickers/packages/<id>/package.zip`
- **Shapes manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/manifest.json
- **Per-shape files (resolved by convention relative to `assets/shapes/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/thumbnail.webp`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/preview.webp`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/shapes/packages/<id>/package.zip`
- **Mattes manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/mattes/manifest.json
- **Per-matte files (resolved by convention relative to `assets/mattes/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/mattes/packages/<id>/thumbnail.webp`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/mattes/packages/<id>/preview.webp`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/mattes/packages/<id>/package.zip`
- **Brushes manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/brushes/manifest.json
- **Per-brush files (resolved by convention relative to `assets/brushes/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/brushes/packages/<id>/thumbnail.webp`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/brushes/packages/<id>/preview.webp`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/brushes/packages/<id>/package.zip`
- **Fonts manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/fonts/manifest.json
- **Per-font files (resolved by convention relative to `assets/fonts/manifest.json`):**
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/assets/fonts/packages/<id>/package.zip`
