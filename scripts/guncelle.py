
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
        "name": "Kariyer Kapisi",
        "url": "https://isealimkariyerkapisi.cbiko.gov.tr/",
        "domains": ["cbiko.gov.tr"],
        "type": "general"
    },
    {
        "name": "ISKUR",
        "url": "https://esube.iskur.gov.tr/Istihdam/AcikIsIlanAra.aspx",
        "domains": ["iskur.gov.tr"],
        "type": "general"
    }
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 P94TakipBot/2.0"
}

MAX_ANNOUNCEMENTS = 500
MAX_LINKS_PER_SOURCE = 80
MAX_DETAILS_PER_SOURCE = 40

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
    text = text.lower()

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

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        for key, value in default_data.items():
            if key not in data:
                data[key] = value

        return data

    except (json.JSONDecodeError, OSError) as error:
        print("Veri dosyasi okunamadi:", error)
        raise


def is_allowed_domain(url, domains):

    host = urlparse(url).hostname or ""

    return any(
        host == domain or host.endswith("." + domain)
        for domain in domains
    )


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


def contains_p94(text):

    text = normalize_text(text)

    patterns = [
        r"\bkpss\s*p\s*-?\s*94\b",
        r"\bp\s*-?\s*94\b",
        r"\bp94\b",
        r"\bkpss94\b"
    ]

    return any(re.search(pattern, text) for pattern in patterns)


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


def get_page_text(url):

    response = requests.get(
        url,
        headers=HEADERS,
        timeout=30
    )

    response.raise_for_status()

    response.encoding = response.apparent_encoding

    soup = BeautifulSoup(response.text, "html.parser")

    for element in soup([
        "script",
        "style",
        "noscript"
    ]):
        element.decompose()

    return soup, soup.get_text(" ", strip=True)


def get_announcements(source):

    print("\nKontrol ediliyor:", source["name"])

    soup, page_text = get_page_text(source["url"])

    found = []
    seen_urls = set()
    checked_details = 0

    for link in soup.find_all("a", href=True):

        if len(found) >= MAX_LINKS_PER_SOURCE:
            break

        title = " ".join(
            link.get_text(" ", strip=True).split()
        )

        if not title:
            continue

        if not is_relevant_title(title, source["type"]):
            continue

        url = urljoin(source["url"], link["href"])

        if not url.startswith("https://"):
            continue

        if not is_allowed_domain(url, source["domains"]):
            continue

        if url in seen_urls:
            continue

        seen_urls.add(url)

        detail_text = ""
        detail_checked = False

        if checked_details < MAX_DETAILS_PER_SOURCE:

            try:
                detail_soup, detail_text = get_page_text(url)
                detail_checked = True
                checked_details += 1

                # Sayfa basligi ile detay metnini birlestir.
                title = title or detail_soup.title.get_text(
                    strip=True
                )

            except requests.RequestException as error:
                print("Detay sayfasi okunamadi:", error)

        combined_text = normalize_text(
            title + " " + detail_text
        )

        has_p94 = contains_p94(combined_text)
        has_kpss = "kpss" in combined_text

        if not has_p94 and not has_kpss:
            continue

        if has_p94:
            verification = "P94 ifadesi sayfa metninde bulundu."
            p94_status = "confirmed"
        else:
            verification = (
                "KPSS ifadesi bulundu. P94 sarti "
                "ayrica kontrol edilmeli."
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

        title = item.get("title", "")

        item["category"] = classify_announcement(title)

        if "verification" not in item:
            item["verification"] = (
                "Eski kayit. P94 sarti yeniden dogrulanmali."
            )

        if "p94Status" not in item:
            item["p94Status"] = "unverified"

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

            print(
                source["name"],
                "baglanti hatasi:",
                error
            )

        except Exception as error:

            print(
                source["name"],
                "kontrol hatasi:",
                error
            )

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

    print("\n========== SONUC ==========")
    print("Yeni duyuru:", len(new_items))
    print("Toplam duyuru:", len(data["announcements"]))

    confirmed = sum(
        1 for item in data["announcements"]
        if item.get("p94Status") == "confirmed"
    )

    print("P94 ifadesi bulunan:", confirmed)
    print("Veri dosyasi guncellendi.")
    print("===========================")


if __name__ == "__main__":
    main()
