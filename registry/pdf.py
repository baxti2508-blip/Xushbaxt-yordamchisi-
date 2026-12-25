"""Bounded, local text-layer inspection. Never treat extraction as approval."""
from pathlib import Path
import re
import subprocess
import tempfile

MAX_BYTES = 19 * 1024 * 1024


def is_pdf(media):
    return (media.get("mime_type", "").lower() == "application/pdf"
            or media.get("file_name", "").casefold().endswith(".pdf"))


def extract(raw):
    if len(raw) > MAX_BYTES or b"%PDF-" not in raw[:1024]:
        return "PDF формати ёки ҳажми мос эмас. Асл файлни текширинг."
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "text.txt"
        # Limit the converter, not the multithreaded bot. No file names from the chat.
        try:
            subprocess.run(
                ["prlimit", "--as=402653184", "--cpu=8", "--fsize=1048576", "--",
                 "pdftotext", "-enc", "UTF-8", "-f", "1", "-l", "10", "-", str(out)],
                input=raw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=12, cwd=tmp, check=True, env={"PATH": "/usr/bin:/bin", "HOME": tmp})
            text = " ".join(out.read_text(encoding="utf-8", errors="replace").split())
        except FileNotFoundError:
            return "PDF таҳлили учун poppler-utils ва util-linux керак. Қўлда текширинг."
        except (OSError, subprocess.SubprocessError):
            return "PDF ўқилмади. Пароль, файл бутунлиги ва ҳажмини қўлда текширинг."
    if not text:
        return "Дастлабки 10 бетда матн топилмади. Скан бўлиши мумкин. OCR йўқ, қўлда текширинг."
    names = {"сертификат": r"сертификат|sertifikat|certificate",
             "паспорт": r"паспорт|pasport|passport",
             "акт": r"\bакт\b|\bakt\b|далолатнома|dalolatnoma",
             "протокол": r"протокол|protokol|баённома|bayonnoma|protocol"}
    tags = [key for key, regex in names.items() if re.search(regex, text, re.I)]
    number = re.search(r"(?:№|#|\bNo\.?)\s*([\w./-]{1,40})", text, re.I)
    dates = re.findall(r"\b(?:\d{2}[./-]\d{2}[./-]\d{4}|\d{4}[./-]\d{2}[./-]\d{2})\b", text)
    return ("PDF, дастлабки 10 бетгача. Калит сўзлар — " + (", ".join(tags) or "топилмади")
            + ". Эҳтимолий рақам — " + (number[1] if number else "топилмади")
            + ". Учраган саналар — " + (", ".join(list(dict.fromkeys(dates))[:3]) or "топилмади")
            + ". Объект, партия, имзо ва амал қилиш муддатини қўлда текширинг.")


def inspect(bot, media):
    if not is_pdf(media):
        return "Расм. Қўлда текширинг."
    if media.get("file_size", 0) > MAX_BYTES:
        return "PDF 19 MiB дан катта. Матн таҳлил қилинмади."
    try:
        raw = bot.download(media)
    except Exception:
        return "PDF юклаб олинмади. Қайта таҳлил учун файлга жавоб қилиб /tahlil юборинг."
    return extract(raw)
