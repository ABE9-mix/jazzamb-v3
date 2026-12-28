import json, re, subprocess
from pathlib import Path

out = subprocess.check_output(["git", "-C", r"F:\Audio\jazzamb-v3", "show", "HEAD:presentation/outline.md"]).decode("utf-8")
blocks = re.split(r"(?=### P\d)", out)
notes = {}
for b in blocks:
    m = re.match(r"### P(\d+)", b)
    n = re.search(r"\*\*演讲备注\*\*：\s*(.+)", b)
    if m and n:
        notes[m.group(1)] = n.group(1).strip()

mp = {"01": "01", "02": "02", "03": "03", "04": "04", "06": "05", "07": "06", "08": "07", "09": "08", "11": "09", "12": "10", "13": "11"}
outmap = {new: notes[old] for old, new in mp.items()}
outmap["12"] = "谢谢大家，欢迎提问。"
Path(r"F:\Audio\jazzamb-v3\presentation\speaker_notes.json").write_text(json.dumps(outmap, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(outmap), list(outmap))
