"""Deleting part of a span preserves retained glyphs, images, and subsequent edits."""
import tempfile
from pathlib import Path
import pymupdf
from server.services import pdf_edit_service as edit


def run():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for name, original, replacement in [
            ("chinese", "测试五个字", "测试五"),
            ("middle", "测试五个字", "测个字"),
            ("latin", "ABCDE", "ACE"),
            ("repeated", "人人人人人", "人人人"),
            ("spaces", "A B C", "ABC"),
            ("empty", "测试五个字", ""),
        ]:
            source = root / (name + ".pdf")
            with pymupdf.open() as doc:
                page = doc.new_page()
                pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 30), False)
                pix.clear_with(180)
                page.insert_image(page.rect, stream=pix.tobytes("png"))
                page.insert_text((72, 72), original, fontname="china-s", fontsize=20)
                page.insert_text((72, 120), "Neighbor", fontsize=16)
                doc.save(source)
            output = root / (name + "-edited.pdf")
            edit.apply_items(str(source), str(output), [], [{"page": 0, "span": 0, "text": replacement}])
            with pymupdf.open(output) as result, pymupdf.open(source) as before:
                text = "".join(result[0].get_text().split())
                assert text == replacement + "Neighbor", (name, text)
                assert len(result[0].get_images()) == 1
                visible = [code for run in result[0].get_texttrace()
                           if run["type"] == 0 and run["opacity"] > 0
                           for code, _, _, _ in run["chars"]]
                for char in replacement:
                    assert ord(char) in visible, (name, char)
                # Retain the original CJK font rather than writing fallback text.
                if replacement:
                    assert result[0].get_fonts()[0][3] == before[0].get_fonts()[0][3]
                result[0].get_pixmap()
                if replacement:
                    spans = edit._editable_spans(result[0], edit._text_spans(result[0]))
                    sid = next(i for i, s in spans.items() if "Neighbor" not in "".join(c["c"] for c in s["chars"]))
                    second = root / (name + "-second.pdf")
                    edit.apply_items(str(output), str(second), [], [{"page": 0, "span": sid, "text": "新文字"}])
                    with pymupdf.open(second) as again:
                        assert "新文字" in again[0].get_text()
                        again[0].get_pixmap()
            print("PASS", name)

if __name__ == "__main__":
    run()
