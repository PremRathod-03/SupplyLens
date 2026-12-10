import re
import unicodedata

HEADER_FOOTER = re.compile(r"^(Arbor Furniture Distribution Pvt\. Ltd\.|FICTIONAL DEMONSTRATION MATERIAL|Page \d+)$", re.I)


def normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for line in value.splitlines():
        line = re.sub(r"[ \t]+", " ", line).strip()
        if not line or HEADER_FOOTER.match(line):
            continue
        lines.append(line)
    value = "\n".join(lines)
    return re.sub(r"(?<=\w)-\n(?=\w)", "", value)


def normalize_pages(pages: list[str]) -> list[str]:
    return [normalize_text(page) for page in pages]
