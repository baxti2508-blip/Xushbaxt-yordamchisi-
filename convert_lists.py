"""Reproduce catalog.json from the two source checklists without Word or network."""
import hashlib
import json
from collections import Counter
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

SOURCES = ("GREEN_TOWER_63_sertifikat_va_pasport.docx",
           "GREEN_TOWER_aktlar_va_laboratoriya_protokollari.docx")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def convert(directory):
    records = []
    sources = []
    for index, name in enumerate(SOURCES):
        file = Path(directory) / name
        sources.append(dict(name=name, sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
        with zipfile.ZipFile(file) as z:
            root = ET.fromstring(z.read("word/document.xml"))
        section = hint = ""
        number = 0
        for p in root.iter(W + "p"):
            line = "".join(t.text or "" for t in p.iter(W + "t")).strip()
            if re.match(r"^\d+\. ", line):
                section, hint = line, ""
            elif line.startswith("Масъул:"):
                hint = line[7:].strip()
            elif line.startswith("☐"):
                m = re.fullmatch(r"☐\s*(\d+)\.\s*(?:\[([АЛС])\]\s*)?(.+)", line)
                number += 1
                if not m or int(m[1]) != number or not section or bool(m[2]) != bool(index):
                    raise ValueError(line)
                kind = {None: "P", "А": "A", "Л": "L", "С": "S"}[m[2]]
                records.append(dict(code=f"{kind}{number:03}", section=section,
                                    title=m[3], hint=hint))
    if Counter(r["code"][0] for r in records) != dict(P=63, A=140, L=20, S=47):
        raise ValueError("Source totals changed")
    return dict(sources=sources, records=records)


if __name__ == "__main__":
    print(json.dumps(convert(sys.argv[1]), ensure_ascii=False, indent=2))
