import tokenize, io
src = open("reply_modal.py", encoding="utf-8").read()
print("=== tokenize attempt ===")
try:
    list(tokenize.tokenize(io.BytesIO(src.encode()).readline))
    print("OK")
except Exception as e:
    print("ERR:", e)

print("\n=== all STRING tokens (first 80 chars) ===")
toks = tokenize.tokenize(io.BytesIO(src.encode()).readline)
for t in toks:
    if t.type == tokenize.STRING:
        print(f"line {t.start[0]}: {t.string[:80]!r}")
