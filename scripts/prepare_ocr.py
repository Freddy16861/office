"""Download the project's OCR models and verify actual inference before going offline."""
import cv2
import numpy as np

from server.services.ocr_service import _load_engine


def main():
    print("Preparing OCR; the first run may download detection and recognition models.", flush=True)
    # RapidOCR's 1 KiB download chunks cause excessive overhead on some networks.
    from rapidocr.utils.download_file import DownloadFile
    DownloadFile.BLOCK_SIZE = 1024 * 1024
    run, version = _load_engine()
    # New RapidOCR versions load models lazily, so constructing the engine is insufficient.
    image = np.full((160, 850, 3), 255, dtype=np.uint8)
    cv2.putText(image, "Froffice OCR 123", (25, 105), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 3)
    text = " ".join(item[1] for item in run(image))
    if "123" not in text:
        raise RuntimeError(f"OCR verification failed: expected 123, recognized {text!r}")
    print(f"OCR ready: {version}; recognized: {text}", flush=True)


if __name__ == "__main__":
    main()
