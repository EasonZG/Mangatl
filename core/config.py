from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

APP_NAME = "Mangatl"
SCHEMA_VERSION = 1
PROMPT_VERSION = 3

IS_FROZEN = bool(getattr(sys, "frozen", False))


def _app_root() -> Path:
    if IS_FROZEN:
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


APP_ROOT = _app_root()


def user_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    path = (Path(base) if base else Path.home()) / APP_NAME
    if not IS_FROZEN:
        return path
    try:
        path.mkdir(parents=True, exist_ok=True)
        return path
    except OSError:
        fallback = Path.home() / f".{APP_NAME.lower()}"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


MODELS_DIR = (user_data_dir() / "models") if IS_FROZEN else (APP_ROOT / "models")
MODELS_DIR.mkdir(parents=True, exist_ok=True)

SETTINGS_FILE = (
    (user_data_dir() / "settings.ini")
    if IS_FROZEN
    else (APP_ROOT / "settings.ini")
)

VENDOR_DIR = APP_ROOT / "vendor" / "comic-text-detector-master"
DETECTOR_WEIGHTS = MODELS_DIR / "comictextdetector.pt"
OCR_MODEL_DIR = MODELS_DIR / "manga-ocr-base"
OCR_REPO = "kha-white/manga-ocr-base"
HF_ENDPOINT = os.environ.get("MANGATL_HF_ENDPOINT", "https://hf-mirror.com")
HF_HOME = MODELS_DIR / "hf-cache"
HF_HOME.mkdir(parents=True, exist_ok=True)

os.environ.setdefault("HF_ENDPOINT", HF_ENDPOINT)
os.environ.setdefault("HF_HOME", str(HF_HOME))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))

DEEPSEEK_BASE_URL = os.environ.get("MANGATL_DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEEPSEEK_MODEL = os.environ.get("MANGATL_DEEPSEEK_MODEL", "deepseek-chat")
DEEPSEEK_TIMEOUT = float(os.environ.get("MANGATL_DEEPSEEK_TIMEOUT", "90"))

# 标准文本翻译的思考深度。官方字段为 reasoning_effort，off 映射到 none。
TEXT_THINKING_LEVEL = os.environ.get("MANGATL_TEXT_THINKING", "off")

# 视觉精翻（deepseek-flash 多模态）。
DEEPSEEK_VISION_MODEL = os.environ.get(
    "MANGATL_DEEPSEEK_VISION_MODEL", "deepseek-flash"
)
VISION_PROMPT_VERSION = 1
VISION_THINKING_LEVEL = os.environ.get("MANGATL_VISION_THINKING", "off")
VISION_TIMEOUT = float(os.environ.get("MANGATL_VISION_TIMEOUT", "120"))
VISION_IMAGE_LONG_SIDE = 1536
VISION_JPEG_QUALITY = 85
VISION_MAX_TOKENS = 16384

# 视觉精翻的新增块策略：
#   off         完全不新增，只修正已有框
#   conservative 只补充清晰对话气泡和很大标牌（默认）
#   balanced    放宽到较小对话和中等标牌，仍拒绝拟声词和未知类型
# VISION_ALLOW_NEW_BLOCKS=False 是优先级更高的总开关。
VISION_ALLOW_NEW_BLOCKS = True
VISION_NEW_BLOCK_MODE = "conservative"
VISION_NEW_DEDUPE_TEXT = True

# 面积占比按整页像素计算，side 指 bbox 短边像素。
VISION_NEW_DIALOGUE_MIN_AREA_RATIO = 0.0008
VISION_NEW_DIALOGUE_MIN_SIDE_PX = 12.0
VISION_NEW_DIALOGUE_MIN_CONFIDENCE = 0.60
VISION_NEW_SIGN_MIN_AREA_RATIO = 0.01
VISION_NEW_SIGN_MIN_SIDE_PX = 48.0
VISION_NEW_SIGN_MIN_CONFIDENCE = 0.70

# balanced 模式阈值。
VISION_BALANCED_DIALOGUE_MIN_AREA_RATIO = 0.0005
VISION_BALANCED_DIALOGUE_MIN_SIDE_PX = 10.0
VISION_BALANCED_DIALOGUE_MIN_CONFIDENCE = 0.50
VISION_BALANCED_SIGN_MIN_AREA_RATIO = 0.005
VISION_BALANCED_SIGN_MIN_SIDE_PX = 36.0
VISION_BALANCED_SIGN_MIN_CONFIDENCE = 0.60

# 已有框的文本变化低于该置信度时保留原 OCR，不强行改写。
VISION_EXISTING_MIN_CONFIDENCE = 0.40

# 精翻后清理已有重复框：IoU 高且文字相同/高度相似，或其中一个是空框。
VISION_DEDUPE_EXISTING_BLOCKS = True
VISION_DEDUPE_MIN_IOU = 0.70
VISION_DEDUPE_TEXT_SIMILARITY = 0.90
VISION_DEDUPE_ALLOW_EMPTY_TEXT = True

THINKING_LEVELS = ["off", "low", "high", "max"]
THINKING_LABELS = {
    "off": "off（关闭）",
    "low": "low（低）",
    "high": "high（高）",
    "max": "max（最高）",
}

# reasoning_effort 可取值：none/minimal/low/medium/high/xhigh/ultra/max。
# 程序内统一用 off/low/high/max 表达，发送前映射。
_EFFORT_ALIASES = {
    "off": "none",
    "none": "none",
    "minimal": "minimal",
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "xhigh",
    "ultra": "ultra",
    "max": "max",
}


def reasoning_effort(level: str) -> str:
    return _EFFORT_ALIASES.get(str(level).strip().lower(), "none")


SIDECAR_DIR = ".mangatl"


@functools.lru_cache(maxsize=1)
def best_device() -> str:
    forced = os.environ.get("MANGATL_DEVICE", "").strip().lower()
    if forced in {"cpu", "cuda"}:
        return forced
    try:
        import torch

        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


def key_file_candidates() -> list[Path]:
    paths: list[Path] = []
    env_file = os.environ.get("MANGATL_KEY_FILE")
    if env_file:
        paths.append(Path(env_file))
    paths.extend(
        [
            APP_ROOT / "key.txt",
            APP_ROOT.parent / "key.txt",
            Path.cwd() / "key.txt",
            user_data_dir() / "key.txt",
        ]
    )
    return paths


def load_api_key(explicit: str | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()
    for env in ("DEEPSEEK_API_KEY", "MANGATL_DEEPSEEK_API_KEY"):
        value = os.environ.get(env)
        if value and value.strip():
            return value.strip()

    try:
        import keyring

        value = keyring.get_password(APP_NAME, "deepseek")
        if value and value.strip():
            return value.strip()
    except Exception:
        pass

    seen: set[Path] = set()
    for path in key_file_candidates():
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            continue
        seen.add(resolved)
        try:
            if path.is_file():
                value = path.read_text(encoding="utf-8-sig").strip()
                if value:
                    return value
        except OSError:
            continue
    raise RuntimeError(
        "未找到 DeepSeek API key。请设置环境变量 DEEPSEEK_API_KEY，"
        "或在程序目录、漫画目录放置 key.txt，或在设置中填写。"
    )
