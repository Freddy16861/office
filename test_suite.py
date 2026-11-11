"""
Automated Test Suite for Value-Added Office Toolbox
测试套件：覆盖格式互转、表格提取、PPT重建、长图、压缩瘦身、去水印、离线OCR与文档比对
"""

import os
import cv2
import numpy as np
import pymupdf
from docx import Document
from docx.oxml import parse_xml
from fastapi.testclient import TestClient
from server.main import app
from server.services.pdf_service import PDFService
from server.storage.manager import StorageManager

client = TestClient(app)

def _body_pdf(path, pages=3):
    doc = pymupdf.open()
    for n in range(pages):
        page = doc.new_page()
        for i in range(45):
            page.insert_text((50, 60 + i * 16), f"Page {n + 1} line {i + 1} contract clause alpha beta gamma delta epsilon zeta", fontsize=11)
    doc.save(path)
    doc.close()


def _word_counts(path):
    with pymupdf.open(path) as doc:
        return [len(page.get_text("words")) for page in doc]


def _analyze(path):
    with open(path, "rb") as f:
        res = client.post("/api/pdf/watermark/analyze", files={"file": (os.path.basename(path), f)})
    assert res.status_code == 200, res.text
    return res.json()


def _clean(token, **body):
    res = client.post("/api/pdf/watermark/clean", json={"token": token, **body})
    assert res.status_code == 200, res.text
    found = StorageManager.find_file(res.json()["filename"])
    assert found, "结果文件应当存在"
    return res.json(), str(found)


def check_doc_watermark(temp_dir):
    body = os.path.join(temp_dir, "wm_body.pdf")
    _body_pdf(body)
    expected = _word_counts(body)

    # 斜放半透明文字水印：不输入任何文字也能找到；正文一个词都不能少（旧实现会删掉约一半）
    text_pdf = os.path.join(temp_dir, "wm_text.pdf")
    PDFService.add_watermark(body, text_pdf, "CONFIDENTIAL", font_size=60)
    data = _analyze(text_pdf)
    picked = [c for c in data["candidates"] if c["preselect"]]
    assert len(picked) == 1 and picked[0]["text"] == "CONFIDENTIAL" and picked[0]["every_page"], data
    page = client.get(f"/api/pdf/watermark/session/{data['token']}/page/0", params={"keys": [picked[0]["key"]]})
    assert page.status_code == 200 and page.headers["content-type"] == "image/jpeg"
    res, out = _clean(data["token"], keys=[picked[0]["key"]])
    assert res["removed_objects"] == 1
    assert _word_counts(out) == expected, _word_counts(out)
    with pymupdf.open(out) as doc:
        assert not any("CONFIDENTIAL" in p.get_text() for p in doc)

    # 重复出现的图片：列出但不默认勾选（可能是页眉 Logo）；勾选后才删除
    mark = np.zeros((200, 600, 4), np.uint8)
    cv2.putText(mark, "DRAFT", (60, 150), cv2.FONT_HERSHEY_SIMPLEX, 5, (160, 160, 160, 110), 12)
    png = cv2.imencode(".png", mark)[1].tobytes()
    image_pdf = os.path.join(temp_dir, "wm_image.pdf")
    with pymupdf.open(body) as doc:
        for p in doc:
            p.insert_image(pymupdf.Rect(100, 300, 500, 433), stream=png, overlay=True)
        doc.save(image_pdf)
    data = _analyze(image_pdf)
    images = [c for c in data["candidates"] if c["kind"] == "image"]
    assert len(images) == 1 and not images[0]["preselect"] and images[0]["every_page"], data
    _, out = _clean(data["token"], keys=[images[0]["key"]])
    assert _word_counts(out) == expected
    with pymupdf.open(out) as doc:
        assert not any(p.get_images() for p in doc), "图片水印应被删除"

    # 扫描件：框选后水印变回纸色，压在下面的文字和 OCR 文字层都保留
    paper = 250
    scan = np.full((1100, 850, 3), paper, np.uint8)
    for y in range(80, 1060, 40):
        cv2.putText(scan, "Scanned contract clause 12345", (40, y), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (30, 30, 30), 2)
    clean_scan = scan.copy()
    stroke = np.zeros(scan.shape[:2], np.uint8)
    cv2.putText(stroke, "SAMPLE", (120, 560), cv2.FONT_HERSHEY_SIMPLEX, 4, 255, 8)
    light = (stroke > 0) & (scan.mean(axis=2) > 128)
    scan[light] = (205, 205, 205)
    scan_pdf = os.path.join(temp_dir, "wm_scan.pdf")
    doc = pymupdf.open()
    for _ in range(2):
        p = doc.new_page(width=612, height=792)
        p.insert_image(p.rect, stream=cv2.imencode(".png", scan)[1].tobytes())
        p.insert_text((40, 60), "OCR layer text", fontsize=11, render_mode=3)
    doc.save(scan_pdf)
    doc.close()
    data = _analyze(scan_pdf)
    assert data["scanned"], data
    region = {"page": 0, "x": 90 / 850, "y": 440 / 1100, "w": 620 / 850, "h": 160 / 1100}
    res, out = _clean(data["token"], regions=[region])
    assert res["cleaned_pages"] == 1
    with pymupdf.open(out) as doc:
        assert "OCR layer text" in doc[0].get_text(), "OCR 文字层应保留"
        info = doc[0].get_images(full=True)
        assert len(info) == 1, "应就地替换图片，而不是把整页转成图片"
        fixed = pymupdf.Pixmap(doc, info[0][0])
        arr = np.frombuffer(fixed.samples, np.uint8).reshape(fixed.h, fixed.w, fixed.n)[..., :3]
        assert (fixed.w, fixed.h) == (850, 1100), "应保持原分辨率"
    assert arr[light].mean() > paper - 15, "水印应变回纸色"
    ink = (stroke > 0) & (clean_scan.mean(axis=2) < 80)
    assert ink.sum() > 50 and arr[ink].mean() < 110, "水印下的文字应保留"
    box = np.zeros(scan.shape[:2], bool)
    box[440:600, 90:710] = True
    assert np.abs(arr[~cv2.dilate(box.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)].astype(int) - clean_scan[~cv2.dilate(box.astype(np.uint8), np.ones((9, 9), np.uint8)).astype(bool)].astype(int)).max() <= 12, "框外不应变化"
    res, _ = _clean(data["token"], regions=[region], all_pages=True)
    assert res["cleaned_pages"] == 2

    # Word：页眉里的水印删除，正文保留
    word_path = os.path.join(temp_dir, "wm_word.docx")
    word = Document()
    word.add_paragraph("Body paragraph stays")
    para = word.sections[0].header.paragraphs[0]
    pict = parse_xml(
        '<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml"><w:pict>'
        '<v:shape id="PowerPlusWaterMarkObject1" style="position:absolute;z-index:-1"><v:textpath string="内部资料"/></v:shape>'
        '</w:pict></w:r>'
    )
    para._p.append(pict)
    word.save(word_path)
    data = _analyze(word_path)
    assert data["kind"] == "docx" and data["candidates"][0]["text"] == "内部资料" and data["candidates"][0]["preselect"], data
    _, out = _clean(data["token"], keys=[data["candidates"][0]["key"]])
    assert out.endswith(".docx")
    result = Document(out)
    assert result.paragraphs[0].text == "Body paragraph stays"
    assert "PowerPlusWaterMarkObject" not in result.sections[0].header._element.xml

    # 结果能替换阅读器里打开的文档
    with open(text_pdf, "rb") as f:
        did = client.post("/api/doc/open", files={"file": ("x.pdf", f)}).json()["id"]
    data = _analyze(text_pdf)
    res, _ = _clean(data["token"], keys=[c["key"] for c in data["candidates"] if c["preselect"]])
    info = client.post(f"/api/doc/{did}/apply", json={"filename": res["filename"], "tool": "remove-watermark"}).json()
    assert info["page_count"] == 3

    # 失败时说清原因
    assert client.post("/api/pdf/watermark/clean", json={"token": "0" * 32}).status_code == 400
    assert client.post("/api/pdf/watermark/clean", json={"token": "../../etc"}).status_code == 400
    assert client.get(f"/api/pdf/watermark/session/{'0' * 32}/page/0").status_code == 400
    assert client.post("/api/pdf/watermark/analyze", files={"file": ("a.txt", b"x")}).status_code == 400
    data = _analyze(text_pdf)
    assert client.post("/api/pdf/watermark/clean", json={"token": data["token"]}).status_code == 400
    locked = os.path.join(temp_dir, "wm_locked.pdf")
    with pymupdf.open(body) as doc:
        doc.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")
    with open(locked, "rb") as f:
        res = client.post("/api/pdf/watermark/analyze", files={"file": ("locked.pdf", f)})
    assert res.status_code == 400 and "密码" in res.json()["detail"], res.text


def check_pdf_edit(temp_dir):
    """调整页面大小、页码、裁剪、涂黑、签名 / 编辑（含旋转页）"""
    import base64
    from server.services import pdf_edit_service as pdf_edit
    src = os.path.join(temp_dir, "edit_src.pdf")
    d = pymupdf.open()
    for n in range(3):
        p = d.new_page(width=420, height=595)
        p.insert_text((40, 80), f"P{n + 1} 身份证 110101199003077777", fontname="china-s", fontsize=10)
        p.insert_text((40, 100), "电话 13812345678 邮箱 a@b.com", fontname="china-s", fontsize=10)
    d[1].set_rotation(90)
    d.save(src)
    d.close()

    def up(url, **data):
        with open(src, "rb") as f:
            res = client.post(url, files={"file": ("合同.pdf", f, "application/pdf")}, data=data)
        assert res.status_code == 200, res.text
        return res.json()

    def out(res):
        return pymupdf.open(str(StorageManager.find_file(res["filename"])))

    # 调整页面大小：跟随原方向，旋转页变横向 A4，文字保留
    with out(up("/api/pdf/resize", size="A4")) as o:
        assert [(round(p.rect.width), round(p.rect.height)) for p in o] == [(595, 842), (842, 595), (595, 842)]
        assert "P2" in o[1].get_text()
    with open(src, "rb") as f:
        assert client.post("/api/pdf/resize", files={"file": ("a.pdf", f)}, data={"size": "custom"}).status_code == 400

    # 页码：「2-」跳过封面，编号从 1 开始
    with out(up("/api/pdf/page-numbers", format="cn_total", pages="2-")) as o:
        assert "第 1 页 共 2 页" in o[1].get_text() and "第 2 页 共 2 页" in o[2].get_text()
        assert "共" not in o[0].get_text()

    sess = up("/api/pdf/edit/open")
    tok = sess["token"]
    assert sess["page_count"] == 3 and sess["pages"][1]["w"] > sess["pages"][1]["h"]
    assert client.get(f"/api/pdf/edit/{tok}/page/1").headers["content-type"] == "image/jpeg"

    # 涂黑：查找身份证、手机号、邮箱，真正删除文字
    found = client.post("/api/pdf/edit/find", json={"token": tok, "patterns": ["id_card", "phone", "email"]}).json()["matches"]
    assert len(found) == 9, found
    res = client.post("/api/pdf/edit/redact", json={"token": tok, "boxes": found})
    assert res.status_code == 200, res.text
    with out(res.json()) as o:
        text = "".join(p.get_text() for p in o)
        assert "110101199003077777" not in text and "13812345678" not in text and "a@b.com" not in text
        assert "P1" in text and "身份证" in text
    assert client.post("/api/pdf/edit/find", json={"token": tok}).status_code == 400

    # 裁剪：框选所有页、自动去白边；已有裁剪框的页按原点换算
    res = client.post("/api/pdf/edit/crop", json={"token": tok, "boxes": [{"page": 0, "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5}], "all_pages": True}).json()
    with out(res) as o:
        assert res["cropped_count"] == 3 and round(o[0].rect.width) == 210
    res = client.post("/api/pdf/edit/crop", json={"token": tok, "auto": True, "padding_mm": 2}).json()
    with out(res) as o:
        assert o[0].rect.width < 420 and o[0].rect.height < 200
    crop_src = os.path.join(temp_dir, "edit_crop.pdf")
    with pymupdf.open() as d:
        p = d.new_page(width=500, height=700)
        p.set_cropbox(pymupdf.Rect(40, 40, 460, 640))
        d.save(crop_src)
    pdf_edit.crop_pages(crop_src, crop_src + ".out.pdf", boxes=[{"page": 0, "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5}])
    with pymupdf.open(crop_src + ".out.pdf") as o:
        assert [round(v) for v in o[0].cropbox] == [82, 100, 292, 400], o[0].cropbox

    # 签名 / 编辑：文字在旋转页上保持正向，图片放到每一页，字体只嵌入用到的字
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 20), False)
    pix.clear_with(90)
    img = "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()
    items = [
        {"type": "text", "page": 1, "x": 0.05, "y": 0.05, "w": 0.5, "h": 0.05, "text": "已审核 Approved", "size": 14, "color": "#cc0000"},
        {"type": "image", "page": -1, "x": 0.6, "y": 0.8, "w": 0.3, "h": 0.1, "data": img},
        {"type": "highlight", "page": 0, "x": 0.1, "y": 0.1, "w": 0.5, "h": 0.05},
        {"type": "whiteout", "page": 0, "x": 0.1, "y": 0.5, "w": 0.2, "h": 0.1},
        {"type": "rect", "page": 0, "x": 0.1, "y": 0.6, "w": 0.2, "h": 0.1},
        {"type": "line", "page": 0, "x": 0.1, "y": 0.8, "w": 0.3, "h": 0},
    ]
    res = client.post("/api/pdf/edit/apply", json={"token": tok, "items": items, "label": "sign"})
    assert res.status_code == 200, res.text
    assert "签名" in res.json()["filename"] and res.json()["item_count"] == 8
    path = StorageManager.find_file(res.json()["filename"])
    assert os.path.getsize(path) < 200_000  # 嵌入的中文字体已精简
    with pymupdf.open(str(path)) as o:
        page = o[1]
        assert "已审核 Approved" in page.get_text()
        # 横向显示的页：文字应出现在看到的页面左上方
        word = [w for w in page.get_text("words") if "Approved" in w[4]][0]
        vis = (pymupdf.Rect(word[:4]) * page.rotation_matrix).normalize()
        assert vis.x0 < page.rect.width * 0.5 and vis.y0 < page.rect.height * 0.2, vis
        assert all(len(p.get_images()) == 1 for p in o)
    for bad in ({"token": "0" * 32, "items": items}, {"token": tok, "items": []},
                {"token": tok, "items": [{"type": "bomb", "page": 0, "x": 0, "y": 0, "w": 0.1, "h": 0.1}]}):
        assert client.post("/api/pdf/edit/apply", json=bad).status_code == 400


def check_stamp_annot_header(temp_dir):
    """盖章与骑缝章、批注（添加 / 列出 / 删除）、页眉页脚"""
    import base64
    src = os.path.join(temp_dir, "stamp_src.pdf")
    d = pymupdf.open()
    for n in range(4):
        p = d.new_page()
        p.insert_text((60, 100), f"第{n + 1}页 合同金额人民币壹拾万元整", fontname="china-s", fontsize=12)
    d[2].set_rotation(90)
    d[0].add_text_annot((300, 300), "旧批注")
    d.save(src)
    d.close()

    def out(res):
        return pymupdf.open(str(StorageManager.find_file(res["filename"])))

    # 页眉页脚：占位符、分隔线；什么都没填时报错
    with open(src, "rb") as f:
        res = client.post("/api/pdf/header-footer", files={"file": ("合同.pdf", f)},
                          data={"header_left": "{file}", "footer_center": "第 {page} 页 共 {total} 页", "divider": "both"})
    assert res.status_code == 200, res.text
    with out(res.json()) as o:
        assert all("合同" in p.get_text() and f"第 {i + 1} 页 共 4 页" in p.get_text() for i, p in enumerate(o))
        assert sum(1 for g in o[0].get_drawings() if g["type"] == "s") == 2  # 页眉、页脚两条分隔线
    with open(src, "rb") as f:
        assert client.post("/api/pdf/header-footer", files={"file": ("a.pdf", f)}).status_code == 400

    with open(src, "rb") as f:
        tok = client.post("/api/pdf/edit/open", files={"file": ("合同.pdf", f)}).json()["token"]

    # 盖章 + 骑缝章：每页边缘一条，4 条拼回完整印章宽度
    seal = np.zeros((300, 300, 4), np.uint8)
    cv2.circle(seal, (150, 150), 140, (30, 30, 220, 255), 12)
    data = "data:image/png;base64," + base64.b64encode(cv2.imencode(".png", seal)[1].tobytes()).decode()
    items = [{"type": "seam", "page": -1, "x": 0, "y": 0.5, "w": 0, "h": 0, "data": data, "size_mm": 40, "pages": "1-4"},
             {"type": "image", "page": 3, "x": 0.6, "y": 0.7, "w": 0.2, "h": 0.14, "data": data}]
    res = client.post("/api/pdf/edit/apply", json={"token": tok, "label": "stamp", "items": items})
    assert res.status_code == 200, res.text
    assert "盖章" in res.json()["filename"]
    with out(res.json()) as o:
        assert [len(p.get_images()) for p in o] == [1, 1, 1, 2]
        widths = []
        for p in o:
            r = (p.get_image_rects(p.get_images()[0][0])[0] * p.rotation_matrix).normalize()
            assert abs(r.x1 - p.rect.width) < 1, (r, p.rect)  # 贴在看到的页面右边缘
            widths.append(r.width)
        assert abs(sum(widths) - 40 * 72 / 25.4) < 1, widths
    one = {"type": "seam", "page": -1, "x": 0, "y": 0.5, "w": 0, "h": 0, "data": data, "pages": "2"}
    assert client.post("/api/pdf/edit/apply", json={"token": tok, "items": [one]}).status_code == 400

    # 批注：列出已有、按字高亮、便签、删除旧批注
    annots = client.post("/api/pdf/edit/annots", json={"token": tok}).json()["annots"]
    assert len(annots) == 1 and annots[0]["content"] == "旧批注" and annots[0]["kind"] == "note"
    body = {"token": tok, "author": "张三",
            "items": [{"type": "hl", "page": 0, "x": 0.05, "y": 0.09, "w": 0.2, "h": 0.04, "comment": "金额核对"},
                      {"type": "note", "page": 2, "x": 0.5, "y": 0.5, "w": 0, "h": 0, "comment": "请法务确认"},
                      {"type": "box", "page": 1, "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.1},
                      {"type": "so", "page": 1, "x": 0.05, "y": 0.09, "w": 0.5, "h": 0.04}],
            "delete": [{"page": 0, "xref": annots[0]["xref"]}]}
    res = client.post("/api/pdf/edit/annotate", json=body)
    assert res.status_code == 200, res.text
    assert res.json()["added"] == 4 and res.json()["removed"] == 1
    with out(res.json()) as o:
        found = [(p.number, a.type[1], a.info["content"], a.info["title"]) for p in o for a in p.annots()]
        assert (0, "Highlight", "金额核对", "张三") in found and (2, "Text", "请法务确认", "张三") in found
        assert not any(c == "旧批注" for _, _, c, _ in found)
        first = o[0]  # 批注对象依附于页对象，页要先留住
        hl = [a for a in first.annots() if a.type[1] == "Highlight"][0]
        assert hl.rect.width < 0.3 * first.rect.width  # 只标框住的字，不是整行
    assert client.post("/api/pdf/edit/annotate", json={"token": tok}).status_code == 400


OFD_NS = 'xmlns:ofd="http://www.ofdspec.org/2016"'


def make_ofd(path, number="24112000000012345678", total="106.00", seal=True, attach=False):
    """造一张最小的 OFD 电子发票：模板边框、文字、填充路径（含弧线）、图片、电子签章（PNG 印章）"""
    import zipfile
    img = np.full((40, 40, 3), 255, np.uint8)
    cv2.rectangle(img, (5, 5), (35, 35), (0, 0, 255), 3)
    png = cv2.imencode(".png", img)[1].tobytes()

    def text(i, y, s, size="3.5"):
        return (f'<ofd:TextObject ID="{i}" Boundary="20 {y} 180 10" Font="2" Size="{size}">'
                f'<ofd:FillColor Value="0 0 0"/><ofd:TextCode X="0" Y="{size}">{s}</ofd:TextCode></ofd:TextObject>')

    body = "".join([
        text(5, 10, "电子发票（普通发票）", "5"),
        text(6, 25, f"发票号码：{number}"),
        text(7, 35, "开票日期：2024年11月05日"),
        text(8, 45, "购买方名称：北京测试科技有限公司 统一社会信用代码/纳税人识别号：91110000MA01234567"),
        text(12, 55, "销售方名称：上海示例餐饮有限公司 统一社会信用代码/纳税人识别号：91310000MA07654321"),
        text(17, 63, "*餐饮服务*餐费"),
        text(13, 70, "合计 ¥100.00 ¥6.00"),
        text(14, 80, f"价税合计（大写）壹佰零陆圆整 （小写）¥{total}"),
    ])
    files = {
        "OFD.xml": f'<ofd:OFD {OFD_NS} Version="1.0"><ofd:DocBody><ofd:DocInfo><ofd:DocID>x</ofd:DocID></ofd:DocInfo>'
                   '<ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot>'
                   + ('<ofd:Signatures>Doc_0/Signs/Signatures.xml</ofd:Signatures>' if seal else '') + '</ofd:DocBody></ofd:OFD>',
        "Doc_0/Document.xml": f'<ofd:Document {OFD_NS}><ofd:CommonData><ofd:PageArea><ofd:PhysicalBox>0 0 210 140</ofd:PhysicalBox>'
                              '</ofd:PageArea><ofd:PublicRes>PublicRes.xml</ofd:PublicRes><ofd:DocumentRes>DocumentRes.xml</ofd:DocumentRes>'
                              '<ofd:TemplatePage ID="9" BaseLoc="Tpls/Tpl_0/Content.xml"/></ofd:CommonData>'
                              '<ofd:Pages><ofd:Page ID="1" BaseLoc="Pages/Page_0/Content.xml"/></ofd:Pages></ofd:Document>',
        "Doc_0/PublicRes.xml": f'<ofd:Res {OFD_NS} BaseLoc="Res"><ofd:Fonts><ofd:Font ID="2" FontName="宋体" FamilyName="宋体"/></ofd:Fonts></ofd:Res>',
        "Doc_0/DocumentRes.xml": f'<ofd:Res {OFD_NS} BaseLoc="Res"><ofd:MultiMedias><ofd:MultiMedia ID="3" Type="Image">'
                                 '<ofd:MediaFile>img.png</ofd:MediaFile></ofd:MultiMedia></ofd:MultiMedias></ofd:Res>',
        "Doc_0/Res/img.png": png,
        "Doc_0/Tpls/Tpl_0/Content.xml": f'<ofd:Page {OFD_NS}><ofd:Content><ofd:Layer ID="10"><ofd:PathObject ID="11" Boundary="5 5 200 130" LineWidth="0.5">'
                                        '<ofd:StrokeColor Value="128 0 0"/><ofd:AbbreviatedData>M 0 0 L 200 0 L 200 130 L 0 130 C</ofd:AbbreviatedData>'
                                        '</ofd:PathObject></ofd:Layer></ofd:Content></ofd:Page>',
        "Doc_0/Pages/Page_0/Content.xml": f'<ofd:Page {OFD_NS}><ofd:Template TemplateID="9" ZOrder="Background"/><ofd:Content><ofd:Layer ID="4">'
                                          + body +
                                          '<ofd:ImageObject ID="15" Boundary="170 100 20 20" CTM="20 0 0 20 0 0" ResourceID="3"/>'
                                          '<ofd:PathObject ID="16" Boundary="20 100 40 20" Fill="true" Stroke="false"><ofd:FillColor Value="0 0 255"/>'
                                          '<ofd:AbbreviatedData>M 0 0 L 40 0 B 40 10 30 20 20 20 A 10 10 0 0 1 0 10 C</ofd:AbbreviatedData></ofd:PathObject>'
                                          '</ofd:Layer></ofd:Content></ofd:Page>',
    }
    if seal:
        files["Doc_0/Signs/Signatures.xml"] = f'<ofd:Signatures {OFD_NS}><ofd:Signature ID="1" BaseLoc="/Doc_0/Signs/Sign_0/Signature.xml"/></ofd:Signatures>'
        files["Doc_0/Signs/Sign_0/Signature.xml"] = (f'<ofd:Signature {OFD_NS}><ofd:SignedInfo><ofd:StampAnnot ID="1" PageRef="1" Boundary="120 90 40 30"/>'
                                                     '</ofd:SignedInfo><ofd:SignedValue>SignedValue.dat</ofd:SignedValue></ofd:Signature>')
        files["Doc_0/Signs/Sign_0/SignedValue.dat"] = b"\x30\x82junk" + png + b"\x04\x00tail"
    if attach:
        files["Doc_0/Attachs/original_invoice.xml"] = ("<EInvoice><InvoiceNumber>99990000000000000001</InvoiceNumber>"
                                                       "<IssueDate>2024-12-01</IssueDate><TaxInclusiveTotalAmount>212.00</TaxInclusiveTotalAmount></EInvoice>")
    with zipfile.ZipFile(path, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)


def check_new_tools(temp_dir):
    """OFD 转 PDF 与打开、发票台账与拼版、表单填写、表格转 Excel、证件照"""
    import io
    import json
    import openpyxl

    def out_path(res):
        return str(StorageManager.find_file(res["filename"]))

    # ---- OFD → PDF：文字可搜索、模板边框与路径、图片 + 印章
    ofd = os.path.join(temp_dir, "invoice_a.ofd")
    make_ofd(ofd)
    with open(ofd, "rb") as f:
        res = client.post("/api/convert/ofd-to-pdf", files={"file": ("发票.ofd", f)})
    assert res.status_code == 200, res.text
    assert res.json()["page_count"] == 1 and res.json()["seals"] == 1
    with pymupdf.open(out_path(res.json())) as o:
        p = o[0]
        assert abs(p.rect.width - 210 * 72 / 25.4) < 1
        assert "发票号码：24112000000012345678" in p.get_text().replace(" ", "")
        assert len(p.get_images()) == 2 and len(p.get_drawings()) >= 2
    assert client.post("/api/convert/ofd-to-pdf", files={"file": ("坏.ofd", b"not a zip")}).status_code == 400
    # 阅读器直接打开 OFD：变成同名 PDF
    with open(ofd, "rb") as f:
        info = client.post("/api/doc/open", files={"file": ("发票.ofd", f)}).json()
    assert info["kind"] == "pdf" and info["name"] == "发票.pdf" and info["page_count"] == 1

    # ---- 发票台账：OFD、带附件 XML 的 OFD、重复票、文字 PDF、坏文件
    ofd_b = os.path.join(temp_dir, "invoice_b.ofd")
    make_ofd(ofd_b, number="24112000000099999999", total="53.00", seal=False, attach=True)
    pdf_dup = out_path(res.json())  # 同一张票转出的 PDF，用来测重复
    uploads = [("files", ("a.ofd", open(ofd, "rb").read())), ("files", ("b.ofd", open(ofd_b, "rb").read())),
               ("files", ("a.pdf", open(pdf_dup, "rb").read())), ("files", ("坏.pdf", b"%PDF-broken"))]
    res = client.post("/api/invoice/ledger", files=uploads)
    assert res.status_code == 200, res.text
    r = res.json()
    assert r["count"] == 4 and r["duplicates"] == 1 and r["failed"] == 1, r
    assert abs(r["total"] - (106.0 + 212.0)) < 0.01, r  # 附件 XML 的金额优先；重复和失败不计
    ws = openpyxl.load_workbook(out_path(r)).active
    rows = [[c.value for c in row] for row in ws.iter_rows(min_row=2, max_row=5)]
    first = rows[0]
    assert first[4] == "24112000000012345678" and first[5] == "2024-11-05"
    assert first[6] == "北京测试科技有限公司" and first[8] == "上海示例餐饮有限公司"
    assert first[7] == "91110000MA01234567" and first[10] == "*餐饮服务*餐费"
    assert (first[11], first[12], first[13]) == (100.0, 6.0, 106.0)
    assert rows[1][4] == "99990000000000000001" and rows[1][5] == "2024-12-01"
    assert "重复" in rows[2][14] and rows[3][14]
    assert client.post("/api/invoice/ledger", files=[("files", ("x.docx", b"1"))]).status_code == 400

    # ---- 发票拼版：3 张、每页 2 张 → 2 页 A4
    res = client.post("/api/invoice/print", files=uploads[:3], data={"per_page": "2"})
    assert res.status_code == 200, res.text
    assert res.json()["invoice_count"] == 3 and res.json()["page_count"] == 2
    with pymupdf.open(out_path(res.json())) as o:
        assert abs(o[0].rect.height - 297 * 72 / 25.4) < 1
        assert o[0].get_text().count("发票号码") == 2

    # ---- 表单：列出、填写保留可编辑、锁定（中文值画进页面）
    form_pdf = os.path.join(temp_dir, "form.pdf")
    d = pymupdf.open()
    pg = d.new_page()
    specs = [(pymupdf.PDF_WIDGET_TYPE_TEXT, "name", (50, 50, 250, 70)),
             (pymupdf.PDF_WIDGET_TYPE_CHECKBOX, "agree", (50, 80, 64, 94)),
             (pymupdf.PDF_WIDGET_TYPE_COMBOBOX, "city", (50, 100, 250, 120))]
    for kind, name, rect in specs:
        w = pymupdf.Widget()
        w.field_type, w.field_name, w.rect = kind, name, pymupdf.Rect(rect)
        if name == "name":
            w.field_label = "姓名"
        if name == "city":
            w.choice_values = ["北京", "上海"]
        pg.add_widget(w)
    d.save(form_pdf)
    d.close()
    with open(form_pdf, "rb") as f:
        fields = client.post("/api/pdf/form/fields", files={"file": ("表.pdf", f)}).json()["fields"]
    assert [(x["name"], x["kind"]) for x in fields] == [("name", "text"), ("agree", "checkbox"), ("city", "select")]
    assert fields[0]["label"] == "姓名" and fields[2]["options"] == ["北京", "上海"]
    values = json.dumps({"name": "张三丰", "agree": "true", "city": "上海"})
    with open(form_pdf, "rb") as f:
        res = client.post("/api/pdf/form/fill", files={"file": ("表.pdf", f)}, data={"values": values, "flatten": "no"})
    assert res.status_code == 200, res.text
    with pymupdf.open(out_path(res.json())) as o:
        got = {w.field_name: w.field_value for w in o[0].widgets()}
        assert got["name"] == "张三丰" and got["city"] == "上海" and got["agree"] not in ("Off", "", None)
    with open(form_pdf, "rb") as f:
        res = client.post("/api/pdf/form/fill", files={"file": ("表.pdf", f)}, data={"values": values, "flatten": "yes"})
    assert res.json()["flattened"] and res.json()["filled_count"] == 3
    with pymupdf.open(out_path(res.json())) as o:
        assert not list(o[0].widgets())
        text = o[0].get_text()
        assert "张三丰" in text and "上海" in text
    with open(os.path.join(temp_dir, "stamp_src.pdf"), "rb") as f:  # 没有表单域
        assert client.post("/api/pdf/form/fill", files={"file": ("a.pdf", f)}, data={"values": "{}"}).status_code == 400

    # ---- 表格转 Excel：有框线、表头合并；文字层 PDF 和扫描图片两条路
    tbl = os.path.join(temp_dir, "table.pdf")
    d = pymupdf.open()
    pg = d.new_page()
    xs, ys = [60, 180, 300, 420], [100, 130, 160, 190, 220]
    for y in ys:
        pg.draw_line((xs[0], y), (xs[-1], y), width=1)
    for i, x in enumerate(xs):
        pg.draw_line((x, ys[1] if i in (1, 2) else ys[0]), (x, ys[-1]), width=1)
    pg.insert_text((180, 120), "2024年销售汇总表", fontname="china-s", fontsize=12)
    for r, row in enumerate([["产品", "数量", "金额"], ["苹果", "120", "3600.50"], ["香蕉", "80", "0012"]]):
        for c, v in enumerate(row):
            pg.insert_text((xs[c] + 8, ys[r + 1] + 20), v, fontname="china-s", fontsize=11)
    d.save(tbl)
    png = pg.get_pixmap(dpi=200).tobytes("png")
    d.close()
    expect = [["2024年销售汇总表", None, None], ["产品", "数量", "金额"], ["苹果", 120, 3600.5], ["香蕉", 80, "0012"]]
    for name, data in (("表.pdf", open(tbl, "rb").read()), ("表.png", png)):
        res = client.post("/api/ocr/table-to-xlsx", files={"file": (name, data)})
        assert res.status_code == 200, res.text
        ws = openpyxl.load_workbook(out_path(res.json())).active
        rows = [[(c.value.replace(" ", "") if isinstance(c.value, str) else c.value) for c in row] for row in ws.iter_rows()]
        assert rows == expect, (name, rows)
        assert [str(m) for m in ws.merged_cells.ranges] == ["A1:C1"]

    # ---- 证件照：找不到人脸给出提示；指定人脸位置时换底、裁剪、排版尺寸正确
    from server.services.id_photo_service import IdPhotoService
    canvas = np.full((900, 700, 3), (40, 200, 40), np.uint8)  # 绿幕
    cv2.ellipse(canvas, (350, 380), (110, 140), 0, 0, 360, (150, 180, 220), -1)  # 头
    cv2.rectangle(canvas, (200, 560), (500, 900), (60, 60, 160), -1)  # 身体
    photo = os.path.join(temp_dir, "person.png")
    cv2.imwrite(photo, canvas)
    with open(photo, "rb") as f:
        assert client.post("/api/image/id-photo", files={"file": ("p.png", f)}).status_code == 400
    one = os.path.join(temp_dir, "id_one.jpg")
    res = IdPhotoService.make(photo, one, size="one_inch", background="blue", face=(260, 270, 180, 200))
    assert (res["width"], res["height"]) == (295, 413), res
    out = cv2.imread(one)
    corner = out[10, 10].astype(int)
    assert abs(corner[0] - 219) < 25 and abs(corner[2] - 67) < 25, corner  # 角落是蓝底
    center = out[int(out.shape[0] * 0.45), out.shape[1] // 2].astype(int)
    assert abs(center[2] - 220) < 40, center  # 脸还在
    body = out[out.shape[0] - 8, out.shape[1] // 2].astype(int)
    assert abs(body[2] - 160) < 40 and body[1] < 110, body  # 和头分开的身体也保留，没被换成底色
    sheet = os.path.join(temp_dir, "id_sheet.jpg")
    res = IdPhotoService.make(photo, sheet, size="one_inch", background="white", layout="sheet", face=(260, 270, 180, 200))
    assert (res["width"], res["height"]) == (1800, 1200) and res["count"] == 10, res
    with open(one, "rb") as f:
        head = f.read(20)
    assert head[13] == 1 and int.from_bytes(head[14:16], "big") == 300  # JFIF 里写了 300 dpi


def run_tests():
    print(">>> 1. 测试健康检查 API...")
    res = client.get("/api/health")
    assert res.status_code == 200, f"Health check failed: {res.text}"
    features = res.json()["features"]
    assert features["pdf_to_docx"] and features["pdf_to_xlsx"] and features["doc_diff"]
    print("   [OK] 健康检查成功，增值功能特性完备")

    temp_dir = os.path.join(os.path.dirname(__file__), "temp")
    os.makedirs(temp_dir, exist_ok=True)
    pdf1_path = os.path.join(temp_dir, "test1.pdf")
    pdf2_path = os.path.join(temp_dir, "test2.pdf")

    # 生成包含文本与表格的样本 PDF
    doc1 = pymupdf.open()
    p1 = doc1.new_page()
    p1.insert_text((50, 80), "Purchase Order #1001", fontsize=18)
    p1.insert_text((50, 110), "Item: High Precision Tooling", fontsize=12)
    p1.insert_text((50, 130), "Quantity: 5   Price: $1200", fontsize=12)
    # 画一个简单的表格边框
    p1.draw_rect(pymupdf.Rect(45, 100, 400, 160), color=(0, 0, 0), width=1)
    doc1.save(pdf1_path)
    doc1.close()

    # 第二个样本 PDF (用于比对)
    doc2 = pymupdf.open()
    p2 = doc2.new_page()
    p2.insert_text((50, 80), "Purchase Order #1001 (Revised)", fontsize=18)
    p2.insert_text((50, 110), "Item: High Precision Tooling", fontsize=12)
    p2.insert_text((50, 130), "Quantity: 10   Price: $1100", fontsize=12)
    doc2.save(pdf2_path)
    doc2.close()

    print(">>> 2. 测试 PDF 转 Word (.docx)...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-docx", files={"file": ("test1.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    print("   [OK] PDF 转 Word 成功:", res.json()["filename"])

    print(">>> 3. 测试 PDF 提取表格转 Excel (.xlsx)...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-xlsx", files={"file": ("test1.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    print("   [OK] 提取表格转 Excel 成功:", res.json()["filename"])

    print(">>> 4. 测试 PDF 转 PPT (.pptx)...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-pptx", files={"file": ("test1.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    print("   [OK] PDF 转 PPT 成功:", res.json()["filename"])

    print(">>> 5. 测试 PDF 拼合为无缝长图 (.png)...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-long-image", files={"file": ("test1.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    print("   [OK] 拼合长图成功:", res.json()["filename"])

    print(">>> 6. 测试 PDF 压缩瘦身...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/compress", files={"file": ("test1.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    print("   [OK] PDF 压缩成功，减小比率:", res.json()["reduction_percent"], "%")

    print(">>> 7. 测试双 PDF 文档差异比对 (Diff)...")
    with open(pdf1_path, "rb") as f1, open(pdf2_path, "rb") as f2:
        res = client.post("/api/diff/compare-pdfs", files={
            "file1": ("test1.pdf", f1, "application/pdf"),
            "file2": ("test2.pdf", f2, "application/pdf")
        })
    assert res.status_code == 200, res.text
    print("   [OK] 文档差异比对成功，生成报告:", res.json()["filename"])

    print(">>> 8. 测试添加半透明防泄密水印...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/watermark/add", files={"file": ("test1.pdf", f, "application/pdf")}, data={"text": "内部保密", "opacity": "0.25"})
    assert res.status_code == 200, res.text
    print("   [OK] 添加水印成功")

    print(">>> 9. 测试文档去水印（PDF 对象 / 扫描件框选 / Word）...")
    check_doc_watermark(temp_dir)
    print("   [OK] 文档去水印成功，正文完好")

    print(">>> 10. 测试免密解除打印与复制限制...")
    perm_doc = pymupdf.open()
    perm_page = perm_doc.new_page()
    perm_page.insert_text((50, 100), "Confidential Restricted Document")
    perm_pdf_path = os.path.join(temp_dir, "restricted_test.pdf")
    perm_doc.save(perm_pdf_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="", owner_pw="owner123", permissions=pymupdf.PDF_PERM_ACCESSIBILITY)
    perm_doc.close()

    with open(perm_pdf_path, "rb") as f:
        res = client.post("/api/pdf/remove-restrictions", files={"file": ("restricted_test.pdf", f, "application/pdf")})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "success"
    print("   [OK] 免密一键解除打印/复制限制成功:", res.json()["message"])

    print(">>> 11. 测试离线找回/破解打开密码...")
    locked_doc = pymupdf.open()
    locked_page = locked_doc.new_page()
    locked_page.insert_text((50, 100), "Secret Protected Document")
    locked_pdf_path = os.path.join(temp_dir, "locked_test.pdf")
    locked_doc.save(locked_pdf_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="888888", owner_pw="owner123")
    locked_doc.close()

    with open(locked_pdf_path, "rb") as f:
        res = client.post("/api/pdf/crack-password", files={"file": ("locked_test.pdf", f, "application/pdf")}, data={"mode": "smart"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["found"] is True, f"Crack failed: {data}"
    assert data["password"] == "888888"
    print(f"   [OK] 离线密码破解成功: 命中密码 '{data['password']}', 测试了 {data['attempts']} 次, 耗时 {data['elapsed_seconds']}s")

    print(">>> 12. 测试 Excel 工作表保护免密一键解密脱壳...")
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ProtectedSheet"
    ws["A1"] = "Confidential Financial Data"
    ws.protection.set_password("SecretExcelPassword123")
    ws.protection.sheet = True
    ws.protection.enable()
    excel_path = os.path.join(temp_dir, "locked_sheet.xlsx")
    wb.save(excel_path)
    wb.close()

    with open(excel_path, "rb") as f:
        res = client.post("/api/pdf/remove-restrictions", files={"file": ("locked_sheet.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "success"
    print("   [OK] Excel 工作表保护免密脱壳成功:", res.json()["message"])

    print(">>> 13. 测试 Office 文件设置打开密码并用已知密码移除...")
    with open(excel_path, "rb") as f:
        res = client.post("/api/pdf/encrypt", files={"file": ("表格.xlsx", f)}, data={"password": "pw2026"})
    assert res.status_code == 200, res.text
    enc_name = res.json()["filename"]
    enc_bytes = client.get(f"/api/download/{enc_name}").content
    res = client.post("/api/pdf/decrypt", files={"file": (enc_name, enc_bytes)}, data={"password": "pw2026"})
    assert res.status_code == 200, res.text
    res = client.post("/api/pdf/decrypt", files={"file": (enc_name, enc_bytes)}, data={"password": "wrong"})
    assert res.status_code == 403, res.text
    print("   [OK] Office 加密 / 解密成功，错误密码被拒绝")

    print(">>> 14. 测试页面缩略图、旋转指定页、PDF 转图片与图片合成 PDF...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/thumbnails", files={"file": ("test1.pdf", f)})
    assert res.status_code == 200 and res.json()["page_count"] == 1, res.text
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/rotate", files={"file": ("test1.pdf", f)}, data={"angle": "180", "pages": "1"})
    assert res.status_code == 200 and res.json()["rotated_count"] == 1, res.text
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/to-images", files={"file": ("test1.pdf", f)}, data={"dpi": "100"})
    assert res.status_code == 200, res.text
    png = pymupdf.open(pdf1_path)[0].get_pixmap(dpi=60).tobytes("png")
    res = client.post("/api/pdf/from-images", files=[("files", ("a.png", png)), ("files", ("b.png", png))])
    assert res.status_code == 200 and res.json()["page_count"] == 2, res.text
    print("   [OK] 页面工具与图片互转成功")

    print(">>> 15. 测试 Word 与 PDF 跨格式比对...")
    from docx import Document
    docx_path = os.path.join(temp_dir, "order.docx")
    d = Document()
    d.add_paragraph("Purchase Order #1001")
    d.add_paragraph("Quantity: 7")
    d.save(docx_path)
    with open(docx_path, "rb") as f1, open(pdf1_path, "rb") as f2:
        res = client.post("/api/diff/compare", files={"file1": ("order.docx", f1), "file2": ("test1.pdf", f2)})
    assert res.status_code == 200, res.text
    assert res.json()["identical"] is False
    print("   [OK] 跨格式比对成功:", res.json()["added"], "行新增 /", res.json()["changed"], "行修改")

    print(">>> 16. 测试 Office 转 PDF（检测到引擎时）...")
    caps = client.get("/api/system/capabilities").json()
    if caps["office_to_pdf"]:
        with open(docx_path, "rb") as f:
            res = client.post("/api/convert/office-to-pdf", files={"file": ("采购 order.docx", f)})
        assert res.status_code == 200, res.text
        with pymupdf.open(str(StorageManager.find_file(res.json()["filename"]))) as converted:
            assert "Purchase Order" in "".join(page.get_text() for page in converted), "转换后的 PDF 应保留正文"
        print("   [OK] Office 转 PDF 成功，引擎:", res.json()["engine"])
    else:
        print("   [SKIP] 本机没有 LibreOffice / Office / WPS")

    print(">>> 17. 测试 AI 接口配置与调用（本机模拟 OpenAI 兼容接口）...")
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from server.settings_store import load_settings, save_section

    class MockLLM(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self._send({"data": [{"id": "mock-model"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self._send({"choices": [{"message": {"content": "要点：" + body["messages"][-1]["content"][-30:]}}]})

        def _send(self, obj):
            data = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

    srv = HTTPServer(("127.0.0.1", 0), MockLLM)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    original_ai = load_settings()["ai"]
    cfg = {"enabled": True, "provider": "openai", "base_url": f"http://127.0.0.1:{srv.server_port}/v1", "model": "mock-model"}
    try:
        assert client.post("/api/ai/models", json=cfg).json()["models"] == ["mock-model"]
        assert client.post("/api/ai/test", json=cfg).status_code == 200
        assert client.put("/api/ai/config", json={**cfg, "api_key": "sk-secret-123456"}).status_code == 200
        conf = client.get("/api/ai/config").json()["config"]
        assert "api_key" not in conf and conf["has_api_key"], "API Key 不应回传给前端"
        with open(docx_path, "rb") as f:
            res = client.post("/api/ai/run", files={"file": ("order.docx", f)}, data={"task": "summarize"})
        assert res.status_code == 200 and res.json()["answer"], res.text
        res = client.post("/api/ai/run", data={"task": "ask", "text": "hello"})
        assert res.status_code == 400, "提问任务缺少问题时应返回 400"
        res = client.post("/api/system/export-docx", json={"title": "摘要", "content": res.text})
        assert res.status_code == 200, res.text
    finally:
        save_section("ai", original_ai)
        srv.shutdown()
    print("   [OK] AI 配置、模型列表、文档摘要与导出 Word 成功")

    # 模拟扫描件：文字页渲染成图片（盖一个压字的红章），再横躺着放进 PDF
    scan_path = os.path.join(temp_dir, "scan.pdf")
    src = pymupdf.open()
    sp = src.new_page()
    sp.insert_text((150, 90), "关于调整办公地点的通知", fontname="china-s", fontsize=20)
    sp.insert_text((60, 150), "各部门：自下月起办公地点调整至科技园三号楼。", fontname="china-s", fontsize=13)
    sp.insert_text((60, 180), "联系电话：0755-12345678", fontname="china-s", fontsize=13)
    sp.insert_text((360, 260), "综合管理部", fontname="china-s", fontsize=13)
    sp.draw_circle((400, 255), 45, color=(0.85, 0.1, 0.1), width=3)
    png = sp.get_pixmap(dpi=150).tobytes("png")
    scan = pymupdf.open()
    page = scan.new_page(width=sp.rect.width, height=sp.rect.height)
    page.insert_image(page.rect, stream=png)
    page.set_rotation(90)  # 扫描时放歪了
    scan.save(scan_path)
    scan.close()
    src.close()

    print(">>> 18. 测试扫描件转 Word / 提取文字（自动识别、自动转正）...")
    with open(scan_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-docx", files={"file": ("scan.pdf", f)})
    assert res.status_code == 200 and res.json()["method"] == "ocr", res.text
    from docx import Document as _Docx
    docx_text = "\n".join(p.text for p in _Docx(str(StorageManager.find_file(res.json()["filename"]))).paragraphs)
    assert "办公地点" in docx_text and "0755" in docx_text, f"扫描件转 Word 应得到可编辑文字: {docx_text[:80]}"
    with open(scan_path, "rb") as f:
        res = client.post("/api/convert/pdf-to-txt", files={"file": ("scan.pdf", f)})
    assert res.status_code == 200 and res.json()["ocr_pages"] == 1, res.text
    print("   [OK] 扫描件转出可编辑文字:", docx_text.splitlines()[0])

    print(">>> 19. 测试生成可搜索 PDF（横躺页自动摆正）...")
    with open(scan_path, "rb") as f:
        res = client.post("/api/ocr/searchable-pdf", files={"file": ("scan.pdf", f)})
    assert res.status_code == 200 and res.json()["pages_straightened"] == 1, res.text
    with pymupdf.open(str(StorageManager.find_file(res.json()["filename"]))) as d:
        assert d[0].rotation == 0 and d[0].search_for("办公地点"), "文字层应可搜索，页面应已摆正"
    print("   [OK] 已摆正并叠加文字层")

    print(">>> 20. 测试文档阅读器：打开、页面编辑、撤销重做、替换与另存...")
    with open(pdf1_path, "rb") as f:
        info = client.post("/api/doc/open", files={"file": ("合同.pdf", f)}).json()
    did = info["id"]
    assert info["kind"] == "pdf" and info["page_count"] == 1 and not info["scanned"]
    assert client.get(f"/api/doc/{did}/page/0?w=300").headers["content-type"] == "image/jpeg"
    with open(scan_path, "rb") as f:
        info = client.post(f"/api/doc/{did}/insert", files={"file": ("scan.pdf", f)}, data={"at": "1"}).json()
    assert info["page_count"] == 2 and info["scanned_pages"] == 1
    info = client.post(f"/api/doc/{did}/pages", json={"op": "rotate", "pages": [1], "angle": 90}).json()
    assert info["pages"][0]["w"] > info["pages"][0]["h"]
    info = client.post(f"/api/doc/{did}/pages", json={"op": "move", "order": [2, 1]}).json()
    rev_moved = info["rev"]
    info = client.post(f"/api/doc/{did}/pages", json={"op": "delete", "pages": [2]}).json()
    assert info["page_count"] == 1 and info["undo_label"] == {"key": "delete", "vars": {"n": 1}}
    assert client.post(f"/api/doc/{did}/pages", json={"op": "delete", "pages": [1]}).status_code == 400, "不能删光全部页"
    info = client.post(f"/api/doc/{did}/undo").json()
    assert info["page_count"] == 2 and info["can_redo"] and info["rev"] == rev_moved
    info = client.post(f"/api/doc/{did}/pages", json={"op": "duplicate", "pages": [1]}).json()
    assert info["page_count"] == 3 and not info["can_redo"], "新操作应清掉重做记录"
    assert info["rev"] != rev_moved, "版本文件名不能复用，否则页面图片会读到旧缓存"
    res = client.post(f"/api/doc/{did}/extract", json={"op": "extract", "pages": [1, 3]}).json()
    assert res["page_count"] == 2
    other = client.post("/api/doc/open-output", json={"filename": res["filename"]}).json()
    assert other["page_count"] == 2 and other["id"] != did
    with open(pdf1_path, "rb") as f:
        wm = client.post("/api/pdf/watermark/add", files={"file": ("x.pdf", f)}, data={"text": "样张"}).json()
    info = client.post(f"/api/doc/{did}/apply", json={"filename": wm["filename"], "tool": "add-watermark"}).json()
    assert info["page_count"] == 1 and info["version_label"] == {"key": "apply", "vars": {"tool": "add-watermark"}}
    texts = client.get(f"/api/doc/{did}/text").json()["pages"]
    assert "Purchase Order" in texts[0]["text"]
    file_res = client.get(f"/api/doc/{did}/file")
    assert file_res.status_code == 200 and "attachment" in file_res.headers["content-disposition"]

    # 扫描件：识别文字作为新版本，可撤销
    with open(scan_path, "rb") as f:
        sinfo = client.post("/api/doc/open", files={"file": ("scan.pdf", f)}).json()
    assert sinfo["scanned"]
    sinfo = client.post(f"/api/doc/{sinfo['id']}/ocr").json()
    assert not sinfo["scanned"] and sinfo["message"]["vars"]["straightened"] == 1, sinfo
    # 图片：旋转 + 识别
    with open(scan_path, "rb") as f:
        with pymupdf.open(stream=f.read(), filetype="pdf") as d:
            img_bytes = d[0].get_pixmap(dpi=120).tobytes("png")
    iinfo = client.post("/api/doc/open", files={"file": ("拍照.png", img_bytes)}).json()
    assert iinfo["kind"] == "image"
    w0 = iinfo["pages"][0]["w"]
    iinfo = client.post(f"/api/doc/{iinfo['id']}/pages", json={"op": "rotate", "angle": 90}).json()
    assert iinfo["pages"][0]["h"] == w0
    itext = client.get(f"/api/doc/{iinfo['id']}/text?ocr=1").json()["pages"][0]["text"]
    assert "办公地点" in itext, itext
    # 加密 PDF：输入密码后解开
    enc_path = os.path.join(temp_dir, "enc.pdf")
    with pymupdf.open(pdf1_path) as d:
        d.save(enc_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="1234")
    with open(enc_path, "rb") as f:
        einfo = client.post("/api/doc/open", files={"file": ("enc.pdf", f)}).json()
    assert einfo["encrypted"]
    assert client.post(f"/api/doc/{einfo['id']}/unlock", json={"password": "0000"}).status_code == 400
    einfo = client.post(f"/api/doc/{einfo['id']}/unlock", json={"password": "1234"}).json()
    assert not einfo["encrypted"] and einfo["page_count"] == 1
    assert client.get("/api/doc/notexist0000/page/0").status_code == 404
    print("   [OK] 页面编辑、撤销重做、提取另存、替换结果、扫描件识别、图片旋转、密码文档均正常")

    print(">>> 21. 测试页面大小、页码、裁剪、涂黑、签名与编辑 PDF...")
    check_pdf_edit(temp_dir)
    print("   [OK] 调整页面大小、加页码、裁剪、涂黑脱敏、签名、编辑 PDF 均正常")

    print(">>> 22. 测试盖章与骑缝章、批注、页眉页脚...")
    check_stamp_annot_header(temp_dir)
    print("   [OK] 盖章、骑缝章、批注添加与删除、页眉页脚均正常")

    print(">>> 23. 测试 OFD 转 PDF、发票台账与拼版、表单填写、表格转 Excel、证件照...")
    check_new_tools(temp_dir)
    print("   [OK] OFD 转换与打开、发票台账（含重复与附件 XML）、发票拼版、表单填写与锁定、表格转 Excel、证件照均正常")

    print("\n==========================================")
    print(" 全部 23 项功能自动化测试通过！")
    print("==========================================")

if __name__ == "__main__":
    run_tests()
