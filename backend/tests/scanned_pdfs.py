"""Makes scanned copies of synthetic statements: each page is a picture, with no text layer.

Only the synthetic statements from tests/statement_pdfs.py are ever scanned here.
"""

import cv2
import fitz
import numpy as np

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
