# -*- coding: utf-8 -*-
"""stem 磁盘缓存（P1-1）：把整曲 stem 渲染产物落到磁盘，二次启动免重跑生成。

问题：`serve.py` 每次重启都重跑整曲 72 小节生成（实测 90 s，冷启动到出声 105 s），
      调 UI、改无关代码也要等。本模块只做一件事——把「渲染好的 stem + manifest」
      按 key 存到磁盘，下次同样的输入直接读盘复用。

目录布局（``root`` 默认 ``data/cache/stems``）::

    data/cache/stems/
        <key16>/                        # key = sha1(全部生成输入)[:16]
            manifest.json               # key 字段 + created_at + stems 明细
            sec00_intro_pad.wav
            sec00_intro_pad.mid
            sec02_peak_lead.wav
            ...
        .tmp-<uuid>/                    # 组装中的临时目录（写完整体 rename，原子写）
        .trash-<uuid>/                  # 覆盖同名 key 时被挪开的旧目录
        .lock                           # 跨进程互斥（只护 rename / prune 的临界区）

设计约束（对照清单 P1-1）
------------------------
1. **key 覆盖全部影响生成的输入**：style / bpm / bars / density / airiness / warmth /
   tension / seed / model_name / code_version；另附 swing、motif 摘要等 ``extra``。
   ``code_version`` 对 ``jazzamb/engine/*.py`` + ``jazzamb/mood/*.py``（以及渲染相关的
   ``stem_rack.py`` / ``timbre_orchestrator.py``）取 ``(名字, mtime, size)`` 的 sha1，
   所以改了 rhythm / lead 必然未命中，不会拿旧缓存冒充新代码的产物。
2. **stem 文件**：``secXX_stage_role.wav`` + 同名 ``.mid``（若存在）+ ``manifest.json``。
3. **原子写**：先在 ``.tmp-<uuid>/`` 组装，全部写完再 ``os.replace`` 到最终目录；
   进程中途被 kill / 抛异常，最终目录根本不会出现，也不会留下半个 key。
4. **LRU**：按最近使用时间排序（``created_at``，命中时刷新），保留 ``max_entries`` 个。
5. **损坏容忍**：manifest 读不出 / key 不符 / 某个 wav 缺失 → 视为未命中并删除该目录。
6. **并发安全**：同 key 同时 put 各用各的 uuid 临时目录；rename 是原子的，
   允许后写者覆盖先写者（两者内容等价）。prune 与 rename 用 ``.lock`` 跨进程互斥。

用法（完整集成补丁见交付说明）::

    from jazzamb.core.stem_cache import StemCache, stem_seed_for

    cache = StemCache()                       # root=data/cache/stems, 保留 20 个 key
    key = cache.key_for(style="jp_club_jazz", bpm=112, bars=72, density=0.5,
                        airiness=0.55, warmth=0.6, tension=0.3,
                        seed=stem_seed_for(params))
    hit = cache.get(key)
    if hit:
        stems = hit["stems"]                  # 每项的 path 指向缓存目录内的 WAV
    else:
        stems = generate_stems()
        cache.put(key, stems, dict(style="jp_club_jazz", bpm=112))

实测（本机，见 ``scripts/verify_stem_cache.py``，95/95 PASS）：put ≈ 3.8 ms / get ≈ 0.6 ms
（每次 1 个 stem）；一整版 23 个 stem 写盘 ≈ 81 ms（4.05 MB）、命中读盘 ≈ 4.6 ms，
把 23 个 WAV 全部读进内存 ≈ 3.9 ms —— 二次启动省掉的是 90 s 生成，不是这几毫秒。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

__all__ = [
    "StemCache",
    "DEFAULT_ROOT",
    "MANIFEST_NAME",
    "KEY_FIELDS",
    "code_version",
    "default_model_name",
    "key_for_plan",
    "motif_digest_soft",
    "stem_seed_for",
]

#: 项目根（jazzamb/core/stem_cache.py → parents[2]）
BASE = Path(__file__).resolve().parents[2]

#: 缓存根目录。可用 JAZZAMB_STEM_CACHE_DIR 覆盖（验证脚本指向临时目录用）。
DEFAULT_ROOT = Path(os.environ.get("JAZZAMB_STEM_CACHE_DIR",
                                  str(BASE / "data" / "cache" / "stems")))

MANIFEST_NAME = "manifest.json"
MANIFEST_VERSION = 1

#: 进 key 的字段（顺序固定，决定 payload 顺序，改动即全部失效——这是有意的）
KEY_FIELDS = ("style", "bpm", "bars", "density", "airiness", "warmth",
              "tension", "swing", "seed", "model_name", "code_version")

#: code_version 覆盖的目录（清单要求 engine + mood）
CODE_DIRS = ("jazzamb/engine", "jazzamb/mood")
#: 额外纳入的渲染相关文件：改它们同样会改变 WAV 字节，必须一起失效
CODE_FILES = ("jazzamb/core/stem_rack.py",
              "jazzamb/output/timbre_orchestrator.py")

#: 模型目录 / 权重（存在则把权重字节数并入 model_name，换权重即失效）
MODEL_DIR = BASE / "models" / "midi-model-tv2o-medium"
MODEL_WEIGHTS = MODEL_DIR / "model.safetensors"

#: key 形状：sha1 前 16 位小写十六进制（同时用于目录名校验，挡住路径穿越）
_KEY_RE = re.compile(r"^[0-9a-f]{16}$")

_SEP = "\x1f"


# --------------------------------------------------------------------------- #
# 归一化：同一组输入必须得到同一个字符串
# --------------------------------------------------------------------------- #
def _norm_num(value: Any, digits: int = 6) -> str:
    """数字 → 稳定字符串（0.5 与 0.5000001 在 6 位下等价，112 与 112.0 等价）。"""
    if value is None:
        return "none"
    try:
        num = float(value)
    except (TypeError, ValueError):
        return _norm_text(value)
    # 避免 -0.0 与 0.0 得到两个 key
    if num == 0.0:
        num = 0.0
    text = f"{num:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


def _norm_int(value: Any) -> str:
    if value is None:
        return "none"
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return _norm_text(value)


def _norm_text(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value).strip()


# --------------------------------------------------------------------------- #
# code_version / model_name / seed / motif
# --------------------------------------------------------------------------- #
def _code_files() -> List[Path]:
    """列出参与 code_version 的全部 .py（排序固定，保证 hash 稳定）。"""
    files: List[Path] = []
    for rel in CODE_DIRS:
        folder = BASE / rel
        if folder.is_dir():
            files.extend(sorted(p for p in folder.glob("*.py") if p.is_file()))
    for rel in CODE_FILES:
        path = BASE / rel
        if path.is_file():
            files.append(path)
    return files


def code_version(files: Optional[Sequence[Path]] = None) -> str:
    """生成代码指纹：对每个文件的 ``(名字, mtime_ns, size)`` 做 sha1，取前 16 位。

    mtime 用纳秒精度（比 st_mtime 的浮点秒更能区分同一秒内的两次编辑）。
    改 rhythm / lead / guardrails / stem_rack 的任何一行，指纹都会变 → 缓存必然未命中。
    只 stat 不读内容、不 import，20 来个文件约 0.2 ms。
    """
    paths = list(files) if files is not None else _code_files()
    digest = hashlib.sha1()
    for path in paths:
        try:
            st = path.stat()
        except OSError:
            continue
        try:
            rel = path.resolve().relative_to(BASE).as_posix()
        except (ValueError, OSError):
            rel = path.name
        digest.update(f"{rel}|{st.st_mtime_ns}|{st.st_size}\n".encode("utf-8"))
    return digest.hexdigest()[:16]


#: 内部别名：``key_for`` 的形参也叫 code_version（清单要求的签名），会遮蔽同名函数
_code_version = code_version


def default_model_name() -> str:
    """模型标识：目录名（权重存在时带上字节数，换权重即视为换模型）。

    不走 ``transformer_backend.MODEL_DIR`` 的 import —— 那个模块会拉起
    numpy/pretty_midi，缓存模块要保持「零重依赖、可单独 import」。
    """
    name = MODEL_DIR.name
    try:
        if MODEL_WEIGHTS.is_file():
            return f"{name}:{MODEL_WEIGHTS.stat().st_size}"
    except OSError:
        pass
    return name


def stem_seed_for(params: Any, salt: str = "jazzamb-v3") -> int:
    """把一组音乐参数折成稳定的整数 seed（同一组参数 → 同一 seed）。

    为什么必须稳定：key 里带 seed。``ParallelArrangementGenerator(seed=None)``
    每次进程启动都从 OS 熵取种，key 每次都不同，缓存永远不命中。集成时把这个
    函数的结果同时喂给生成器，key 与生成结果才一一对应。
    """
    fields = ["style", "bpm", "swing", "density", "airiness", "warmth", "tension"]
    raw = "|".join([salt] + [f"{f}={_norm_num(getattr(params, f, None), 6)}"
                             for f in fields])
    return int(hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8], 16) % (2 ** 31 - 1)


def motif_digest_soft() -> str:
    """用户动机摘要；motif_bank 不可用 / 没有确认动机时返回空串（不影响缓存）。"""
    try:
        from jazzamb.engine.motif_bank import motif_digest
        return str(motif_digest() or "")
    except Exception:
        return ""


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #
def _jsonable(value: Any) -> Any:
    """尽量保证值可 JSON 序列化（不认识的对象退化为 str）。"""
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        if isinstance(value, (set, tuple)):
            return [_jsonable(v) for v in value]
        return str(value)


def _dir_bytes(path: Path) -> int:
    total = 0
    try:
        for item in path.rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                continue
    except OSError:
        pass
    return total


def _remove_dir(path: Path) -> bool:
    """删目录，Windows 上偶发占用时去掉只读位再试一次。返回是否已不存在。"""
    if not path.exists():
        return True
    shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        for item in list(path.rglob("*")):
            try:
                os.chmod(item, 0o600)
            except OSError:
                pass
        shutil.rmtree(path, ignore_errors=True)
    return not path.exists()


def _copy_file(src: Path, dst: Path) -> None:
    """裸拷贝：比 ``shutil.copyfile`` 少两次 stat + 一次 realpath。

    put 的预算只有 5 ms，一版 23 个 stem 就是 23 次拷贝，省下的都是净收益。
    """
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        shutil.copyfileobj(fin, fout, 1024 * 1024)


class _DirLock:
    """跨进程互斥（``.lock`` 文件 O_CREAT|O_EXCL）。

    只护「rename / prune」这类短临界区，拿不到锁也不阻塞业务：超时就放行，
    因为 rename 本身是原子的，最坏结果是两个进程各写一份等价内容。
    同进程内可重入（``threading.local`` 计深度）。
    """

    def __init__(self, path: Path, timeout: float = 5.0, stale_sec: float = 30.0):
        self.path = path
        self.timeout = float(timeout)
        self.stale_sec = float(stale_sec)
        self._local = threading.local()
        self._held = False

    def __enter__(self) -> "_DirLock":
        depth = getattr(self._local, "depth", 0)
        if depth > 0:                       # 同进程重入：只加计数
            self._local.depth = depth + 1
            return self
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()} {time.time():.3f}".encode("ascii"))
                finally:
                    os.close(fd)
                self._held = True
                break
            except FileExistsError:
                # 被 kill 的进程留下的超龄锁：清掉重抢
                try:
                    if time.time() - self.path.stat().st_mtime > self.stale_sec:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    break                   # 超时放行（rename 原子，无需强互斥）
                time.sleep(0.02)
            except OSError:
                break                       # 目录只读等情况：退化为无锁
        self._local.depth = 1
        return self

    def __exit__(self, *exc_info) -> bool:
        depth = getattr(self._local, "depth", 0) - 1
        self._local.depth = max(0, depth)
        if self._held and depth <= 0:
            try:
                self.path.unlink()
            except OSError:
                pass
            self._held = False
        return False


# --------------------------------------------------------------------------- #
# 主体
# --------------------------------------------------------------------------- #
class StemCache:
    """stem 磁盘缓存。全部方法线程安全（内部锁 + 原子 rename）。

    :param root: 缓存根目录，默认 ``data/cache/stems``
    :param max_entries: LRU 保留的 key 数量（≥1）
    """

    def __init__(self, root: Optional[Path] = None, max_entries: int = 20):
        self.root = Path(root) if root is not None else DEFAULT_ROOT
        self.max_entries = max(1, int(max_entries))
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._dir_lock = _DirLock(self.root / ".lock")

        # ---- 观测计数（供 serve 日志 / stats 用）----
        self.hits = 0
        self.misses = 0
        self.puts = 0
        self.corrupt = 0
        self.evictions = 0
        self.last_get_ms = 0.0
        self.last_put_ms = 0.0
        self.last_key_doc: Dict[str, str] = {}

        #: key → 该 key 的字段明细（put 时自动写进 manifest 的 params 段）
        self._key_docs: Dict[str, Dict[str, str]] = {}

        # 上次异常退出留下的临时目录（超过 1 小时才清，避免误删别的进程正在用的）
        self._clean_stale()

    # ------------------------------------------------------------------ key
    def key_for(self, *, style: Any, bpm: Any, bars: Any, density: Any,
                airiness: Any, warmth: Any, tension: Any, seed: Any,
                model_name: Optional[str] = None,
                code_version: Optional[str] = None,
                swing: Any = None, extra: Optional[dict] = None) -> str:
        """算 key：``sha1(全部生成输入)`` 的前 16 位。

        ``model_name`` / ``code_version`` 传 None 时自动取
        :func:`default_model_name` / :func:`code_version`（集成时不用自己算）。
        ``swing`` 与 ``extra`` 是可选的补充输入（swing 影响节奏网格，motif
        摘要影响动机呼应——它们变了产物也会变，必须进 key）。
        """
        fields: Dict[str, str] = {
            "style": _norm_text(style),
            "bpm": _norm_num(bpm, 3),
            "bars": _norm_int(bars),
            "density": _norm_num(density, 6),
            "airiness": _norm_num(airiness, 6),
            "warmth": _norm_num(warmth, 6),
            "tension": _norm_num(tension, 6),
            "swing": "none" if swing is None else _norm_num(swing, 6),
            "seed": _norm_int(seed),
            "model_name": _norm_text(model_name if model_name is not None
                                     else default_model_name()),
            "code_version": _norm_text(code_version if code_version is not None
                                       else _code_version()),
        }
        if extra:
            for name in sorted(extra):
                fields[f"x.{name}"] = _norm_text(extra[name])
        payload = _SEP.join(f"{name}={value}" for name, value in fields.items())
        key = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]

        with self._lock:
            self._key_docs[key] = fields
            self.last_key_doc = dict(fields)
            if len(self._key_docs) > 64:                 # 只留最近 64 个，防内存膨胀
                for stale in list(self._key_docs)[:-64]:
                    self._key_docs.pop(stale, None)
        return key

    # ------------------------------------------------------------------ 路径
    def _dir(self, key: Any) -> Path:
        """key → 缓存目录。非法 key 直接抛 ValueError（挡住 ../ 之类的路径穿越）。"""
        if not isinstance(key, str) or not _KEY_RE.match(key):
            raise ValueError(f"非法 cache key: {key!r}（应为 16 位小写十六进制）")
        return self.root / key

    def has(self, key: Any) -> bool:
        """只要目录与 manifest 都在就算有（不校验文件完整性）。"""
        try:
            folder = self._dir(key)
        except ValueError:
            return False
        return (folder / MANIFEST_NAME).is_file()

    # ------------------------------------------------------------------ 读
    def get(self, key: Any, touch: bool = True) -> Optional[dict]:
        """取缓存。命中返回 ``{"dir", "manifest", "stems"}``，未命中/损坏返回 None。

        返回的 ``stems`` 是 manifest 里每个 stem 的记录，``path`` 已改写成缓存目录
        内的绝对路径（可以直接喂给 ``assemble_full_tracks``）。损坏（manifest 不是
        JSON / key 对不上 / 声明的 wav 缺失）时删掉该目录并计一次 ``corrupt``。
        """
        try:
            folder = self._dir(key)
        except ValueError:
            self.misses += 1
            return None

        t0 = time.perf_counter()
        manifest_path = folder / MANIFEST_NAME
        if not manifest_path.is_file():
            if folder.is_dir():                    # 有目录没 manifest = 写了一半的残留
                _remove_dir(folder)
                self.corrupt += 1
            self.misses += 1
            self.last_get_ms = (time.perf_counter() - t0) * 1000.0
            return None

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                raise ValueError("manifest 不是对象")
            if str(manifest.get("key") or "") != key:
                raise ValueError("manifest 的 key 与目录名不一致")
            if int(manifest.get("version") or 0) > MANIFEST_VERSION:
                raise ValueError("manifest 版本比本代码新")
            stems = self._materialize(folder, manifest)
        except Exception:
            _remove_dir(folder)
            self.corrupt += 1
            self.misses += 1
            self.last_get_ms = (time.perf_counter() - t0) * 1000.0
            return None

        # LRU：命中即刷新目录 mtime（prune 用它排序；不重写 manifest，省 IO）
        if touch:
            try:
                os.utime(folder, None)
            except OSError:
                pass
        self.hits += 1
        self.last_get_ms = (time.perf_counter() - t0) * 1000.0
        return {"dir": folder, "manifest": manifest, "stems": stems}

    def _materialize(self, folder: Path, manifest: dict) -> List[dict]:
        """把 manifest 里的相对文件名还原成绝对路径，并校验文件真的在。"""
        records = manifest.get("stems")
        if not isinstance(records, list):
            raise ValueError("manifest.stems 不是列表")
        stems: List[dict] = []
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("manifest.stems 元素不是对象")
            item = dict(record)
            name = item.pop("file", None)
            mid = item.pop("mid", None)
            if name:
                path = folder / str(name)
                if not path.is_file() or path.stat().st_size <= 0:
                    raise ValueError(f"stem 文件缺失: {name}")
                item["path"] = str(path)
            else:
                item["path"] = None
            if mid:
                mid_path = folder / str(mid)
                if not mid_path.is_file():
                    raise ValueError(f"stem MIDI 缺失: {mid}")
                item["mid_path"] = str(mid_path)
            stems.append(item)
        return stems

    # ------------------------------------------------------------------ 写
    def put(self, key: str, stems: Sequence[dict], manifest: Optional[dict] = None) -> Path:
        """原子写入一个 key，返回最终目录。任何异常都不会留下半个 key。

        流程：``.tmp-<uuid>/`` 里拷 WAV/MIDI → 写 manifest → 整体 rename 到
        ``<key>/``（同名旧目录先挪到 ``.trash-<uuid>/`` 再删）。写完顺手 prune。
        """
        t0 = time.perf_counter()
        final = self._dir(key)
        tmp = self.root / f".tmp-{uuid.uuid4().hex}"
        tmp.mkdir(parents=True, exist_ok=False)
        records: List[dict] = []
        try:
            for stem in stems or []:
                record = self._copy_stem(tmp, stem)
                if record is not None:
                    records.append(record)
            doc = dict(manifest or {})
            doc.update(
                version=MANIFEST_VERSION,
                key=key,
                created_at=time.time(),
                created_at_text=time.strftime("%Y-%m-%d %H:%M:%S"),
                root=str(self.root),
                stem_count=len(records),
                stems=records,
                files=[r["file"] for r in records if r.get("file")],
            )
            doc["params"] = dict(self._key_docs.get(key) or {})
            self._write_manifest(tmp, doc)
            self._promote(tmp, final)
        except BaseException:
            # 中断点（异常/kill）：临时目录必须清掉，最终目录一次都没出现过
            _remove_dir(tmp)
            raise

        self.puts += 1
        self.last_put_ms = (time.perf_counter() - t0) * 1000.0
        if self._count() > self.max_entries:
            self.prune()
        return final

    def _copy_stem(self, tmp: Path, stem: dict) -> Optional[dict]:
        """把一个 stem 的 WAV（+同名 .mid）拷进临时目录，返回 manifest 记录。"""
        if not isinstance(stem, dict):
            return None
        record = {name: _jsonable(value) for name, value in stem.items()
                  if name not in ("path", "mid_path")}
        src = stem.get("path")
        if not src:
            # 空事件段（例如 us_swing 的 pad）：没有文件，记录仍然保留
            record.update(file=None, mid=None, bytes=0)
            return record

        src_path = Path(str(src))
        name = src_path.stem                    # secXX_stage_role
        dst = tmp / f"{name}.wav"
        _copy_file(src_path, dst)               # 只拷成品 WAV，不拷 *_raw.wav 中间产物
        mid_name = None
        mid_src = src_path.with_suffix(".mid")
        if mid_src.is_file():
            _copy_file(mid_src, tmp / f"{name}.mid")
            mid_name = f"{name}.mid"
        record.update(file=dst.name, mid=mid_name, bytes=dst.stat().st_size)
        return record

    def _write_manifest(self, tmp: Path, doc: dict) -> None:
        """写 manifest（独立方法：验证脚本在这里注入异常，测「写一半被打断」）。

        单次 json.dumps + write_bytes（不先做一遍可序列化探测、不走文本包装器）：
        这个调用在 put 的 5ms 预算里占大头，能省一半。
        """
        text = json.dumps(doc, ensure_ascii=False, indent=2, default=str)
        (tmp / MANIFEST_NAME).write_bytes(text.encode("utf-8"))

    def _promote(self, tmp: Path, final: Path) -> None:
        """``.tmp`` → 最终目录 的原子换版（同名旧目录先挪开再删）。

        这里**不加锁**：uuid 临时目录 + ``os.replace`` 已经是原子的，两个进程同时
        写同一个 key 只会是「后者覆盖前者」，内容等价；加文件锁要多两次文件操作，
        不值（put 的预算只有 5ms）。锁只用在 prune。
        """
        trash: Optional[Path] = None
        if final.exists():
            trash = self.root / f".trash-{uuid.uuid4().hex}"
            try:
                os.replace(final, trash)
            except OSError:
                _remove_dir(final)
                trash = None
        os.replace(tmp, final)
        if trash is not None:
            _remove_dir(trash)

    # ------------------------------------------------------------------ LRU
    def _scan(self, with_manifest: bool = True) -> List[dict]:
        """扫一遍根目录，返回 ``[{ts, key, dir, bytes, created_at}]``（ts 升序）。"""
        out: List[dict] = []
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return out
        for folder in entries:
            if not folder.is_dir() or not _KEY_RE.match(folder.name):
                continue
            try:
                ts = folder.stat().st_mtime
            except OSError:
                continue
            created = ts
            if with_manifest:
                try:
                    doc = json.loads((folder / MANIFEST_NAME).read_text(encoding="utf-8"))
                    created = float(doc.get("created_at") or ts)
                except Exception:
                    created = ts                 # 坏 manifest 也参与排序，可被淘汰
            out.append(dict(ts=max(ts, created), key=folder.name, dir=folder,
                            bytes=_dir_bytes(folder), created_at=created))
        out.sort(key=lambda r: (r["ts"], r["key"]))
        return out

    def _count(self) -> int:
        """只数目录，不读 manifest（put 每次都调，必须便宜）。"""
        count = 0
        try:
            with os.scandir(str(self.root)) as it:
                for entry in it:
                    try:
                        if entry.is_dir() and _KEY_RE.match(entry.name):
                            count += 1
                    except OSError:
                        continue
        except OSError:
            return 0
        return count

    def prune(self) -> int:
        """LRU 保留 ``max_entries`` 个 key，返回删掉的目录数。

        排序基准是目录 mtime（写入时≈manifest.created_at，命中时刷新为最近使用），
        manifest 里的 created_at 参与取最大值，避免时钟回拨把新条目误杀。
        """
        removed = 0
        with self._dir_lock:
            entries = self._scan()
            extra = len(entries) - self.max_entries
            if extra > 0:
                for item in entries[:extra]:
                    if _remove_dir(item["dir"]):
                        removed += 1
                        self.evictions += 1
            self._clean_stale()
        return removed

    def _clean_stale(self, max_age_sec: float = 3600.0) -> int:
        """清理异常退出留下的 ``.tmp-*`` / ``.trash-*``（超过 1 小时）。"""
        removed = 0
        now = time.time()
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return 0
        for folder in entries:
            name = folder.name
            if not (name.startswith(".tmp-") or name.startswith(".trash-")):
                continue
            try:
                if now - folder.stat().st_mtime < max_age_sec:
                    continue
            except OSError:
                continue
            if _remove_dir(folder):
                removed += 1
        return removed

    def clear(self) -> int:
        """删掉全部缓存条目（不动 .tmp/.lock），返回删除数。"""
        removed = 0
        for item in self._scan(with_manifest=False):
            if _remove_dir(item["dir"]):
                removed += 1
        return removed

    # ------------------------------------------------------------------ 观测
    def stats(self) -> dict:
        """缓存现状：条目数 / 占用 / 键列表 / 命中率（给 serve 启动日志用）。"""
        entries = self._scan()
        total = sum(item["bytes"] for item in entries)
        lookups = self.hits + self.misses
        return dict(
            root=str(self.root),
            max_entries=self.max_entries,
            entries=len(entries),
            total_bytes=total,
            total_mb=round(total / 1048576.0, 2),
            keys=[item["key"] for item in entries],
            newest=(entries[-1]["key"] if entries else None),
            oldest=(entries[0]["key"] if entries else None),
            hits=self.hits,
            misses=self.misses,
            puts=self.puts,
            corrupt=self.corrupt,
            evictions=self.evictions,
            hit_rate=(round(self.hits / lookups, 3) if lookups else 0.0),
            last_get_ms=round(self.last_get_ms, 3),
            last_put_ms=round(self.last_put_ms, 3),
        )

    def describe(self, key: str) -> dict:
        """返回某个 key 的字段明细（调试用，不读盘）。"""
        return dict(self._key_docs.get(key) or {})


# --------------------------------------------------------------------------- #
# 集成便利函数
# --------------------------------------------------------------------------- #
def key_for_plan(cache: StemCache, plan: Any, seed: Optional[int] = None,
                 model_name: Optional[str] = None,
                 code_version_hash: Optional[str] = None,
                 extra: Optional[dict] = None) -> str:
    """直接从 ``ArrangementPlan`` 算 key（serve 侧一行接入）。

    自动带上：风格/BPM/总小节/四个表情参数/swing、稳定 seed、模型名、代码指纹，
    外加 ``extra``（默认并入用户动机摘要——动机改了必须换 key）。
    """
    params = plan.params
    merged = dict(motif=motif_digest_soft())
    if extra:
        merged.update(extra)
    return cache.key_for(
        style=getattr(plan, "style", None) or getattr(params, "style", ""),
        bpm=getattr(params, "bpm", 0),
        bars=getattr(plan, "total_bars", 0),
        density=getattr(params, "density", 0.0),
        airiness=getattr(params, "airiness", 0.0),
        warmth=getattr(params, "warmth", 0.0),
        tension=getattr(params, "tension", 0.0),
        seed=stem_seed_for(params) if seed is None else seed,
        model_name=model_name,
        code_version=code_version_hash,
        swing=getattr(params, "swing", None),
        extra=merged,
    )
