import functools
import http.server
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from MasterDownloader import MasterDownloader

# Link share that da resolve tu vt.tiktok.com (bot bot tham so chia se), khong goi mang
STORY_SHORT = "https://vt.tiktok.com/ZS9PhJGkqfkVu-3kKvh/"
STORY_RESOLVED = ("https://www.tiktok.com/@chang18102003/video/7710581771921935636"
                  "?_r=1&aweme_type=40&story_type=1&story_uid=6653009287621623809&utm_source=copy")
PHOTO_SHORT = "https://vt.tiktok.com/ZSsJ1rXSN/"
PHOTO_RESOLVED = "https://www.tiktok.com/@linhpntt/photo/7699806432195005748?_r=1&_t=ZS-9Bap8YURX0r"
VIDEO = "https://www.tiktok.com/@linhpntt/video/7699806432195005748"


def make_downloader(root):
    dl = object.__new__(MasterDownloader)
    dl.download_root = root
    dl.base_dir = root
    dl.history = {}
    dl.save_history = lambda: None
    dl.get_manual_cookie = lambda platform: None
    dl.archive_dir = root
    dl.data_dir = root
    # Khong goi mang: so bai cong khai khong doc duoc
    dl._tiktok_video_count = lambda username: None
    return dl


class UrlKindTest(unittest.TestCase):
    def setUp(self):
        self.dl = make_downloader(tempfile.gettempdir())

    def test_kinds(self):
        cases = {
            VIDEO: "video",
            VIDEO + "?story_type=0&aweme_type=0": "video",
            VIDEO + "?aweme_type=400": "video",
            VIDEO + "?aweme_type=40": "story",
            "https://www.tiktok.com/@linhpntt": "profile",
            "https://www.tiktok.com/@linhpntt/?lang=vi": "profile",
            PHOTO_RESOLVED: "photo",
            STORY_RESOLVED: "story",
            "https://www.tiktok.com/@chang18102003/story/7710581771921935636": "story",
            "https://www.tiktok.com/@chang18102003/stories": "stories",
            "https://www.tiktok.com/@chang18102003/stories/": "stories",
        }
        for url, kind in cases.items():
            self.assertEqual(self.dl._tiktok_url_kind(url), kind, url)

    def test_story_link_maps_to_video(self):
        self.assertEqual(
            self.dl._tiktok_post_url("https://www.tiktok.com/@a.b/story/123?x=1"),
            "https://www.tiktok.com/@a.b/video/123?x=1",
        )
        self.assertEqual(self.dl._tiktok_post_url(PHOTO_RESOLVED), PHOTO_RESOLVED)

    def test_short_link_follows_redirect(self):
        for short, resolved, kind in ((STORY_SHORT, STORY_RESOLVED, "story"), (PHOTO_SHORT, PHOTO_RESOLVED, "photo")):
            with mock.patch("MasterDownloader.requests.get") as get:
                get.return_value.url = resolved
                url = self.dl._resolve_tiktok_short_url(short)
            get.assert_called_once()
            self.assertEqual(url, resolved)
            self.assertEqual(self.dl._tiktok_url_kind(url), kind)

    def test_full_link_is_not_fetched(self):
        with mock.patch("MasterDownloader.requests.get") as get:
            self.assertEqual(self.dl._resolve_tiktok_short_url(VIDEO), VIDEO)
        get.assert_not_called()


class GalleryDlFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dl = make_downloader(self.tmp.name)
        # Chuoi du phong 403: khong ngu that, khong goi yt-dlp that
        self.sleep = mock.patch("MasterDownloader.time.sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.dl._tiktok_id_url = mock.Mock(side_effect=RuntimeError("no network in tests"))

    def tearDown(self):
        self.tmp.cleanup()

    def _download(self, short, resolved, runs):
        calls = []

        def fake_run(cmd, progress_callback=None):
            calls.append(cmd)
            return runs[len(calls) - 1]

        progress = []
        with mock.patch("MasterDownloader.requests.get") as get, \
                mock.patch.object(self.dl, "_run_gallerydl", side_effect=fake_run):
            get.return_value.url = resolved
            self.dl.download_tiktok(short, progress_callback=lambda s, m: progress.append(s))
        return calls, progress

    def test_photo_short_link_saves_to_user_folder(self):
        calls, progress = self._download(PHOTO_SHORT, PHOTO_RESOLVED, [(0, ["ok"])])
        self.assertEqual(len(calls), 1)
        cmd = calls[0]
        folder = os.path.join(self.tmp.name, "linhpntt")
        self.assertEqual(cmd[cmd.index("--directory") + 1], folder)
        self.assertTrue(os.path.isdir(folder))
        self.assertTrue(cmd[cmd.index("--download-archive") + 1].startswith(folder))
        self.assertEqual(cmd[-1], PHOTO_RESOLVED)
        self.assertNotIn("extractor.tiktok.filename", " ".join(cmd))
        self.assertEqual(progress[-1], "100%")

    def test_story_short_link_uses_story_filename(self):
        calls, progress = self._download(STORY_SHORT, STORY_RESOLVED, [(0, ["ok"])])
        cmd = calls[0]
        self.assertEqual(cmd[cmd.index("--directory") + 1], os.path.join(self.tmp.name, "chang18102003"))
        self.assertIn("STORY - ", " ".join(cmd))
        self.assertEqual(cmd[-1], STORY_RESOLVED)
        self.assertEqual(progress[-1], "100%")

    def test_profile_stories_retries_403_posts_in_new_process(self):
        post = "https://www.tiktok.com/@chang18102003/video/7710581771921935636"
        fail = (f"[tiktok][error] {post}: Failed to extract post "
                f"(HttpError: '403 Forbidden' for '{post}?redirected=1')")
        stories = "https://www.tiktok.com/@chang18102003/stories"
        nr = "[tiktok][info] No results for " + stories
        # browser=chrome 403, lay ID loi, cau hinh mac dinh 403, roi chay lai bai 403 bang browser=chrome
        calls, progress = self._download(stories, stories, [(4, [fail, nr]), (4, [fail, nr]), (0, ["ok"])])
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][-1], stories)
        self.assertNotIn("browser=chrome", calls[1])
        self.assertEqual(calls[2][-1], post)
        self.assertEqual(calls[2][:-1], calls[0][:-1])
        self.assertEqual(progress[-1], "100%")

    def test_profile_without_stories_raises_for_gui(self):
        stories = "https://www.tiktok.com/@chang18102003/stories"
        with self.assertRaisesRegex(RuntimeError, "Không có story"):
            self._download(stories, stories, [(0, ["[tiktok][info] No results for " + stories])])

    def test_retry_still_403_is_not_reported_as_no_stories(self):
        post = "https://www.tiktok.com/@chang18102003/video/1"
        fail = f"[tiktok][error] {post}: Failed to extract post (HttpError: '403 Forbidden' for '{post}')"
        stories = "https://www.tiktok.com/@chang18102003/stories"
        no_results = "[tiktok][info] No results for " + stories
        with self.assertRaisesRegex(RuntimeError, r"chặn \(403\)"):
            self._download(stories, stories, [(4, [fail, no_results])] * 2 + [(4, [fail, "[tiktok][info] No results for " + post])])

    def test_post_without_results_has_clear_message(self):
        with self.assertRaisesRegex(RuntimeError, "Không tìm thấy nội dung"):
            self._download(PHOTO_SHORT, PHOTO_RESOLVED, [(0, ["[tiktok][info] No results for " + PHOTO_RESOLVED])])

    def test_other_errors_survive_successful_retry(self):
        post = "https://www.tiktok.com/@chang18102003/video/1"
        fail = f"[tiktok][error] {post}: Failed to extract post (HttpError: '403 Forbidden' for '{post}')"
        other = "[download][error] Failed to download STORY - 2.mp4"
        stories = "https://www.tiktok.com/@chang18102003/stories"
        with self.assertRaisesRegex(RuntimeError, "STORY - 2"):
            self._download(stories, stories, [(4, [fail, other])] * 2 + [(0, ["ok"])])


class ProfileFlowTest(unittest.TestCase):
    PROFILE = "https://www.tiktok.com/@linhpntt?lang=vi"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dl = make_downloader(self.tmp.name)
        # Chuoi du phong 403: khong ngu that, khong goi yt-dlp that
        self.sleep = mock.patch("MasterDownloader.time.sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.dl._tiktok_id_url = mock.Mock(side_effect=RuntimeError("no network in tests"))

    def tearDown(self):
        self.tmp.cleanup()

    POSTS = "https://www.tiktok.com/@linhpntt/posts"
    # Dong log that cua gallery-dl 1.32 (extractor tiktok, creator/item_list)
    PAGE1 = f"[tiktok][info] {POSTS}: retrieving creator/item_list page 1 (0 items)"
    NONE_LEFT = "[tiktok][warning] Could not extract any posts from TikTok user linhpntt, try extracting post information using yt-dlp with the -o ytdl=true argument"
    NO_RESULTS = f"[tiktok][info] No results for {POSTS}"

    def _download(self, runs, ydl_errors=()):
        # yt-dlp mock khong goi match_filter: ban that co the loi o bai anh truoc khi loc
        ydl_calls, gdl_calls, progress = [], [], []

        def fake_prepare(opts, label):
            ydl = mock.MagicMock()
            inner = ydl.__enter__.return_value

            def download(urls):
                # Nhu yt-dlp that voi ignoreerrors: moi loi qua trouble(), retcode 1 neu co loi
                ydl_calls.append((opts, urls))
                for err in ydl_errors:
                    inner.trouble(f"ERROR: {err}")
                return int(bool(ydl_errors))
            inner.download.side_effect = download
            return ydl

        def fake_run(cmd, progress_callback=None):
            gdl_calls.append(cmd)
            run = runs[len(gdl_calls) - 1]
            # Phan tu thu 3 (neu co): ten file gallery-dl tao ra trong lan chay nay
            for name in (run[2] if len(run) > 2 else ()):
                open(os.path.join(self.tmp.name, "linhpntt", name), "w").close()
            return run[:2]

        with mock.patch.object(self.dl, "_prepare_yt_dlp", side_effect=fake_prepare), \
                mock.patch.object(self.dl, "_run_gallerydl", side_effect=fake_run):
            try:
                self.dl.download_tiktok(self.PROFILE, progress_callback=lambda s, m: progress.append((s, m)))
            finally:
                self.ydl_calls, self.gdl_calls, self.progress = ydl_calls, gdl_calls, progress

    def test_profile_downloads_videos_photos_and_stories(self):
        self._download([(0, ["ok"]), (0, ["ok"])])
        (opts, urls), = self.ydl_calls
        self.assertEqual(urls, [self.PROFILE])
        folder = os.path.join(self.tmp.name, "linhpntt")
        self.assertTrue(opts["download_archive"].startswith(folder))
        photos, stories = self.gdl_calls
        self.assertEqual(photos[-1], "https://www.tiktok.com/@linhpntt/posts")
        self.assertIn("extractor.tiktok.videos=false", photos)
        self.assertNotIn("STORY - ", " ".join(photos))
        self.assertEqual(stories[-1], "https://www.tiktok.com/@linhpntt/stories")
        self.assertIn("STORY - ", " ".join(stories))
        for cmd in (photos, stories):
            self.assertEqual(cmd[cmd.index("--directory") + 1], folder)
            self.assertEqual(cmd[cmd.index("--download-archive") + 1], os.path.join(folder, ".masterdownloader_tiktok_gallerydl_linhpntt.sqlite3"))
        self.assertEqual(self.progress[-1][0], "100%")

    def test_edge_cookie_failure_falls_back_to_no_cookies(self):
        # yt-dlp boc loi doc cookie Edge thanh CookieLoadError('failed to load cookies')
        from yt_dlp.cookies import CookieLoadError
        used = []

        def prepare(opts, label):
            if "cookiesfrombrowser" in opts:
                raise CookieLoadError("failed to load cookies")
            ydl = mock.MagicMock()
            ydl.__enter__.return_value.download.side_effect = lambda urls: used.append(opts)
            return ydl

        with mock.patch.object(self.dl, "_prepare_yt_dlp", side_effect=prepare), \
                mock.patch.object(self.dl, "_run_gallerydl", return_value=(0, ["ok"])):
            self.dl.download_tiktok(self.PROFILE)
        self.assertEqual(len(used), 1)
        self.assertNotIn("cookiesfrombrowser", used[0])

    def test_failed_image_is_named_in_gui_error(self):
        err = "[download][error] Failed to download 1_02 x.jpg"
        with self.assertRaisesRegex(RuntimeError, r"Failed to download 1_02"):
            self._download([(4, [err, "/out/linhpntt/1_03 x.jpg"]), (0, ["ok"])])

    def test_ytdlp_skips_photo_posts_only(self):
        self._download([(0, ["ok"]), (0, ["ok"])])
        match = self.ydl_calls[0][0]["match_filter"]
        photo = {"formats": [{"vcodec": "none", "acodec": "aac"}]}
        video = {"formats": [{"vcodec": "none"}, {"vcodec": "h264"}]}
        self.assertIsNotNone(match(photo, incomplete=False))
        self.assertIsNone(match(photo, incomplete=True))
        self.assertIsNone(match(video, incomplete=False))
        self.assertIsNone(match({"url": "x"}, incomplete=True))

    def test_video_only_profile_and_no_stories_is_not_an_error(self):
        # Danh sach co bai nhung videos=false loc het
        video_only = (0, [self.PAGE1, self.NONE_LEFT, self.NO_RESULTS])
        no_story = (0, ["[tiktok][info] No results for https://www.tiktok.com/@linhpntt/stories"])
        self._download([video_only, no_story])
        status, msg = self.progress[-1]
        self.assertEqual(status, "100%")
        self.assertIn("Không có story", msg)
        self.assertIn("Không có bài ảnh", msg)

    def _assert_list_error(self, lines):
        with self.assertRaisesRegex(RuntimeError, "không trả danh sách bài"):
            self._download([(0, lines), (0, ["ok"])])
        self.assertNotIn("Đã tải xong video, bài ảnh và story của trang cá nhân.", [m for _, m in self.progress])

    def test_empty_first_page_is_an_error(self):
        # TikTok tra trang dau rong (bi chan): gallery-dl van thoat 0 voi "No results"
        self._assert_list_error([self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                                 self.NONE_LEFT, self.NO_RESULTS])

    def test_failed_list_request_is_an_error(self):
        self._assert_list_error([self.PAGE1, f"[tiktok][warning] {self.POSTS}: failed to retrieve creator/item_list page 1",
                                 f"[tiktok][error] {self.POSTS}: failed to retrieve creator/item_list page 1",
                                 self.NONE_LEFT, self.NO_RESULTS])

    def test_retry_warning_then_video_only_is_not_an_error(self):
        # Lan dau loi, lan thu lai thanh cong: chi co ][warning], khong phai bi chan
        self._download([(0, [self.PAGE1, f"[tiktok][warning] {self.POSTS}: failed to retrieve creator/item_list page 1",
                             self.NONE_LEFT, self.NO_RESULTS]), (0, ["ok"])])
        status, msg = self.progress[-1]
        self.assertEqual(status, "100%")
        self.assertIn("Không có bài ảnh", msg)

    def test_list_error_on_later_page_is_partial(self):
        # Trang 2 loi het so lan thu nhung gallery-dl van thoat 0 voi anh cua trang 1
        lines = [self.PAGE1, f"[tiktok][info] {self.POSTS}: retrieving creator/item_list page 2 (15 items)",
                 f"[tiktok][warning] {self.POSTS}: failed to retrieve creator/item_list page 2",
                 f"[tiktok][error] {self.POSTS}: failed to retrieve creator/item_list page 2",
                 "/out/linhpntt/7704774145829063967_01 x.jpg"]
        with self.assertRaisesRegex(RuntimeError, "Chỉ tải được một phần bài ảnh"):
            self._download([(0, lines), (0, ["ok"])])

    def test_story_403_after_retry_fails_row_but_photos_still_run(self):
        post = "https://www.tiktok.com/@linhpntt/video/1"
        fail = f"[tiktok][error] {post}: Failed to extract post (HttpError: '403 Forbidden' for '{post}')"
        with self.assertRaisesRegex(RuntimeError, r"chặn \(403\)"):
            self._download([(0, ["ok"]), (4, [fail]), (4, [fail]), (4, [fail])])
        self.assertEqual(len(self.gdl_calls), 4)
        self.assertEqual(self.gdl_calls[3][-1], post)

    # Dong log that tu owner (v1.0.2, Windows, 2026-11-24): gallery-dl lay danh sach qua yt-dlp
    PARSE_JSON = ("[tiktok][error] An unexpected error occurred: DownloadError - ERROR: nabisayhiii: "
                  "Failed to parse JSON (caused by JSONDecodeError(\"Expecting value in '': line 1 column 1 (char 0)\"))")

    def test_post_list_does_not_go_through_ytdlp(self):
        # extractor.ytdl.raw-options (ffmpeg) bat che do ytdl cua tiktok neu khong tat rieng
        self._download([(0, ["ok"]), (0, ["ok"])])
        for cmd in self.gdl_calls:
            self.assertIn("extractor.tiktok.ytdl=false", cmd)

    def test_empty_json_is_friendly_and_keeps_videos(self):
        with self.assertRaises(RuntimeError) as ctx:
            self._download([(1, [self.PARSE_JSON]), (0, ["ok"])])
        msg = str(ctx.exception)
        self.assertTrue(msg.startswith("Video đã tải; "))
        self.assertIn("TikTok tạm chặn", msg)
        self.assertNotIn("JSONDecodeError", msg)
        self.assertEqual(len(self.ydl_calls), 1)
        self.assertEqual(self.gdl_calls[1][-1], "https://www.tiktok.com/@linhpntt/stories")

    def test_bad_saved_cookie_retries_without_cookie(self):
        self.dl.get_manual_cookie = lambda platform: "sessionid=expired"
        self.dl.data_dir = self.tmp.name
        self._download([(1, [self.PARSE_JSON]), (0, ["ok"]), (0, ["ok"])])
        with_cookie, without_cookie, stories = self.gdl_calls
        self.assertIn("--cookies", with_cookie)
        self.assertNotIn("--cookies", without_cookie)
        self.assertEqual(without_cookie[-1], self.POSTS)
        self.assertIn("--cookies", stories)
        self.assertEqual(self.progress[-1][0], "100%")

    def _with_cookie(self):
        self.dl.get_manual_cookie = lambda platform: "sessionid=expired"
        self.dl.data_dir = self.tmp.name

    def test_cookie_run_with_ordinary_error_is_not_retried(self):
        # 1 anh loi mang -> exit 4, khong phai dau hieu cookie hong: khong chay lai ca danh sach
        self._with_cookie()
        with self.assertRaisesRegex(RuntimeError, "Failed to download 1_02"):
            self._download([(4, ["[download][error] Failed to download 1_02 x.jpg"]), (0, ["ok"])])
        self.assertEqual(len(self.gdl_calls), 2)
        self.assertEqual(self.gdl_calls[1][-1], "https://www.tiktok.com/@linhpntt/stories")

    def test_failed_no_cookie_retry_keeps_cookie_run_message(self):
        self._with_cookie()
        login = "[tiktok][error] HttpError: login required"
        with self.assertRaisesRegex(RuntimeError, "TikTok tạm chặn") as ctx:
            self._download([(1, [self.PARSE_JSON]), (1, [login]), (0, ["ok"])])
        self.assertNotIn("đăng nhập", str(ctx.exception))
        self.assertEqual(len(self.gdl_calls), 3)

    def test_other_unexpected_error_is_shown_as_is(self):
        disk = "[tiktok][error] An unexpected error occurred: OSError - [Errno 28] No space left on device"
        with self.assertRaisesRegex(RuntimeError, "No space left on device") as ctx:
            self._download([(1, [disk]), (0, ["ok"])])
        self.assertNotIn("TikTok tạm chặn", str(ctx.exception))

    # Dong log that tu owner (v1.0.3): tuong lua TikTok tra 403 ngau nhien cho trang ca nhan
    PROFILE_403 = "[tiktok][error] HttpError: '403 Forbidden' for 'https://www.tiktok.com/@linhpntt'"

    SEC_UID = "MS4wLjABAAAAGBM6no_We8HlJv9Glfhv3lgSs_OUYJDS42A1f5XWsc5Cm5QDyZF1kYgwT6fB1uiz"
    ID_URL = f"https://www.tiktok.com/@{SEC_UID}/posts"

    POST_403 = ("[tiktok][error] https://www.tiktok.com/@linhpntt/video/1: Failed to extract post "
                "(HttpError: '403 Forbidden' for 'https://www.tiktok.com/@linhpntt/video/1')")

    def _download_403(self, runs, id_url=ID_URL):
        self.dl._tiktok_id_url = mock.Mock(return_value=id_url) if isinstance(id_url, str) else mock.Mock(side_effect=id_url)
        try:
            self._download(runs)
        finally:
            self.sleeps = [c.args[0] for c in self.sleep.call_args_list]

    def test_gallerydl_runs_as_chrome_first(self):
        self._download([(0, ["ok"]), (0, ["ok"])])
        for cmd in self.gdl_calls:
            self.assertIn("browser=chrome", cmd)
        self.sleep.assert_not_called()

    def test_profile_403_uses_id_from_ytdlp_without_waiting(self):
        self._download_403([(4, [self.PROFILE_403]), (0, ["ok"]), (0, ["ok"])])
        self.assertEqual(self.sleeps, [0])
        self.assertEqual(self.gdl_calls[1][-1], self.ID_URL)
        self.assertEqual(self.gdl_calls[1][:-1], self.gdl_calls[0][:-1])
        self.assertTrue(any("1 browser=chrome: 403; 2 lấy ID tài khoản bằng yt-dlp, không mở trang cá nhân: CHẠY ĐƯỢC" in m
                            for _, m in self.progress))
        self.assertEqual(self.progress[-1][0], "100%")

    def test_post_403_is_not_success(self):
        # Review t-0008: buoc lay ID het 403 trang ca nhan nhung tung bai van 403 -> chua chay duoc
        self._download_403([(4, [self.PROFILE_403]), (4, [self.POST_403]), (0, ["ok"]), (0, ["ok"])])
        self.assertEqual(self.sleeps, [0, 5])
        default = self.gdl_calls[2]
        self.assertNotIn("browser=chrome", default)
        self.assertEqual(default[-1], self.POSTS)
        msg = next(m for _, m in self.progress if "CHẠY ĐƯỢC" in m)
        self.assertIn("2 lấy ID tài khoản bằng yt-dlp, không mở trang cá nhân: 403; 3 cấu hình mặc định của gallery-dl: CHẠY ĐƯỢC", msg)

    def test_profile_403_with_cookie_tries_without_cookie_last(self):
        self.dl.get_manual_cookie = lambda platform: "msToken=x; sessionid=y"
        self.dl.data_dir = self.tmp.name
        self._download_403([(4, [self.PROFILE_403])] * 3 + [(0, ["ok"]), (0, ["ok"])])
        self.assertEqual(self.sleeps, [0, 5, 8])
        for cmd in self.gdl_calls[:3]:
            self.assertIn("--cookies", cmd)
        no_cookie = self.gdl_calls[3]
        self.assertNotIn("--cookies", no_cookie)
        self.assertIn("browser=chrome", no_cookie)
        self.assertTrue(any("4 không gửi TikTok Cookie đã lưu: CHẠY ĐƯỢC" in m and "hãy cập nhật cookie" in m
                            for _, m in self.progress))

    def test_every_fallback_403_with_exit_0_is_not_success(self):
        # Log owner v1.0.4: trang ca nhan mo duoc nhung moi bai 403; gallery-dl ghi ][error] ma van thoat 0
        self.dl.get_manual_cookie = lambda platform: "msToken=x; sessionid=y"
        with self.assertRaises(RuntimeError) as ctx:
            self._download_403([(0, [self.POST_403])] * 10)
        msg = str(ctx.exception)
        self.assertIn("TikTok chặn (403) mọi cách thử; chưa tải được bài ảnh/story nào, thử lại sau.", msg)
        self.assertNotIn("Đã tải xong", " ".join(m for _, m in self.progress))
        # Moi phan 4 cach + 1 lan chay lai tung bai, khong chay lai ca chuoi khong cookie
        self.assertEqual(len(self.gdl_calls), 10)
        self.assertNotIn("--cookies", self.gdl_calls[4])
        self.assertIn("browser=chrome", self.gdl_calls[4])

    def test_profile_without_public_posts_is_not_an_error(self):
        # @nabisayhiii: trang mo duoc, videoCount=0; yt-dlp loi "Unable to extract secondary user ID"
        self.dl._tiktok_video_count = lambda username: 0
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        no_story = "[tiktok][info] No results for https://www.tiktok.com/@linhpntt/stories"
        self._download([(0, empty), (0, empty), (0, [no_story])],
                       ydl_errors=["[TikTok] nabisayhiii: Unable to extract secondary user ID"])
        status, msg = self.progress[-1]
        self.assertEqual(status, "100%")
        self.assertIn("Không có bài công khai nào", msg)
        self.assertNotIn("Video", msg)

    def test_empty_profile_with_unknown_count_is_unsure_not_done(self):
        # v1.0.5 Windows: so bai khong doc duoc (None), danh sach rong, yt-dlp khong tim duoc secUid.
        # Trang nhung bi chan cung cho ra dung cac dau hieu nay: khong nem loi nhung khong bao 100%/"Đã tải xong"
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        no_story = "[tiktok][info] No results for https://www.tiktok.com/@linhpntt/stories"
        self._download([(0, empty), (0, [no_story])],
                       ydl_errors=["[tiktok:user] nabisayhiii: Unable to extract secondary user ID. If you are able"])
        status, msg = self.progress[-1]
        self.assertNotEqual(status, "100%")
        self.assertIn("Có vẻ trang không có bài công khai", msg)
        self.assertIn("thử lại sau", msg)
        self.assertNotIn("Đã tải xong", msg)
        self.assertNotIn("Video", msg)

    def test_unknown_count_with_other_video_error_is_still_an_error(self):
        # Loi yt-dlp khac loi secUid: khong phai dau hieu trang rong
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        with self.assertRaises(RuntimeError) as ctx:
            self._download([(0, empty), (0, ["ok"])],
                           ydl_errors=["[tiktok:user] linhpntt: Unable to extract secondary user ID.",
                                       "[TikTok] 7300: HTTP Error 403: Forbidden"])
        self.assertIn("không trả danh sách bài", str(ctx.exception))

    def test_video_count_retries_once(self):
        found = mock.Mock()
        found._extract_rehydration_data_user.return_value = {"videoCount": 0}
        with mock.patch("gallery_dl.extractor.find", side_effect=[Exception("403"), found]):
            self.assertEqual(MasterDownloader._tiktok_video_count("nabisayhiii"), 0)
        self.sleep.assert_called_once()
        with mock.patch("gallery_dl.extractor.find", side_effect=Exception("403")):
            self.assertIsNone(MasterDownloader._tiktok_video_count("nabisayhiii"))

    def test_empty_list_with_posts_counted_is_still_blocked(self):
        # TikTok bao co bai ma danh sach rong: dang chan, du yt-dlp cung khong tim duoc secUid
        self.dl._tiktok_video_count = lambda username: 5
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        with self.assertRaises(RuntimeError) as ctx:
            self._download([(0, empty), (0, ["ok"])],
                           ydl_errors=["[tiktok:user] linhpntt: Unable to extract secondary user ID."])
        self.assertIn("không trả danh sách bài", str(ctx.exception))
        self.assertIn("Video: yt-dlp báo lỗi", str(ctx.exception))

    def test_story_rescued_by_retry_says_how_many_files(self):
        # @nabisayhiii tren Windows: moi cach deu 403 o trang story, chay lai trong tien trinh moi thi tai duoc
        post = "https://www.tiktok.com/@linhpntt/video/7716212743572884757"
        fail = f"[tiktok][error] {post}: Failed to extract post (HttpError: '403 Forbidden' for '{post}')"
        nr = "[tiktok][info] No results for https://www.tiktok.com/@linhpntt/stories"
        self._download([(0, ["ok"]), (0, [fail, nr]), (0, [fail, nr]), (0, ["ok"], ["STORY - 1.mp4"])])
        story = next(m for _, m in self.progress if "story" in m and m.startswith("Đã tải xong TikTok"))
        self.assertIn("1 file mới", story)
        self.assertIn("1 bài bị 403 lần đầu đã chạy lại không lỗi", story)
        self.assertEqual(self.progress[-1][0], "100%")

    def test_photo_post_without_formats_is_not_a_video_error(self):
        # yt-dlp that (@tiktok): bai anh bao "No video formats found!" truoc match_filter, retcode 1
        self._download([(0, ["ok"]), (0, ["ok"])],
                       ydl_errors=["[TikTok] 7301: No video formats found!; please report this issue"])
        status, msg = self.progress[-1]
        self.assertEqual(status, "100%")
        self.assertIn("Đã tải xong video, bài ảnh và story", msg)

    def test_failed_videos_are_not_reported_as_downloaded(self):
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        with self.assertRaises(RuntimeError) as ctx:
            self._download([(0, empty), (0, ["ok"])], ydl_errors=["[TikTok] 7300: HTTP Error 403: Forbidden"])
        msg = str(ctx.exception)
        self.assertNotIn("Video đã tải", msg)
        self.assertIn("Video: yt-dlp báo lỗi", msg)
        self.assertIn("không trả danh sách bài", msg)

    def test_stale_cookie_files_from_killed_runs_are_removed(self):
        stale, fresh = (os.path.join(self.tmp.name, f"cookies_{n}.txt") for n in ("old", "new"))
        for path in (stale, fresh):
            open(path, "w").close()
        os.utime(stale, (time.time() - 2 * 86400,) * 2)
        os.utime(fresh, (time.time() - 7200,) * 2)
        made = self.dl._create_temp_cookie_file("sessionid=y")
        self.addCleanup(self.dl._remove_temp_file, made)
        self.assertFalse(os.path.exists(stale))
        self.assertTrue(os.path.exists(fresh))

    def test_video_count_uses_gallerydl_internal_api(self):
        # auto-patch nang gallery-dl hang tuan; ham noi bo doi ten thi so bai lang le thanh None
        from gallery_dl import extractor
        ex = extractor.find("https://www.tiktok.com/@a/avatar")
        self.assertTrue(callable(getattr(ex, "_extract_rehydration_data_user", None)))

    def test_saved_cookie_file_is_private_per_run_and_removed(self):
        self.dl.get_manual_cookie = lambda platform: 'Cookie: sessionid="y"; _waftokenid=w; msToken=x'
        legacy = os.path.join(self.tmp.name, "temp_cookies.txt")
        open(legacy, "w").close()
        seen = []

        def fake_run(cmd, progress_callback=None):
            path = cmd[cmd.index("--cookies") + 1]
            with open(path) as f:
                seen.append((path, os.stat(path).st_mode & 0o777, f.read(), cmd))
            return 0, ["ok"]

        with mock.patch.object(self.dl, "_run_gallerydl", side_effect=fake_run):
            self.dl.download_tiktok_gallerydl("https://www.tiktok.com/@linhpntt/posts", "photos")
        (path, mode, text, cmd), = seen
        if os.name == "posix":
            self.assertEqual(mode, 0o600)
        self.assertIn("\tsessionid\ty\n", text)
        self.assertIn("\tmsToken\tx\n", text)
        self.assertNotIn("_waftokenid", text)
        self.assertIn("cookies-update=false", cmd)
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(legacy))

    def test_early_fallback_with_empty_list_still_retries_without_cookie(self):
        # Review #11: buoc 2 (con cookie) het 403 nhung danh sach rong -> van thu khong cookie
        self.dl.get_manual_cookie = lambda platform: "msToken=x; sessionid=y"
        empty = [self.PAGE1, f"[tiktok][warning] {self.POSTS}: could not extract any posts for this user",
                 self.NONE_LEFT, self.NO_RESULTS]
        self._download_403([(4, [self.PROFILE_403]), (0, empty), (0, ["ok"], ["1_01 x.jpg"]), (0, ["ok"])])
        self.assertNotIn("--cookies", self.gdl_calls[2])
        self.assertEqual(self.progress[-1][0], "100%")

    def test_mp3_mode_converts_files_whose_name_looks_like_a_token(self):
        # Review #11: che token chi o log, duong dan file cho MP3 giu nguyen
        self.dl.audio_only = True
        path = os.path.join(self.tmp.name, "1 - msToken=abc.mp4")
        open(path, "w").close()
        with mock.patch.object(self.dl, "_convert_videos_to_mp3", return_value=[]) as conv:
            self.dl._run_gallerydl([sys.executable, "-c", f"print({path!r})", "extension in (x)"])
        self.assertEqual(conv.call_args.args[0], [path])

    def test_gallerydl_log_hides_session_tokens(self):
        self.dl.audio_only = False
        line = "https://www.tiktok.com/api/x?msToken=abc&X-Bogus=def&a=1"
        code, lines = self.dl._run_gallerydl([sys.executable, "-c", f"print({line!r})"])
        self.assertEqual(lines, ["https://www.tiktok.com/api/x?msToken=***&X-Bogus=***&a=1"])

    def test_profile_403_gives_up_with_one_clear_message(self):
        # Bai anh va story deu bi 403: moi buoc thu het cac cach, loi chi hien 1 lan; tong cho <= 30s
        self.dl.get_manual_cookie = lambda platform: "msToken=x; sessionid=y"
        self.dl.data_dir = self.tmp.name
        with self.assertRaises(RuntimeError) as ctx:
            self._download_403([(4, [self.PROFILE_403])] * 8, id_url=RuntimeError("yt-dlp không trả secUid của tài khoản"))
        self.assertEqual(self.sleeps, [0, 5, 8] * 2)
        self.assertLessEqual(sum(self.sleeps), 30)
        self.assertEqual(len(self.gdl_calls), 6)
        msg = str(ctx.exception)
        self.assertIn("TikTok chặn (403) mọi cách thử; chưa tải được bài ảnh/story nào, thử lại sau.", msg)
        self.assertIn("đã thử: 1 browser=chrome: 403; 2 lấy ID tài khoản bằng yt-dlp, không mở trang cá nhân: lỗi (yt-dlp không trả secUid", msg)
        self.assertIn("3 cấu hình mặc định của gallery-dl: 403; 4 không gửi TikTok Cookie đã lưu: 403", msg)
        self.assertEqual(msg.count("TikTok chặn"), 1)
        self.assertNotIn("|", msg)

    def test_id_url_from_ytdlp(self):
        del self.dl._tiktok_id_url  # ham that, yt-dlp mock
        info = {"id": self.SEC_UID, "entries": [{"channel_id": self.SEC_UID, "uploader_id": "7307341852653552641"}]}
        with mock.patch("MasterDownloader.yt_dlp.YoutubeDL") as ydl:
            ydl.return_value.__enter__.return_value.extract_info.return_value = info
            self.assertEqual(self.dl._tiktok_id_url(self.POSTS), self.ID_URL)
            self.assertEqual(self.dl._tiktok_id_url("https://www.tiktok.com/@linhpntt/stories"),
                             "https://www.tiktok.com/@7307341852653552641/stories")
            ydl.return_value.__enter__.return_value.extract_info.return_value = {"id": "linhpntt", "entries": []}
            with self.assertRaises(RuntimeError):
                self.dl._tiktok_id_url(self.POSTS)

    def test_403_on_a_file_names_the_cause(self):
        err = "[download][error] HttpError: '403 Forbidden' for 'https://p16-sign-va.tiktokcdn.com/x.jpeg'"
        with self.assertRaisesRegex(RuntimeError, r"Chỉ tải được 1 file; TikTok chặn \(403\) phần còn lại"):
            self._download([(4, [err, "/out/linhpntt/1_01 x.jpg"], ["1_01 x.jpg"]), (4, [err])] + [(0, ["ok"])])
        self.assertEqual(len(self.gdl_calls), 3)


class UAHandler(http.server.SimpleHTTPRequestHandler):
    agents = []

    def do_GET(self):
        self.agents.append(self.headers.get("User-Agent", ""))
        super().do_GET()

    def log_message(self, *args):
        pass


class GalleryDlChromeTest(unittest.TestCase):
    """gallery-dl that voi browser=chrome (header + bo ma TLS Chrome) qua HTTP cuc bo.
    CI Windows la noi duy nhat kiem duoc tuy chon nay tren Windows."""

    def test_browser_chrome_runs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        src, out = os.path.join(tmp.name, "src"), os.path.join(tmp.name, "out")
        os.makedirs(src)
        with open(os.path.join(src, "a.jpg"), "wb") as f:
            f.write(b"\xff\xd8\xff\xe0 test")
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(UAHandler, directory=src))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        dl = make_downloader(tmp.name)
        cmd = [sys.executable, "-m", "gallery_dl", "--no-colors", "-o", "browser=chrome", "--directory", out,
               f"http://127.0.0.1:{server.server_address[1]}/a.jpg"]
        code, lines = dl._run_gallerydl(cmd)
        self.assertEqual(code, 0, lines)
        # Ten file co "127.0.0.1:port__" (Windows doi ":"), chi xet duoi
        files = os.listdir(out)
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].endswith("a.jpg"), files)
        # browser=chrome co hieu luc: User-Agent Chrome thay vi Firefox mac dinh
        self.assertIn("Chrome/", UAHandler.agents[-1])


if __name__ == "__main__":
    unittest.main()
