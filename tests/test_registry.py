"""End-to-end local checks through the same Bot.handle/dispatch entry points."""
from collections import Counter
from datetime import datetime
import io
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from reportlab.pdfgen.canvas import Canvas

from bot import Bot
from registry import pdf, report, remind
from registry.store import TZ, overdue


def sample(text="Passport #ITP-17 25.12.2026"):
    b = io.BytesIO()
    c = Canvas(b)
    if text:
        c.drawString(25, 700, text)
    c.showPage()
    c.save()
    return b.getvalue()


def document(n=1):
    return dict(file_id=f"private_file_{n}", file_unique_id=f"id{n}",
                mime_type="application/pdf", file_name=f"doc-{n}.pdf", file_size=1000)


class RegistryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        baseline = Path(tmp.name)/"fixture.json"
        baseline.write_text("{}")
        env = patch.dict(os.environ, dict(DATA_DIR=tmp.name, BASELINE_FILE=str(baseline),
                         TELEGRAM_CHAT_ID="-777", OWNER_TELEGRAM_USER_ID="10",
                         TELEGRAM_BOT_TOKEN="test-only"), clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.n = 0
        self.start()

    def start(self):
        self.b = Bot()
        self.addCleanup(self.b.db.close)
        self.s = self.b.registry
        self.b.send = Mock()
        self.b.tg = Mock()
        self.b.download = Mock(return_value=sample())
        self.b.ai = Mock(side_effect=AssertionError("Unexpected AI call"))

    def msg(self, text, actor=10, chat=-777, **kwargs):
        self.n += 1
        key = "caption" if "document" in kwargs or "photo" in kwargs else "text"
        return {key: text, "message_id": self.n, "from": {"id": actor},
                "chat": {"id": chat}, "date": self.b.started, **kwargs}

    def run_msg(self, m):
        self.b.send.reset_mock()
        self.b.handle(m, received=False)
        return self.b.send.call_args.args[0] if self.b.send.called else ""

    def say(self, *a, **kw):
        return self.run_msg(self.msg(*a, **kw))

    def upload(self, n=1, code="P034", actor=10):
        return self.say("/hfayl "+code, actor, document=document(n))

    def test_sources(self):
        rows = self.s.rows()
        self.assertEqual(Counter(r["code"][0] for r in rows), dict(P=63,A=140,L=20,S=47))
        self.assertEqual(len(set(r["code"] for r in rows)), 270)
        self.assertEqual([int(r["code"][1:]) for r in rows], list(range(1,64))+list(range(1,208)))
        self.assertEqual(self.s.get("P034")["title"], "ИТП завод паспорти.")
        self.assertIn("ИТП", self.s.get("S119")["title"])
        self.assertTrue(all(r["hint"] for r in rows[63:]))
        self.assertTrue(all(not r["due"] and not r["person"] for r in rows))

    def test_legacy_data_and_restart(self):
        self.say("/vazifa 2026-12-25 | A | Old task")
        self.say("/nuqson 2026-12-26 | B | floor | test")
        self.upload()
        self.say("/htasdiq P034 | 1")
        self.b.db.close()
        self.start()
        self.assertEqual(self.s.get("P034")["status"], "approved")
        self.assertEqual(len(self.s.rows()),270)
        self.assertIn("Old task",self.b.task_summary())
        self.assertIn("floor",self.b.defect_summary())
        self.assertEqual(self.b.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_isolation(self):
        self.assertFalse(self.say("/hfayl P034", chat=-999, document=document()))
        self.say("/hfayl P034", actor=20, document=document())
        self.b.download.assert_not_called()
        self.upload()
        os.environ["TELEGRAM_CHAT_ID"] = "-998"
        self.start()
        self.assertEqual(self.s.get("P034")["status"],"missing")
        self.assertIn("топилмади",self.say("/holish 1", chat=-998))
        self.b.tg.assert_not_called()

    def test_assign_and_authorize(self):
        self.say("/hmasul P034 | 2027-02-29 | A | 20")
        self.assertIsNone(self.s.get("P034")["due"])
        self.say("/hmasul P034 | 2027-01-12 | Вали | 20")
        self.upload(actor=20)
        self.assertEqual(self.s.get("P034")["status"],"pending")
        self.say("/htasdiq P034 | 1", actor=20)
        self.say("/hrad P034 | 1 | x", actor=20)
        self.say("/hmasul P034 | 2026-09-12 | X", actor=20)
        self.assertEqual(self.s.get("P034")["person"], "Вали")
        self.assertEqual(self.s.get("P034")["status"],"pending")
        self.say("/htasdiq P034 | 1", sender_chat={"id":-777})
        self.assertEqual(self.s.get("P034")["status"],"pending")
        self.say("/htasdiq P034 | 1")
        self.assertEqual(self.s.get("P034")["reviewer"], 10)

    def test_approval_binds_current_version(self):
        self.say("/htasdiq P034 | 1")
        self.assertEqual(self.s.get("P034")["status"], "missing")
        self.upload()
        self.upload(2)
        self.say("/htasdiq P034 | 1")
        self.assertEqual(self.s.get("P034")["status"], "pending")
        self.say("/htasdiq P034 | 2")
        self.upload(3)
        self.assertEqual(self.s.get("P034")["current_file"], 2)
        self.assertEqual(self.s.get("P034")["status"], "approved")
        self.say("/hoch P034 | тузатиш")
        self.assertIsNone(self.s.get("P034")["current_file"])
        self.assertEqual(self.s.file(2)["name"], "doc-2.pdf")

    def test_reject_replace_and_history(self):
        self.upload()
        self.say("/hrad P034 | 1")
        self.assertEqual(self.s.get("P034")["status"],"pending")
        self.say("/hrad P034 | 1 | Имзо йўқ")
        self.assertIn("Имзо йўқ", self.say("/hujjat P034"))
        self.assertEqual(self.s.get("P034")["status"],"rejected")
        self.upload(2)
        self.assertIsNone(self.s.get("P034")["reviewer"])
        self.assertIn("P034", self.say("/hkutish"))
        self.assertEqual(len(self.s.query("SELECT * FROM gt_history WHERE chat=?")), 3)

    def test_multiple_scopes(self):
        self.say("/hjoy L046 | 1-қават")
        cmd = self.msg("/hnusxa L046 | 2-қават")
        self.run_msg(cmd)
        self.run_msg(cmd)
        self.say("/hnusxa L046 | 2-қават")
        self.assertEqual(len(self.s.rows()),271)
        self.assertEqual(self.s.get("L046-2")["scope"],"2-қават")
        self.upload(code="L046-2")
        self.assertEqual(self.s.get("L046")["status"],"missing")

    def test_exclusion(self):
        self.say("/histisno P063")
        self.assertEqual(self.s.get("P063")["status"],"missing")
        self.say("/histisno P063 | Ўрнатилмаган")
        self.assertIn("0/269", self.say("/hujjatlar"))
        self.say("/hoch P063 | Лойиҳа ўзгарди")
        self.assertEqual(self.s.get("P063")["status"],"missing")

    def test_reply_dedup_and_shared_evidence(self):
        source = self.msg("", actor=31, document=document())
        self.say("/hfayl A118", reply_to_message=source)
        self.say("/hfayl A118", reply_to_message=source)
        self.say("/hfayl S119", reply_to_message=source)
        self.assertEqual(len(self.s.query("SELECT * FROM gt_files WHERE chat=?")),2)
        self.assertEqual(self.s.file(1)["uploader"],31)
        self.assertEqual(self.s.file(1)["linked_by"],10)
        self.say("/holish 1")
        self.b.tg.assert_called_once()
        self.assertEqual(self.b.tg.call_args.kwargs["document"], "private_file_1")
        self.assertEqual(self.b.tg.call_args.kwargs["chat_id"], -777)

    def test_bad_media(self):
        self.say("/hfayl P034",reply_to_message=self.msg("",chat=-99,document=document()))
        self.say("/hfayl P034",document={**document(),"mime_type":"text/plain","file_name":"a.txt"})
        self.say("/hfayl P034",document={"file_id":"x"})
        self.say("/hfayl P034")
        self.assertEqual(self.s.get("P034")["status"],"missing")
        self.b.download.assert_not_called()

    def test_photo(self):
        self.say("/hfayl P034", photo=[document(1),document(2)])
        self.b.download.assert_not_called()
        self.say("/holish 1")
        self.assertEqual(self.b.tg.call_args.kwargs["photo"], "private_file_2")

    def test_pdf_real_converter(self):
        msg = self.msg("",document=document())
        self.assertIn("ITP-17", self.run_msg(msg))
        self.assertIn("25.12.2026",self.say("/tahlil", reply_to_message=msg))
        self.assertEqual(self.s.get("P034")["status"],"missing")
        self.upload()
        self.assertIn("паспорт",self.s.get("P034")["analysis"])
        self.assertFalse(self.b.db.execute("SELECT * FROM media_queue").fetchone())
        self.b.ai.assert_not_called()

    def test_pdf_limits_and_failures(self):
        self.assertIn("Скан",pdf.extract(sample("")))
        self.assertIn("формати",pdf.extract(b"not pdf"))
        self.assertIn("ўқилмади",pdf.extract(b"%PDF-x\nBAD"))
        self.say("/hfayl P034",document={**document(),"file_size":pdf.MAX_BYTES+1})
        self.b.download.assert_not_called()
        self.assertIn("19 MiB", self.s.get("P034")["analysis"])
        self.b.download.side_effect=RuntimeError("PRIVATE")
        reply=self.upload(2)
        self.assertNotIn("PRIVATE",reply)
        self.assertEqual(self.s.get("P034")["status"],"pending")

    def test_deadlines_once(self):
        self.say("/hmasul P034 | 2026-12-24 | Вали")
        self.say("/hmasul P033 | 2026-12-25 | Али")
        now=datetime(2026,12,25,9,tzinfo=TZ)
        self.assertFalse(overdue(self.s.get("P033"),"2026-12-25"))
        self.assertTrue(overdue(self.s.get("P034"),"2026-12-25"))
        self.b.send.reset_mock()
        remind(self.b,now.replace(hour=8))
        self.b.send.assert_not_called()
        remind(self.b,now)
        remind(self.b,now)
        self.b.send.assert_called_once()
        self.assertIn("P034",self.b.send.call_args.args[0])
        self.start()
        remind(self.b,now)
        self.b.send.assert_not_called()

    def test_work_queue_restart(self):
        m=self.msg("/hfayl@ExampleBot P034",document=document())
        self.b.dispatch({"update_id":78,"message":m})
        self.b.db.close()
        self.start()
        self.assertTrue(self.b.process_job())
        self.assertFalse(self.b.process_job())
        self.assertEqual(self.s.get("P034")["status"],"pending")
        self.b.ai.assert_not_called()

    def test_read_commands(self):
        self.assertIn("P034", self.say("/hizla ИТП"))
        self.assertIn("L006", self.say("/hkam L"))
        self.assertIn("P009", self.say("/hroyxat P 2"))
        self.assertIn("S119", self.say("/hujjat s119"))
        self.assertIn("мавжуд эмас",self.say("/hkam A 9999"))
        self.assertNotIn("P034",self.say("/hujjat P034",actor=20))

    def test_excel_contents_and_injection(self):
        self.say("/hmasul P001 | 2026-12-20 | =1+2")
        self.upload()
        self.upload(2, "A118")
        self.say("/htasdiq A118 | 2")
        self.say("/histisno P063 | Йўқ")
        self.upload(3, "L046")
        self.say("/hrad L046 | 3 | Имзо")
        data=report.export(self.s, datetime(2026,12,25,tzinfo=TZ))
        wb=load_workbook(io.BytesIO(data),data_only=True)
        self.assertEqual(len(wb.sheetnames),7)
        self.assertEqual([c.value for c in wb["Жамланма"][9]][1:8],[270,266,1,1,1,1,1])
        self.assertEqual(wb["Кам"].max_row,271)
        self.assertEqual(wb["Реестр"].max_row,274)
        self.assertEqual(wb["Тасдиқ"]["A5"].value,"P034")
        self.assertEqual(wb["Кечиккан"]["A5"].value,"P001")
        self.assertEqual(wb["Файллар"].max_row,7)
        wb=load_workbook(io.BytesIO(data))
        self.assertEqual(wb["Реестр"]["D5"].data_type,"s")
        self.assertEqual(wb["Жамланма"]["B9"].value,'=COUNTIF(\'Реестр\'!$A$5:$A$274,"*")')
        self.assertFalse(any("private_file_" in str(c.value) for sh in wb for row in sh for c in row))

    def test_excel_telegram_transport_mock(self):
        with patch("urllib.request.urlopen") as opener:
            opener.return_value.__enter__.return_value=io.BytesIO(b'{"ok":true}')
            self.say("/hexcel",actor=21)
            opener.assert_not_called()
            self.say("/hexcel")
            opener.assert_called_once()
            req=opener.call_args.args[0]
            self.assertTrue(req.full_url.endswith("/sendDocument"))
            self.assertIn(b'PK\x03\x04',req.data)
            self.assertIn(b'-777',req.data)
            self.assertIn(b'name="document"',req.data)

    def test_transaction_rolls_back(self):
        self.b.db.execute("""CREATE TRIGGER fail_test BEFORE INSERT ON gt_history
                           BEGIN SELECT RAISE(ABORT,'test'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.upload()
        self.assertEqual(self.s.get("P034")["status"],"missing")
        self.assertFalse(self.s.query("SELECT * FROM gt_files WHERE chat=?"))


    def test_search_pagination(self):
        self.assertIn('/hizla бетон | 2', self.say('/hizla бетон'))
        self.assertNotEqual(self.say('/hizla бетон'), self.say('/hizla бетон | 2'))

    def test_assignment_revocation(self):
        self.say('/hmasul P034 | 2026-12-31 | A | 20')
        self.say('/hmasul P034 | 2026-12-31 | B')
        self.upload(actor=20)
        self.b.download.assert_not_called()
        self.assertEqual(self.s.get('P034')['status'], 'missing')

    def test_original_media_flow(self):
        self.b.analyze = Mock()
        self.say('Монолит', photo=[{'file_id':'f'}])
        self.b.analyze.assert_called_once()
        self.assertTrue(self.b.db.execute('SELECT * FROM media_queue').fetchone())
        self.say('/hfayl P034', photo=[{'file_id':'f', 'file_unique_id':'id'}])
        self.b.analyze.assert_called_once()

    def test_unconfigured_setup(self):
        os.environ['OWNER_TELEGRAM_USER_ID']='0'
        self.start()
        self.upload()
        self.b.download.assert_not_called()
        self.b.send.assert_not_called()
        self.assertEqual(self.s.get('P034')['status'], 'missing')
