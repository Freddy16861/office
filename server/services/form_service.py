"""
PDF 表单填写
列出 PDF 里的表单域（文本框、复选框、单选、下拉、列表），按名称填值；可选「锁定」：把填好的内容
画进页面并去掉表单域，别人收到后不能再改。

PyMuPDF 生成的表单外观对部分汉字缺字，所以：
- 锁定时，文本类的值由我们用内嵌中文字体直接画在框里；复选 / 单选用表单自己的外观烘焙；
- 不锁定时，写入值并打开 NeedAppearances，让 Adobe、WPS 等阅读器打开时按值重新生成外观。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pymupdf

from server.services.pdf_edit_service import CJK_FONT, EditError, _open, _save, _use_font

TEXTUAL = {pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX}
KIND = {
    pymupdf.PDF_WIDGET_TYPE_TEXT: "text",
    pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "select",
    pymupdf.PDF_WIDGET_TYPE_LISTBOX: "select",
    pymupdf.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    pymupdf.PDF_WIDGET_TYPE_BUTTON: "button",
}


def _on_state(w) -> str:
    try:
        s = w.on_state()
    except Exception:
        s = None
    return s if s not in (None, False, "Off") else "Yes"


def _choices(w) -> List[str]:
    out = []
    for c in w.choice_values or []:
        out.append(c[1] if isinstance(c, (list, tuple)) and len(c) > 1 else (c[0] if isinstance(c, (list, tuple)) else str(c)))
    return out


class FormService:
    @staticmethod
    def list_fields(path: str) -> Dict[str, Any]:
        doc = _open(path)
        try:
            fields: Dict[str, Dict[str, Any]] = {}
            for page in doc:
                for w in page.widgets():
                    kind = KIND.get(w.field_type)
                    if kind in (None, "button", "signature") or not w.field_name:
                        continue
                    f = fields.get(w.field_name)
                    if f is None:
                        f = fields[w.field_name] = {
                            "name": w.field_name, "kind": kind, "label": (w.field_label or "").strip(),
                            "page": page.number + 1, "value": "", "options": [],
                            "multiline": bool(w.field_flags & (1 << 12)) if kind == "text" else False,
                            "readonly": bool(w.field_flags & 1),
                            "max_len": w.text_maxlen or 0 if kind == "text" else 0,
                            "y": round(w.rect.y0 / page.rect.height, 4),
                        }
                    if kind == "checkbox":
                        f["value"] = "true" if w.field_value not in (None, "", "Off", False) else ""
                    elif kind == "radio":
                        opt = _on_state(w)
                        if opt not in f["options"]:
                            f["options"].append(opt)
                        if w.field_value not in (None, "", "Off", False):
                            f["value"] = opt
                    elif kind == "select":
                        f["options"] = _choices(w)
                        f["value"] = w.field_value if isinstance(w.field_value, str) else ""
                    else:
                        f["value"] = w.field_value or ""
            ordered = sorted(fields.values(), key=lambda f: (f["page"], f["y"]))
            return {"fields": ordered, "page_count": len(doc)}
        finally:
            doc.close()

    @staticmethod
    def fill(path: str, output: str, values: Dict[str, Any], flatten: bool = False) -> Dict[str, Any]:
        doc = _open(path)
        filled = set()
        try:
            has_fields = False
            for page in doc:
                text_jobs = []
                for w in list(page.widgets()):
                    has_fields = True
                    name = w.field_name
                    kind = KIND.get(w.field_type)
                    if name not in values or kind in (None, "button", "signature"):
                        if flatten and w.field_type in TEXTUAL and w.field_value:
                            text_jobs.append((w.rect, str(w.field_value), w.text_fontsize, kind))
                            page.delete_widget(w)
                        continue
                    val = values[name]
                    if kind == "checkbox":
                        on = str(val).lower() in ("1", "true", "yes", "on", _on_state(w).lower())
                        w.field_value = _on_state(w) if on else "Off"
                        w.update()
                    elif kind == "radio":
                        w.field_value = _on_state(w) if str(val) == _on_state(w) else "Off"
                        w.update()
                    else:
                        text = "" if val is None else str(val)
                        if kind == "text" and w.text_maxlen:
                            text = text[: w.text_maxlen]
                        if flatten:
                            if text:
                                text_jobs.append((w.rect, text, w.text_fontsize,
                                                  "multiline" if w.field_flags & (1 << 12) else kind))
                            page.delete_widget(w)
                        else:
                            w.field_value = text
                            try:
                                w.update()
                            except Exception:
                                pass
                    filled.add(name)
                if text_jobs:
                    _use_font(page)
                    for rect, text, size, kind in text_jobs:
                        _draw_value(page, rect, text, size, kind == "multiline")
            if not has_fields:
                raise EditError("这个 PDF 没有可填写的表单域。没有表单域的 PDF 请用「编辑 PDF」在页面上加文字。")
            if flatten:
                doc.bake(annots=False, widgets=True)
            else:
                try:
                    cat = doc.pdf_catalog()
                    af = doc.xref_get_key(cat, "AcroForm")
                    if af[0] == "xref":
                        doc.xref_set_key(int(af[1].split()[0]), "NeedAppearances", "true")
                    elif af[0] == "dict":
                        doc.xref_set_key(cat, "AcroForm/NeedAppearances", "true")
                except Exception:
                    pass
            _save(doc, output, subset=flatten)
        finally:
            doc.close()
        return {"filled_count": len(filled), "flattened": flatten}


def _draw_value(page: pymupdf.Page, rect: pymupdf.Rect, text: str, size: float, multiline: bool):
    """在表单框里画文字：单行垂直居中、按框高定字号；多行从上往下排，放不下就缩小"""
    r = pymupdf.Rect(rect).normalize()  # 表单域坐标是未旋转的页面坐标，与 insert_text 一致
    pad = 2
    box = pymupdf.Rect(r.x0 + pad, r.y0 + 1, r.x1 - pad, r.y1 - 1)
    fs = float(size or 0) or (min(12.0, max(6.0, (r.height - 4) * 0.75)) if not multiline else 10.0)
    font = pymupdf.Font("cjk")
    if not multiline:
        while fs > 5 and font.text_length(text, fontsize=fs) > box.width:
            fs -= 0.5
        y = box.y0 + (box.height + fs * 0.7) / 2
        page.insert_text((box.x0, y), text, fontname=CJK_FONT, fontsize=fs, rotate=page.rotation)
        return
    while fs >= 5:
        left = page.insert_textbox(box, text, fontname=CJK_FONT, fontsize=fs, rotate=page.rotation)
        if left >= 0:
            return
        fs -= 1
    page.insert_textbox(box, text, fontname=CJK_FONT, fontsize=5, rotate=page.rotation)
