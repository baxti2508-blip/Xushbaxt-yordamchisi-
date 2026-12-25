"""SQLite ledger for a single configured Telegram group per bot instance."""
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import re
import sqlite3

TZ = ZoneInfo("Asia/Tashkent")
KINDS = {"P": "Сертификат ва паспорт", "A": "Акт", "L": "Лаборатория", "S": "Техник синов"}
STATES = {"missing": "Файл йўқ", "pending": "Тасдиқ кутилмоқда", "approved": "Тасдиқланган",
          "rejected": "Қайтарилган", "excluded": "Татбиқ этилмайди"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS gt_catalog (
    base TEXT PRIMARY KEY, sequence INTEGER NOT NULL UNIQUE,
    title TEXT NOT NULL, section TEXT NOT NULL, hint TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gt_files (
    fid INTEGER PRIMARY KEY, chat INTEGER NOT NULL, code TEXT NOT NULL,
    source INTEGER NOT NULL, source_date INTEGER NOT NULL, uploader INTEGER,
    linked_by INTEGER NOT NULL, linked_at TEXT NOT NULL,
    file_id TEXT NOT NULL, unique_id TEXT NOT NULL, name TEXT NOT NULL,
    media TEXT NOT NULL, size INTEGER, analysis TEXT NOT NULL,
    UNIQUE(chat,code,source,unique_id), UNIQUE(chat,code,fid),
    FOREIGN KEY(chat,code) REFERENCES gt_items(chat,code)
);
CREATE TABLE IF NOT EXISTS gt_items (
    chat INTEGER NOT NULL, code TEXT NOT NULL, base TEXT NOT NULL REFERENCES gt_catalog(base),
    scope TEXT NOT NULL DEFAULT '', person TEXT, user_id INTEGER, due TEXT,
    status TEXT NOT NULL DEFAULT 'missing'
        CHECK(status IN ('missing','pending','approved','rejected','excluded')),
    current_file INTEGER, reviewer INTEGER, reviewed_at TEXT, reason TEXT,
    PRIMARY KEY(chat,code), UNIQUE(chat,base,scope),
    FOREIGN KEY(chat,code,current_file) REFERENCES gt_files(chat,code,fid),
    CHECK(status NOT IN ('pending','approved','rejected') OR current_file IS NOT NULL),
    CHECK(status != 'approved' OR (reviewer IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS gt_history (
    hid INTEGER PRIMARY KEY, chat INTEGER NOT NULL, message INTEGER NOT NULL,
    code TEXT NOT NULL, actor INTEGER NOT NULL, action TEXT NOT NULL,
    stamp TEXT NOT NULL, detail TEXT NOT NULL, fid INTEGER,
    UNIQUE(chat,message), FOREIGN KEY(chat,code) REFERENCES gt_items(chat,code)
);
CREATE INDEX IF NOT EXISTS gt_files_lookup ON gt_files(chat,code,fid);
CREATE INDEX IF NOT EXISTS gt_history_lookup ON gt_history(chat,code,hid);
"""
VIEW = """SELECT i.*, c.title,c.section,c.hint,f.name,f.analysis,f.source,f.linked_at
          FROM gt_items i JOIN gt_catalog c ON c.base=i.base
          LEFT JOIN gt_files f ON f.fid=i.current_file AND f.chat=i.chat AND f.code=i.code
          WHERE i.chat=?"""


class Invalid(Exception):
    """Only fixed user-facing messages, never API or SQLite errors."""


def check_date(value):
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except ValueError:
        pass
    raise Invalid("Санани YYYY-MM-DD шаклида киритинг.")


def short(value, limit=160):
    val = " ".join(value.split())
    if not val or len(val) > limit:
        raise Invalid(f"Майдонга 1 дан {limit} тагача белги киритинг.")
    return val


def num(value):
    if not re.fullmatch(r"[1-9][0-9]{0,17}", value):
        raise Invalid("Мусбат рақам киритинг.")
    return int(value)


def overdue(row, day):
    return bool(row["due"] and row["due"] < day and row["status"] not in ("approved", "excluded"))


def missing(row):
    return row["status"] in ("missing", "rejected")


class Store:
    def __init__(self, db, chat, owner):
        self.db, self.chat, self.owner = db, chat, owner
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(SCHEMA)
        records = json.loads(Path(__file__).with_name("catalog.json").read_text("utf-8"))["records"]
        if Counter(r["code"][0] for r in records) != dict(P=63, A=140, L=20, S=47):
            raise RuntimeError("Catalog counts differ")
        with db:
            db.executemany("INSERT OR IGNORE INTO gt_catalog VALUES(?,?,?,?,?)",
                           [(r["code"], i, r["title"], r["section"], r["hint"])
                            for i, r in enumerate(records, 1)])
            if chat and owner:
                db.execute("""INSERT OR IGNORE INTO gt_items(chat,code,base)
                              SELECT ?,base,base FROM gt_catalog""", (chat,))

    def query(self, sql, *args):
        cur = self.db.cursor()
        cur.row_factory = sqlite3.Row
        return [dict(r) for r in cur.execute(sql, (self.chat, *args))]

    def rows(self):
        return self.query(VIEW + " ORDER BY c.sequence,length(i.code),i.code")

    def get(self, code):
        rows = self.query(VIEW + " AND i.code=?", code)
        if not rows:
            raise Invalid("Код топилмади. Масалан, P034, A118, L046 ёки S119.")
        return rows[0]

    def file(self, fid):
        files = self.query("SELECT * FROM gt_files WHERE chat=? AND fid=?", fid)
        if not files:
            raise Invalid("Файл топилмади.")
        return files[0]

    def authorize(self, row, actor, action):
        if actor == self.owner and actor:
            return
        if action == "/hfayl" and actor and actor == row["user_id"]:
            return
        raise Invalid("Бу амал учун рухсат йўқ. Бот эгасига мурожаат қилинг.")

    def change(self, message, actor, action, code, args, attachment=None):
        """One command, state transition and audit row in the same transaction."""
        stamp = datetime.now(TZ).isoformat(timespec="seconds")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.query("SELECT 1 FROM gt_history WHERE chat=? AND message=?", message):
                return "Бу буйруқ аввал қайд этилган."
            row = self.get(code)
            self.authorize(row, actor, action)
            old = row["status"]
            fid = row["current_file"]
            key = (self.chat, code)
            detail = " | ".join(args)
            if action == "/hmasul":
                if len(args) not in (2, 3):
                    raise Invalid("/hmasul P034 | 2027-01-15 | Исм | Telegram_ID")
                due, person = check_date(args[0]), short(args[1], 100)
                uid = num(args[2]) if len(args) == 3 else None
                self.db.execute("UPDATE gt_items SET person=?,user_id=?,due=? WHERE chat=? AND code=?",
                                (person, uid, due, *key))
            elif action == "/hnusxa":
                if len(args) != 1:
                    raise Invalid("/hnusxa L046 | 2-қават, А–Б ўқлари")
                scope = short(args[0], 100)
                base = row["base"]
                n = self.query("SELECT count(*) n FROM gt_items WHERE chat=? AND base=?", base)[0]["n"]
                code = f"{base}-{n+1}"
                try:
                    self.db.execute("INSERT INTO gt_items(chat,code,base,scope) VALUES(?,?,?,?)",
                                    (self.chat, code, base, scope))
                except sqlite3.IntegrityError:
                    raise Invalid("Ушбу жой ёки партия аввал киритилган.") from None
                fid = None
            elif action == "/hjoy":
                if len(args) != 1 or old != "missing":
                    raise Invalid("Жойни файл бириктиришдан олдин /hjoy P005 | 1-партия орқали белгиланг.")
                try:
                    self.db.execute("UPDATE gt_items SET scope=? WHERE chat=? AND code=?",
                                    (short(args[0], 100), *key))
                except sqlite3.IntegrityError:
                    raise Invalid("Бу жой ёки партия банд.") from None
            elif action == "/hfayl":
                if old in ("approved", "excluded"):
                    raise Invalid("Банд ёпилган. Қайта очиш учун /hoch КОД | сабаб.")
                if args or not attachment:
                    raise Invalid("Файлга жавоб ёки изоҳ сифатида /hfayl КОД юборинг.")
                cur = self.db.execute("""INSERT OR IGNORE INTO gt_files
                    (chat,code,linked_by,linked_at,source,source_date,uploader,file_id,
                     unique_id,name,media,size,analysis) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (*key, actor, stamp, *attachment))
                if not cur.rowcount:
                    raise Invalid("Ушбу хабардаги файл бандга аввал бириктирилган.")
                fid = cur.lastrowid
                self.db.execute("""UPDATE gt_items SET status='pending',current_file=?,reviewer=NULL,
                    reviewed_at=NULL,reason=NULL WHERE chat=? AND code=?""", (fid, *key))
                detail = attachment[5]
            elif action in ("/htasdiq", "/hrad", "/histisno", "/hoch"):
                reason = None
                if action in ("/htasdiq", "/hrad"):
                    if old != "pending" or not args or num(args[0]) != fid:
                        raise Invalid("Фақат жорий, тасдиқ кутаётган файл рақамини киритинг. /hujjat КОД")
                    new = "approved" if action == "/htasdiq" else "rejected"
                    if new == "approved" and len(args) != 1:
                        raise Invalid("/htasdiq КОД | файл_рақами")
                    if new == "rejected":
                        if len(args) != 2:
                            raise Invalid("/hrad КОД | файл_рақами | сабаб")
                        reason = short(args[1], 500)
                else:
                    if len(args) != 1:
                        raise Invalid("Коддан кейин | сабаб киритинг.")
                    reason = short(args[0], 500)
                    new = "excluded" if action == "/histisno" else "missing"
                    if (new == "excluded" and old not in ("missing","rejected")) or (
                            new == "missing" and old not in ("approved","excluded","rejected")):
                        raise Invalid("Банд ҳолати бу амалга мос эмас.")
                current = None if new in ("excluded", "missing") else fid
                self.db.execute("""UPDATE gt_items SET status=?,current_file=?,reviewer=?,
                    reviewed_at=?,reason=? WHERE chat=? AND code=?""",
                    (new, current, actor, stamp, reason, *key))
            else:
                raise Invalid("Номаълум амал.")
            self.db.execute("""INSERT INTO gt_history
                (chat,message,code,actor,action,stamp,detail,fid) VALUES(?,?,?,?,?,?,?,?)""",
                (self.chat, message, code, actor, action, stamp, detail, fid))
        return self.get(code)
