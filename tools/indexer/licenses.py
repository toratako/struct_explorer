"""Keep upstream license texts and notices together in the dataset license file."""


def read_license_bundle(source, primary, additional):
    text = primary.read_text(encoding="utf-8") if primary else None
    seen = {primary}
    for path in additional:
        if path in seen:
            continue
        seen.add(path)
        name = (
            path.relative_to(source).as_posix()
            if path.is_relative_to(source)
            else path.name
        )
        text = (text or "").rstrip() + (
            f"\n\n===== {name} =====\n\n" + path.read_text(encoding="utf-8")
        )
    return text
