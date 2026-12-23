"""Exercise real upstream exporters using local images only."""

import importlib.util
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

from jmcomic import JmAlbumDetail, JmOption, read_metadata_file
from PIL import Image

from jmcomic_ai.core import JmcomicService


class TestRealPostProcessExports(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.album = JmAlbumDetail(
            "1", "0", "Example", [("11", "1", "One"), ("12", "2", "Two")], 1, "", "", "0", "0", "0", [], [], [], []
        )
        self.service = object.__new__(JmcomicService)
        self.service.logger = logging.getLogger("test.exports")
        self.service.client = Mock()
        self.service.client.get_album_detail.return_value = self.album
        self.service.option = JmOption.construct(
            {"log": False, "dir_rule": {"base_dir": str(self.root / "images"), "rule": "Bd/Aid/Pid"}}
        )
        for photo in self.album:
            directory = Path(self.service.option.decide_image_save_dir(photo))
            directory.mkdir(parents=True, exist_ok=True)
            for name, color in [("1.png", "red"), ("2.png", "green"), ("10.png", "blue")]:
                Image.new("RGB", (4, 4), color).save(directory / name)
            (directory / "3.png").mkdir()
            (directory / ".hidden.png").write_bytes(b"ignored")
        self.output = self.root / "exports"
        self.output.mkdir()

    def run_export(self, kind, **params):
        directory_key = {"zip": "zip_dir", "long_img": "img_dir", "img2pdf": "pdf_dir"}[kind]
        result = self.service.post_process("1", kind, {directory_key: str(self.output), **params})
        self.assertEqual("success", result["status"], result)
        self.assertTrue(all(Path(p).is_file() for p in result["output_paths"]))
        return result

    def test_zip_album_and_chapter_defaults_and_cleanup(self):
        result = self.run_export("zip")
        self.assertEqual("[JM1]Example.zip", Path(result["output_path"]).name)
        with ZipFile(result["output_path"]) as archive:
            self.assertEqual(
                ["11/1.png", "11/2.png", "11/10.png", "12/1.png", "12/2.png", "12/10.png"], archive.namelist()
            )
            self.assertIsNone(archive.testzip())
        result = self.run_export("zip", level="photo", delete_original_file=True)
        self.assertEqual({"[JM11]One.zip", "[JM12]Two.zip"}, {Path(p).name for p in result["output_paths"]})
        self.assertEqual([], list((self.root / "images").rglob("1.png")))
        self.assertEqual(2, len(list((self.root / "images").rglob(".hidden.png"))))

    def test_long_image_page_order_and_custom_filename(self):
        result = self.run_export("long_img", filename_rule="custom-{Aid}")
        self.assertEqual("custom-1.png", Path(result["output_path"]).name)
        with Image.open(result["output_path"]) as image:
            self.assertEqual((4, 24), image.size)
            self.assertEqual(
                [(255, 0, 0), (0, 128, 0), (0, 0, 255)] * 2, [image.getpixel((0, y)) for y in range(0, 24, 4)]
            )

    def test_full_path_rule_takes_precedence(self):
        result = self.run_export(
            "zip", filename_rule="unused", dir_rule={"base_dir": str(self.output), "rule": "Bd/chosen.zip"}
        )
        self.assertEqual("chosen.zip", Path(result["output_path"]).name)

    @unittest.skipUnless(
        importlib.util.find_spec("img2pdf") and importlib.util.find_spec("pikepdf"),
        "PDF integration requires img2pdf and pikepdf",
    )
    def test_pdf_pages_and_fixed_encryption(self):
        import pikepdf

        result = self.run_export("img2pdf", encrypt={"password": "test-only-password"})
        self.assertEqual("[JM1]Example.pdf", Path(result["output_path"]).name)
        with pikepdf.open(result["output_path"], password="test-only-password") as pdf:
            self.assertEqual(6, len(pdf.pages))
            self.assertTrue(pdf.is_encrypted)

    @unittest.skipUnless(
        importlib.util.find_spec("img2pdf") and importlib.util.find_spec("pikepdf"),
        "PDF integration requires img2pdf and pikepdf",
    )
    def test_pdf_random_encryption(self):
        from unittest.mock import patch

        import pikepdf
        from jmcomic import Img2pdfPlugin

        with patch.object(Img2pdfPlugin, "generate_random_str", return_value="test-only-random"):
            result = self.run_export("img2pdf", encrypt={"type": "random"})
        with pikepdf.open(result["output_path"], password="test-only-random") as pdf:
            self.assertEqual(6, len(pdf.pages))
            self.assertTrue(pdf.is_encrypted)

    def test_chapter_long_images(self):
        result = self.run_export("long_img", level="photo")
        self.assertEqual({"[JM11]One.png", "[JM12]Two.png"}, {Path(p).name for p in result["output_paths"]})
        for path in result["output_paths"]:
            with Image.open(path) as image:
                self.assertEqual((4, 12), image.size)

    def test_invalid_level_returns_error(self):
        result = self.service.post_process("1", "zip", {"level": "invalid"})
        self.assertEqual("error", result["status"])
        self.assertIn("level must be", result["message"])
        self.service.client.get_album_detail.assert_not_called()

    def test_non_whitelisted_plugin_is_rejected_before_network_call(self):
        for bad_type in ("download_progress", "login", "jm_server", "unknown_plugin"):
            with self.subTest(process_type=bad_type):
                result = self.service.post_process("1", bad_type)
                self.assertEqual("error", result["status"])
                self.assertIn("Unsupported process_type", result["message"])
        self.service.client.get_album_detail.assert_not_called()

    def test_cover_jpg_is_excluded_from_exports_and_page_count(self):
        for photo in self.album:
            directory = Path(self.service.option.decide_image_save_dir(photo))
            Image.new("RGB", (4, 4), "yellow").save(directory / "cover.jpg")

        result = self.run_export("zip")
        with ZipFile(result["output_path"]) as archive:
            self.assertEqual(
                ["11/1.png", "11/2.png", "11/10.png", "12/1.png", "12/2.png", "12/10.png"],
                archive.namelist(),
            )

        long_result = self.run_export("long_img", level="photo")
        for path in long_result["output_paths"]:
            with Image.open(path) as image:
                self.assertEqual((4, 12), image.size)

    def test_metadata_post_process_backfills_page_arr_isolates_existing_and_rejects_bad_params(self):
        # Pre-existing ComicInfo.xml must NOT leak into output_paths when only generating jms.
        first_dir = Path(self.service.option.decide_image_save_dir(self.album[0]))
        Image.new("RGB", (4, 4), "yellow").save(first_dir / "cover.jpg")
        preexisting = first_dir / "ComicInfo.xml"
        preexisting.write_text("<ComicInfo><Title>Old</Title></ComicInfo>", encoding="utf-8")

        result = self.service.post_process("1", "metadata", {"targets": ["jms"]})
        self.assertEqual("success", result["status"], result)
        self.assertEqual(2, len(result["output_paths"]))
        self.assertTrue(all(Path(p).name == "meta_jm.yml" for p in result["output_paths"]))
        self.assertNotIn(str(preexisting.resolve()), result["output_paths"])

        parsed = read_metadata_file(result["output_paths"][0])
        self.assertEqual("1", parsed["album_id"])
        self.assertEqual(3, parsed["photo"]["page_count"])

        # Multi-target export including built-in zero-dependency Calibre OPF.
        multi = self.service.post_process("1", "metadata", {"targets": ["jms", "comicinfo", "calibre"]})
        self.assertEqual("success", multi["status"], multi)
        self.assertEqual({"meta_jm.yml", "ComicInfo.xml", "metadata.opf"}, {Path(p).name for p in multi["output_paths"]})

        # Unsupported params must be explicitly rejected rather than silently swallowed by **kwargs.
        for bad_params in (
            {"delete_original_file": True},
            {"dir_rule": {"rule": "Bd/out", "base_dir": str(self.output)}},
            {"filename_rule": "custom"},
            {"encrypt": {"password": "pw"}},
            {"zip_dir": str(self.output)},
        ):
            with self.subTest(bad_params=bad_params):
                bad = self.service.post_process("1", "metadata", bad_params)
                self.assertEqual("error", bad["status"])
                self.assertIn("Unsupported parameters for metadata post-process", bad["message"])

    def test_zip_post_process_packs_and_cleans_existing_metadata_files(self):
        meta_result = self.service.post_process("1", "metadata", {"targets": ["jms", "comicinfo"]})
        self.assertEqual("success", meta_result["status"], meta_result)

        zip_result = self.run_export("zip", delete_original_file=True)
        with ZipFile(zip_result["output_path"]) as archive:
            names = set(archive.namelist())
            self.assertIn("11/meta_jm.yml", names)
            self.assertIn("11/ComicInfo.xml", names)
            self.assertIn("12/meta_jm.yml", names)
            self.assertIn("12/ComicInfo.xml", names)
        self.assertEqual([], list((self.root / "images").rglob("meta_jm.yml")))
        self.assertEqual([], list((self.root / "images").rglob("ComicInfo.xml")))

    @unittest.skipUnless(
        importlib.util.find_spec("img2pdf") and importlib.util.find_spec("pikepdf"),
        "PDF metadata integration requires img2pdf and pikepdf",
    )
    def test_pdf_write_metadata_default_and_opt_out(self):
        import pikepdf

        res_with = self.run_export("img2pdf", filename_rule="with-meta")
        with pikepdf.open(res_with["output_path"]) as pdf:
            self.assertEqual("Example", str(pdf.docinfo.get("/Title", "")))

        res_without = self.run_export("img2pdf", filename_rule="without-meta", write_metadata=False)
        with pikepdf.open(res_without["output_path"]) as pdf:
            self.assertEqual("", str(pdf.docinfo.get("/Title", "")))
