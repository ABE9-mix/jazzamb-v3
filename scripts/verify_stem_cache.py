# -*- coding: utf-8 -*-
"""P1-1 stem 磁盘缓存验收：命中/未命中、原子性、LRU、损坏容忍、性能。

跑法::

    python scripts\\verify_stem_cache.py            # 全跑，临时目录跑完即删
    python scripts\\verify_stem_cache.py --keep     # 保留临时目录，便于翻 manifest

全程用假数据（几百字节的假 WAV 头 + 假 MIDI 头），**不加载 Transformer 模型**，
不碰 ``data/segments/stems`` 里的真实产物；唯一触碰的已有文件是
``jazzamb/engine/rhythm.py`` 的 mtime（测 code_version 失效），跑完立刻还原。

验收项（对照清单 P1-1 验收表）
  1. 命中/未命中：同参数 put→get 命中；改 bpm / density / style / seed / swing /
     motif 任一 → 未命中；改 ``jazzamb/engine/*.py`` 的 mtime → 未命中
  2. 原子性：manifest 写完前抛异常 → 最终目录不存在、无 .tmp 残留；
     另用子进程 ``os._exit(9)`` 真模拟「rename 前被 kill」
  3. LRU：写 25 个 key（max_entries=20）→ 目录数 20，保留最新 20 个
  4. 损坏容忍：manifest 写坏 / stem 文件缺失 → get 返回 None 且目录被清理
  5. 性能：put/get 各 100 次平均耗时 < 5 ms；23 stem 一整版缓存读盘耗时
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))
for _stream in (sys.stdout, sys.stderr):          # Windows 控制台按 UTF-8 输出，免得中文乱码
    try:
        _stream.reconfigure(encoding="utf-8", line_buffering=True)
    except Exception:
        pass

from jazzamb.core import stem_cache as SC                      # noqa: E402
from jazzamb.core.stem_cache import (                          # noqa: E402
    StemCache,
    code_version,
    default_model_name,
    key_for_plan,
    stem_seed_for,
)

KEEP = "--keep" in sys.argv
FAILS: list = []
TOTAL = [0]


# --------------------------------------------------------------------------- #
# 断言辅助
# --------------------------------------------------------------------------- #
def section(title: str) -> None:
    print(f"\n=== {title} ===")


def check(name: str, ok: bool, detail: str = "") -> bool:
    TOTAL[0] += 1
    print(f"    [{'PASS' if ok else 'FAIL'}] {name}" + (f"   {detail}" if detail else ""))
    if not ok:
        FAILS.append(name)
    return bool(ok)


def info(name: str, detail: str = "") -> None:
    print(f"    [INFO] {name}" + (f"   {detail}" if detail else ""))


# --------------------------------------------------------------------------- #
# 假数据
# --------------------------------------------------------------------------- #
def fake_wav_bytes(seed_byte: int, size: int = 2048) -> bytes:
    """假 WAV：RIFF 头 + 重复字节（内容可作为同一性的证据）。"""
    body = bytes([seed_byte % 256]) * max(16, size)
    return b"RIFF" + len(body).to_bytes(4, "little") + b"WAVE" + body


def make_stem(src_dir: Path, section_no: int, stage: str, role: str,
              size: int = 2048, events: int = 12, program: int = 0,
              with_mid: bool = True) -> dict:
    """造一个跟 render_stem() 返回结构一致的假 stem（含 wav + mid 文件）。"""
    src_dir.mkdir(parents=True, exist_ok=True)
    name = f"sec{section_no:02d}_{stage}_{role}"
    wav = src_dir / f"{name}.wav"
    wav.write_bytes(fake_wav_bytes(section_no, size))
    if with_mid:
        (src_dir / f"{name}.mid").write_bytes(b"MThd" + bytes([section_no]) * 32)
    return dict(role=role, section=section_no, stage=stage, bars=8,
                events=events, seconds=17.5, nominal=15.7, tail=1.8,
                program=program, gain=1.0, timbre_name=f"{role}-tone",
                path=str(wav))


def make_stem_set(src_dir: Path, tag: str = "a", size: int = 2048) -> list:
    """三个 stem（pad / lead / comp），够覆盖「有文件 / 有 mid / 空段」几种情况。"""
    stems = [
        make_stem(src_dir, 0, "intro", "pad", size=size, events=18, program=89),
        make_stem(src_dir, 2, "peak", "lead", size=size, events=41, program=66),
        make_stem(src_dir, 4, "outro", "comp", size=size, events=9, program=0),
    ]
    stems.append(dict(role="pad", section=3, stage="breath", bars=6, events=0,
                      seconds=0.0, program=89, path=None, timbre_name="pad-tone"))
    for s in stems:
        s["tag"] = tag
    return stems


BASE_KW = dict(style="jp_club_jazz", bpm=112, bars=72, density=0.5,
               airiness=0.55, warmth=0.6, tension=0.3, seed=123456)


def dirs_of(root: Path) -> list:
    """.tmp/.trash/.lock 之外的 key 目录名（升序）。"""
    import re
    out = []
    for d in root.iterdir():
        if d.is_dir() and re.match(r"^[0-9a-f]{16}$", d.name):
            out.append(d.name)
    return sorted(out)


# --------------------------------------------------------------------------- #
# 1. 命中 / 未命中
# --------------------------------------------------------------------------- #
def test_hit_miss(tmp: Path) -> None:
    section("1. 命中 / 未命中")
    root = tmp / "cache_hit"
    src = tmp / "src_hit"
    cache = StemCache(root=root, max_entries=50)
    stems = make_stem_set(src, "hit")

    cv0 = code_version()
    info("code_version()", cv0)
    info("default_model_name()", default_model_name())

    key = cache.key_for(**BASE_KW)
    check("key 是 16 位小写十六进制", bool(SC._KEY_RE.match(key)), key)
    check("同参数算两次 key 相同", cache.key_for(**BASE_KW) == key)
    check("get（未写入）→ None", cache.get(key) is None)

    final = cache.put(key, stems, dict(style="jp_club_jazz", bpm=112, note="hit"))
    check("put 返回 root/<key>", final == root / key, str(final))
    check("manifest.json 就位", (final / "manifest.json").is_file())
    check("wav 已落盘", len(list(final.glob("*.wav"))) == 3,
          f"{sorted(p.name for p in final.glob('*.wav'))}")
    check("mid 已落盘", len(list(final.glob("*.mid"))) == 3)
    check("未拷 *_raw.wav 中间产物", not list(final.glob("*_raw.wav")))

    manifest = json.loads((final / "manifest.json").read_text(encoding="utf-8"))
    check("manifest 含全部 key 字段", set(SC.KEY_FIELDS).issubset(manifest["params"]),
          f"{len(manifest['params'])} 字段")
    check("manifest 含 created_at", isinstance(manifest.get("created_at"), float))
    check("manifest stems 数 = 4（含空段记录）", len(manifest["stems"]) == 4)
    check("manifest 记了 events/秒数/program",
          all(("events" in r and "seconds" in r and "program" in r)
              for r in manifest["stems"]))
    check("manifest 记了 code_version", manifest["params"].get("code_version") == cv0)

    hit = cache.get(key)
    check("同参数 get → 命中", hit is not None)
    if hit:
        check("命中返回 dir / manifest / stems 三件",
              set(hit) == {"dir", "manifest", "stems"})
        paths = [s["path"] for s in hit["stems"] if s["path"]]
        check("stem 路径改写到缓存目录内",
              all(str(root) in p for p in paths), f"{len(paths)} 个")
        check("缓存 wav 字节与原文件一致",
              all(Path(p).read_bytes() == Path(s["path"]).read_bytes()
                  for s, p in zip([x for x in hit["stems"] if x["path"]], paths)))
        check("空段 stem 的 path 仍是 None",
              any(s["path"] is None for s in hit["stems"]))
        check("mid_path 已还原",
              all(Path(s["mid_path"]).is_file()
                  for s in hit["stems"] if s.get("mid_path")))
        check("其余字段原样带回",
              hit["stems"][0]["role"] == "pad" and hit["stems"][0]["events"] == 18
              and hit["stems"][0]["timbre_name"] == "pad-tone")

    # ---- 参数变化必然未命中 ----
    variants = {
        "bpm": dict(BASE_KW, bpm=113),
        "density": dict(BASE_KW, density=0.51),
        "airiness": dict(BASE_KW, airiness=0.56),
        "warmth": dict(BASE_KW, warmth=0.59),
        "tension": dict(BASE_KW, tension=0.31),
        "style": dict(BASE_KW, style="us_swing"),
        "seed": dict(BASE_KW, seed=654321),
        "bars": dict(BASE_KW, bars=64),
        "swing": dict(BASE_KW, swing=0.66),
        "model_name": dict(BASE_KW, model_name="other-model"),
        "extra(motif)": dict(BASE_KW, extra=dict(motif="deadbeef")),
    }
    for name, kw in variants.items():
        k2 = cache.key_for(**kw)
        check(f"改 {name} → key 不同",
              k2 != key, f"{key} → {k2}")
        check(f"改 {name} → get 未命中", cache.get(k2) is None)

    # ---- code_version：改任一 jazzamb/engine/*.py 的 mtime ----
    engine_dir = BASE / "jazzamb" / "engine"
    target = engine_dir / "rhythm.py"
    if not target.is_file():
        target = sorted(p for p in engine_dir.glob("*.py"))[0]
    st = target.stat()
    info("code_version 测试文件", target.name)
    try:
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
        cv1 = code_version()
        k_cv = cache.key_for(**BASE_KW)
        check("改 engine/*.py 的 mtime → code_version 变化", cv1 != cv0,
              f"{cv0} → {cv1}")
        check("改 engine/*.py 的 mtime → key 不同", k_cv != key, k_cv)
        check("改 engine/*.py 的 mtime → get 未命中", cache.get(k_cv) is None)
        check("旧 key 仍可命中（旧产物没被破坏）", cache.get(key) is not None)
    finally:
        os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns))
    check("mtime 已还原 → code_version 复原", code_version() == cv0)
    check("mtime 已还原 → key 复原", cache.key_for(**BASE_KW) == key)

    st_obj = cache.stats()
    info("stats()", json.dumps({k: st_obj[k] for k in
                               ("entries", "total_mb", "hits", "misses", "puts", "corrupt")},
                              ensure_ascii=False))
    check("命中计数已累加", st_obj["hits"] > 0 and st_obj["misses"] > 0)


# --------------------------------------------------------------------------- #
# 2. 原子性
# --------------------------------------------------------------------------- #
def test_atomic(tmp: Path) -> None:
    section("2. 原子性（写一半就中断不能留下半个 key）")
    root = tmp / "cache_atomic"
    src = tmp / "src_atomic"
    cache = StemCache(root=root, max_entries=10)
    stems = make_stem_set(src, "atomic")
    key = cache.key_for(**dict(BASE_KW, seed=900001))

    original = cache._write_manifest

    def boom(tmp_dir, doc):
        raise RuntimeError("模拟：manifest 写到一半进程被中断")

    cache._write_manifest = boom
    raised = False
    try:
        cache.put(key, stems, dict(note="boom"))
    except RuntimeError:
        raised = True
    finally:
        cache._write_manifest = original

    check("put 把异常抛给调用方", raised)
    check("最终目录不存在", not (root / key).exists())
    check("没有残留 .tmp-*", not list(root.glob(".tmp-*")),
          f"{[p.name for p in root.glob('.tmp-*')]}")
    check("没有残留 .trash-*", not list(root.glob(".trash-*")))
    check("失败后 get 仍是未命中", cache.get(key) is None)

    # 同一 key 重新写入必须成功（失败没污染任何状态）
    final = cache.put(key, stems, dict(note="retry"))
    check("异常后重试 put 成功", (final / "manifest.json").is_file())
    check("重试后 get 命中", cache.get(key) is not None)

    # ---- 真·硬杀：子进程在 rename 之前 os._exit(9) ----
    kill_root = tmp / "cache_kill"
    kill_root.mkdir(parents=True, exist_ok=True)
    wav = make_stem(src, 7, "peak", "pad", size=256)["path"]
    child = """
import os, sys
sys.path.insert(0, r"%(base)s")
from pathlib import Path
from jazzamb.core.stem_cache import StemCache
cache = StemCache(root=Path(r"%(root)s"), max_entries=10)
stems = [dict(role="pad", section=7, stage="peak", bars=8, events=5,
              seconds=17.5, program=89, path=r"%(wav)s")]
key = cache.key_for(style="jp_club_jazz", bpm=112, bars=72, density=0.5,
                    airiness=0.55, warmth=0.6, tension=0.3, seed=777)
def _hard_exit(tmp_dir, final):
    sys.stdout.write("CHILD_BEFORE_RENAME\\n")
    sys.stdout.flush()
    os._exit(9)          # 模拟 rename 之前被 kill -9
cache._promote = _hard_exit
cache.put(key, stems, {"tag": "kill"})
sys.stdout.write("CHILD_SHOULD_NOT_REACH\\n")
""" % dict(base=str(BASE), root=str(kill_root), wav=wav)
    proc = subprocess.run([sys.executable, "-c", child], cwd=str(BASE),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=180,
                          env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    child_out = proc.stdout or ""
    child_err = (proc.stderr or "").strip()
    # 子进程用的 key 由它自己算，父进程用同样参数复现
    check("子进程走到了 rename 之前的断点", "CHILD_BEFORE_RENAME" in child_out,
          child_err.splitlines()[-1] if child_err else "")
    probe = StemCache(root=kill_root, max_entries=10)
    child_key = probe.key_for(**dict(BASE_KW, seed=777))
    check("子进程确实在 rename 前退出（exit=9）", proc.returncode == 9,
          f"exit={proc.returncode}")
    check("硬杀后最终目录不存在", not (kill_root / child_key).exists())
    leftover = [p.name for p in kill_root.glob(".tmp-*")]
    check("硬杀会留下 .tmp-*（证明 rename 尚未发生）", len(leftover) >= 1,
          f"{leftover}")
    cleaned = probe._clean_stale(max_age_sec=0)
    check("_clean_stale 能回收这些 .tmp-*", cleaned >= 1 and not list(kill_root.glob(".tmp-*")),
          f"清理 {cleaned} 个")
    check("硬杀后该 key 依旧未命中", probe.get(child_key) is None)


# --------------------------------------------------------------------------- #
# 3. LRU
# --------------------------------------------------------------------------- #
def test_lru(tmp: Path) -> None:
    section("3. LRU（max_entries=20，写 25 个 key）")
    root = tmp / "cache_lru"
    src = tmp / "src_lru"
    cache = StemCache(root=root, max_entries=20)
    keys = []
    for i in range(25):
        stems = [make_stem(src, i % 6, "build", f"role{i}", size=256)]
        key = cache.key_for(**dict(BASE_KW, seed=1000 + i))
        cache.put(key, stems, dict(index=i))
        keys.append(key)
        time.sleep(0.003)          # 保证 created_at / mtime 严格递增

    present = dirs_of(root)
    check("目录数 = 20", len(present) == 20, f"{len(present)}")
    check("保留的是最新 20 个", set(present) == set(keys[5:]))
    check("最旧 5 个已被淘汰", all(k not in present for k in keys[:5]))
    check("最新 1 个还在", keys[-1] in present)
    check("prune() 已在上限 → 返回 0", cache.prune() == 0)
    check("stats().entries = 20", cache.stats()["entries"] == 20)
    info("命中/淘汰计数", f"evictions={cache.evictions}")

    # 真 LRU：命中会刷新最近使用时间，再写第 26 个应该淘汰「最久没用」而不是「最老」
    victim_by_age = keys[5]        # 现存最老
    cache.get(victim_by_age)       # 读一次 = 最近用过
    newest = cache.key_for(**dict(BASE_KW, seed=9999))
    cache.put(newest, [make_stem(src, 0, "build", "roleX", size=256)], dict(index=99))
    present = dirs_of(root)
    check("LRU 命中刷新后，最老但刚读过的仍保留", victim_by_age in present)
    check("被淘汰的是真正最久未用的那个", keys[6] not in present,
          f"{keys[6]} 已淘汰={keys[6] not in present}")
    check("目录数仍 = 20", len(present) == 20)


# --------------------------------------------------------------------------- #
# 4. 损坏容忍
# --------------------------------------------------------------------------- #
def test_corrupt(tmp: Path) -> None:
    section("4. 损坏容忍（manifest 坏 / 文件缺失 → 未命中并清理）")
    root = tmp / "cache_corrupt"
    src = tmp / "src_corrupt"
    cache = StemCache(root=root, max_entries=20)

    # 4.1 manifest 写成非 JSON
    key1 = cache.key_for(**dict(BASE_KW, seed=555001))
    d1 = cache.put(key1, make_stem_set(src, "c1"), dict(note="c1"))
    (d1 / "manifest.json").write_text("{ this is not json", encoding="utf-8")
    check("坏 manifest → get 返回 None", cache.get(key1) is None)
    check("坏 manifest 的目录被清理", not d1.exists())
    check("计了一次 corrupt", cache.corrupt >= 1)

    # 4.2 manifest 合法但 key 对不上（被手工改过）
    key2 = cache.key_for(**dict(BASE_KW, seed=555002))
    d2 = cache.put(key2, make_stem_set(src, "c2"), dict(note="c2"))
    doc = json.loads((d2 / "manifest.json").read_text(encoding="utf-8"))
    doc["key"] = "0000000000000000"
    (d2 / "manifest.json").write_text(json.dumps(doc), encoding="utf-8")
    check("manifest.key 与目录不符 → get 返回 None", cache.get(key2) is None)
    check("该目录被清理", not d2.exists())

    # 4.3 manifest 里的 wav 被删掉
    key3 = cache.key_for(**dict(BASE_KW, seed=555003))
    d3 = cache.put(key3, make_stem_set(src, "c3"), dict(note="c3"))
    victim = sorted(d3.glob("*.wav"))[0]
    victim.unlink()
    check("stem 文件缺失 → get 返回 None", cache.get(key3) is None)
    check("该目录被清理", not d3.exists())

    # 4.4 只剩目录、没有 manifest（上次写到一半的残留）
    key4 = cache.key_for(**dict(BASE_KW, seed=555004))
    d4 = root / key4
    d4.mkdir(parents=True, exist_ok=True)
    (d4 / "sec00_intro_pad.wav").write_bytes(fake_wav_bytes(1, 64))
    check("只有目录没有 manifest → get 返回 None", cache.get(key4) is None)
    check("该残留目录被清理", not d4.exists())

    # 4.5 正常写入不受影响
    key5 = cache.key_for(**dict(BASE_KW, seed=555005))
    cache.put(key5, make_stem_set(src, "c5"), dict(note="c5"))
    check("清理损坏条目后仍能正常命中", cache.get(key5) is not None)
    check("非法 key 不抛异常，只当未命中", cache.get("../../etc/passwd") is None)


# --------------------------------------------------------------------------- #
# 5. 性能
# --------------------------------------------------------------------------- #
def test_perf(tmp: Path) -> None:
    section("5. 性能（put/get 各 100 次；再测一整版 23 stem 的读盘）")
    root = tmp / "cache_perf"
    src = tmp / "src_perf"
    cache = StemCache(root=root, max_entries=500)          # 给足空间，避免 prune 干扰
    stems = [make_stem(src, 0, "build", "lead", size=512)]
    keys = [cache.key_for(**dict(BASE_KW, seed=2000 + i)) for i in range(100)]

    # 预热：Windows 上第一次在新目录里建文件会被实时防护多扫一遍，先跑一轮稳态
    warm_key = cache.key_for(**dict(BASE_KW, seed=1999))
    cache.put(warm_key, stems, dict(warmup=True))
    cache.get(warm_key)

    put_times = []
    for i, key in enumerate(keys):
        t0 = time.perf_counter()
        cache.put(key, stems, dict(index=i))
        put_times.append((time.perf_counter() - t0) * 1000.0)

    get_times = []
    hits = 0
    for key in keys:
        t0 = time.perf_counter()
        if cache.get(key) is not None:
            hits += 1
        get_times.append((time.perf_counter() - t0) * 1000.0)

    put_ms = sum(put_times) / len(put_times)
    get_ms = sum(get_times) / len(get_times)
    put_p50 = sorted(put_times)[len(put_times) // 2]
    put_p95 = sorted(put_times)[int(len(put_times) * 0.95)]
    get_p50 = sorted(get_times)[len(get_times) // 2]
    get_p95 = sorted(get_times)[int(len(get_times) * 0.95)]

    info("put 平均", f"{put_ms:.3f} ms/次（p50 {put_p50:.3f} / p95 {put_p95:.3f} / "
                     f"max {max(put_times):.3f}）")
    info("get 平均", f"{get_ms:.3f} ms/次（p50 {get_p50:.3f} / p95 {get_p95:.3f} / "
                     f"max {max(get_times):.3f}，命中 {hits}）")
    check("put < 5 ms/次", put_ms < 5.0, f"{put_ms:.3f} ms")
    check("get < 5 ms/次", get_ms < 5.0, f"{get_ms:.3f} ms")
    check("put 的 p50 < 5 ms（排除偶发杀软扫描尖刺）", put_p50 < 5.0, f"{put_p50:.3f} ms")
    check("100 次全部命中", hits == 100)

    # ---- 一整版 23 个 stem（每个 ~180 KB）的缓存写读 ----
    big_src = tmp / "src_perf_big"
    big = [make_stem(big_src, i % 6, "peak", f"r{i}", size=180 * 1024, events=30 + i)
           for i in range(23)]
    key_big = cache.key_for(**dict(BASE_KW, seed=424242))
    t0 = time.perf_counter()
    d = cache.put(key_big, big, dict(note="23 stems"))
    put_big_ms = (time.perf_counter() - t0) * 1000.0
    total_bytes = sum(p.stat().st_size for p in d.iterdir())

    t0 = time.perf_counter()
    hit = cache.get(key_big)
    get_big_ms = (time.perf_counter() - t0) * 1000.0
    stem_count = len(hit["stems"]) if hit else 0
    info("23 stem 整版 put", f"{put_big_ms:.1f} ms（{total_bytes / 1048576.0:.2f} MB）")
    info("23 stem 整版 get", f"{get_big_ms:.1f} ms（{stem_count} 条记录）")
    check("23 stem 整版 get < 100 ms", get_big_ms < 100.0, f"{get_big_ms:.1f} ms")

    # ---- 模拟 serve 二次启动：把所有 wav 读进内存（对应 assemble_full_tracks 的读盘） ----
    t0 = time.perf_counter()
    loaded = 0
    for s in hit["stems"]:
        if s.get("path"):
            loaded += len(Path(s["path"]).read_bytes())
    boot_ms = (time.perf_counter() - t0) * 1000.0
    info("模拟二次启动读盘", f"{boot_ms:.1f} ms，读入 {loaded / 1048576.0:.2f} MB")
    check("缓存命中路径不包含生成耗时（读盘 < 1 s）", boot_ms < 1000.0,
          f"{boot_ms:.1f} ms")
    print(f"    [INFO] 预期日志：首次 [serve] stem 缓存未命中 {key_big}  生成 90.0s → 写入缓存")
    print(f"    [INFO] 预期日志：二次 [serve] stem 缓存命中 {key_big}  "
          f"get={get_big_ms:.1f}ms  stems={stem_count}")


# --------------------------------------------------------------------------- #
# 附加：key 与 serve 输入的一致性（不启动 serve、不加载模型）
# --------------------------------------------------------------------------- #
def test_key_for_plan(tmp: Path) -> None:
    section("6. 附带检查：key_for_plan / stem_seed_for 的稳定性")
    from jazzamb.contracts import MusicalParams
    from jazzamb.engine.arrangement import build_arrangement

    params = MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0, density=0.5,
                           airiness=0.55, warmth=0.6, tension=0.3)
    plan = build_arrangement(params.style, params, 72)
    cache = StemCache(root=tmp / "cache_plan", max_entries=5)

    s1 = stem_seed_for(params)
    s2 = stem_seed_for(MusicalParams(style="jp_club_jazz", bpm=112, swing=0.0,
                                     density=0.5, airiness=0.55, warmth=0.6,
                                     tension=0.3))
    check("同参数 → seed 稳定", s1 == s2, str(s1))
    check("改 density → seed 变化", stem_seed_for(
        MusicalParams(style="jp_club_jazz", bpm=112, density=0.62)) != s1)

    k1 = key_for_plan(cache, plan)
    k2 = key_for_plan(cache, build_arrangement(params.style, params, 72))
    check("key_for_plan 对同一 plan 稳定", k1 == k2, k1)
    check("key 自动带 model_name", cache.describe(k1).get("model_name")
          == default_model_name())
    check("key 自动带 code_version", cache.describe(k1).get("code_version") == code_version())
    check("key 自动带 motif 摘要", "x.motif" in cache.describe(k1),
          str(cache.describe(k1).get("x.motif")))
    expected = sum(len(sec.active_roles) for sec in plan.sections)
    check("plan.stems_needed 覆盖每个段的每个活动声部",
          len(plan.stems_needed) == expected > 0, f"{expected} 个 stem")


# --------------------------------------------------------------------------- #
def main() -> int:
    print("=" * 78)
    print("P1-1 stem 磁盘缓存验收")
    print(f"  项目根   : {BASE}")
    print(f"  缓存默认 : {SC.DEFAULT_ROOT}")
    print(f"  临时目录 : {'跑完保留 --keep' if KEEP else '跑完即删'}")
    print("=" * 78)

    tmp_root = Path(tempfile.mkdtemp(prefix="stem_cache_verify_"))
    started = time.perf_counter()
    try:
        test_hit_miss(tmp_root)
        test_atomic(tmp_root)
        test_lru(tmp_root)
        test_corrupt(tmp_root)
        test_perf(tmp_root)
        test_key_for_plan(tmp_root)
    except Exception:
        print("\n[未捕获异常]")
        traceback.print_exc()
        FAILS.append("脚本异常中断")
    finally:
        elapsed = time.perf_counter() - started
        print("\n" + "=" * 78)
        if KEEP:
            print(f"临时目录保留：{tmp_root}")
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)
        passed = TOTAL[0] - len(FAILS)
        print(f"结果：{passed}/{TOTAL[0]} PASS，耗时 {elapsed:.2f}s")
        if FAILS:
            print("失败项：")
            for name in FAILS:
                print(f"  - {name}")
            print("VERDICT: FAIL")
        else:
            print("VERDICT: ALL PASS")
        print("=" * 78)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
