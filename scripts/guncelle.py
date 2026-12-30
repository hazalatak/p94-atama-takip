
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

TIMEOUT = (5, 12)
MAX_LINKS = 80
MAX_DETAILS = 12
MAX_PDFS = 2
MAX_PDF_PAGES = 8
MAX_ANNOUNCEMENTS = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
}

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

KEYWORDS = [
    "kpss",
    "personel alimi",
    "personel alim",
    "memur alimi",
    "sozlesmeli personel",
    "kamu personel",
    "isci alimi",
    "atama",
    "yerlestirme",
    "tercih"
]


def now():
    return datetime.now(timezone.utc).isoformat()


def normalize(text):
    text = str(text).lower()

    replacements = {
        "ı": "i", "ş": "s", "ğ": "g",
        "ü": "u", "ö": "o", "ç": "c"
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    return " ".join(text.split())


def load_data():
    default = {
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
        return default

    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    for key, value in default.items():
        if key not in data:
            data[key] = value

    return data


def allowed_domain(url, domains):
    host = urlparse(url).hostname or ""

    return any(
        host == domain or host.endswith("." + domain)
        for domain in domains
    )


def contains_p94(text):
    text = normalize(text)

    patterns = [
        r"\bkpss\s*p\s*-?\s*94\b",
        r"\bkpssp94\b",
        r"\bp\s*-?\s*94\b",
        r"\bp94\b",
        r"\bkpss94\b"
    ]

    return any(re.search(pattern, text) for pattern in patterns)


def get_page(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=TIMEOUT
    )

    response.raise_for_status()
    response.encoding = response.apparent_encoding

    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()

    return soup, soup.get_text(" ", strip=True)


def get_title(soup, fallback):
    for tag in ["h1", "h2"]:
        heading = soup.find(tag)

        if heading:
            value = heading.get_text(" ", strip=True)

            if value:
                return value

    if soup.title:
        value = soup.title.get_text(" ", strip=True)

        if value:
            return value

    return fallback or "Kamu personel duyurusu"


def relevant_title(title, source_type):
    title = normalize(title)

    if source_type == "osym":
        return (
            "kpss" in title
            and any(word in title for word in [
                "tercih", "yerlestirme", "sonuc", "kilavuz"
            ])
        )

    return any(word in title for word in KEYWORDS)


def classify(title):
    title = normalize(title)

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


def read_pdf(url):
    try:
        response = requests.get(
            url,
            headers=HEADERS,
            timeout=TIMEOUT
        )

        response.raise_for_status()

        reader = PdfReader(BytesIO(response.content))

        text = ""

        for page in reader.pages[:MAX_PDF_PAGES]:
            text += " " + (page.extract_text() or "")

        return text

    except Exception as error:
        print("PDF okunamadi:", error)
        return ""


def find_pdfs(soup, page_url, domains):
    pdfs = []

    for link in soup.find_all("a", href=True):
        url = urljoin(page_url, link["href"])

        if not url.startswith("https://"):
            continue

        if not allowed_domain(url, domains):
            continue

        if ".pdf" in url.lower():
            if url not in pdfs:
                pdfs.append(url)

        if len(pdfs) >= MAX_PDFS:
            break

    return pdfs


def scan_source(source):
    print("\nKontrol ediliyor:", source["name"])

    soup, _ = get_page(source["url"])

    found = []
    seen = set()
    checked = 0

    links = soup.find_all("a", href=True)

    for link in links[:MAX_LINKS]:
        url = urljoin(source["url"], link["href"])

        if not url.startswith("https://"):
            continue

        if not allowed_domain(url, source["domains"]):
            continue

        title = link.get_text(" ", strip=True).strip()

        if not title:
            title = link.get("title", "").strip()

        is_kamu_detail = (
            source["type"] == "kamuilan"
            and "ilandetay.aspx" in url.lower()
        )

        if source["type"] == "kamuilan":
            if not is_kamu_detail:
                continue
        elif not relevant_title(title, source["type"]):
            continue

        if url in seen:
            continue

        seen.add(url)

        if checked >= MAX_DETAILS:
            break

        checked += 1

        try:
            detail_soup, detail_text = get_page(url)
            title = get_title(detail_soup, title)

        except requests.RequestException as error:
            print("Detay sayfasi okunamadi:", error)
            continue

        pdf_urls = find_pdfs(
            detail_soup,
            url,
            source["domains"]
        )

        p94_found = contains_p94(
            title + " " + detail_text
        )

        pdf_p94_found = False

        for pdf_url in pdf_urls:
            print("PDF kontrol ediliyor:", pdf_url)

            pdf_text = read_pdf(pdf_url)

            if contains_p94(pdf_text):
                pdf_p94_found = True

        if not p94_found and not pdf_p94_found:
            if "kpss" not in normalize(title + " " + detail_text):
                continue

        if p94_found:
            status = "confirmed"
            evidence = "P94 ifadesi ilan metninde bulundu."
        elif pdf_p94_found:
            status = "confirmed"
            evidence = (
                "P94 ifadesi bağlantılı PDF belgesinde bulundu. "
                "Kadro bazında ayrıca kontrol gereklidir."
            )
        else:
            status = "unverified"
            evidence = "KPSS ifadesi bulundu, P94 doğrulanamadı."

        found.append({
            "title": title,
            "url": url,
            "source": source["name"],
            "category": classify(title),
            "checkedAt": now(),
            "p94Status": status,
            "verification": evidence,
            "pdfUrls": pdf_urls
        })

    print("Bulunan aday duyuru:", len(found))

    return found


def main():
    data = load_data()

    announcements = data.get("announcements", [])

    existing = {
        item.get("url"): item
        for item in announcements
        if item.get("url")
    }

    new_count = 0
    updated_count = 0
    errors = []

    for source in SOURCES:
        try:
            items = scan_source(source)

            for item in items:
                url = item["url"]

                if url in existing:
                    existing[url].update(item)
                    updated_count += 1
                else:
                    announcements.insert(0, item)
                    existing[url] = item
                    new_count += 1

        except requests.RequestException as error:
            message = (
                source["name"] + " baglanti hatasi: " + str(error)
            )

            print(message)
            errors.append(message)

        except Exception as error:
            message = (
                source["name"] + " kontrol hatasi: " + str(error)
            )

            print(message)
            errors.append(message)

    data["announcements"] = announcements[:MAX_ANNOUNCEMENTS]
    data["lastUpdated"] = now()

    confirmed = sum(
        1 for item in data["announcements"]
        if item.get("p94Status") == "confirmed"
    )

    data["statistics"]["confirmedP94Announcements"] = confirmed

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )

    print("\n========== SONUC ==========")
    print("Yeni duyuru:", new_count)
    print("Guncellenen duyuru:", updated_count)
    print("Toplam duyuru:", len(data["announcements"]))
    print("P94 ifadesi bulunan:", confirmed)
    print("Kaynak hatasi:", len(errors))
    print("Veri dosyasi kaydedildi.")
    print("===========================")


if __name__ == "__main__":
    main()
