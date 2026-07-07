import re
from pathlib import Path

h = Path("snapshots/error_modal_7656740497213997861_1782976465.html").read_text(encoding="utf-8")

# 查"回复@"前后看 containers
i = h.find("回复@")
ctx = h[i-700:i+200]
print("=== 回复@上下文 ===")
print(ctx)

# 再看 comment-input-container 整体
print("\n=== comment-input-container 块 ===")
j = h.find("comment-input-container")
print(h[j:j+1500])

# placeholder- 在哪？
print("\n=== placeholder- ID 分布 ===")
for m in re.finditer(r'id="(placeholder-[^"]+)"', h):
    print("  id=", m.group(1))
    # 取其后的 inner text 内容
    end = h.find("</div>", m.end())
    print("  text=", h[m.end():end][:120].replace("\n", " "))
