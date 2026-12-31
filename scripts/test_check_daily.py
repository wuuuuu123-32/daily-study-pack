import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest

import check_daily as check


class DailyTests(unittest.TestCase):
    def test_page(self):
        for role in "13":
            for text in ["6.22 修正值 12", "正确答案：B", "答案为 5", "【答案】C"]:
                self.assertTrue(list(check.scan_page(role, text)))
            for text in ["答案：____ 错因：____", "纯题无答案：10题", "对照标准解答与自评表"]:
                self.assertFalse(list(check.scan_page(role, text)))
        self.assertFalse(list(check.scan_page("4", "答案：B")))
        self.assertTrue(list(check.scan_page("4", "# Verify 6.19\nprint(x)")))

    def test_schedule(self):
        rows = check.schedule(["D5-\n12.31\n3.5h 拓展②\nD6-01.01 其他"])
        plan = "D5（12.31）原拓展②已移至独立模块E1"
        self.assertTrue(list(check.compare(5, (12, 31), plan, rows[5])))
        correct = check.schedule(["D5-12.31 拓展②移至E1"])
        self.assertFalse(list(check.compare(5, (12, 31), plan, correct[5])))
        self.assertTrue(list(check.compare(5, (12, 30), plan, correct[5])))

    def test_package(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as temp, redirect_stdout(io.StringIO()):
            root = Path(temp)
            folder = root / "D2-12.26"
            folder.mkdir()
            def put(file, text):
                with pymupdf.open() as doc:
                    doc.new_page().insert_text((30, 50), text, fontname="china-s")
                    doc.save(file)
            for role in "1234":
                put(folder / f"{role}-内容.pdf", "D2（12.26）今日计划")
            self.assertEqual(check.audit(root), 3)
            put(root / "00-总纲.pdf", "D2-12.26")
            self.assertEqual(check.audit(root), 0)
            card = folder / "0-上一天(D1)知识点与公式速复习卡.pdf"
            put(card, "昨日回顾")
            self.assertEqual(check.audit(folder), 0)
            wrong = card.rename(folder / card.name.replace("D1", "D3"))
            self.assertEqual(check.audit(folder), 1)
            wrong.rename(folder / "0-先看这页.pdf")
            self.assertEqual(check.audit(folder), 1)
            (folder / "0-先看这页.pdf").unlink()
            (folder / "4-内容.pdf").unlink()
            self.assertEqual(check.audit(folder), 1)


if __name__ == "__main__":
    unittest.main()
