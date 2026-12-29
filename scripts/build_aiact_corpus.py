import json
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

CELLAR = "https://publications.europa.eu/resource/cellar/"
CONSOLIDATED = CELLAR + "b1730fb2-8f1c-11f1-9262-01aa75ed71a1.0011.02/DOC_1"
ORIGINAL = CELLAR + "dc8116a1-3fe6-11ef-865a-01aa75ed71a1.0009.03/DOC_1"
OUTDATED_ARTICLES = {"art_4", "art_57", "art_111", "art_113"}

OUT = Path(__file__).resolve().parents[1] / "data" / "aiact" / "corpus.jsonl"
UNSPLIT = {f"art_{n}" for n in range(102, 111)}  # citent les paragraphes d'autres règlements
SECTION_ID = re.compile(r"(?:art_\d+[a-z]?|anx_[IVX]+)$")
VOID = {"br", "hr", "img", "col", "meta", "link", "input"}
BLOCKS = {"p", "div", "table", "tr", "br"}
PARAGRAPH, ITEM = "\x01", "\x02"


class SectionParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack: list[tuple[str, str]] = []
        self.section: str | None = None
        self.text: dict[str, list[str]] = {}
        self.title: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag in BLOCKS and self.section:
            self.text[self.section].append("\n")
        if tag in VOID:
            return
        role = ""
        if SECTION_ID.match(attrs.get("id") or ""):
            role, self.section = "section", attrs["id"]
            self.text[self.section], self.title[self.section] = [], []
        elif "modref" in classes or "title-article-norm" in classes or "oj-ti-art" in classes \
                or "title-annex-1" in classes:
            role = "skip"
        elif {"stitle-article-norm", "oj-sti-art", "title-annex-2"} & set(classes):
            role = "title"
        elif {"superscript", "oj-super"} & set(classes) and self.section:
            self.text[self.section].append("^")
        elif "no-parag" in classes and self.section:
            self.text[self.section].append(PARAGRAPH)
        elif "grid-list" in classes:
            if self.section and not any(r == "list" for _, r in self.stack):
                self.text[self.section].append(ITEM)
            role = "list"
        self.stack.append((tag, role))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        while self.stack:
            open_tag, role = self.stack.pop()
            if role == "section":
                self.section = None
            if open_tag == tag:
                break

    def handle_data(self, data):
        roles = {role for _, role in self.stack}
        if self.section and "skip" not in roles:
            (self.title if "title" in roles else self.text)[self.section].append(data)


def clean(text: str) -> str:
    text = re.sub(r"[\x01\x02]", "", text)
    text = re.sub(r"\(\s*\^\d+\s*\)", "", text)
    text = re.sub(r"(?<!\d)\^|\^(?!\d)", "", text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.split("\n")]
    text = "\n".join(line for line in lines if line)
    return re.sub(r"(?m)^((?:\d+|[a-z]{1,4})(?: [a-z]{2,10})?[.)]|—|–)\n", r"\1 ", text)


def split_section(key: str, raw: str) -> list[tuple[str, str]]:
    if key in UNSPLIT or (key.startswith("anx_") and key != "anx_III"):
        parts = [raw]
    elif PARAGRAPH in raw:
        parts = raw.split(PARAGRAPH)
    elif key in ("art_3", "anx_III"):
        parts = raw.split(ITEM)
    else:
        parts = re.split(r"\n\s*(?=\d+\.\s{2,}\S)", raw)
    parts = [clean(p) for p in parts]
    if len(parts) == 1:
        return [("", parts[0])]
    result = []
    for part in parts[1:]:
        number = re.match(r"(\d+(?: [a-z]{2,10})?)\s?[.)]", part)
        if not number:
            raise ValueError(f"{key} : paragraphe sans numéro : {part[:60]!r}")
        result.append((number[1].replace(" ", ""), part))
    if parts[0]:
        result[0] = (result[0][0], parts[0] + "\n" + result[0][1])
    return result


def passages(html: str, source: str, prefix: str = "", only: set[str] | None = None) -> list[dict]:
    parser = SectionParser()
    parser.feed(html)
    rows = []
    for key, chunks in parser.text.items():
        if only and key not in only:
            continue
        kind, number = key.split("_")
        name = f"Article {number}" if kind == "art" else f"Annexe {number}"
        title = " ".join("".join(parser.title[key]).split())
        unit = "point" if key in ("art_3", "anx_III") else "paragraphe"
        for part, text in split_section(key, "".join(chunks)):
            rows.append({
                "id": f"{prefix}{'art' if kind == 'art' else 'annexe'}{number}" + (f".{part}" if part else ""),
                "title": f"{name}{f', {unit} {part}' if part else ''} : {title}",
                "text": text,
                "source": source,
            })
    return rows


def download(url: str) -> str:
    with urllib.request.urlopen(url, timeout=90) as response:
        return response.read().decode("utf-8")


def main() -> None:
    rows = passages(download(CONSOLIDATED), "version consolidée au 27 juillet 2026")
    rows += passages(download(ORIGINAL), "version initiale du 13 juin 2024, modifiée depuis",
                     prefix="v2024-", only=OUTDATED_ARTICLES)
    ids = [r["id"] for r in rows]
    if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"identifiants en double : {duplicates}")
    OUT.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    print(f"{len(rows)} passages écrits dans {OUT}")


if __name__ == "__main__":
    main()
