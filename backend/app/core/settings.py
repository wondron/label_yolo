"""进程级设置，启动时从 config/config.yaml 读一次。写错的值当场报错并指出是哪一项，不带着坏配置启动。"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.core.constants import (
    BACKEND_DIR,
    CONFIDENCE_MAX,
    CONFIDENCE_MIN,
    CONFIG_FILE,
    FRONTEND_DIST,
    INTERVAL_MAX_SECONDS,
    INTERVAL_MIN_SECONDS,
    OUTPUT_DIR,
)


@dataclass(frozen=True, slots=True)
class ServerSettings:
    host: str = "127.0.0.1"
    port: int = 8350
    # 能用哪些主机名打开；写 "*" 就是不检查
    allowed_hosts: tuple[str, ...] = ("localhost", "127.0.0.1")
    frontend_dist: Path = FRONTEND_DIST


@dataclass(frozen=True, slots=True)
class StorageSettings:
    data_dir: Path = BACKEND_DIR / "data"
    # 有哪些项目、各在哪个文件夹
    registry_file: Path = OUTPUT_DIR / "projects.json"


@dataclass(frozen=True, slots=True)
class ImportSettings:
    max_image_bytes: int = 50 * 2**20
    video_extensions: tuple[str, ...] = ("mp4", "mov", "m4v", "avi", "mkv", "webm")
    max_video_bytes: int = 10 * 2**30
    default_interval_seconds: float = 1.0
    max_frames_per_video: int = 5000
    jpeg_quality: int = 95


@dataclass(frozen=True, slots=True)
class ModelSettings:
    max_model_bytes: int = 2**30
    confidence: float = 0.25
    use_gpu: bool = True
    device_id: int = 0


@dataclass(frozen=True, slots=True)
class LoggingSettings:
    log_dir: Path = OUTPUT_DIR / "logs"
    save_to_file: bool = True


@dataclass(frozen=True, slots=True)
class Settings:
    server: ServerSettings = field(default_factory=ServerSettings)
    storage: StorageSettings = field(default_factory=StorageSettings)
    imports: ImportSettings = field(default_factory=ImportSettings)
    model: ModelSettings = field(default_factory=ModelSettings)
    logging: LoggingSettings = field(default_factory=LoggingSettings)


class _Section:
    """config.yaml 里的一节。每个取值方法都带检查，报错时说出是哪一项。"""

    def __init__(self, config: Mapping[str, Any], name: str, known: set[str]) -> None:
        values = config.get(name) or {}
        if not isinstance(values, Mapping):
            raise ValueError(f"配置 {name} 应该是一组「名字: 值」")
        unknown = set(values) - known
        if unknown:
            raise ValueError(f"配置 {name} 里有不认识的项：{'、'.join(sorted(map(str, unknown)))}")
        self._name = name
        self._values = values

    def number(self, key: str, default: float, low: float, high: float) -> float:
        value = self._values.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"配置 {self._name}.{key} 应该是数字，现在是 {value!r}")
        if not low <= value <= high:
            raise ValueError(f"配置 {self._name}.{key} 应该在 {low:g} 到 {high:g} 之间，现在是 {value!r}")
        return float(value)

    def integer(self, key: str, default: int, low: int, high: int) -> int:
        value = self.number(key, default, low, high)
        if not value.is_integer():
            raise ValueError(f"配置 {self._name}.{key} 应该是整数，现在是 {value!r}")
        return int(value)

    def boolean(self, key: str, default: bool) -> bool:
        value = self._values.get(key, default)
        if not isinstance(value, bool):
            raise ValueError(f"配置 {self._name}.{key} 应该是 true 或 false，现在是 {value!r}")
        return value

    def text(self, key: str, default: str) -> str:
        value = str(self._values.get(key, default) or "").strip()
        if not value:
            raise ValueError(f"配置 {self._name}.{key} 不能为空")
        return value

    def path(self, key: str, default: Path) -> Path:
        """相对路径从 backend/ 算起。"""
        return (BACKEND_DIR / Path(self.text(key, str(default))).expanduser()).resolve()

    def texts(self, key: str, default: tuple[str, ...]) -> tuple[str, ...]:
        value = self._values.get(key, list(default))
        if not isinstance(value, list) or not value or not all(str(item).strip() for item in value):
            raise ValueError(f"配置 {self._name}.{key} 应该是一个不为空的列表，现在是 {value!r}")
        return tuple(dict.fromkeys(str(item).strip().lower() for item in value))


def load_settings(path: Path = CONFIG_FILE) -> Settings:
    config = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(config, Mapping):
        raise ValueError(f"{path} 的内容应该是一组配置")
    server = _Section(config, "SERVER_CONFIG", {"host", "port", "allowed_hosts"})
    storage = _Section(config, "STORAGE_CONFIG", {"data_dir"})
    imports = _Section(config, "IMPORT_CONFIG", {
        "max_image_mb", "video_extensions", "max_video_gb", "default_interval_seconds", "max_frames_per_video",
        "jpeg_quality",
    })
    model = _Section(config, "MODEL_CONFIG", {"max_model_mb", "confidence", "use_gpu", "device_id"})
    base = Settings()
    return Settings(
        server=ServerSettings(
            host=server.text("host", base.server.host),
            port=server.integer("port", base.server.port, 1, 65535),
            allowed_hosts=server.texts("allowed_hosts", base.server.allowed_hosts),
        ),
        storage=StorageSettings(data_dir=storage.path("data_dir", base.storage.data_dir)),
        imports=ImportSettings(
            max_image_bytes=int(imports.number("max_image_mb", 50, 0.1, 2000) * 2**20),
            video_extensions=tuple(
                item.lstrip(".") for item in imports.texts("video_extensions", base.imports.video_extensions)
            ),
            max_video_bytes=int(imports.number("max_video_gb", 10, 0.001, 10_000) * 2**30),
            default_interval_seconds=imports.number(
                "default_interval_seconds", 1.0, INTERVAL_MIN_SECONDS, INTERVAL_MAX_SECONDS
            ),
            max_frames_per_video=imports.integer("max_frames_per_video", 5000, 1, 200_000),
            jpeg_quality=imports.integer("jpeg_quality", 95, 50, 100),
        ),
        model=ModelSettings(
            max_model_bytes=int(model.number("max_model_mb", 1024, 0.1, 100_000) * 2**20),
            confidence=model.number("confidence", 0.25, CONFIDENCE_MIN, CONFIDENCE_MAX),
            use_gpu=model.boolean("use_gpu", True),
            device_id=model.integer("device_id", 0, 0, 63),
        ),
    )
