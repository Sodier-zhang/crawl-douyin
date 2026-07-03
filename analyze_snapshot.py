import re
from pathlib import Path

h = Path("snapshots/02_after_wait.html").read_text(encoding="utf-8")

print("=== modal 类名 ===")
for m in sorted(set(re.findall(r'class="[^"]*modal[^"]*"', h, re.I)))[:30]:
    print("  ", m[:140])

print("\n=== close 相关属性片段 ===")
# 找前 20 个含 close 的 style/class 上下文
for m in re.finditer(r'.{0,40}(close|关闭).{0,40}', h, re.I):
    print("  ", m.group(0).replace("\n", " ")[:160])
    if m.start() > 5000:
        break

print("\n=== video 容器 / player ===")


print("\n=== data-e2e 全部 ===")
for m in sorted(set(re.findall(r'data-e2e="[^"]*"', h))):
    print("  ", m)

print("\n=== 包含 comment 的 class ===")
for m in sorted(set(re.findall(r'class="[^"]*omment[^"]*"', h)))[:40]:
    print("  ", m[:140])
