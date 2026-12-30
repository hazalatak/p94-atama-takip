
import json
import os
import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

DATA_FILE = "data.json"

SOURCES = [
    {
        "name": "ÖSYM",
        "url": "https://www.osym.gov.tr/SinavGrubu/Index/3",
        "domains": ["osym.gov.tr"],
        "type": "osym"
    },
    {
        "name": "Resmi Gazete",
        "url": "https://www.resmigazete.gov.tr/ilanlar/",
        "domains": ["resmigazete.gov.tr"],
        "type": "general"
    },
    {
        "name": "Kamu İlan",
        "url": "https://kamuilan.sbb.gov.tr/",
        "domains": ["kamuilan.sbb.gov.tr"],
        "type": "kamuilan"
    },
    {
        "name": "Kariyer Kapısı",
        "url": "https://kariyerkapisi.gov.tr/isealim",
        "domains": ["kariyerkapisi.gov.tr"],
        "type": "general"
    },
    {
        "name": "İŞKUR",
        "url": "https://esube.iskur.gov.tr/Istihdam/AcikIsIlanAra.aspx",
        "domains": ["iskur.gov.tr"],
        "type": "general"
    }
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 P94TakipBot/3.0"
}

TIMEOUT = (5, 10)
MAX_ANNOUNCEMENTS = 500
MAX_LINKS_PER_SOURCE = 80
MAX_DETAILS_PER_SOURCE = 12

KEYWORDS = [
    "kpss",
    "personel alimi",
    "personel alim",
    "memur alimi",
    "sozlesmeli personel",
    "kamu personel",
    "isci alimi",
    "eleman alimi",
    "atama",
    "yerlestirme"
]


def now():
    return datetime.now(timezone.utc).isoformat()


def normalize_text(text):
    text = str(text).lower()

    replacements = {
        "ı": "i",
        "ş": "s",
        "ğ": "g",
        "ü": "u",
        "ö": "o",
        "ç": "c"
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    return " ".join(text.split())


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


def is_allowed_domain(url, domains):
    host = urlparse(url).hostname or ""

    return any(
        host == domain or host.endswith("." + domain)
        for domain in domains
    )


def contains_p94(text):
    text = normalize_text(text)

    patterns = [
        r"\bkpss\s*p\s*-?\s*94\b",
        r"\bkpssp94\b",
        r"\bp\s*-?\s*94\b",
        r"\bp94\b",
        r"\bkpss94\b"
    ]

    return any(re.search(pattern, text) for pattern in patterns)


def is_relevant_title(title, source_type):
    title = normalize_text(title)

    if source_type == "osym":
        return (
            "kpss" in title
            and any(word in title for word in [
                "tercih",
                "yerlestirme",
                "sonuc",
                "kilavuz"
            ])
        )

    return any(keyword in title for keyword in KEYWORDS)


def classify_announcement(title):
    title = normalize_text(title)

    if "sonuc" in title:
        return "Yerleştirme sonuçları"

    if "tercih kilavuzu" in title:
        return "Tercih kılavuzu"

    if "tercih" in title:
        return "Tercih duyurusu"

    if "sozlesmeli personel" in title:
        return "Sözleşmeli personel"

    if "isci" in title:
        return "İşçi alımı"

    if "personel" in title or "memur" in title:
        return "Personel alımı"

    return "KPSS duyurusu"


def get_page(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=TIMEOUT
    )

    response.raise_for_status()
    response.encoding = response.apparent_encoding

    soup = BeautifulSoup(response.text, "html.parser")

    for element in soup(["script", "style", "noscript"]):
        element.decompose()

    return soup, soup.get_text(" ", strip=True)


def get_title(soup, fallback=""):
    for tag in ["h1", "h2"]:
        heading = soup.find(tag)

        if heading:
            text = heading.get_text(" ", strip=True)

            if text:
                return text

    if soup.title:
        title = soup.title.get_text(" ", strip=True)

        if title:
            return title

    return fallback or "Kamu personel duyurusu"


def get_announcements(source):
    print("\nKontrol ediliyor:", source["name"])

    soup, _ = get_page(source["url"])

    found = []
    seen_urls = set()
    checked_details = 0

    for link in soup.find_all("a", href=True):

        if len(found) >= MAX_LINKS_PER_SOURCE:
            break

        href = link["href"].strip()
        url = urljoin(source["url"], href)

        if not url.startswith("https://"):
            continue

        if not is_allowed_domain(url, source["domains"]):
            continue

        # Kamu İlan sitesindeki ilan detay bağlantılarını özel yakala.
        is_kamu_detail = (
            source["type"] == "kamuilan"
            and "ilandetay.aspx" in url.lower()
        )

        title = " ".join(
            link.get_text(" ", strip=True).split()
        )

        if not title:
            title = link.get("title", "").strip()

        if source["type"] == "kamuilan":
            if not is_kamu_detail:
                continue
        elif not is_relevant_title(title, source["type"]):
            continue

        if url in seen_urls:
            continue

        seen_urls.add(url)

        if checked_details >= MAX_DETAILS_PER_SOURCE:
            continue

        detail_text = ""
        detail_checked = False

        try:
            detail_soup, detail_text = get_page(url)
            detail_checked = True
            checked_details += 1

            title = get_title(detail_soup, title)

        except requests.RequestException as error:
            print("Detay sayfasi okunamadi:", error)
            checked_details += 1

        combined_text = normalize_text(
            title + " " + detail_text
        )

        has_p94 = contains_p94(combined_text)
        has_kpss = "kpss" in combined_text

        if not has_p94 and not has_kpss:
            continue

        if has_p94:
            verification = "P94 ifadesi ilan metninde bulundu."
            p94_status = "confirmed"
        else:
            verification = (
                "KPSS ifadesi bulundu. P94 şartı ayrıca doğrulanmalı."
            )
            p94_status = "unverified"

        found.append({
            "title": title,
            "url": url,
            "source": source["name"],
            "category": classify_announcement(title),
            "checkedAt": now(),
            "verification": verification,
            "p94Status": p94_status,
            "detailChecked": detail_checked
        })

    print("Bulunan aday duyuru:", len(found))

    return found


def update_old_categories(announcements):
    for item in announcements:
        item["category"] = classify_announcement(
            item.get("title", "")
        )

        item.setdefault(
            "verification",
            "Eski kayıt. P94 şartı yeniden doğrulanmalı."
        )

        item.setdefault("p94Status", "unverified")

    return announcements


def main():
    data = load_data()

    announcements = update_old_categories(
        data.get("announcements", [])
    )

    existing_by_url = {
        item.get("url"): item
        for item in announcements
        if item.get("url")
    }

    new_count = 0
    updated_count = 0

    for source in SOURCES:
        try:
            items = get_announcements(source)

            for item in items:
                url = item["url"]

                if url in existing_by_url:
                    existing_by_url[url].update(item)
                    updated_count += 1
                else:
                    announcements.insert(0, item)
                    existing_by_url[url] = item
                    new_count += 1

        except requests.RequestException as error:
            print(source["name"], "baglanti hatasi:", error)

        except Exception as error:
            print(source["name"], "kontrol hatasi:", error)

    data["announcements"] = announcements[:MAX_ANNOUNCEMENTS]
    data["lastUpdated"] = now()

    with open(DATA_FILE, "w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2
        )

    confirmed = sum(
        1 for item in data["announcements"]
        if item.get("p94Status") == "confirmed"
    )

    print("\n========== SONUC ==========")
    print("Yeni duyuru:", new_count)
    print("Guncellenen duyuru:", updated_count)
    print("Toplam duyuru:", len(data["announcements"]))
    print("P94 ifadesi bulunan:", confirmed)
    print("Veri dosyasi guncellendi.")
    print("===========================")


if __name__ == "__main__":
    main()
