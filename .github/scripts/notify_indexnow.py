"""Notify IndexNow about the published project page after validating its live key."""
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    page = os.environ["PAGE_URL"].rstrip("/") + "/"
    if page != "https://zhangerdong20030514.github.io/font-cache-export/":
        raise ValueError("Unexpected Pages URL")
    key = os.environ["INDEXNOW_KEY"]
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Missing or invalid IndexNow key")
    location = f"{page}{key}.txt"
    for attempt in range(6):
        try:
            req = Request(location, headers={"Cache-Control": "no-cache"})
            with urlopen(req, timeout=10) as response:
                if response.read(100).strip() == key.encode("ascii"):
                    break
        except (HTTPError, URLError, TimeoutError):
            pass
        if attempt < 5:
            time.sleep(5)
    else:
        raise RuntimeError("The published IndexNow verification file is unavailable")

    payload = {"host": urlsplit(page).hostname, "key": key, "keyLocation": location, "urlList": [page]}
    request = Request("https://www.bing.com/indexnow", data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json; charset=utf-8"})
    with urlopen(request, timeout=30) as response:
        if response.status not in (200, 202):
            raise RuntimeError(f"IndexNow returned HTTP {response.status}")
        message = f"Bing IndexNow returned HTTP {response.status} for {page}"
        print(message)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
                output.write(message + "\n")


if __name__ == "__main__":
    main()
