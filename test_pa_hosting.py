"""PA hosted mode, plus standalone compatibility. Run with .venv/bin/python test_pa_hosting.py."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import pymupdf
from fastapi.testclient import TestClient
from server.main import app
from server import config
from server.storage import manager
from server.services import doc_session


def run():
    with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"OFFICE_PA_KEY": "integration-test"}):
        root = Path(directory)
        with patch.object(config, "TEMP_DIR", root), patch.object(manager, "TEMP_DIR", root), patch.object(doc_session, "DOCS_DIR", root / "docs"):
            client = TestClient(app)
            def headers(user):
                return {"X-PA-Office-Key": "integration-test", "X-PA-Office-User": str(user)}
            assert client.get("/api/health").status_code == 401
            assert client.get("/api/health", headers={**headers(1), "X-PA-Office-Key": "wrong"}).status_code == 401
            assert client.get("/api/health", headers=headers(1)).status_code == 200
            assert client.post("/api/ai/run", headers=headers(1)).status_code == 404
            pdf = pymupdf.open()
            for text in ("First page", "Second page"):
                pdf.new_page().insert_text((72, 72), text)
            data = pdf.tobytes()
            pdf.close()
            opened = client.post("/api/doc/open", headers=headers(1), files={"file": ("sample.pdf", data, "application/pdf")})
            assert opened.status_code == 200, opened.text
            doc_id = opened.json()["id"]
            assert (root / "workspaces" / "user-1" / "docs" / doc_id).exists()
            assert client.get(f"/api/doc/{doc_id}", headers=headers(2)).status_code != 200
            rotated = client.post(f"/api/doc/{doc_id}/pages", headers=headers(1), json={"op": "rotate", "pages": [1], "angle": 90})
            assert rotated.status_code == 200, rotated.text
            download = client.get(f"/api/doc/{doc_id}/file", headers=headers(1))
            with pymupdf.open(stream=download.content, filetype="pdf") as out:
                assert len(out) == 2 and out[0].rotation == 90
            assert client.post(f"/api/doc/{doc_id}/undo", headers=headers(1)).status_code == 200
            assert client.post(f"/api/doc/{doc_id}/redo", headers=headers(1)).status_code == 200
            # A generated conversion output is also scoped to its PA owner.
            result = client.post("/api/pdf/rotate", headers=headers(1), files={"file": ("sample.pdf", data, "application/pdf")}, data={"angle": "90"})
            assert result.status_code == 200, result.text
            filename = result.json()["filename"]
            assert client.get(f"/api/download/{filename}", headers=headers(1)).status_code == 200
            assert client.get(f"/api/download/{filename}", headers=headers(2)).status_code == 404
            assert client.post("/api/doc/open-output", headers=headers(2), json={"filename": filename}).status_code != 200
            with patch.dict(os.environ, {"OFFICE_PA_KEY": ""}):
                assert client.get("/api/health").status_code == 200
            # The collector must not delete active tenant document versions at the shorter output TTL.
            import time
            version = next((root / "workspaces" / "user-1" / "docs" / doc_id).glob("v0.pdf"))
            old = time.time() - 3 * 3600
            os.utime(version, (old, old))
            manager.StorageManager.clean_expired_files()
            assert version.exists()
    print("PASS: hosted auth, per-user documents/outputs, PDF editing/download/undo/redo, GC and standalone health")

if __name__ == "__main__":
    run()
