"""测试脱离进程是否能访问外网（modelscope / dashscope）。"""
import urllib.request, json, os, sys
os.environ["PYTHONUTF8"] = "1"
out = r"D:\timeplay\TimePlay\calendar_backend\training\net_test.txt"
res = {}
for url in ["https://www.modelscope.cn",
            "https://dashscope.aliyuncs.com",
            "https://download.pytorch.org"]:
    try:
        r = urllib.request.urlopen(url, timeout=15)
        res[url] = f"OK status={r.status}"
    except Exception as e:
        res[url] = f"FAIL {type(e).__name__}: {str(e)[:90]}"
open(out, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=2))
print("net test done")
