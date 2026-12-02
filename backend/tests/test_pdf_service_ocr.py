import fitz
import httpx
import pytest
from PIL import Image, ImageDraw

from app.core.config import settings
from app.services.deepseek_ocr import DeepSeekOCRClient
from app.services.pdf_service import PDFParseError, PDFService


def test_text_pdf_auto_mode_uses_pymupdf_without_ocr(monkeypatch, tmp_path):
    pdf = tmp_path / "text.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "hello OCR")
        doc.save(pdf)

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "auto")
    monkeypatch.setattr(
        DeepSeekOCRClient,
        "recognize",
        lambda *args, **kwargs: pytest.fail("文字型 PDF 不应调用 OCR"),
    )

    result = PDFService().extract_document(str(pdf))

    assert result.source == "pymupdf"
    assert result.page_count == 1
    assert "hello OCR" in result.text


def test_image_only_pdf_auto_mode_uses_deepseek_ocr(monkeypatch, tmp_path):
    from app.services import deepseek_ocr

    image_path = tmp_path / "page.png"
    image = Image.new("RGB", (600, 800), "white")
    ImageDraw.Draw(image).text((72, 72), "scaned text", fill="black")
    image.save(image_path)
    pdf = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.insert_image(page.rect, filename=image_path)
        doc.save(pdf)

    payload = {
        "page_count": 1,
        "pages": [{"index": 0, "text": "OCR 正文", "finish_reason": "stop"}],
    }
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "auto")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(deepseek_ocr.httpx, "post", fake_post)

    result = PDFService().extract_document(str(pdf))

    assert result.source == "deepseek_ocr"
    assert result.page_count == 1
    assert "OCR 正文" in result.text
    assert len(calls) == 1


def test_force_mode_ocrs_text_pdf(monkeypatch, tmp_path):
    from app.services import deepseek_ocr

    pdf = tmp_path / "text.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "已有文本层")
        doc.save(pdf)
    payload = {
        "page_count": 1,
        "pages": [{"index": 0, "text": "强制 OCR 正文", "finish_reason": "stop"}],
    }
    calls = []

    def fake_post(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "force")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(deepseek_ocr.httpx, "post", fake_post)

    result = PDFService().extract_document(str(pdf))

    assert result.source == "deepseek_ocr"
    assert "强制 OCR 正文" in result.text
    assert len(calls) == 1


def test_off_mode_rejects_scan_without_ocr(monkeypatch, tmp_path):
    image_path = tmp_path / "page.png"
    Image.new("RGB", (300, 300), "white").save(image_path)
    pdf = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=300, height=300)
        page.insert_image(page.rect, filename=image_path)
        doc.save(pdf)
    monkeypatch.setattr(settings, "PDF_OCR_MODE", "off")

    with pytest.raises(PDFParseError, match="OCR 已关闭"):
        PDFService().extract_document(str(pdf))


def test_ocr_text_is_sorted_and_marked_by_page(monkeypatch, tmp_path):
    from app.services import deepseek_ocr

    # 用真实空白页 PDF：以前直接写 b"%PDF-test"，靠 get_page_count 吞异常返回 0 才过，
    # 现在页数读不出来会抛 PDFParseError，假文件不再能糊过去。
    pdf = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.new_page()
        doc.save(pdf)
    payload = {
        "page_count": 2,
        "pages": [
            {"index": 1, "text": "第二页", "finish_reason": "stop"},
            {"index": 0, "text": "第一页", "finish_reason": "stop"},
        ],
    }

    def fake_post(url, **kwargs):
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "force")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(deepseek_ocr.httpx, "post", fake_post)

    result = PDFService().extract_document(str(pdf))

    assert result.text.index("[第 1 页]") < result.text.index("[第 2 页]")


def test_ocr_text_marks_incomplete_page(monkeypatch, tmp_path):
    from app.services import deepseek_ocr

    pdf = tmp_path / "scan.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(pdf)
    payload = {
        "page_count": 1,
        "pages": [{"index": 0, "text": "部分正文", "finish_reason": "length"}],
    }

    def fake_post(url, **kwargs):
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "force")
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(deepseek_ocr.httpx, "post", fake_post)

    result = PDFService().extract_document(str(pdf))

    assert "该页输出不完整" in result.text


def _mixed_pdf(tmp_path):
    """第 1 页有文字层，第 2 页是纯图片（模拟扫描页混排）。"""
    image_path = tmp_path / "scan.png"
    Image.new("RGB", (300, 300), "white").save(image_path)
    pdf = tmp_path / "mixed.pdf"
    with fitz.open() as doc:
        first = doc.new_page()
        first.insert_text((72, 72), "text layer page one")
        second = doc.new_page(width=300, height=300)
        second.insert_image(second.rect, filename=image_path)
        doc.save(pdf)
    return pdf


def test_mixed_pdf_ocrs_only_blank_pages(monkeypatch, tmp_path):
    """混排 PDF：文字页走文字层，空白页单独切片送 OCR，两页都要进正文。"""
    from app.services.deepseek_ocr import OCRPage, OCRResult

    pdf = _mixed_pdf(tmp_path)
    seen = {}

    def fake_recognize(self, file_path, page_count=None):
        seen["page_count"] = page_count
        return OCRResult(
            id="ocr-1",
            purpose="text_recognition",
            page_count=page_count or 1,
            pages=[OCRPage(index=0, text="scanned page two", finish_reason="stop")],
            usage={},
        )

    monkeypatch.setattr(settings, "PDF_OCR_MODE", "auto")
    monkeypatch.setattr(DeepSeekOCRClient, "recognize", fake_recognize)

    result = PDFService().extract_document(str(pdf))

    assert seen["page_count"] == 1, "只应把空白页切片送 OCR"
    assert result.source == "deepseek_ocr"
    assert result.page_count == 2
    assert "text layer page one" in result.text
    assert "scanned page two" in result.text
    assert result.text.index("[第 2 页]") < result.text.index("scanned page two")


def test_mixed_pdf_off_mode_marks_blank_pages_without_ocr(monkeypatch, tmp_path):
    """OCR 关闭时不能静默丢页：空白页要标出来。"""
    pdf = _mixed_pdf(tmp_path)
    monkeypatch.setattr(settings, "PDF_OCR_MODE", "off")
    monkeypatch.setattr(
        DeepSeekOCRClient,
        "recognize",
        lambda *args, **kwargs: pytest.fail("off 模式不应调用 OCR"),
    )

    result = PDFService().extract_document(str(pdf))

    assert result.source == "pymupdf"
    assert "text layer page one" in result.text
    assert "[第 2 页]" in result.text
    assert "该页无文字层" in result.text


def test_partial_ocr_failure_keeps_text_layer_and_marks_page(monkeypatch, tmp_path):
    pdf = _mixed_pdf(tmp_path)
    monkeypatch.setattr(settings, "PDF_OCR_MODE", "auto")

    def boom(*args, **kwargs):
        raise RuntimeError("OCR 超时")

    monkeypatch.setattr(DeepSeekOCRClient, "recognize", boom)

    result = PDFService().extract_document(str(pdf))

    assert result.source == "pymupdf"
    assert "text layer page one" in result.text
    assert "该页无文字层，未能识别" in result.text


def test_extract_text_honors_import_max_chars(monkeypatch, tmp_path):
    """截断上限要读配置，而不是写死 50000。"""
    pdf = tmp_path / "long.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "A" * 400)
        doc.save(pdf)

    monkeypatch.setattr(settings, "IMPORT_MAX_CHARS", 50)
    text = PDFService().extract_text(str(pdf))

    assert len(text) < 400
    assert "[内容已截断，原文过长]" in text
