"""Telegram command router. Uses the existing bot's durable work queue."""
from datetime import datetime

from . import pdf, report
from .store import Invalid, KINDS, STATES, Store, TZ, missing, num, overdue, short

WRITE = {"/hmasul", "/hfayl", "/htasdiq", "/hrad", "/histisno", "/hoch", "/hnusxa", "/hjoy"}
COMMANDS = WRITE | {"/hujjatlar", "/hujjat", "/holish", "/hexcel", "/hroyxat", "/hkam",
                    "/hkech", "/hkutish", "/hizla", "/hyordam"}
HELP = """GREEN TOWER · 66 хонадон
/hujjatlar — жамланма
/hroyxat P 1 — тур ва саҳифа. P паспорт/сертификат, A акт, L лаборатория, S техник синов
/hizla ИТП — ном, бўлим, жой ёки масъул бўйича қидириш
/hkam 1 — файлсиз ва қайтарилганлар
/hkech — муддати ўтганлар
/hkutish — тасдиқ кутаётганлар
/hujjat P034 — банд ва жорий файл
/hjoy P005 | 1-партия — жойни белгилаш
/hnusxa P005 | 2-партия — яна бир банд
/hmasul P034 | 2027-01-15 | Исм | 123456 — охирги Telegram ID ихтиёрий
/hfayl P034 — файл изоҳида ёки файлга жавобда. Эгаси ёки тайинланган ID
/holish 7 — файлни гуруҳга қайта чиқариш
/htasdiq P034 | 7 — айнан 7-рақамли файлни тасдиқлаш
/hrad P034 | 7 | сабаб — қайтариш
/histisno P063 | сабаб — татбиқ этилмайди
/hoch P063 | сабаб — қайта очиш
/hexcel — Excel ҳисоботини шу гуруҳга юбориш"""


def summary(store, day):
    rows = store.rows()
    total = len(rows)
    counts = {k: sum(r["status"] == k for r in rows) for k in STATES}
    active = total - counts["excluded"]
    progress = f'{100*counts["approved"]/active:.1f}%' if active else "—"
    lines = [f"Урганч · 66 хонадон · {day}", f"270 асосий банд ва {total-270} та қўшимча.",
             f'Эгаси тасдиқлаган — {counts["approved"]}/{active} ({progress})']
    lines.extend(f'{v} — {counts[k]}' for k, v in STATES.items() if k != "approved")
    lines.extend([f'Кечиккан — {sum(overdue(r, day) for r in rows)}',
                  f'Очиқ бандлардан масъулсиз — {sum(not r["person"] and r["status"] not in ("approved","excluded") for r in rows)}',
                  "/hkam · /hkech · /hkutish · /hexcel · /hyordam"])
    return "\n".join(lines)


def card(r):
    code, fid = r["code"], r["current_file"]
    lines = [f'{code} · {r["section"]}', r["title"], r["scope"], STATES[r["status"]],
             f'Масъул — {r["person"] or "белгиланмаган"} · Муддат — {r["due"] or "йўқ"}']
    if r["hint"]:
        lines.append("Рўйхатдаги кўрсатма — " + r["hint"])
    if fid:
        lines += [f'Файл №{fid} · {r["name"]} · хабар #{r["source"]}', r["analysis"]]
    if r["reviewed_at"]:
        lines += [f'Қарор — {r["reviewer"]} · {r["reviewed_at"]}', r["reason"]]
    if r["status"] == "pending":
        lines += [f"/holish {fid}", f"/htasdiq {code} | {fid}", f"/hrad {code} | {fid} | сабаб"]
    elif missing(r):
        lines.append(f"/hfayl {code}")
    return "\n".join(filter(None, lines))


def listing(rows, cmd, arg, day):
    page, kind = 1, ""
    if cmd == "/hizla":
        term, sep, page_text = arg.partition("|")
        term = short(term, 100).casefold()
        if sep:
            page = num(page_text.strip())
        rows = [r for r in rows if any(term in (r[k] or "").casefold()
                for k in ("code", "title", "section", "scope", "person"))]
    else:
        parts = arg.upper().split()
        if parts and parts[0] in KINDS:
            kind = parts.pop(0)
            rows = [r for r in rows if r["base"].startswith(kind)]
        if len(parts) > 1:
            raise Invalid("Масалан, /hkam L 1")
        page = num(parts[0]) if parts else 1
        if cmd == "/hkam":
            rows = [r for r in rows if missing(r)]
        elif cmd == "/hkech":
            rows = [r for r in rows if overdue(r, day)]
        elif cmd == "/hkutish":
            rows = [r for r in rows if r["status"] == "pending"]
    if not rows:
        return "Мос банд йўқ."
    start = (page-1)*8
    if start >= len(rows):
        raise Invalid("Бу саҳифа мавжуд эмас.")
    selected = rows[start:start+8]
    lines = [f"Жами {len(rows)} та · {day}"]
    for r in selected:
        lines.append(f'{r["code"]}  {r["title"]} {r["scope"]}\n'
                     f'{STATES[r["status"]]} · {r["person"] or "масъул йўқ"} · {r["due"] or "сана йўқ"}')
    if cmd == "/hizla" and len(rows) > start+8:
        lines.append(f"Кейинги — /hizla {term} | {page+1}")
    elif len(rows) > start+8:
        lines.append(f"Кейинги — {cmd} {kind} {page+1}".replace("  ", " "))
    return "\n\n".join(lines)


def attachment(bot, m):
    target = m if m.get("document") or m.get("photo") else m.get("reply_to_message", {})
    if target.get("chat", {}).get("id") != bot.chat or not target.get("message_id"):
        raise Invalid("Шу гуруҳдаги файлга жавоб қилинг ёки изоҳда /hfayl КОД ёзинг.")
    photo = bool(target.get("photo"))
    media = target["photo"][-1] if photo else target.get("document", {})
    if not media.get("file_id") or not media.get("file_unique_id"):
        raise Invalid("Telegram файл маълумотини бермади. Асл файлни юборинг.")
    if not photo and not pdf.is_pdf(media) and media.get("mime_type") not in ("image/jpeg", "image/png"):
        raise Invalid("PDF, JPEG, PNG ёки Telegram расмини юборинг.")
    name = (media.get("file_name") or ("photo.jpg" if photo else "document"))[:240]
    return (target["message_id"], target["date"], target.get("from", {}).get("id"),
            media["file_id"], media["file_unique_id"], name, "photo" if photo else "document",
            media.get("file_size"), "Расм. Қўлда текширинг." if photo else pdf.inspect(bot, media))


def route(bot, m, cmd):
    store = bot.registry
    actor = m.get("from", {}).get("id")
    day = datetime.now(TZ).date().isoformat()
    tokens = (m.get("text") or m.get("caption") or "").split(maxsplit=1)
    arg = tokens[1].strip() if len(tokens) > 1 else ""
    if cmd == "/hyordam":
        return HELP
    if not actor or m.get("sender_chat") or (cmd != "/hfayl" and actor != bot.owner):
        raise Invalid("Бу буйруқ бот эгаси учун.")
    if cmd == "/hujjatlar":
        return summary(store, day)
    if cmd == "/hujjat":
        return card(store.get(arg.upper()))
    if cmd == "/holish":
        file = store.file(num(arg))
        photo = file["media"] == "photo"
        try:
            bot.tg("sendPhoto" if photo else "sendDocument", chat_id=bot.chat,
                   caption=f'{file["code"]} · Файл №{file["fid"]} · Манба #{file["source"]}',
                   **{file["media"]: file["file_id"]})
        except Exception:
            raise Invalid("Файл қайта юборилмади. Асл хабарни текширинг.") from None
        return None
    if cmd == "/hexcel":
        try:
            report.send_excel(bot, report.export(store))
        except ImportError:
            raise Invalid("Excel учун XlsxWriter ўрнатилиши керак.") from None
        except Exception:
            raise Invalid("Ҳисоботни юборишда хато. Реестр сақланган. /hexcel ни такрорланг.") from None
        return None
    if cmd in WRITE:
        code, *args = [p.strip() for p in arg.split("|")]
        code = code.upper()
        file = None
        if cmd == "/hfayl":
            row = store.get(code)
            store.authorize(row, actor, cmd)
            if row["status"] in ("approved", "excluded"):
                raise Invalid("Банд ёпилган. Қайта очиш учун /hoch КОД | сабаб.")
            file = attachment(bot, m)
        result = store.change(m["message_id"], actor, cmd, code, args, file)
        return result if isinstance(result, str) else card(result)
    return listing(store.rows(), cmd, arg, day)


def handle(bot, m, cmd):
    """Called after Bot.handle's group/configuration checks, before AI routing."""
    if cmd in COMMANDS:
        try:
            response = route(bot, m, cmd)
        except Invalid as exc:
            response = str(exc)
        if response:
            bot.send(response, m["message_id"])
        return True
    if cmd == "/tahlil" and m.get("from", {}).get("id") != bot.owner:
        return False
    target = m
    if cmd == "/tahlil" and not any(m.get(k) for k in ("document", "photo", "voice", "audio", "video")):
        target = m.get("reply_to_message", {})
        if target.get("chat", {}).get("id") != bot.chat:
            return False
    doc = target.get("document", {})
    if pdf.is_pdf(doc) and (cmd == "/tahlil" or not cmd.startswith("/")):
        text = pdf.inspect(bot, doc)
        bot.send(text + "\nБандга бириктириш учун PDFга жавоб қилиб /hfayl КОД юборинг.",
                 m["message_id"])
        return True
    return False


def remind(bot, now):
    if now.hour < 9:
        return
    day = now.date().isoformat()
    key = f"gt_deadlines:{bot.chat}:{day}"
    if bot.get_state(key):
        return
    rows = [r for r in bot.registry.rows() if r["due"] and r["due"] <= day
            and r["status"] not in ("approved", "excluded")]
    rows.sort(key=lambda r: r["due"])
    if rows:
        text = [f"Ҳужжатлар · бугун ёки олдин топширилиши керак — {len(rows)} та"]
        for r in rows[:10]:
            text.append(f'{r["code"]} · {r["due"]} · {r["person"]} · {STATES[r["status"]]}')
        bot.send("\n".join(text) + "\n/hkech · /hkutish · /hexcel")
    bot.set_state(key, "sent")
