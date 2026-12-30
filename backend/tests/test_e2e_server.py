"""浏览器测试用的后端，自己清数据文件夹：没人看着就整个删，所以主要看它不该删的时候不删。"""

import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.e2e_server import MARKER, data_folder


class DataFolderTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="标注 test ")
        self.addCleanup(directory.cleanup)
        self.files = Path(directory.name)
        with socket.create_server(("127.0.0.1", 0)) as free:  # 让系统挑一个没人用的
            self.port = free.getsockname()[1]
        self.folder = self.files / f"run-{self.port}"

    def leave_behind(self) -> None:
        """跑过一次，没来得及删就被强行结束了：趁它开着拷一份，等它退出再放回去。"""
        with data_folder(self.port, self.files) as (folder, _):
            for name in ("data/上次的项目/classes.txt", "shared/old-dataset/classes.txt"):
                (folder / name).parent.mkdir(parents=True)
                (folder / name).write_text("human\n", "utf-8")
            shutil.copytree(folder, self.files / "拷的")
        (self.files / "拷的").rename(folder)

    def refused(self) -> str:
        """起不来，返回它说的为什么。"""
        with self.assertRaises(SystemExit) as caught:
            with data_folder(self.port, self.files):
                pass
        self.assertIn(str(self.folder), str(caught.exception))
        return str(caught.exception)

    def content(self) -> dict[str, bytes]:
        return {path.relative_to(self.folder).as_posix(): path.read_bytes() for path in self.folder.rglob("*") if path.is_file()}

    def test_leftover_is_cleared(self):
        """上次留下的先清掉，给出来的是空的；正常退出时删干净，旁边的模型和视频不动。"""
        self.leave_behind()
        (self.files / "clip.mp4").write_bytes(b"video")
        self.assertEqual(len(self.content()), 3)  # 两个旧文件，加上记号
        with data_folder(self.port, self.files) as (folder, _):
            self.assertEqual(folder, self.folder)
            self.assertEqual(list(self.content()), [MARKER])
            (folder / "data").mkdir()
        self.assertEqual([path.name for path in self.files.iterdir()], ["clip.mp4"])

    def test_folder_without_the_marker_is_kept(self):
        """同名的文件夹里有东西，却没有记号：不是这里建的，一个文件都不删。"""
        (self.folder / "资料").mkdir(parents=True)
        (self.folder / "资料" / "要紧的.txt").write_text("不能删", "utf-8")
        before = self.content()
        self.assertIn(MARKER, self.refused())
        self.assertEqual(self.content(), before)

    def test_port_in_use(self):
        """同一个端口上已经有一个在跑：第二个不启动，第一个正在用的数据一个文件都不动。"""
        with data_folder(self.port, self.files) as (folder, _):
            (folder / "正在用的.txt").write_text("第一个的", "utf-8")
            before = self.content()
            self.assertIn(str(self.port), self.refused())
            self.assertEqual(self.content(), before)

    def test_leftover_that_cannot_be_deleted(self):
        """清不干净就不启动，不带着上次的项目往下跑；记号还在，下次接着清。"""
        self.leave_behind()
        with mock.patch("tests.e2e_server.shutil.rmtree", side_effect=PermissionError(13, "另一个程序正在使用此文件")):
            self.assertIn("另一个程序正在使用此文件", self.refused())
        self.assertIn(MARKER, self.content())
        with data_folder(self.port, self.files):
            self.assertEqual(list(self.content()), [MARKER])

    def test_port_is_kept_until_the_data_is_gone(self):
        """退出时删完数据才放开端口：不然这中间起的第二个，刚建好的数据会被第一个删掉。"""
        delete = shutil.rmtree

        def another_one_starts(path):
            self.refused()
            delete(path)

        with mock.patch("tests.e2e_server.shutil.rmtree", side_effect=another_one_starts) as rmtree:
            with data_folder(self.port, self.files) as (folder, listener):
                (folder / "data").mkdir()
                listener.close()  # uvicorn 停下来时会关掉给它的
        rmtree.assert_called_once()
        self.assertFalse(self.folder.exists())
