
import json
import os
import re
from io import BytesIO
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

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
        "url": "https://kariyerkapisi.gov.tr/",
        "domains": ["kariyerkapisi.gov.tr"],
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
    "User-Agent": "Mozilla/5.0 P94TakipBot/3.0"
}

MAX_ANNOUNCEMENTS = 500
MAX_LINKS_PER_SOURCE = 100
MAX_DETAILS_PER_SOURCE = 50
MAX_PDF_PER_DETAIL = 8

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
    text = str(text or "").lower()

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


def is_pdf_url(url):
    return urlparse(url).path.lower().endswith(".pdf")


def is_exam_only_title(title):
    title = normalize_text(title)

    exam_words = [
        "sinav sonucu",
        "sinav sonuclari",
        "sinav basvuru",
        "sinava giris",
        "sinav takvimi"
    ]

    placement_words = [
        "yerlestirme",
        "tercih",
        "personel alimi"
    ]

    return (
        any(word in title for word in exam_words)
        and not any(word in title for word in placement_words)
    )


def is_relevant_title(title, source_type):
    title = normalize_text(title)

    if is_exam_only_title(title):
        return False

    if source_type == "osym":
        return (
            "kpss" in title
            and any(word in title for word in [
                "tercih",
                "yerlestirme",
                "kilavuz",
                "personel"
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

    if "sinav sonuc" in title:
        return "Sınav sonuçları"

    if "yerlestirme" in title and "sonuc" in title:
        return "Yerleştirme sonuçları"

    if "tercih kilavuzu" in title or "tercih tablolar" in title:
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


def get_response(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=35
    )
    response.raise_for_status()
    return response


def get_page_text(url):
    response = get_response(url)

    if is_pdf_url(url) or "application/pdf" in response.headers.get(
        "Content-Type", ""
    ).lower():
        return None, extract_pdf_text(response.content)

    response.encoding = response.apparent_encoding
    soup = BeautifulSoup(response.text, "html.parser")

    for element in soup(["script", "style", "noscript"]):
        element.decompose()

    return soup, soup.get_text(" ", strip=True)


def extract_pdf_text(pdf_bytes):
    try:
        reader = PdfReader(BytesIO(pdf_bytes))

        pages = []
        for page in reader.pages[:100]:
            pages.append(page.extract_text() or "")

        return " ".join(pages)

    except Exception as error:
        print("PDF okunamadi:", error)
        return ""


def find_pdf_links(soup, page_url, domains):
    if soup is None:
        return []

    links = []
    seen = set()

    for link in soup.find_all("a", href=True):
        url = urljoin(page_url, link["href"])

        if not url.startswith("https://"):
            continue

        if not is_allowed_domain(url, domains):
            continue

        if not is_pdf_url(url):
            continue

        if url in seen:
            continue

        seen.add(url)
        links.append(url)

        if len(links) >= MAX_PDF_PER_DETAIL:
            break

    return links


def inspect_pdf_links(soup, page_url, domains):
    pdf_texts = []
    pdf_urls = []

    for pdf_url in find_pdf_links(soup, page_url, domains):
        try:
            response = get_response(pdf_url)
            text = extract_pdf_text(response.content)

            if text:
                pdf_texts.append(text)
                pdf_urls.append(pdf_url)

                print("PDF incelendi:", pdf_url)

        except requests.RequestException as error:
            print("PDF baglanti hatasi:", error)

    return " ".join(pdf_texts), pdf_urls


def get_announcements(source):
    print("\nKontrol ediliyor:", source["name"])

    soup, page_text = get_page_text(source["url"])

    if soup is None:
        print("Kaynak bir PDF dosyasi.")
        return []

    found = []
    seen_urls = set()
    checked_details = 0

    for link in soup.find_all("a", href=True):
        if len(found) >= MAX_LINKS_PER_SOURCE:
            break

        title = " ".join(link.get_text(" ", strip=True).split())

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
        pdf_text = ""
        pdf_urls = []
        detail_checked = False

        if checked_details < MAX_DETAILS_PER_SOURCE:
            try:
                detail_soup, detail_text = get_page_text(url)
                checked_details += 1
                detail_checked = True

                if detail_soup is not None:
                    pdf_text, pdf_urls = inspect_pdf_links(
                        detail_soup,
                        url,
                        source["domains"]
                    )

                    if detail_soup.title:
                        page_title = detail_soup.title.get_text(
                            " ",
                            strip=True
                        )
                        if page_title and len(title) < 5:
                            title = page_title

            except requests.RequestException as error:
                print("Detay sayfasi okunamadi:", error)

        combined_text = " ".join([
            title,
            detail_text,
            pdf_text
        ])

        has_p94 = contains_p94(combined_text)
        has_kpss = "kpss" in normalize_text(combined_text)

        if not has_p94 and not has_kpss:
            continue

        if has_p94:
            verification = (
                "P94 ifadesi duyuru veya baglantili PDF metninde bulundu."
            )
            p94_status = "confirmed"
        else:
            verification = (
                "KPSS ifadesi bulundu. P94 sarti henuz dogrulanamadi."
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
            "detailChecked": detail_checked,
            "pdfUrls": pdf_urls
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


def merge_announcement(old_item, new_item):
    merged = dict(old_item)
    merged.update(new_item)

    if (
        old_item.get("p94Status") == "confirmed"
        and new_item.get("p94Status") != "confirmed"
    ):
        merged["p94Status"] = "confirmed"
        merged["verification"] = old_item.get(
            "verification",
            "P94 daha once dogrulanmisti."
        )

    return merged


def main():
    data = load_data()

    data["announcements"] = update_old_categories(
        data.get("announcements", [])
    )

    existing_by_url = {
        item.get("url"): item
        for item in data["announcements"]
        if item.get("url")
    }

    new_count = 0

    for source in SOURCES:
        try:
            items = get_announcements(source)

            for item in items:
                url = item["url"]

                if url in existing_by_url:
                    old_item = existing_by_url[url]
                    updated_item = merge_announcement(old_item, item)

                    index = data["announcements"].index(old_item)
                    data["announcements"][index] = updated_item
                    existing_by_url[url] = updated_item

                else:
                    data["announcements"].insert(0, item)
                    existing_by_url[url] = item
                    new_count += 1

        except requests.RequestException as error:
            print(source["name"], "baglanti hatasi:", error)

        except Exception as error:
            print(source["name"], "kontrol hatasi:", error)

    data["announcements"] = data["announcements"][:MAX_ANNOUNCEMENTS]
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

    unverified = sum(
        1 for item in data["announcements"]
        if item.get("p94Status") == "unverified"
    )

    print("\n========== SONUC ==========")
    print("Yeni duyuru:", new_count)
    print("Toplam duyuru:", len(data["announcements"]))
    print("P94 dogrulanan:", confirmed)
    print("Dogrulanmayi bekleyen:", unverified)
    print("Veri dosyasi guncellendi.")
    print("===========================")


if __name__ == "__main__":
    main()
