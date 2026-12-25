"""Makes scanned copies of synthetic statements: each page is a picture, with no text layer.

Only the synthetic statements from tests/statement_pdfs.py are ever scanned here.
"""

import cv2
import fitz
import numpy as np

from app.ingestion.pdf_scan import PAGE_PIXELS, _Box

JPEG_QUALITY = 90


def scan_of(pdf: bytes, dpi: int = 200, tilt: float = 0.0, noise: float = 0.0) -> bytes:
    """Each page drawn at dpi, turned by tilt degrees, with noise of the given strength, as a JPEG page."""
    source = fitz.open(stream=pdf, filetype="pdf")
    scan = fitz.open()
    try:
        for number, page in enumerate(source):
            picture = _picture(page, dpi, tilt, noise, seed=number)
            target = scan.new_page(width=page.rect.width, height=page.rect.height)
            target.insert_image(target.rect, stream=picture, keep_proportion=False)
        return scan.tobytes()
    finally:
        source.close()
        scan.close()


def locked(pdf: bytes, password: str) -> bytes:
    """The same PDF, opening only with the password."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    try:
        return doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=password, user_pw=password)
    finally:
        doc.close()


def _picture(page: fitz.Page, dpi: int, tilt: float, noise: float, seed: int) -> bytes:
    drawn = page.get_pixmap(dpi=dpi, alpha=False)
    rows = np.frombuffer(drawn.samples, np.uint8).reshape(drawn.h, drawn.stride)
    image = rows[:, : drawn.w * drawn.n].reshape(drawn.h, drawn.w, drawn.n).copy()
    if tilt:
        turn = cv2.getRotationMatrix2D((drawn.w / 2, drawn.h / 2), tilt, 1.0)
        image = cv2.warpAffine(image, turn, (drawn.w, drawn.h), borderValue=(255, 255, 255))
    if noise:
        generator = np.random.default_rng(seed)
        jitter = generator.normal(0.0, noise, image.shape)
        image = np.clip(image + jitter, 0, 255).astype(np.uint8)
    # OpenCV writes BGR; the pixmap is RGB.
    ok, encoded = cv2.imencode(".jpg", image[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise ValueError("the page picture could not be encoded")
    return encoded.tobytes()


def with_marks(pdf: bytes) -> bytes:
    """The same PDF with ruled table lines and a filled circle drawn on its first page."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    try:
        page = doc[0]
        width, height = page.rect.width, page.rect.height
        for y in (150, 400, 650):
            page.draw_line(fitz.Point(20, y), fitz.Point(width - 20, y), width=0.8)
        for x in (120, 300, 460):
            page.draw_line(fitz.Point(x, 120), fitz.Point(x, height - 120), width=0.8)
        page.draw_circle(fitz.Point(width - 60, height - 60), 14, color=(0, 0, 0), fill=(0, 0, 0))
        return doc.tobytes()
    finally:
        doc.close()


def rendered_words(pdf: bytes, tilt: float = 0.0, contrast: float = 1.0) -> tuple[np.ndarray, list[tuple]]:
    """Page 1 drawn as a scan would draw it, with its true word boxes.

    Returns the BGR image and (row key, box) pairs; a row key is the text line the word sits on.
    """
    doc = fitz.open(stream=pdf, filetype="pdf")
    try:
        page = doc[0]
        scale = PAGE_PIXELS / max(page.rect.width, page.rect.height)
        drawn = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
        rows = np.frombuffer(drawn.samples, np.uint8).reshape(drawn.h, drawn.stride)
        image = rows[:, : drawn.w * 3].reshape(drawn.h, drawn.w, 3)[:, :, ::-1].copy()
        words = page.get_text("words")
    finally:
        doc.close()
    turn = cv2.getRotationMatrix2D((image.shape[1] / 2, image.shape[0] / 2), tilt, 1.0)
    if tilt:
        image = cv2.warpAffine(image, turn, (image.shape[1], image.shape[0]), borderValue=(255, 255, 255))
    if contrast != 1.0:
        image = np.clip(128 + (image.astype(float) - 128) * contrast, 0, 255).astype(np.uint8)
    pairs = []
    for x0, y0, x1, y1, _text, block, line, _word in words:
        corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=float) * scale
        corners = corners @ turn[:, :2].T + turn[:, 2]
        pairs.append(((block, line), _Box(_text, corners)))
    return image, pairs
