# -*- coding: utf-8 -*-
"""给 motif_bank 加 motion_is_live()：判断 motion 数据是否新鲜且处于 sensor 模式。"""
import io

p = r"F:\Audio\jazzamb-v3\jazzamb\engine\motif_bank.py"
s = io.open(p, encoding="utf-8").read()

anchor = "def get_motion_features(path: Optional[Path] = None) -> Optional[Dict[str, Any]]:"
assert anchor in s

new_fn = '''def motion_is_live(max_age_sec: float = 15.0,
                   path: Optional[Path] = None) -> bool:
    """motion 数据是否「正在使用中」：需要同时满足

    1. ``input_mode == "sensor"``（用户当前选的是姿态输入，不是旋律/律动）；
    2. ``motion.updated_at`` 在 ``max_age_sec`` 秒内（否则是离线残留值）。

    只有为真时才允许运动特征调制生成参数，避免旧数据污染。
    """
    data = load_current(path)
    if not data:
        return False
    if str(data.get("input_mode") or "").strip().lower() != "sensor":
        return False
    motion = data.get("motion")
    if not isinstance(motion, dict) or not motion:
        return False
    stamp = motion.get("updated_at") or data.get("updated_at")
    if not stamp:
        return False
    try:
        from datetime import datetime, timezone
        raw = str(stamp).replace("Z", "+00:00")
        ts = datetime.fromisoformat(raw)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - ts.astimezone(timezone.utc)).total_seconds()
        return 0.0 <= age <= float(max_age_sec)
    except Exception:
        return False


''' + anchor

s = s.replace(anchor, new_fn, 1)
# 导出
s = s.replace('"get_sensor_modulation",', '"get_sensor_modulation",\n    "motion_is_live",', 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("motion_is_live added")
