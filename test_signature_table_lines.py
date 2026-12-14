"""Regression: moving signatures must not delete adjacent table lines, and thick handwriting
inside a transparent signature image must not be mistaken for table borders."""
import os
import sys
import tempfile

import cv2
import numpy as np
import pymupdf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from server.services.pdf_edit_service import apply_items  # noqa: E402
from server.services.pdf_image_objects import split_page_objects  # noqa: E402


def _signature_path(page, x0, y0, color=(0, 0, 0)):
    shape = page.new_shape()
    for k in range(40):
        x = x0 + k * 1.4
        shape.draw_bezier((x, y0 + 20), (x + 3, y0 + 2), (x + 6, y0 + 26), (x + 9, y0 + 8))
    shape.finish(color=color, width=0.6)
    shape.commit()


def _thick_signature_png():
    img = np.zeros((500, 700, 4), np.uint8)
    strokes = [((150, 150), (300, 140)), ((220, 140), (230, 420)), ((260, 150), (280, 400)),
               ((100, 330), (330, 260)), ((200, 300), (340, 380)), ((380, 120), (520, 125)),
               ((450, 90), (455, 420)), ((380, 330), (560, 260)), ((420, 200), (540, 400))]
    for a, b in strokes:
        cv2.line(img, a, b, (20, 20, 20, 255), 22, cv2.LINE_AA)
    ok, buf = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA))
    return buf.tobytes()


def main():
    tmp = tempfile.mkdtemp()
    src, out = os.path.join(tmp, "in.pdf"), os.path.join(tmp, "out.pdf")
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    # Table: one vertical divider (1.44pt) and row lines
    page.draw_line((300, 100), (300, 700), color=(0, 0, 0), width=1.44)
    for y in range(100, 701, 32):
        page.draw_line((100, y), (500, y), color=(0, 0, 0), width=0.72)
    _signature_path(page, 300.5, 135)          # touches the divider
    _signature_path(page, 330, 230)            # drawn over a transparent image
    page.insert_image(pymupdf.Rect(320, 225, 440, 310), stream=_thick_signature_png())
    doc.save(src)

    listed = split_page_objects(src, 0)
    vec = [r for r in listed["regions"] if r["kind"] == "vector"]
    assert len(vec) == 2, f"expected 2 vector signatures, got {vec}"
    img_regions = [r for r in listed["regions"] if r["kind"] == "region"]
    assert len(img_regions) <= 1, f"thick handwriting split into fragments: {img_regions}"

    regs = []
    for g in vec:
        box = {k: g[k] for k in "xywh"}
        regs.append({"page": 0, "src": box, "action": "vector_move", "dst": {**box, "x": 0.2}})
    apply_items(src, out, [], region_edits=regs)
    with pymupdf.open(out) as result:
        drawings = result[0].get_drawings()
        assert any(abs(d["rect"].x0 - 300) < 0.2 and d["rect"].height > 500 for d in drawings), "divider removed"
        rows = [d for d in drawings if d["rect"].width > 350 and d["rect"].height < 1]
        assert len(rows) == 19, f"row lines removed: {len(rows)}"
    # Editor preview background must equal the saved page minus the moved copies (same removal code)
    from unittest import mock
    from server.services import pdf_edit_service as svc
    deletes = [{**r, "action": "vector_delete", "dst": None} for r in regs]
    apply_items(src, out, [], region_edits=deletes)
    with pymupdf.open(out) as saved:
        expected = svc._render_doc_page(saved, 0, 800)
    with mock.patch.object(svc, "session_file", lambda token: __import__("pathlib").Path(src)):
        preview = svc.render_removal_preview("t", 0, 800, {"region_edits": regs})
    assert preview == expected, "preview background differs from saved result"
    print("PASS signature move keeps table lines; thick handwriting stays whole; preview == save")


if __name__ == "__main__":
    main()
