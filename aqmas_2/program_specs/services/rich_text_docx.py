"""
محرك معالجة وتنظيف وتصدير المحتوى النصي الغني (Rich Text HTML + الصور والجداول) إلى Word (.docx) و HTML/PDF.
مخصص لملحق (1): معايير المحتوى العلمي لهيئة اعتماد دولية.
"""

from __future__ import annotations

import base64
from html import escape
from html.parser import HTMLParser
import io
from pathlib import Path
import re
import urllib.parse

from django.conf import settings
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from PIL import Image

from core.docx_styler import (
    PRIMARY_COLOR,
    apply_header_row_style,
    set_ltr,
    set_rtl,
    set_table_rtl,
    style_table_cell,
)

ALLOWED_TAGS = {
    "p",
    "div",
    "span",
    "br",
    "hr",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "strong",
    "b",
    "em",
    "i",
    "u",
    "s",
    "sub",
    "sup",
    "ul",
    "ol",
    "li",
    "blockquote",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "a",
    "img",
}

VOID_TAGS = {"br", "hr", "img"}
FORBIDDEN_BLOCK_TAGS = {"script", "style", "iframe", "object", "embed", "form", "svg", "math"}

SAFE_STYLE_KEYS = {
    "color",
    "background-color",
    "text-align",
    "font-weight",
    "font-style",
    "text-decoration",
    "font-size",
    "width",
    "max-width",
    "direction",
    "margin",
    "margin-top",
    "margin-bottom",
    "padding",
    "border",
    "border-collapse",
}


def _clean_style_attr(raw_style: str) -> str:
    cleaned = []
    for part in (raw_style or "").split(";"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        key = k.strip().lower()
        val = v.strip()
        if key not in SAFE_STYLE_KEYS:
            continue
        if any(bad in val.lower() for bad in ("expression", "javascript:", "url(")):
            continue
        cleaned.append(f"{key}: {val}")
    return "; ".join(cleaned)


class _SafeHTMLSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        t = tag.lower()
        if t in FORBIDDEN_BLOCK_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return
        if t == "font":
            t = "span"
        if t not in ALLOWED_TAGS:
            return

        safe_attrs = []
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}
        if "dir" in attr_map and attr_map["dir"].lower() in ("rtl", "ltr", "auto"):
            safe_attrs.append(f'dir="{attr_map["dir"].lower()}"')
        if "align" in attr_map and attr_map["align"].lower() in ("right", "left", "center", "justify"):
            safe_attrs.append(f'align="{attr_map["align"].lower()}"')
        if "style" in attr_map:
            st = _clean_style_attr(attr_map["style"])
            if st:
                safe_attrs.append(f'style="{escape(st, quote=True)}"')
        if t in ("td", "th"):
            for span_attr in ("colspan", "rowspan"):
                if attr_map.get(span_attr, "").isdigit():
                    safe_attrs.append(f'{span_attr}="{attr_map[span_attr]}"')
        if t == "a":
            href = attr_map.get("href", "").strip()
            if href.startswith(("http://", "https://", "mailto:", "/")):
                safe_attrs.append(f'href="{escape(href, quote=True)}"')
                safe_attrs.append('target="_blank" rel="noopener noreferrer"')
        if t == "img":
            src = attr_map.get("src", "").strip()
            if src.startswith(("/media/", "media/", "http://", "https://", "data:image/")):
                safe_attrs.append(f'src="{escape(src, quote=True)}"')
                alt = attr_map.get("alt", "")
                if alt:
                    safe_attrs.append(f'alt="{escape(alt, quote=True)}"')
                w = attr_map.get("width", "").strip()
                if re.match(r"^\d+(%|px)?$", w):
                    safe_attrs.append(f'width="{w}"')
            else:
                return

        attr_str = (" " + " ".join(safe_attrs)) if safe_attrs else ""
        self.out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in FORBIDDEN_BLOCK_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0:
            return
        if t == "font":
            t = "span"
        if t in ALLOWED_TAGS and t not in VOID_TAGS:
            self.out.append(f"</{t}>")

    def handle_data(self, data: str):
        if self._skip_depth == 0 and data:
            self.out.append(escape(data))


def sanitize_rich_html(html_str: str | None) -> str:
    """تنظيف كود HTML الغني من أي وسوم ضارة مع الحفاظ الكامل على التنسيقات والجداول والصور."""
    if not html_str or not html_str.strip():
        return ""
    parser = _SafeHTMLSanitizer()
    parser.feed(html_str)
    parser.close()
    return "".join(parser.out).strip()


def build_default_annex1_html(program, bodies_refs) -> str:
    """بناء مسودة نص غني مبدئية لملحق (1) انطلاقاً من الهيئات الدولية المسجلة."""
    prog_name = program.program_name if program else "البرنامج الأكاديمي"
    parts = [
        f'<h2>المعايير والإرشادات المرجعية الدولية للمحتوى العلمي — {escape(prog_name)}</h2>',
        f'<p>يستند المحتوى العلمي لبرنامج <strong>{escape(prog_name)}</strong> إلى أحدث الإرشادات والمعايير الدولية الصادرة عن الهيئات والجمعيات العلمية العالمية المتخصصة:</p>',
    ]
    if bodies_refs:
        for br in bodies_refs:
            title = br.university_name or br.program_accrediting_body or "International Standard"
            body_org = br.program_accrediting_body or br.faculty or ""
            parts.append(f'<h3 dir="ltr" style="text-align:left;">{escape(title)}</h3>')
            if body_org or br.url:
                meta_txt = " | ".join(filter(None, [body_org, br.country, br.url]))
                parts.append(f'<p dir="ltr" style="text-align:left; color:#475569;"><em>{escape(meta_txt)}</em></p>')
            if br.program_takeaways:
                parts.append(f"<p>{escape(br.program_takeaways)}</p>")
            ros = list(br.reference_objective.all().order_by("objective_order", "pk"))
            if ros:
                parts.append("<h4>المحاور والأهداف المرجعية:</h4><ul>")
                for ro in ros:
                    parts.append(f'<li dir="ltr" style="text-align:left;">{escape(ro.objective_text)}</li>')
                parts.append("</ul>")
            los = list(br.learning_outcomes.all().order_by("outcome_code", "pk"))
            if los:
                parts.append("<h4>المعايير ومخرجات التعلم الدولية المعتمدة:</h4><ul>")
                for lo in los:
                    code_part = f"<strong>({escape(lo.outcome_code)})</strong> " if lo.outcome_code else ""
                    parts.append(
                        f'<li dir="ltr" style="text-align:left;">{code_part}{escape(lo.outcome_text or "")}</li>'
                    )
                parts.append("</ul>")
    else:
        parts.append(
            "<p>لم تُضف بيانات للهيئات الدولية المرجعية بعد.</p>"
        )
    return "\n".join(parts)


# ==============================================================================
# تحويل HTML الغني (فقرات + قوائم + جداول + صور) إلى مستند Word (.docx)
# ==============================================================================


class _DomNode:
    def __init__(self, tag: str, attrs: dict[str, str] | None = None, text: str = ""):
        self.tag = tag
        self.attrs = attrs or {}
        self.text = text
        self.children: list[_DomNode] = []


class _MiniTreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _DomNode("root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        t = tag.lower()
        node = _DomNode(t, {k.lower(): (v or "") for k, v in attrs if k})
        self.stack[-1].children.append(node)
        if t not in VOID_TAGS:
            self.stack.append(node)

    def handle_endtag(self, tag: str):
        t = tag.lower()
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == t:
                del self.stack[idx:]
                break

    def handle_data(self, data: str):
        if data:
            self.stack[-1].children.append(_DomNode("#text", text=data))


def _parse_style_dict(style_str: str) -> dict[str, str]:
    res = {}
    for chunk in (style_str or "").split(";"):
        if ":" in chunk:
            k, v = chunk.split(":", 1)
            res[k.strip().lower()] = v.strip()
    return res


def _parse_rgb_color(val: str) -> RGBColor | None:
    if not val:
        return None
    s = val.strip()
    m_hex = re.match(r"^#([0-9a-fA-F]{6})$", s)
    if m_hex:
        hx = m_hex.group(1)
        return RGBColor(int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
    m_hex3 = re.match(r"^#([0-9a-fA-F]{3})$", s)
    if m_hex3:
        hx = m_hex3.group(1)
        return RGBColor(int(hx[0] * 2, 16), int(hx[1] * 2, 16), int(hx[2] * 2, 16))
    m_rgb = re.match(r"^rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)$", s, re.IGNORECASE)
    if m_rgb:
        r, g, b = (min(255, int(x)) for x in m_rgb.groups())
        return RGBColor(r, g, b)
    return None


def _resolve_image_bytes_and_width(node: _DomNode, max_width_inches: float = 6.2) -> tuple[io.BytesIO | None, float]:
    src = (node.attrs.get("src") or "").strip()
    if not src:
        return None, max_width_inches

    raw_bytes: bytes | None = None
    if src.startswith("data:image/") and "," in src:
        header, b64_part = src.split(",", 1)
        if ";base64" in header:
            try:
                raw_bytes = base64.b64decode(b64_part)
            except Exception:
                raw_bytes = None
    else:
        parsed_path = urllib.parse.unquote(urllib.parse.urlparse(src).path)
        media_url = "/" + settings.MEDIA_URL.strip("/") + "/"
        rel_path = None
        if parsed_path.startswith(media_url):
            rel_path = parsed_path[len(media_url) :]
        elif parsed_path.startswith("media/"):
            rel_path = parsed_path[len("media/") :]
        if rel_path:
            disk_path = (Path(settings.MEDIA_ROOT) / rel_path).resolve()
            media_root = Path(settings.MEDIA_ROOT).resolve()
            if disk_path.is_relative_to(media_root) and disk_path.is_file():
                raw_bytes = disk_path.read_bytes()

    if not raw_bytes:
        return None, max_width_inches

    # Normalize via Pillow into PNG/JPEG stream and determine target width
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            px_w, _px_h = img.size
            out_buf = io.BytesIO()
            fmt = img.format if img.format in ("PNG", "JPEG") else "PNG"
            save_img = img
            if fmt == "PNG" and img.mode not in ("RGB", "RGBA", "L", "P"):
                save_img = img.convert("RGBA")
            elif fmt == "JPEG" and img.mode != "RGB":
                save_img = img.convert("RGB")
            save_img.save(out_buf, format=fmt)
            out_buf.seek(0)
    except Exception:
        return None, max_width_inches

    style_d = _parse_style_dict(node.attrs.get("style", ""))
    w_spec = style_d.get("width") or node.attrs.get("width") or ""
    target_w = min(max_width_inches, max(1.5, px_w / 96.0))
    if w_spec.endswith("%"):
        try:
            pct = max(15.0, min(100.0, float(w_spec[:-1])))
            target_w = round(max_width_inches * (pct / 100.0), 2)
        except ValueError:
            pass
    elif w_spec.endswith("px") or w_spec.isdigit():
        try:
            px = float(w_spec.replace("px", ""))
            target_w = min(max_width_inches, max(1.0, px / 96.0))
        except ValueError:
            pass

    return out_buf, target_w


def _node_plain_text(node: _DomNode) -> str:
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    return "".join(_node_plain_text(ch) for ch in node.children)


def _emit_inline_runs(paragraph, node: _DomNode, fmt: dict):
    if node.tag == "#text":
        txt = node.text
        if not txt:
            return
        r = paragraph.add_run(txt)
        r.font.name = "Arial"
        r.font.size = Pt(fmt.get("size", 10.5))
        if fmt.get("bold"):
            r.font.bold = True
        if fmt.get("italic"):
            r.font.italic = True
        if fmt.get("underline"):
            r.font.underline = True
        if fmt.get("color"):
            r.font.color.rgb = fmt["color"]
        return

    if node.tag == "br":
        paragraph.add_run("\n")
        return

    if node.tag == "img":
        img_stream, w_in = _resolve_image_bytes_and_width(node)
        if img_stream:
            r = paragraph.add_run()
            r.add_picture(img_stream, width=Inches(w_in))
        return

    next_fmt = dict(fmt)
    if node.tag in ("strong", "b"):
        next_fmt["bold"] = True
    elif node.tag in ("em", "i"):
        next_fmt["italic"] = True
    elif node.tag == "u":
        next_fmt["underline"] = True

    st = _parse_style_dict(node.attrs.get("style", ""))
    if st.get("font-weight", "").lower() in ("bold", "700", "800", "900"):
        next_fmt["bold"] = True
    if st.get("font-style", "").lower() == "italic":
        next_fmt["italic"] = True
    if "underline" in st.get("text-decoration", "").lower():
        next_fmt["underline"] = True
    rgb = _parse_rgb_color(st.get("color", ""))
    if rgb:
        next_fmt["color"] = rgb

    for ch in node.children:
        _emit_inline_runs(paragraph, ch, next_fmt)


def _apply_paragraph_direction_and_align(p, node: _DomNode, default_rtl: bool = True):
    st = _parse_style_dict(node.attrs.get("style", ""))
    dir_val = (node.attrs.get("dir") or st.get("direction") or "").lower()
    align_val = (st.get("text-align") or node.attrs.get("align") or "").lower()

    is_ltr = dir_val == "ltr" or (not dir_val and not default_rtl)
    if is_ltr:
        set_ltr(p)
    else:
        set_rtl(p)

    if align_val == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align_val == "left":
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    elif align_val == "right":
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    elif align_val == "justify":
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def _render_html_table_to_docx(doc, tbl_node: _DomNode):
    tr_nodes: list[_DomNode] = []
    for child in tbl_node.children:
        if child.tag == "tr":
            tr_nodes.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            tr_nodes.extend(c for c in child.children if c.tag == "tr")

    if not tr_nodes:
        return

    max_cols = max(
        (sum(1 for c in tr.children if c.tag in ("td", "th")) for tr in tr_nodes),
        default=0,
    )
    if max_cols == 0:
        return

    table = doc.add_table(rows=len(tr_nodes), cols=max_cols)
    set_table_rtl(table)

    for r_idx, tr in enumerate(tr_nodes):
        cells = [c for c in tr.children if c.tag in ("td", "th")]
        is_header_row = r_idx == 0 and any(c.tag == "th" for c in cells)
        for c_idx in range(min(len(cells), max_cols)):
            c_node = cells[c_idx]
            txt = _node_plain_text(c_node).strip()
            cell = table.rows[r_idx].cells[c_idx]
            cell.paragraphs[0].text = txt or "—"
            if not is_header_row:
                c_dir = (c_node.attrs.get("dir") or "").lower()
                style_table_cell(
                    cell,
                    bold=(c_node.tag == "th"),
                    font_size=9.0,
                    align=WD_ALIGN_PARAGRAPH.LEFT if c_dir == "ltr" else WD_ALIGN_PARAGRAPH.RIGHT,
                    ltr=(c_dir == "ltr"),
                )
        if is_header_row:
            apply_header_row_style(table.rows[r_idx], fill_hex="1E3A8A", font_size=9.0)


BLOCK_TAGS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "ul", "ol", "table", "hr"}


def _contains_img(node: _DomNode) -> bool:
    """فحص عودي للتحقق من وجود وسم <img> داخل العنصر أو أي عنصر متداخل بداخله."""
    if node.tag == "img":
        return True
    return any(_contains_img(c) for c in node.children)


def _render_dom_children(doc, parent: _DomNode):
    for node in parent.children:
        t = node.tag
        if t == "#text":
            if node.text.strip():
                p = doc.add_paragraph()
                set_rtl(p)
                r = p.add_run(node.text.strip())
                r.font.name = "Arial"
                r.font.size = Pt(10.5)
            continue

        if t == "hr":
            continue

        if t == "table":
            _render_html_table_to_docx(doc, node)
            continue

        if t in ("ul", "ol"):
            li_items = [c for c in node.children if c.tag == "li"]
            for idx, li in enumerate(li_items, start=1):
                p = doc.add_paragraph()
                _apply_paragraph_direction_and_align(p, li)
                prefix = f"{idx}. " if t == "ol" else "• "
                r_pre = p.add_run(prefix)
                r_pre.font.name = "Arial"
                r_pre.font.bold = True
                r_pre.font.size = Pt(10.5)
                for ch in li.children:
                    _emit_inline_runs(p, ch, {"size": 10.5})
            continue

        if t == "img":
            img_stream, w_in = _resolve_image_bytes_and_width(node)
            if img_stream:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.add_run().add_picture(img_stream, width=Inches(w_in))
            continue

        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            sizes = {"h1": 14.0, "h2": 12.5, "h3": 11.5, "h4": 10.5, "h5": 10.0, "h6": 10.0}
            p = doc.add_paragraph()
            _apply_paragraph_direction_and_align(p, node)
            for ch in node.children:
                _emit_inline_runs(
                    p,
                    ch,
                    {"size": sizes.get(t, 11.5), "bold": True, "color": PRIMARY_COLOR},
                )
            continue

        if t in ("p", "div", "blockquote"):
            # If a div wraps nested blocks, recurse cleanly instead of flattening
            if t == "div" and any(c.tag in BLOCK_TAGS for c in node.children):
                _render_dom_children(doc, node)
                continue
            has_img = _contains_img(node)
            if not _node_plain_text(node).strip() and not has_img:
                continue
            p = doc.add_paragraph()
            _apply_paragraph_direction_and_align(p, node)
            for ch in node.children:
                _emit_inline_runs(p, ch, {"size": 10.5})
            continue

        # Inline element directly under root
        if _node_plain_text(node).strip() or _contains_img(node):
            p = doc.add_paragraph()
            set_rtl(p)
            _emit_inline_runs(p, node, {"size": 10.5})


def render_rich_html_to_docx(doc, html_str: str):
    """تحويل نص HTML الغني المعتمد إلى فقرات وجداول وصور حقيقية داخل مستند Word."""
    clean_html = sanitize_rich_html(html_str)
    if not clean_html:
        return False
    builder = _MiniTreeBuilder()
    builder.feed(clean_html)
    builder.close()
    _render_dom_children(doc, builder.root)
    return True
