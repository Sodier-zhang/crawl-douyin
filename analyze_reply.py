import re
from pathlib import Path

h = Path("snapshots/error_modal_7656740497213997861_1782976465.html").read_text(encoding="utf-8")

print("=== placeholder 关键词计数 ===")
for kw in ["placeholder-", "回复@", "回复 @", "说点什么", "写下评论", "添加评论", "发表新评论", "DraftEditor", "contenteditable", "public-DraftEditor"]:
    print(f"  {kw}: {h.count(kw)}")

print("\n=== placeholder- 元素 ===")
for m in re.finditer(r'<[^>]*id="placeholder-[^"]*"[^>]*>.*?</[^>]*>', h, re.DOTALL):
    print("  ", m.group(0)[:300])

print("\n=== contenteditable 元素 ===")
for m in re.finditer(r'<[^>]*contenteditable[^>]*>', h, re.I):
    print("  ", m.group(0)[:300])

# 当前激活的编辑器（如果有）
print("\n=== editor 容器（class 含 editor / Editor） ===")
for m in re.finditer(r'<[^>]*class="[^"]*[Ee]ditor[^"]*"[^>]*>', h):
    txt = m.group(0)
    # 只取部分，避免太长
    print("  ", txt[:250])
