import os
import tempfile
from dataclasses import dataclass

from app.core.config import settings
from app.services.deepseek_ocr import DeepSeekOCRClient
from app.services.ocr_layout import clean_ocr_text


class PDFParseError(Exception):
    pass


@dataclass(frozen=True)
class PDFExtractionResult:
    text: str
    page_count: int
    source: str


class PDFService:
    def __init__(self):
        self._fitz = None

    def _get_fitz(self):
        if self._fitz is None:
            try:
                import fitz
                self._fitz = fitz
            except ImportError:
                raise PDFParseError("pymupdf 未安装，请运行: pip install pymupdf")
        return self._fitz

    def _extract_page_texts(self, file_path: str) -> list:
        """逐页取文字层。返回与页序对齐的列表，空页为空串。"""
        fitz = self._get_fitz()

        if not os.path.exists(file_path):
            raise PDFParseError("文件不存在")

        try:
            doc = fitz.open(file_path)
        except Exception as e:
            error_msg = str(e).lower()
            if "encrypt" in error_msg or "password" in error_msg:
                raise PDFParseError("PDF 已加密，请先解密")
            raise PDFParseError(f"文件损坏，无法解析: {str(e)}")

        try:
            if doc.is_encrypted:
                raise PDFParseError("PDF 已加密，请先解密")

            total_pages = len(doc)
            if total_pages == 0:
                raise PDFParseError("PDF 为空")

            return [doc[page_num].get_text("text") for page_num in range(total_pages)]
        finally:
            doc.close()

    @staticmethod
    def _limit_chars() -> int:
        # 上限走配置：此前 extract_text 的默认值写死 50000，改 IMPORT_MAX_CHARS 不生效。
        try:
            return max(1, int(settings.IMPORT_MAX_CHARS))
        except (TypeError, ValueError):
            return 50000

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) > limit:
            return text[:limit] + "\n\n[内容已截断，原文过长]"
        return text

    def extract_text(self, file_path: str, max_chars: int | None = None) -> str:
        limit = self._limit_chars() if max_chars is None else max_chars
        pages = self._extract_page_texts(file_path)

        parts = []
        total_chars = 0
        for page_text in pages:
            if page_text.strip():
                parts.append(page_text)
                total_chars += len(page_text)
            if total_chars >= limit:
                break

        full_text = "\n".join(parts)
        if not full_text.strip():
            raise PDFParseError("无法识别文字，可能是扫描版 PDF")

        return self._truncate(full_text, limit)

    def extract_document(self, file_path: str) -> PDFExtractionResult:
        if settings.PDF_OCR_MODE == "force":
            return self._extract_with_ocr(file_path)

        pages = self._extract_page_texts(file_path)
        total_pages = len(pages)
        limit = self._limit_chars()
        blank_pages = [idx for idx, text in enumerate(pages) if not text.strip()]

        if not blank_pages:
            text = self._truncate("\n".join(t for t in pages if t.strip()), limit)
            return PDFExtractionResult(text=text, page_count=total_pages, source="pymupdf")

        if settings.PDF_OCR_MODE == "off":
            if len(blank_pages) == total_pages:
                raise PDFParseError("OCR 已关闭，无法识别扫描版 PDF")
            text = self._merge_pages(pages, {}, limit)
            return PDFExtractionResult(text=text, page_count=total_pages, source="pymupdf")

        if len(blank_pages) == total_pages:
            return self._extract_with_ocr(file_path)

        # 混排：只把空白页切片送去 OCR，文字页保留原文字层。
        ocr_pages = self._ocr_selected_pages(file_path, blank_pages)
        text = self._merge_pages(pages, ocr_pages, limit)
        return PDFExtractionResult(
            text=text,
            page_count=total_pages,
            source="deepseek_ocr" if ocr_pages else "pymupdf",
        )

    @staticmethod
    def _merge_pages(pages: list, ocr_pages: dict, limit: int) -> str:
        blocks = []
        for idx, page_text in enumerate(pages):
            if page_text.strip():
                blocks.append(page_text)
            elif idx in ocr_pages:
                blocks.append(f"[第 {idx + 1} 页]\n{clean_ocr_text(ocr_pages[idx])}")
            else:
                blocks.append(f"[第 {idx + 1} 页]\n[该页无文字层，未能识别]")
        return PDFService._truncate("\n\n".join(blocks), limit)

    def _ocr_selected_pages(self, file_path: str, page_indexes: list) -> dict:
        """把指定页切成临时 PDF 送 OCR，返回 {原始页序: 文本}。

        整份文件送 OCR 会让一篇 200 页里 3 页扫描的文档多花 60 多倍的识别量；
        切片后只识别缺页。识别失败的页不塞假内容，交给 _merge_pages 标成"未能识别"。
        """
        fitz = self._get_fitz()
        tmp_path = None
        try:
            with fitz.open(file_path) as src, fitz.open() as dst:
                for idx in page_indexes:
                    dst.insert_pdf(src, from_page=idx, to_page=idx)
                with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
                    tmp_path = handle.name
                dst.save(tmp_path)

            result = DeepSeekOCRClient().recognize(tmp_path, page_count=len(page_indexes))
            mapping = {}
            for page in result.non_empty_pages:
                if 0 <= page.index < len(page_indexes):
                    mapping[page_indexes[page.index]] = page.text
            return mapping
        except Exception as exc:  # noqa: BLE001
            print(f"Partial OCR failed for {file_path}: {exc}")
            return {}
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.remove(tmp_path)

    def _extract_with_ocr(self, file_path: str) -> PDFExtractionResult:
        page_count = self.get_page_count(file_path)
        result = DeepSeekOCRClient().recognize(file_path, page_count=page_count)
        parts = []
        for page in sorted(result.non_empty_pages, key=lambda item: item.index):
            notice = "\n[该页输出不完整]" if page.finish_reason == "length" else ""
            parts.append(f"[第 {page.index + 1} 页]\n{clean_ocr_text(page.text)}{notice}")

        text = self._truncate("\n\n".join(parts), self._limit_chars())
        if not text.strip():
            raise PDFParseError("OCR 未识别到文字")
        return PDFExtractionResult(text=text, page_count=page_count, source="deepseek_ocr")

    def get_page_count(self, file_path: str) -> int:
        fitz = self._get_fitz()

        try:
            doc = fitz.open(file_path)
            page_count = len(doc)
            doc.close()
            return page_count
        except Exception as e:
            raise PDFParseError(f"无法读取 PDF 页数: {str(e)}")


def get_pdf_service() -> PDFService:
    return PDFService()
