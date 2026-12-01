# -*- coding: utf-8 -*-
"""P4 · 建小节样本索引（真 RAG 检索）。

把 ``data/midi_library/raw/*.mid`` 按小节切开，抽 44 维特征向量，落盘
``data/midi_library/bar_index.npz`` + 同名 ``.json`` 元数据。

用法::

    python scripts\\build_bar_index.py
    python scripts\\build_bar_index.py --verbose
    python scripts\\build_bar_index.py --midi-dir D:\\GiantMIDI --out data\\midi_library\\bar_index_big.npz
    python scripts\\build_bar_index.py --extra D:\\Lakh\\clean_midi --max-files 500

退出码：0 表示建库成功（bars > 0）；1 表示没有可用样本。
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

from jazzamb.engine.bar_index import (  # noqa: E402
    DEFAULT_INDEX_PATH,
    STYLE_BLUES,
    STYLE_BOSSA,
    STYLE_JP,
    STYLE_UNKNOWN,
    STYLE_US,
    BarIndex,
)


def _style_label(style: str) -> str:
    return {
        STYLE_JP: "jp_club_jazz",
        STYLE_US: "us_swing",
        STYLE_BOSSA: "bossa",
        STYLE_BLUES: "blues",
        STYLE_UNKNOWN: "unknown",
    }.get(style, style)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="建小节样本索引（P4）")
    parser.add_argument("--midi-dir", default=str(ROOT / "data" / "midi_library" / "raw"),
                        help="主语料目录（默认 data/midi_library/raw）")
    parser.add_argument("--extra", nargs="*", default=None,
                        help="追加语料目录（GiantMIDI / Lakh 等），可给多个")
    parser.add_argument("--out", default=str(ROOT / DEFAULT_INDEX_PATH),
                        help="索引输出路径（.npz；元数据写同名 .json）")
    parser.add_argument("--max-files", type=int, default=0,
                        help="最多扫描多少个 MIDI（0 = 不限）")
    parser.add_argument("--verbose", "-v", action="store_true", help="逐文件打印中间过程")
    args = parser.parse_args(argv)

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = (ROOT / out_path).resolve()

    print("=" * 78)
    print("P4 · 建小节样本索引")
    print("=" * 78)
    print(f"主语料    : {args.midi_dir}")
    if args.extra:
        print(f"追加语料  : {', '.join(args.extra)}")
    print(f"输出      : {out_path}")
    print("-" * 78)

    index = BarIndex()
    t0 = time.perf_counter()
    summary = index.build(
        args.midi_dir,
        out_path,
        extra_dirs=args.extra,
        max_files=(args.max_files or None),
        verbose=args.verbose,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    if summary.get("bars", 0) <= 0:
        print(f"[FAIL] 没有建出样本：{summary.get('error', '未知原因')}")
        for line in summary.get("failed", [])[:10]:
            print(f"       跳过 {line}")
        return 1

    print("-" * 78)
    print(f"小节样本  : {summary['bars']}")
    print(f"向量维度  : {summary['dim']}")
    print(f"扫描文件  : {summary['files_scanned']}（采用 {summary['files_used']}）")
    print(f"建库耗时  : {elapsed_ms:.0f} ms")
    print(f"索引体积  : {summary['index_bytes'] / 1024.0:.1f} KB "
          f"+ 元数据 {summary['meta_bytes'] / 1024.0:.1f} KB")
    print()
    print("风格分布：")
    for style, count in sorted(summary["styles"].items(), key=lambda kv: -kv[1]):
        print(f"  {_style_label(style):14s} {count:5d} 小节")
    print()
    print("语料来源（前 30）：")
    for source, count in sorted(summary["sources"].items(), key=lambda kv: -kv[1])[:30]:
        print(f"  {source:44s} {count:5d} 小节")
    if len(summary["sources"]) > 30:
        print(f"  ... 其余 {len(summary['sources']) - 30} 个文件省略")
    if summary.get("failed"):
        print()
        print(f"跳过文件（{len(summary['failed'])}）：")
        for line in summary["failed"][:10]:
            print(f"  {line}")
        if len(summary["failed"]) > 10:
            print(f"  ... 其余 {len(summary['failed']) - 10} 条省略")
    print()
    print(f"[PASS] 索引已写入 {summary['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())