import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from PyQt6.QtWidgets import QApplication
    import App
    _HAVE_QT = True
except Exception:
    _HAVE_QT = False


@unittest.skipUnless(_HAVE_QT, "PyQt6 khong san co")
class RowWarningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # Khong tao thu muc du lieu that, khong goi mang
        with mock.patch.object(App, "MasterDownloader"), \
                mock.patch.object(App.MainWindow, "load_settings_tab_data"):
            self.win = App.MainWindow()
        self.addCleanup(self.win.close)
        self.win.add_table_row("https://www.tiktok.com/@nabisayhiii", "TikTok", auto_start=False)
        self.row = self.win.table.rowCount() - 1

    def test_warning_opens_log_and_marks_finished_row(self):
        # Khung log mac dinh an: canh bao "Có vẻ trang không có bài" phai hien ra
        self.win.set_log_visible(False)
        self.win.handle_progress((self.row, "Warning", "", "Trang cá nhân: Có vẻ trang không có bài công khai"))
        self.win.handle_finished(self.row)
        self.assertTrue(self.win.log_output.isVisibleTo(self.win))
        self.assertIn("Có vẻ trang không có bài", self.win.log_output.toPlainText())
        self.assertEqual(self.win.table.item(self.row, 4).text(), "Hoàn tất (xem cảnh báo)")

    def test_plain_finish_stays_plain(self):
        self.win.handle_finished(self.row)
        self.assertEqual(self.win.table.item(self.row, 4).text(), "Hoàn tất")


if __name__ == "__main__":
    unittest.main()
