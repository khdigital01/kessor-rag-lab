"""HTML parser: keeps article content, headings, lists and tables; drops navigation, scripts,
forms and advertising. Scripts are removed, never executed."""
from __future__ import annotations

import re
from pathlib import Path

from shared.extracted import DocumentBuilder, ExtractedDocument

from .base import ParseOptions, read_text
from .text_parser import render_table

DROP_TAGS = ["script", "style", "noscript", "iframe", "nav", "header", "footer", "aside", "form", "svg",
             "button", "input", "select", "textarea", "template", "object", "embed", "canvas", "link", "meta"]
NOISE = re.compile(r"(^|[\s_-])(ad|ads|advert|advertisement|banner|cookie|sidebar|menu|breadcrumb|promo|share|social|newsletter|popup|subscribe)([\s_-]|$)", re.I)
HEADINGS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}


class HtmlParser:
    kind = "html"

    def parse(self, path: Path, options: ParseOptions) -> ExtractedDocument:
        return parse_html(read_text(path, options.encoding), options.title_hint)


def parse_html(html: str, title_hint: str | None = None) -> ExtractedDocument:
    from bs4 import BeautifulSoup, NavigableString, Tag

    soup = BeautifulSoup(html, "lxml")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else None
    for t in soup(DROP_TAGS):
        t.decompose()
    for t in soup.find_all(attrs={"role": ["navigation", "banner", "contentinfo", "complementary"]}):
        t.decompose()
    for t in list(soup.find_all(True)):
        if getattr(t, "decomposed", False):
            continue
        attrs = getattr(t, "attrs", None) or {}
        marker = " ".join(attrs.get("class", []) if isinstance(attrs.get("class"), list) else [str(attrs.get("class", ""))])
        marker += " " + str(attrs.get("id", ""))
        if marker.strip() and NOISE.search(marker):
            t.decompose()

    root = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"}) or soup.body or soup
    b = DocumentBuilder(title=title_hint or page_title)
    first_h1 = None

    def text_of(el: Tag) -> str:
        return " ".join(el.get_text(" ", strip=True).split())

    def walk(node: Tag) -> None:
        nonlocal first_h1
        loose: list[str] = []

        def flush_loose() -> None:
            if loose:
                b.add("paragraph", " ".join(loose))
                loose.clear()

        for child in node.children:
            if isinstance(child, NavigableString):
                s = str(child).strip()
                if s and child.__class__.__name__ == "NavigableString":
                    loose.append(s)
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name.lower()
            if name in HEADINGS:
                flush_loose()
                t = text_of(child)
                if t:
                    b.add("heading", t, level=HEADINGS[name])
                    if name == "h1" and not first_h1:
                        first_h1 = t
            elif name in ("p", "blockquote", "figcaption", "dd", "dt"):
                flush_loose()
                b.add("paragraph", text_of(child))
            elif name == "pre":
                flush_loose()
                b.add("code", child.get_text("\n"))
            elif name in ("ul", "ol"):
                flush_loose()
                items = [text_of(li) for li in child.find_all("li", recursive=False)]
                prefix = (lambda i: f"{i}.") if name == "ol" else (lambda i: "-")
                b.add("list", "\n".join(f"{prefix(i + 1)} {it}" for i, it in enumerate(items) if it))
            elif name == "table":
                flush_loose()
                rows = []
                for tr in child.find_all("tr"):
                    rows.append([text_of(c) for c in tr.find_all(["th", "td"])])
                rows = [r for r in rows if any(r)]
                if rows:
                    header, data = rows[0], rows[1:]
                    b.add("table", render_table(header, data),
                          data={"header": header, "rows": data, "row_numbers": list(range(2, len(data) + 2))})
            elif name in ("br", "hr", "img"):
                continue
            elif name in ("span", "a", "strong", "em", "b", "i", "code", "small", "abbr", "time", "mark", "u"):
                t = text_of(child)
                if t:
                    loose.append(t)
            else:
                flush_loose()
                walk(child)
        flush_loose()

    walk(root)
    doc = b.build()
    doc.title = title_hint or page_title or first_h1
    return doc
