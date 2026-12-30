
import json
import re
from io import BytesIO
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

DATA_FILE = "data.json"

# HIZ SINIRLARI
TIMEOUT = (4, 8)
MAX_DETAILS_PER_SOURCE = 4
MAX_PDFS_PER_SOURCE = 2
MAX_PDF_PAGES = 8
MAX_ANNOUNCEMENTS = 500

HEADERS = {
    "User-Agent": "Mozilla/5.0 P94TakipBot/4.0"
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
        "name": "Kariyer Kapısı",
        "url": "https://kariyerkapisi.gov.tr/",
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
    "yerlestirme"
]


def now():
    return datetime.now(timezone.utc).isoformat()


def normalize(text):
    text = str(text or "").lower()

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

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        for key, value in default.items():
            if key not in data:
                data[key] = value

        return data

    except FileNotFoundError:
        return default


def allowed_domain(url, domains):
    host = urlparse(url).hostname or ""

    return any(
        host == domain or host.endswith("." + domain)
        for domain in domains
    )


def get_response(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=TIMEOUT
    )
    response.raise_for_status()
    return response


def read_page(url):
    response = get_response(url)

    content_type = response.headers.get(
        "Content-Type", ""
    ).lower()

    if (
        urlparse(url).path.lower().endswith(".pdf")
        or "application/pdf" in content_type
    ):
        return None, extract_pdf(response.content)

    response.encoding = response.apparent_encoding
    soup = BeautifulSoup(response.text, "html.parser")

    for element in soup(["script", "style", "noscript"]):
        element.decompose()

    return soup, soup.get_text(" ", strip=True)


def extract_pdf(content):
    try:
        reader = PdfReader(BytesIO(content))
        texts = []

        for page in reader.pages[:MAX_PDF_PAGES]:
            texts.append(page.extract_text() or "")

        return " ".join(texts)

    except Exception as error:
        print("PDF okunamadi:", error)
        return ""


def contains_p94(text):
    text = normalize(text)

    patterns = [
        r"\bkpss\s*p\s*-?\s*94\b",
        r"\bp\s*-?\s*94\b",
        r"\bp94\b",
        r"\bkpss94\b"
    ]

    return any(re.search(pattern, text) for pattern in patterns)


def relevant_title(title, source_type):
    title = normalize(title)

    if any(x in title for x in [
        "sinav sonucu",
        "sinav sonuclari",
        "sinava giris belgesi",
        "sinav basvuru"
    ]):
        return False

    if source_type == "osym":
        return (
            "kpss" in title
            and any(x in title for x in [
                "tercih",
                "yerlestirme",
                "kilavuz",
                "personel"
            ])
        )

    return any(word in title for word in KEYWORDS)


def classify(title):
    title = normalize(title)

    if "yerlestirme" in title and "sonuc" in title:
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


def get_pdf_links(soup, page_url, domains):
    if soup is None:
        return []

    links = []

    for link in soup.find_all("a", href=True):
        url = urljoin(page_url, link["href"])

        if not url.startswith("https://"):
            continue

        if not allowed_domain(url, domains):
            continue

        if not urlparse(url).path.lower().endswith(".pdf"):
            continue

        if url not in links:
            links.append(url)

    return links


def inspect_pdfs(soup, page_url, domains, remaining):
    texts = []
    urls = []

    if remaining <= 0:
        return "", []

    links = get_pdf_links(soup, page_url, domains)

    for pdf_url in links[:remaining]:
        try:
            response = get_response(pdf_url)

            # Aşırı büyük PDF dosyalarını indirme.
            if len(response.content) > 15 * 1024 * 1024:
                print("PDF cok buyuk, atlandi:", pdf_url)
                continue

            pdf_text = extract_pdf(response.content)

            if pdf_text:
                texts.append(pdf_text)
                urls.append(pdf_url)
                print("PDF incelendi:", pdf_url)

        except requests.RequestException as error:
            print("PDF baglanti hatasi:", error)

    return " ".join(texts), urls


def scan_source(source):
    print("\nKontrol ediliyor:", source["name"])

    soup, _ = read_page(source["url"])

    if soup is None:
        return []

    found = []
    seen = set()
    checked = 0
    pdf_count = 0

    for link in soup.find_all("a", href=True):
        if checked >= MAX_DETAILS_PER_SOURCE:
            break

        title = " ".join(link.get_text(" ", strip=True).split())

        if not title or not relevant_title(title, source["type"]):
            continue

        url = urljoin(source["url"], link["href"])

        if not url.startswith("https://"):
            continue

        if not allowed_domain(url, source["domains"]):
            continue

        if url in seen:
            continue

        seen.add(url)
        checked += 1

        detail_text = ""
        pdf_text = ""
        pdf_urls = []
        detail_checked = False

        try:
            detail_soup, detail_text = read_page(url)
            detail_checked = True

            remaining = MAX_PDFS_PER_SOURCE - pdf_count

            pdf_text, pdf_urls = inspect_pdfs(
                detail_soup,
                url,
                source["domains"],
                remaining
            )

            pdf_count += len(pdf_urls)

        except requests.RequestException as error:
            print("Detay sayfasi hatasi:", error)

        combined = title + " " + detail_text + " " + pdf_text

        has_p94 = contains_p94(combined)
        has_kpss = "kpss" in normalize(combined)

        if not has_p94 and not has_kpss:
            continue

        found.append({
            "title": title,
            "url": url,
            "source": source["name"],
            "category": classify(title),
            "checkedAt": now(),
            "verification": (
                "P94 ifadesi HTML veya PDF metninde bulundu."
                if has_p94 else
                "KPSS ifadesi bulundu. P94 sarti henuz dogrulanamadi."
            ),
            "p94Status": "confirmed" if has_p94 else "unverified",
            "detailChecked": detail_checked,
            "pdfUrls": pdf_urls
        })

    print("Bulunan aday duyuru:", len(found))
    return found


def main():
    data = load_data()

    announcements = data.get("announcements", [])

    # Eski kayıtları koru.
    existing = {
        item.get("url"): item
        for item in announcements
        if item.get("url")
    }

    new_count = 0

    for source in SOURCES:
        try:
            items = scan_source(source)

            for item in items:
                url = item["url"]

                if url in existing:
                    old = existing[url]
                    old.update(item)

                    # Önceden doğrulanmış kaydı geriye düşürme.
                    if old.get("p94Status") == "confirmed":
                        old["p94Status"] = "confirmed"

                else:
                    announcements.insert(0, item)
                    existing[url] = item
                    new_count += 1

        except requests.RequestException as error:
            print(source["name"], "baglanti hatasi:", error)

        except Exception as error:
            print(source["name"], "kontrol hatasi:", error)

    data["announcements"] = announcements[:MAX_ANNOUNCEMENTS]
    data["lastUpdated"] = now()

    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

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
