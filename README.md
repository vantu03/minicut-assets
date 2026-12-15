# minicut-assets

Public asset catalogue for **MiniCut**.

## Layout

```text
effects/
├── manifest.json
└── <id>/
    └── <version>/
        ├── thumbnail.png        # (or thumbnail.jpeg)
        ├── preview.gif          # (optional, or preview.png)
        └── package.zip          # effects.json + assets/ (+ runtime files)

stickers/
├── manifest.json
└── <id>/
    └── <version>/
        ├── thumbnail.png        # (or thumbnail.jpeg)
        ├── preview.gif          # (optional, or preview.png)
        └── package.zip          # sticker.json + assets/ (+ runtime files)
```

## Endpoints

- **Effects manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/effects/manifest.json
- **Per-effect files (resolved relative to `effects/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/effects/<id>/<version>/thumbnail.png`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/effects/<id>/<version>/preview.gif`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/effects/<id>/<version>/package.zip`
- **Stickers manifest (JSON):**
  https://raw.githubusercontent.com/vantu03/minicut-assets/main/stickers/manifest.json
- **Per-sticker files (resolved relative to `stickers/manifest.json`):**
  - Thumbnail: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/stickers/<id>/<version>/thumbnail.png`
  - Preview: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/stickers/<id>/<version>/preview.gif`
  - Package ZIP: `https://raw.githubusercontent.com/vantu03/minicut-assets/main/stickers/<id>/<version>/package.zip`
