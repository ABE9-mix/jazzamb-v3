# -*- coding: utf-8 -*-
"""音频 → 动机 接线验收（verify_audio_motif_wire）。

覆盖三处接线：
  [1] MotifStore.handle({"type": "audio_melody", "notes": [...]})
        → melody_notes 整体替换 → _touch()/_rebuild() 重算 pitch_sequence / intervals /
          contour / bars / range / velocity_mean
  [2] commit → committed 快照带上这些音（可以 commit，不报「空动机」）
  [3] serve.register_motif_routes 注册的 POST /api/motif/from-audio：
        用 Flask test_client 真发 multipart 上传 与 JSON path 请求
        （audio_to_melody 与 _motif_ws_send 用 mock 顶替——真模型 load 太慢）

用法：
    python scripts\\verify_audio_motif_wire.py
"""
from __future__ import annotations

import io
import json
import re
import shutil
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import motif_server  # noqa: E402
import jazzamb.engine.motif_bank as motif_bank  # noqa: E402


# --------------------------------------------------------------------------- #
# 断言小工具
# --------------------------------------------------------------------------- #
class Checker:
    def __init__(self) -> None:
        self.passed = 0
        self.total = 0
        self.failures = []

    def check(self, label: str, ok: bool, detail: str = "") -> bool:
        self.total += 1
        if ok:
            self.passed += 1
            print(f"  [PASS] {label}" + (f"   （{detail}）" if detail else ""))
            return True
        self.failures.append(label)
        print(f"  [FAIL] {label}" + (f"   ({detail})" if detail else ""))
        return False


def section(title: str) -> None:
    print("\n" + "-" * 78)
    print(title)
    print("-" * 78)


#: 4 个音：C4 D4 E4 G4（上行）
NOTES_4 = [
    {"pitch": 60, "velocity": 90, "start_beat": 0.0, "duration_beats": 0.5, "channel": 1, "source": "basic-pitch"},
    {"pitch": 62, "velocity": 80, "start_beat": 0.5, "duration_beats": 0.5, "channel": 1, "source": "basic-pitch"},
    {"pitch": 64, "velocity": 85, "start_beat": 1.0, "duration_beats": 0.5, "channel": 1, "source": "basic-pitch"},
    {"pitch": 67, "velocity": 100, "start_beat": 1.5, "duration_beats": 1.0, "channel": 1, "source": "basic-pitch"},
]
PITCHES_4 = [60, 62, 64, 67]
INTERVALS_4 = [2, 2, 3]


def _fresh_store(tmp: Path, name: str):
    """在临时目录里建一个空的 MotifStore。"""
    path = tmp / f"{name}.json"
    store = motif_server.MotifStore(path=path)
    return store, path


# --------------------------------------------------------------------------- #
# [1] audio_melody → melody_notes 整体替换 + 派生字段重算
# --------------------------------------------------------------------------- #
def check_audio_melody_store(checker: Checker, tmp: Path) -> None:
    section("[1] MotifStore.handle(audio_melody) → melody_notes 替换 / pitch_sequence / intervals")
    store, path = _fresh_store(tmp, "basic")

    reply = store.handle({"type": "audio_melody", "notes": NOTES_4})
    checker.check("handle(audio_melody) 不报错（返回 None / ack 均可）", reply is None or reply.get("type") == "state",
                  f"reply={reply!r}")
    melody = store.data.get("melody") or {}
    checker.check("melody.note_count == 4", melody.get("note_count") == 4, f"note_count={melody.get('note_count')}")
    checker.check("pitch_sequence == [60,62,64,67]", melody.get("pitch_sequence") == PITCHES_4,
                  f"pitch_sequence={melody.get('pitch_sequence')}")
    checker.check("intervals == [2,2,3]", melody.get("intervals") == INTERVALS_4,
                  f"intervals={melody.get('intervals')}")
    checker.check("rhythm == [0.0,0.5,1.0,1.5]", melody.get("rhythm") == [0.0, 0.5, 1.0, 1.5],
                  f"rhythm={melody.get('rhythm')}")
    checker.check("contour == 'asc'（_rebuild 重算）", melody.get("contour") == "asc",
                  f"contour={melody.get('contour')}")
    checker.check("bars == 1（max_end=2.5 → 1 小节）", melody.get("bars") == 1, f"bars={melody.get('bars')}")
    checker.check("range == [60,67]", melody.get("range") == [60, 67], f"range={melody.get('range')}")
    checker.check("velocity_mean == 88.8", melody.get("velocity_mean") == 88.8,
                  f"velocity_mean={melody.get('velocity_mean')}")
    checker.check("source 缺省填 'basic-pitch'",
                  all(n.get("source") == "basic-pitch" for n in (melody.get("notes") or [])))
    checker.check("input_mode 落到 'melody'", store.input_mode == "melody", f"input_mode={store.input_mode}")
    checker.check("active_notes 已清空", store.active_notes == {})
    checker.check("stats.melody_notes == 4", store.stats.get("melody_notes") == 4,
                  f"stats.melody_notes={store.stats.get('melody_notes')}")

    # 写盘 → motif_bank 能看到
    store.write_now()
    info = motif_bank.motif_consumption(path)
    checker.check("motif_consumption(path) melody_notes == 4",
                  info.get("melody_notes") == 4, f"info={info}")
    checker.check("motif_consumption(path) 还没 commit → source=live / empty=False",
                  info.get("source") == "live" and info.get("empty") is False,
                  f"source={info.get('source')} empty={info.get('empty')}")
    checker.check("motif_consumption(path) melody_usable == True", info.get("melody_usable") is True)


# --------------------------------------------------------------------------- #
# [2] 整体替换（不是 append）+ 归一化 + 256 上限
# --------------------------------------------------------------------------- #
def check_replace_and_normalize(checker: Checker, tmp: Path) -> None:
    section("[2] 整体替换（非 append）/ 归一化 / 256 上限")
    store, path = _fresh_store(tmp, "replace")

    # 先 note_on 一个「按住的音」，audio_melody 后 active_notes 必须清空
    store.handle({"type": "note_on", "note": 40, "velocity": 100, "beat": 0.0})
    checker.check("前置：note_on 后 active_notes 非空", len(store.active_notes) == 1,
                  f"{list(store.active_notes)}")

    store.handle({"type": "audio_melody", "notes": NOTES_4})
    checker.check("首次 audio_melody → note_count=4", store.data["melody"]["note_count"] == 4)
    store.handle({"type": "audio_melody", "notes": NOTES_4[:2]})
    checker.check("再次 audio_melody(2 音) → 整体替换成 2（不是 append 成 6）",
                  store.data["melody"]["note_count"] == 2
                  and store.data["melody"]["pitch_sequence"] == [60, 62],
                  f"note_count={store.data['melody']['note_count']} pitches={store.data['melody']['pitch_sequence']}")
    checker.check("active_notes 在 audio_melody 后被清空", store.active_notes == {})

    # 归一化：非法 pitch 丢；velocity 钳 1..127；start_beat >=0 且 round4；
    # duration_beats >=0.05；channel 默认 1；source 默认 basic-pitch
    messy = [
        {"pitch": 60, "velocity": 0, "start_beat": -2, "duration_beats": -1},   # → v=1, sb=0, dur=0.05
        {"pitch": 200, "velocity": 90},                                          # 丢
        {"pitch": -1, "velocity": 90},                                           # 丢
        {"pitch": "abc", "velocity": 90},                                        # 丢
        "oops",                                                                  # 丢
        {"pitch": 61.7, "velocity": 300, "start_beat": 1.23456,
         "duration_beats": 0.12345, "channel": 99, "source": ""},               # → v=127, ch=1
    ]
    store.handle({"type": "audio_melody", "notes": messy})
    got = store.data["melody"]["notes"]
    checker.check("非法 pitch/非 dict 条目被丢弃 → 只剩 2 音", len(got) == 2,
                  f"got={[(n['pitch'], n['velocity']) for n in got]}")
    first = got[0] if got else {}
    checker.check("velocity 钳到 1..127（0→1）", first.get("velocity") == 1, f"{first.get('velocity')}")
    checker.check("start_beat 负值 → 0", first.get("start_beat") == 0.0, f"{first.get('start_beat')}")
    checker.check("duration_beats 下限 0.05", first.get("duration_beats") == 0.05, f"{first.get('duration_beats')}")
    checker.check("channel 默认 1 / source 默认 basic-pitch",
                  first.get("channel") == 1 and first.get("source") == "basic-pitch",
                  f"channel={first.get('channel')} source={first.get('source')}")
    second = got[1] if len(got) > 1 else {}
    checker.check("round(4)：start_beat=1.2346 / duration=round(0.12345,4)",
                  second.get("start_beat") == round(1.23456, 4)
                  and second.get("duration_beats") == round(0.12345, 4),
                  f"sb={second.get('start_beat')} dur={second.get('duration_beats')}")
    checker.check("velocity 300 → 127；channel 99 → 1",
                  second.get("velocity") == 127 and second.get("channel") == 1,
                  f"v={second.get('velocity')} ch={second.get('channel')}")

    # 256 上限
    many = [{"pitch": 48 + (i % 12), "velocity": 90, "start_beat": i * 0.25, "duration_beats": 0.25}
            for i in range(300)]
    store.handle({"type": "audio_melody", "notes": many})
    checker.check("300 条输入截断到 256 条", len(store.melody_notes) == 256
                  and store.data["melody"]["note_count"] == 256,
                  f"len={len(store.melody_notes)}")

    # _mode 允许 audio（可选字段）
    store.handle({"type": "mode", "mode": "audio"})
    checker.check("_mode 允许 'audio'", store.input_mode == "audio", f"input_mode={store.input_mode}")


# --------------------------------------------------------------------------- #
# [3] commit → committed 快照带上这些音（不报空动机）
# --------------------------------------------------------------------------- #
def check_commit(checker: Checker, tmp: Path) -> None:
    section("[3] commit → committed 快照有这 4 个音（能 commit，不报空动机）")
    store, path = _fresh_store(tmp, "commit")
    store.handle({"type": "audio_melody", "notes": NOTES_4})
    store.write_now()

    ret = store.handle({"type": "commit"})
    ack = (ret or {}).get("commit") or {}
    checker.check("commit 回执 accepted=True（不是空动机）", ack.get("accepted") is True, f"ack={ack}")
    checker.check("commit 回执 reason != 'empty'", ack.get("reason") != "empty", f"reason={ack.get('reason')}")
    checker.check("commit 回执 message 是「已提交」", ack.get("message") == "已提交", f"{ack.get('message')}")
    checker.check("commit 回执 melody_notes == 4", ack.get("melody_notes") == 4)
    checker.check("commit 回执 not queued", ack.get("queued") is False)

    store.write_now()
    data = json.loads(path.read_text(encoding="utf-8"))
    committed = data.get("committed") or {}
    cm = committed.get("melody") or {}
    checker.check("写盘后的 committed.melody.note_count == 4", cm.get("note_count") == 4,
                  f"committed.melody.note_count={cm.get('note_count')}")
    checker.check("写盘后的 committed.melody.pitch_sequence == [60,62,64,67]",
                  cm.get("pitch_sequence") == PITCHES_4, f"{cm.get('pitch_sequence')}")
    checker.check("committed.input_mode == 'melody'", committed.get("input_mode") == "melody",
                  f"{committed.get('input_mode')}")

    info = motif_bank.motif_consumption(path)
    checker.check("commit 后 motif_consumption → source=committed / melody_notes=4 / empty=False",
                  info.get("source") == "committed" and info.get("melody_notes") == 4
                  and info.get("empty") is False, f"info={info}")
    theme = motif_bank.get_motif_theme(path=path)
    checker.check("commit 后 get_motif_theme() 能拿到主题（非 None）", theme is not None,
                  f"theme={theme}")


# --------------------------------------------------------------------------- #
# [4] serve.py 路由注册（Flask url_map）
# --------------------------------------------------------------------------- #
def _make_test_app():
    """造一个只挂 register_motif_routes 的小 Flask app（不动 web.app 真状态）。"""
    from flask import Flask
    import serve

    app = Flask(__name__)
    webapp = types.SimpleNamespace(app=app)
    serve.register_motif_routes(webapp)
    return app


def check_route_registered(checker: Checker) -> None:
    section("[4] serve.py 注册了 POST /api/motif/from-audio（Flask url_map）")
    import serve

    src = Path(serve.__file__).read_text(encoding="utf-8")
    checker.check("serve.py 源码里有 /api/motif/from-audio", "/api/motif/from-audio" in src)

    app = _make_test_app()
    rules = {rule.rule: rule.methods for rule in app.url_map.iter_rules()}
    checker.check("url_map 有 /api/motif/from-audio", "/api/motif/from-audio" in rules, f"{sorted(rules)}")
    checker.check("该路由允许 POST", "POST" in (rules.get("/api/motif/from-audio") or set()))
    checker.check("原有 /api/motif/commit|clear|status 仍在",
                  all(r in rules for r in ("/api/motif/commit", "/api/motif/clear", "/api/motif/status")))
    checker.check("_audio_motif_available() 返回 bool", isinstance(serve._audio_motif_available(), bool),
                  f"{serve._audio_motif_available()}")
    payload = serve.motif_status_payload()
    checker.check("motif_status_payload() 带 audio_available 字段",
                  isinstance(payload.get("audio_available"), bool),
                  f"audio_available={payload.get('audio_available')}")


# --------------------------------------------------------------------------- #
# [5] Flask test_client 真发 /api/motif/from-audio（mock audio_to_melody）
# --------------------------------------------------------------------------- #
def _fake_audio_result(notes):
    pitches = [int(n["pitch"]) for n in notes]
    intervals = [pitches[i + 1] - pitches[i] for i in range(len(pitches) - 1)]
    return {
        "ok": True,
        "note_count": len(notes),
        "melody": {
            "notes": notes,
            "pitch_sequence": pitches,
            "intervals": intervals,
            "rhythm": [float(n.get("start_beat", 0.0)) for n in notes],
            "contour": "asc",
            "note_count": len(notes),
            "bars": 1,
            "range": [min(pitches), max(pitches)] if pitches else [0, 0],
            "velocity_mean": 88.8,
        },
        "meta": {"fake": True},
        "error": None,
    }


class _FakeAudioModule:
    """patch.dict(sys.modules) 用：替代 jazzamb.engine.audio_motif。"""

    def __init__(self, fn):
        self.module = types.ModuleType("jazzamb.engine.audio_motif")
        self.module.audio_to_melody = fn


def check_from_audio_endpoint(checker: Checker, tmp: Path) -> None:
    section("[5] Flask test_client 真发 POST /api/motif/from-audio（multipart 上传 / JSON path）")
    app = _make_test_app()
    client = app.test_client()

    calls = []

    def fake_audio_to_melody(audio_path, *, bpm=112, max_notes=16):
        calls.append({"audio_path": str(audio_path), "bpm": bpm})
        return _fake_audio_result(NOTES_4)

    fake_mod = _FakeAudioModule(fake_audio_to_melody)
    upload_dir = ROOT / "data" / "audio_uploads"
    before = set(upload_dir.glob("*")) if upload_dir.exists() else set()

    with mock.patch.dict(sys.modules, {"jazzamb.engine.audio_motif": fake_mod.module}):
        # --- 5a) multipart 上传（中文/超长文件名 → uuid 命名 .wav）---
        sent_ws = []
        with mock.patch("serve._motif_ws_send", side_effect=lambda m, timeout=3.0: sent_ws.append(m)):
            resp = client.post(
                "/api/motif/from-audio",
                data={"audio": (io.BytesIO(b"RIFFfake-wav-bytes"), "我的 哼唱 录音 超长名字 2026-12-26.WAV"),
                      "bpm": "120"},
                content_type="multipart/form-data",
            )
        body = resp.get_json() or {}
        checker.check("multipart 上传 → 200", resp.status_code == 200, f"status={resp.status_code} body={body}")
        checker.check("响应 ok=True / note_count=4", body.get("ok") is True and body.get("note_count") == 4,
                      f"{body}")
        checker.check("响应 pitch_sequence / intervals / contour / bars 齐",
                      body.get("pitch_sequence") == PITCHES_4 and body.get("intervals") == INTERVALS_4
                      and body.get("contour") == "asc" and body.get("bars") == 1, f"{body}")
        checker.check("响应 message == '已听出 4 个音'", body.get("message") == "已听出 4 个音",
                      f"{body.get('message')}")
        checker.check("bpm=120 透传给 audio_to_melody", calls and calls[-1].get("bpm") == 120,
                      f"{calls[-1] if calls else None}")
        checker.check("audio_to_melody 收到的是 workspace 下 uav_<uuid8>.wav 的已存文件",
                      bool(calls) and Path(calls[-1]["audio_path"]).name.startswith("uav_")
                      and Path(calls[-1]["audio_path"]).suffix == ".wav"
                      and Path(calls[-1]["audio_path"]).exists(),
                      f"{calls[-1]['audio_path'] if calls else None}")
        checker.check("已向 5401 发 audio_melody 消息（notes 原样）",
                      len(sent_ws) == 1 and sent_ws[0].get("type") == "audio_melody"
                      and sent_ws[0].get("notes") == NOTES_4,
                      f"sent={sent_ws[:1]}")
        after = set(upload_dir.glob("*")) if upload_dir.exists() else set()
        created = sorted(after - before)
        checker.check("data/audio_uploads/ 里新增 1 个 uav_*.wav 文件",
                      len(created) == 1 and re.match(r"^uav_[0-9a-f]{8}\.wav$", created[0].name),
                      f"{[p.name for p in created]}")
        checker.check("上传内容原样落盘",
                      bool(created) and created[0].read_bytes() == b"RIFFfake-wav-bytes")

        # --- 5b) JSON path 本地测试路径 ---
        local_wav = tmp / "local_hum.wav"
        local_wav.write_bytes(b"RIFFlocal")
        sent_ws2 = []
        with mock.patch("serve._motif_ws_send", side_effect=lambda m, timeout=3.0: sent_ws2.append(m)):
            resp2 = client.post("/api/motif/from-audio", json={"path": str(local_wav), "bpm": 80})
        body2 = resp2.get_json() or {}
        checker.check("JSON path → 200 / ok=True", resp2.status_code == 200 and body2.get("ok") is True,
                      f"status={resp2.status_code} {body2}")
        checker.check("JSON path 的 bpm=80 透传", calls[-1].get("bpm") == 80, f"{calls[-1]}")
        checker.check("JSON path 复用原文件（不复制）", calls[-1].get("audio_path") == str(local_wav.resolve()),
                      f"{calls[-1].get('audio_path')}")

        # --- 5c) 错误分支 ---
        resp3 = client.post("/api/motif/from-audio", json={"path": str(ROOT.parent / "not_in_ws.wav")})
        checker.check("workspace 外 path → 400 JSON ok=False",
                      resp3.status_code == 400 and (resp3.get_json() or {}).get("ok") is False,
                      f"status={resp3.status_code} body={resp3.get_json()}")
        bad_ext = tmp / "bad.txt"
        bad_ext.write_text("x")
        resp4 = client.post("/api/motif/from-audio", json={"path": str(bad_ext)})
        checker.check("非白名单扩展名 → 400 JSON", resp4.status_code == 400, f"{resp4.status_code}")
        resp5 = client.post("/api/motif/from-audio", json={})
        checker.check("无 audio 也无 path → 400 JSON", resp5.status_code == 400, f"{resp5.status_code}")
        resp6 = client.post("/api/motif/from-audio",
                            data={"audio": (io.BytesIO(b"x"), "x.txt")},
                            content_type="multipart/form-data")
        checker.check("上传 .txt → 400 JSON", resp6.status_code == 400, f"{resp6.status_code}")

        # ok=False from audio_to_melody → 400
        with mock.patch.dict(sys.modules, {"jazzamb.engine.audio_motif": _FakeAudioModule(
                lambda p, *, bpm=112, max_notes=16: {"ok": False, "error": "没听出音", "melody": {}}).module}):
            resp7 = client.post("/api/motif/from-audio", json={"path": str(local_wav)})
        checker.check("audio_to_melody 返回 ok=False → 400 {ok:false,error}",
                      resp7.status_code == 400 and (resp7.get_json() or {}).get("error") == "没听出音",
                      f"status={resp7.status_code} body={resp7.get_json()}")

        # _motif_ws_send 抛 → 503
        with mock.patch("serve._motif_ws_send", side_effect=TimeoutError("no 5401")):
            resp8 = client.post("/api/motif/from-audio", json={"path": str(local_wav)})
        j8 = resp8.get_json() or {}
        checker.check("5401 不在 → 503 且 error 含 motif_server 不可用",
                      resp8.status_code == 503 and "motif_server 不可用" in str(j8.get("error")),
                      f"status={resp8.status_code} {j8}")

    # 清理这次上传的文件（避免污染 data/audio_uploads）
    try:
        after = set(upload_dir.glob("*")) if upload_dir.exists() else set()
        for p in sorted(after - before):
            p.unlink()
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    checker = Checker()
    # 临时目录放 ROOT/data 下，JSON path 本地测试路径才在 workspace 内
    tmp = Path(tempfile.mkdtemp(prefix="verify_audio_wire_", dir=str(ROOT / "data")))
    try:
        check_audio_melody_store(checker, tmp)
        check_replace_and_normalize(checker, tmp)
        check_commit(checker, tmp)
        check_route_registered(checker)
        check_from_audio_endpoint(checker, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 78)
    print(f"结果：{checker.passed}/{checker.total} PASS")
    if checker.failures:
        print("FAILED:")
        for item in checker.failures:
            print("  -", item)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
