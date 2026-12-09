# -*- coding: utf-8 -*-
"""公开仓库前的敏感信息扫描。"""
import re
import subprocess
from pathlib import Path

ROOT = Path(r"F:\Audio\jazzamb-v3")
files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.splitlines()

print(f"=== 仓库体积 / 文件数 ===")
print(f"  跟踪文件数: {len(files)}")
total = 0
for f in files:
    p = ROOT / f
    if p.exists():
        total += p.stat().st_size
print(f"  合计: {total/1024/1024:.2f} MB")

PATTERNS = [
    (r"ghp_[A-Za-z0-9]{20,}", "GitHub classic PAT"),
    (r"github_pat_[A-Za-z0-9_]{20,}", "GitHub fine-grained PAT"),
    (r"sk-[A-Za-z0-9]{20,}", "OpenAI key"),
    (r"AKIA[0-9A-Z]{16}", "AWS key"),
    (r"-----BEGIN (RSA|OPENSSH|EC|DSA) PRIVATE KEY", "private key"),
    (r"(?i)(password|passwd|pwd)\s*[:=]\s*['\"][^'\"]{4,}['\"]", "password literal"),
    (r"(?i)(api[_-]?key|secret[_-]?key|access[_-]?token)\s*[:=]\s*['\"][^'\"]{8,}['\"]", "api key literal"),
]
print("\n=== 敏感串扫描 ===")
hits = 0
for f in files:
    p = ROOT / f
    if not p.exists() or p.stat().st_size > 2_000_000:
        continue
    try:
        text = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        continue
    for pat, label in PATTERNS:
        for m in re.finditer(pat, text):
            line_no = text[: m.start()].count("\n") + 1
            snippet = text[m.start(): m.start() + 60].replace("\n", " ")
            print(f"  [{label}] {f}:{line_no}  {snippet}")
            hits += 1
if not hits:
    print("  未发现")

print("\n=== 凭据类文件是否被跟踪 ===")
sus = [f for f in files if re.search(r"(\.env|credential|secret|\.pem$|\.key$|id_rsa)", f, re.I)]
for f in sus:
    print("  " + f)
if not sus:
    print("  无")
