
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

DATA_FILE = "data.json"

SOURCES = [
    {
        "name": "ÖSYM",
        "url": "https://www.osym.gov.tr/SinavGrubu/Index/3"
    }
]

KEYWORDS = [
    "kpss-",
    "tercih",
    "yerleştirme",
    "yerlestirme",
    "sonuçları açıklandı",
    "sonuclari aciklandi"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 P94TakipBot/1.0"
}


def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    return {
        "lastUpdated": None,
        "announcements": [],
        "listings": [],
        "results": [],
        "history": [],
        "statistics": {
            "activeListings": 0,
            "totalQuota": 0,
            "applicationCount": None,
            "announcedResults": 0
        }
    }


def get_announcements(source):
    print("Kontrol ediliyor:", source["name"])

    response = requests.get(
        source["url"],
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    found = []

    for link in soup.find_all("a", href=True):
        title = " ".join(link.get_text(" ", strip=True).split())

        if not title:
            continue

        normalized = title.lower()

        if "kpss-" not in normalized:
            continue

        if not any(word in normalized for word in KEYWORDS):
            continue

        url = urljoin(source["url"], link["href"])

        if not url.startswith("https://www.osym.gov.tr/"):
            continue

        found.append({
            "title": title,
            "url": url,
            "source": source["name"],
            "category": "İncelenecek KPSS duyurusu",
            "checkedAt": datetime.now(
                timezone.utc
            ).isoformat()
        })

    return found


def main():
    data = load_data()

    existing_urls = {
        item.get("url")
        for item in data.get("announcements", [])
    }

    new_items = []

    for source in SOURCES:
        try:
            items = get_announcements(source)

            for item in items:
                if item["url"] not in existing_urls:
                    new_items.append(item)
                    existing_urls.add(item["url"])

        except Exception as error:
            print("Kaynak kontrol hatası:", error)

    data.setdefault("announcements", [])
    data["announcements"] = (
        new_items + data["announcements"]
    )[:300]

    data["lastUpdated"] = datetime.now(
        timezone.utc
    ).isoformat()

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )

    print("Yeni duyuru:", len(new_items))
    print("Veri dosyası güncellendi.")


if __name__ == "__main__":
    main()
