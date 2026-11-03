"""
Automated Test Suite for Value-Added Office Toolbox
测试套件：覆盖格式互转、表格提取、PPT重建、长图、压缩瘦身、去水印、离线OCR与文档比对
"""

import os
import pymupdf
from fastapi.testclient import TestClient
from server.main import app

client = TestClient(app)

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

    print(">>> 9. 测试矢量水印擦除...")
    with open(pdf1_path, "rb") as f:
        res = client.post("/api/pdf/watermark/remove", files={"file": ("test1.pdf", f, "application/pdf")}, data={"keywords": "Purchase"})
    assert res.status_code == 200, res.text
    print("   [OK] 矢量水印擦除成功")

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
            res = client.post("/api/convert/office-to-pdf", files={"file": ("order.docx", f)})
        assert res.status_code == 200, res.text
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

    print("\n==========================================")
    print(" 全部 17 项功能自动化测试通过！")
    print("==========================================")

if __name__ == "__main__":
    run_tests()
