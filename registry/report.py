"""Generate a point-in-time workbook. Never export download URLs or Telegram file IDs."""
from datetime import datetime
from io import BytesIO
import json
import textwrap
import urllib.request
import uuid

from .store import TZ, KINDS, STATES, missing, overdue


def export(store, now=None):
    import xlsxwriter
    now = now or datetime.now(TZ)
    day = now.date().isoformat()
    with store.db:
        store.db.execute("BEGIN")
        rows = store.rows()
        files = store.query("SELECT * FROM gt_files WHERE chat=? ORDER BY fid")
        history = store.query("SELECT * FROM gt_history WHERE chat=? ORDER BY hid")
    stream = BytesIO()
    book = xlsxwriter.Workbook(stream, {"in_memory": True, "strings_to_formulas": False,
                                       "strings_to_urls": False})

    def fmt(**kwargs):
        return book.add_format({"font_name": "Calibri", "font_size": 10,
                                "valign": "vcenter", "text_wrap": True, **kwargs})
    title = fmt(font_size=14, bold=True, font_color="white", bg_color="#16324A", indent=1)
    hdr = fmt(bold=True, bg_color="#D6E6EE", font_color="#153855", indent=1)
    note = fmt(font_color="#426276", bg_color="#F2F7FA", indent=1)
    styles = [fmt(bg_color=c, font_color="#17324D") for c in ("#FFFFFF", "#F1F6FA")]
    late = fmt(font_color="#952C17", bg_color="#FFDFD5", bold=True)
    good = fmt(font_color="#135D50", bg_color="#D8F2E9", bold=True)
    date_fmt = fmt(num_format="yyyy-mm-dd", align="center")

    def sheet(name, description, columns, widths):
        s = book.add_worksheet(name)
        s.hide_gridlines(2)
        s.set_landscape()
        s.fit_to_pages(1, 0)
        s.repeat_rows(0, 3)
        s.set_footer("&L GREEN TOWER   •   Урганч&R&P / &N")
        s.set_tab_color("#147868" if name == "Жамланма" else "#325678")
        for i, width in enumerate(widths):
            s.set_column(i, i, width)
        end = min(len(widths)-1, 6)
        s.merge_range(0, 0, 0, end, f"GREEN TOWER   /   Урганч   •   66 хонадон    /    {name}", title)
        s.merge_range(1, 0, 1, end, now.strftime("%d.%m.%Y  %H:%M") + "  Тошкент    |    " + description, note)
        for i, height in enumerate([32, 34, 6, 36]):
            s.set_row(i, height)
        s.write_row(3, 0, columns, hdr)
        s.freeze_panes(4, 1)
        return s

    summary = sheet("Жамланма", "270 асосий банд. Қўшимча қаватлар ва партиялар алоҳида ҳисобланади.",
                    ["Тур", "Жами", "Файл йўқ", "Қайтарилган", "Тасдиқ кутилмоқда",
                     "Тасдиқланган", "Истисно", "Кечиккан", "Тайёрлик"],
                    [28, 11, 14, 18, 19, 18, 13, 15, 16])
    pct = fmt(num_format="0.0%", bold=True, font_color="#155854")

    def col(letter):
        return "'Реестр'!$%s$5:$%s$%d" % (letter, letter, len(rows)+4)

    for n, (kind, label) in enumerate([*KINDS.items(), ("", "Жами")], 4):
        part = [r for r in rows if r["code"].startswith(kind)]
        summary.set_row(n, 34)
        style = hdr if not kind else styles[n % 2]
        summary.write(n, 0, label, style)
        prefix = f'{col("A")},"{kind}*"'
        summary.write_formula(n, 1, f'=COUNTIF({prefix})', style, len(part))
        for j, state in enumerate(("missing", "rejected", "pending", "approved", "excluded"), 2):
            summary.write_formula(n, j, f'=COUNTIFS({prefix},{col("C")},"{STATES[state]}")',
                                  style, sum(r["status"] == state for r in part))
        summary.write_formula(n, 7, f'=COUNTIFS({prefix},{col("F")},"Ҳа")', style,
                              sum(overdue(r, day) for r in part))
        active = sum(r["status"] != "excluded" for r in part)
        i = n+1
        summary.write_formula(n, 8, f'=IF(B{i}=G{i},"—",F{i}/(B{i}-G{i}))', pct,
                              sum(r["status"] == "approved" for r in part)/active if active else "—")
    summary.conditional_format("I5:I9", {"type": "data_bar", "bar_color": "#82D4C7",
                                        "min_type": "num", "min_value": 0, "max_type": "num", "max_value": 1})
    for n, line in enumerate([
            "Тайёрлик — эгаси тасдиқлаган бандлар улуши. Истиснолар ҳисобдан чиқарилган.",
            "«Кам» варағига файлсиз ва қайтарилган бандлар киритилган. «Кечиккан»да тасдиқ кутаётганлар ҳам бўлиши мумкин.",
            "«Файллар» ва «Тарих»да аввалги нусхалар сақланади. Реестрдаги ҳолатни жорий файл белгилайди.",
            "Манбалар — GREEN_TOWER_63_sertifikat_va_pasport.docx ва GREEN_TOWER_aktlar_va_laboratoriya_protokollari.docx.",
            "Реестрга киритилмаган ҳужжат амалда мавжуд бўлиши мумкин. Эгаси тасдиғи ички назорат учун."], 10):
        summary.merge_range(n, 0, n, 8, line, note)
        summary.set_row(n, 30)

    def table(name, description, headers, widths, data):
        s = sheet(name, description, headers, widths)
        for i, values in enumerate(data, 4):
            lines = 1
            for j, val in enumerate(values):
                if val is None:
                    continue
                style = styles[i % 2]
                if headers[j] == "Муддат":
                    val = datetime.fromisoformat(val)
                    style = date_fmt
                elif val in ("Ҳа", STATES["rejected"]):
                    style = late
                elif val == STATES["approved"]:
                    style = good
                if isinstance(val, str):
                    lines = max(lines, len(textwrap.wrap(val, max(6, int(widths[j]*.86)))))
                    s.write_string(i, j, val, style)
                else:
                    s.write(i, j, val, style)
            s.set_row(i, min(400, max(31, 15*lines+9)))
        if data:
            s.autofilter(3, 0, 3+len(data), len(headers)-1)
        else:
            s.write_string(4, 0, "Қайд йўқ", note)

    for name, caption, subset in [
            ("Реестр", "Барча бандлар ва жорий нусхалар", rows),
            ("Кам", "Файл керак ёки тузатиш учун қайтарилган", [r for r in rows if missing(r)]),
            ("Кечиккан", "Муддат ўтган, ҳали ёпилмаган", [r for r in rows if overdue(r, day)]),
            ("Тасдиқ", "Эгаси кўриб чиқиши керак", [r for r in rows if r["status"] == "pending"])]:
        table(name, caption,
              ["Код", "Ҳужжат", "Ҳолат", "Масъул", "Муддат", "Кечиккан", "Қават / партия",
               "Бўлим", "Файл №", "Файл номи", "Хабар №", "Қарор берган ID", "Қарор вақти",
               "Сабаб", "Манбадаги масъул ва шартлар", "PDF текшируви"],
              [14, 53, 22, 20, 16, 15, 24, 34, 12, 30, 14, 22, 27, 32, 46, 54],
              [[r["code"], r["title"], STATES[r["status"]], r["person"], r["due"],
                "Ҳа" if overdue(r, day) else "", r["scope"], r["section"], r["current_file"],
                r["name"], r["source"], str(r["reviewer"] or ""), r["reviewed_at"],
                r["reason"], r["hint"], r["analysis"]] for r in subset])
    table("Файллар", "Telegram хабар рақами ва ботдаги файл рақами алоҳида кўрсатилган.",
          ["Код", "Файл №", "Номи", "Хабар №", "Юклаган ID", "Бириктирган ID", "Бириктирилган вақт",
           "Ҳажм, байт", "Таҳлил"], [14, 13, 38, 16, 22, 22, 30, 17, 60],
          [[r["code"], r["fid"], r["name"], r["source"], str(r["uploader"] or ""),
            str(r["linked_by"]), r["linked_at"], r["size"], r["analysis"]] for r in files])
    table("Тарих", "Қарорлар, файллар ва топшириқлардаги ўзгаришлар",
          ["Код", "Вақт", "Амал", "Фойдаланувчи ID", "Хабар №", "Файл №", "Тафсилот"],
          [14, 30, 20, 23, 15, 13, 65],
          [[r["code"], r["stamp"], r["action"], str(r["actor"]), r["message"],
            r["fid"], r["detail"]] for r in history])
    book.close()
    return stream.getvalue()


def send_excel(bot, data):
    boundary = uuid.uuid4().hex
    filename = datetime.now(TZ).strftime("GREEN_TOWER_%Y-%m-%d.xlsx")
    head = (f'--{boundary}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n'
            f'{bot.chat}\r\n--{boundary}\r\nContent-Disposition: form-data; name="document"; '
            f'filename="{filename}"\r\nContent-Type: application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet\r\n\r\n').encode()
    body = head + data + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{bot.token}/sendDocument",
                                 data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=60) as response:
        if not json.load(response).get("ok"):
            raise RuntimeError("Excel upload failed")
