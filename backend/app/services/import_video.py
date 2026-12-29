"""收下一个视频，在后台抽帧。

同一个视频（看内容，改了名字也算）再上传一次，只补缺的帧，已有的帧和标注不动：接着抽没抽完的、换更小的间隔抽得更密，
都是再上传一次。挪到别的批次去的帧也算已有的：视频原来那一批删掉了再上传，也不会抽出两张同名的图。
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path, PurePath

from app.clients.image_codec import encode_jpeg
from app.clients.video_reader import SampleReader, VideoInfo, probe_video
from app.core.enums import BatchKind, JobKind
from app.core.errors import AppError
from app.core.settings import ImportSettings
from app.repositories.batches import BatchesRepository, BatchRecord, VideoSource
from app.repositories.images import ImagesRepository, frame_name, video_key
from app.repositories.projects import Project, utc_now
from app.services.uploads import Upload, receive_file
from app.workers.jobs import Job, JobManager


class ImportVideo:
    def __init__(
        self, batches: BatchesRepository, images: ImagesRepository, jobs: JobManager, settings: ImportSettings
    ) -> None:
        self._batches = batches
        self._images = images
        self._jobs = jobs
        self._settings = settings

    async def receive(
        self, project: Project, *, file_name: str, interval_seconds: float, declared_size: int | None,
        body: AsyncIterator[bytes],
    ) -> tuple[BatchRecord, Job]:
        suffix = PurePath(file_name).suffix.lower().lstrip(".")
        if suffix not in self._settings.video_extensions:
            raise AppError("UNSUPPORTED_FILE", f"不支持这种文件，可以用的视频格式：{'、'.join(self._settings.video_extensions)}")
        upload = await receive_file(
            project, body, suffix=suffix, limit=self._settings.max_video_bytes, declared_size=declared_size
        )
        return await asyncio.to_thread(self._accept, project, file_name, interval_seconds, upload)

    def _accept(self, project: Project, file_name: str, interval: float, upload: Upload) -> tuple[BatchRecord, Job]:
        try:
            return self._register(project, file_name, interval, upload)
        except BaseException:  # 交给任务以后才由任务删
            upload.discard()
            raise

    def _register(self, project: Project, file_name: str, interval: float, upload: Upload) -> tuple[BatchRecord, Job]:
        info = probe_video(upload.path)
        expected = self._expected_frames(info, interval)
        known = self._batches.find_video(project, upload.sha256)
        record = known or BatchRecord(
            key=video_key(PurePath(file_name).stem, upload.sha256),
            name=file_name, kind=BatchKind.VIDEO, created_at=utc_now(),
        )
        video = VideoSource(upload.sha256, info.width, info.height, info.fps, info.duration_seconds, interval)

        def register() -> None:
            """任务收下以后才写记录。删过的帧在这里现读：这时已经不会有人在删这一批的图片。"""
            deleted = ()
            if known is not None:
                current = self._batches.get(project, record.key).video
                deleted = current.deleted_frames if current else ()
            self._batches.save(project, replace(record, video=replace(video, deleted_frames=deleted)))

        job = Job(
            kind=JobKind.EXTRACT, project_id=project.id, title="抽帧", subject=record.name,
            work=lambda job: self._extract(project, record.key, upload.path, job),
            batches=frozenset({record.key}), clean_up=upload.discard, total=expected,
        )
        self._jobs.submit(job, register=register)
        return self._batches.get(project, record.key), job

    def _expected_frames(self, info: VideoInfo, interval: float) -> int:
        """大概会抽出多少帧，0 是不知道。太多就不收，免得抽到一半才发现。"""
        expected = math.ceil(info.duration_seconds / interval - 1e-6)
        limit = self._settings.max_frames_per_video
        if expected > limit:
            smallest = math.ceil(info.duration_seconds / limit * 100) / 100
            raise AppError(
                "TOO_MANY_FRAMES",
                f"这个视频长 {info.duration_seconds:.0f} 秒，每 {interval:g} 秒一帧要抽约 {expected} 帧，"
                f"超过上限 {limit} 帧；请把间隔调到 {smallest:g} 秒以上",
            )
        return expected

    def _extract(self, project: Project, key: str, source: Path, job: Job) -> str:
        with project.lock:
            record = self._batches.get(project, key)
            video = record.video
            assert video is not None
            frames = self._images.frames(project, video.sha256)
            elsewhere = {index for index, batch in frames.items() if batch != key}
            # 记进这一批：以后它们在别的批次里被删掉，再上传这个视频也不会从这里冒出来
            video = replace(video, deleted_frames=tuple(sorted(elsewhere | set(video.deleted_frames))))
            record = replace(record, video=video)
            self._batches.save(project, record)
        limit = self._settings.max_frames_per_video
        have = set(frames) | set(video.deleted_frames)
        reader = SampleReader(source, video.interval_seconds)
        seen = added = moved = 0
        for sample in reader.read(have, job.check):
            seen += 1
            if seen > limit:
                raise AppError("TOO_MANY_FRAMES", f"已经抽了 {limit} 帧，到了单个视频的上限，后面的没有抽；请调大间隔后重新上传")
            if sample.image is not None:
                data = encode_jpeg(sample.image, self._settings.jpeg_quality)
                self._images.add(project, key, frame_name(key, sample.index), ".jpg", data)
                added += 1
            elif sample.index in elsewhere:
                moved += 1
            job.done = seen
        if seen == 0:
            raise AppError("VIDEO_UNREADABLE", "一帧画面也没解出来：文件不完整，或者编码格式不支持")
        warning = self._short_read(video.duration_seconds, reader.position)
        with project.lock:
            self._batches.save(project, replace(record, video=replace(video, complete=True, warning=warning)))
        result = f"新增 {added} 帧" + (f"，另外 {moved} 帧已经在别的批次里，没有再抽" if moved else "")
        return result + (f"。{warning}" if warning else "")

    @staticmethod
    def _short_read(stated: float, decoded: float) -> str | None:
        """OpenCV 遇到坏掉的后半段和正常读完，表现是一样的，只能比一比时长。"""
        if stated - decoded <= max(2.0, stated * 0.05):
            return None
        return f"文件标着 {stated:.0f} 秒，只解到第 {decoded:.0f} 秒，后面的没有抽；文件可能不完整"
