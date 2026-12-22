"""ZIP болон баримт бичгээс текст гаргах модуль"""
import zipfile
import io
from pathlib import Path
from typing import Optional


def extract_zip(zip_bytes: bytes) -> dict[str, str]:
    """
    ZIP файлаас бүх баримт бичгийн текстийг гаргах.
    Returns: {filename: text_content}
    """
    results = {}
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                filename = _decode_filename(info)
                ext = Path(filename).suffix.lower()
                try:
                    file_bytes = zf.read(info.filename)
                    text = _extract_text(ext, file_bytes)
                    if text and text.strip():
                        results[filename] = text.strip()
                except Exception as e:
                    results[filename] = f"[Файл унших боломжгүй: {e}]"
    except Exception as e:
        results["_error.txt"] = f"ZIP задлах алдаа: {e}"
    return results


def _decode_filename(info: zipfile.ZipInfo) -> str:
    for enc in ("utf-8", "cp437", "cp866", "euc-kr"):
        try:
            raw = info.filename.encode("cp437") if enc != "utf-8" else info.filename.encode("latin-1")
            return raw.decode(enc)
        except Exception:
            pass
    return info.filename


def _extract_text(ext: str, file_bytes: bytes) -> Optional[str]:
    if ext == ".pdf":
        return _pdf(file_bytes)
    if ext in (".docx",):
        return _docx(file_bytes)
    if ext in (".xlsx",):
        return _xlsx(file_bytes)
    if ext in (".txt", ".md", ".csv"):
        return file_bytes.decode("utf-8", errors="replace")
    return None


def _pdf(data: bytes) -> str:
    import pdfplumber
    parts = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages:
            t = page.extract_text()
            if t:
                parts.append(t)
    return "\n".join(parts)


def _docx(data: bytes) -> str:
    from docx import Document
    doc = Document(io.BytesIO(data))
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _xlsx(data: bytes) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    parts = []
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        parts.append(f"[Sheet: {sheet}]")
        for row in ws.iter_rows(values_only=True):
            vals = [str(v) for v in row if v is not None]
            if vals:
                parts.append(" | ".join(vals))
    return "\n".join(parts)
