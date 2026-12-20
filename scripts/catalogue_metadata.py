"""Manifest metadata shared by the asset packers."""

import re


_LOCALE_TAG = re.compile(r"[a-z]{2,8}(?:-[a-z0-9]{1,8})*")


def localized_name_fields(
    entry: dict[str, object], previous: dict[str, object]
) -> dict[str, object]:
    # An empty source map clears old translations. A missing field keeps them.
    names = entry.get("names", previous.get("names"))
    if names is None:
        return {}
    if not isinstance(names, dict):
        raise ValueError(f"Catalogue names for {entry['id']!r} must be an object")
    normalized = set()
    for locale, label in names.items():
        tag = locale.strip().replace("_", "-").lower()
        if (
            not _LOCALE_TAG.fullmatch(tag)
            or tag in normalized
            or not isinstance(label, str)
            or not 1 <= len(label.strip()) <= 255
        ):
            raise ValueError(f"Invalid catalogue names for {entry['id']!r} at {locale!r}")
        normalized.add(tag)
    return {"names": names} if normalized else {}
