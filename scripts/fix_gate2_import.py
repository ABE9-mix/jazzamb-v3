# -*- coding: utf-8 -*-
import io
p = r"F:\Audio\jazzamb-v3\scripts\verify_gate2.py"
s = io.open(p, encoding="utf-8").read()
s = s.replace("""import math
import os
import sys
import tempfile""", """import math
import os
import sys
import tempfile
from pathlib import Path""", 1)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
print("Path import added")