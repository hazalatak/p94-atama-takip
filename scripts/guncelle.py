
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

HEADERS = {
    "User-Agent": "Mozilla/5.0 P94TakipBot/1.0"
}

MAX_ANNOUNCEMENTS = 300


def now():
    return datetime.now(timezone.utc).isoformat()


def load_data():
    default_data = {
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

    if not os.path.exists(DATA_FILE):
        return default_data

    with open(DATA_FILE, "r", encoding="utf-8") as file:
        data = json.load(file)

    for key, value in default_data.items():
        if key not in data:
            data[key] = value

    return data


def normalize_text(text):
    text = text.lower()
    text = text.replace("ı", "i")
    text = text.replace("ş", "s")
    text = text.replace("ğ", "g")
    text = text.replace("ü", "u")
    text = text.replace("ö", "o")
    text = text.replace("ç", "c")
    return text


def classify_announcement(title):
    title = normalize_text(title)

    if "sonuc" in title:
        return "Yerleştirme sonuçları"

    if "tercih kilavuzu" in title or "tercih tablolari" in title:
        return "Tercih kılavuzu"

    if "tercih alinmasi" in title:
        return "Tercih duyurusu"

    return "KPSS duyurusu"


def is_kpss_announcement(title):
    title = normalize_text(title)

    return "kpss" in title and any(
        word in title
        for word in [
            "tercih",
            "yerlestirme",
            "sonuc",
            "kilavuz"
        ]
    )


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
    seen_urls = set()

    for link in soup.find_all("a", href=True):
        title = " ".join(
            link.get_text(" ", strip=True).split()
        )

        if not title or not is_kpss_announcement(title):
            continue

        url = urljoin(source["url"], link["href"])

        if not url.startswith("https://www.osym.gov.tr/"):
            continue

        if url in seen_urls:
            continue

        seen_urls.add(url)

        found.append({
            "title": title,
            "url": url,
            "source": source["name"],
            "category": classify_announcement(title),
            "checkedAt": now(),
            "verification": "Duyuru başlığı bulundu; P94 şartı henüz doğrulanmadı."
        })

    return found


def update_old_categories(announcements):
    for item in announcements:
        title = item.get("title", "")

        item["category"] = classify_announcement(title)

        if "verification" not in item:
            item["verification"] = (
                "Duyuru başlığı bulundu; P94 şartı henüz doğrulanmadı."
            )

    return announcements


def main():
    data = load_data()

    data["announcements"] = update_old_categories(
        data.get("announcements", [])
    )

    existing_urls = {
        item.get("url")
        for item in data["announcements"]
    }

    new_items = []

    for source in SOURCES:
        try:
            items = get_announcements(source)

            for item in items:
                if item["url"] not in existing_urls:
                    new_items.append(item)
                    existing_urls.add(item["url"])

        except requests.RequestException as error:
            print("Kaynak bağlantı hatası:", error)

        except Exception as error:
            print("Kaynak kontrol hatası:", error)

    data["announcements"] = (
        new_items + data["announcements"]
    )[:MAX_ANNOUNCEMENTS]

    data["lastUpdated"] = now()

    with open(DATA_FILE, "w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2
        )

    print("Yeni duyuru:", len(new_items))
    print("Toplam duyuru:", len(data["announcements"]))
    print("Veri dosyası güncellendi.")


if __name__ == "__main__":
    main()
