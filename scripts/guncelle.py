
import json
import os
import re
from datetime import datetime, timezone
from io import BytesIO

import requests
from pypdf import PdfReader
from bs4 import BeautifulSoup

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(BASE_DIR, "data.json")

TABLE_URL = (
    "https://dokuman.osym.gov.tr/web/2026/12/"
    "tablo-1-orj7s2-29124503.pdf"
)

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

TIMEOUT = (10, 40)


def simdi():
    return datetime.now(timezone.utc).isoformat()


def veri_yukle():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    return {
        "announcements": [],
        "listings": [],
        "results": [],
        "history": [],
        "statistics": {}
    }



def pdf_indir_ve_oku(url):
    print("PDF indiriliyor:", url)

    pdf_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/pdf,*/*",
        "Referer": "https://www.osym.gov.tr/"
    }

    response = requests.get(
        url.strip(),
        headers=pdf_headers,
        timeout=TIMEOUT
    )

    response.raise_for_status()

    print("HTTP durumu:", response.status_code)
    print("İçerik türü:", response.headers.get("Content-Type"))
    print("Dosya boyutu:", len(response.content))
    print("İlk karakterler:", repr(response.content[:80]))

    if not response.content.startswith(b"%PDF"):
        raise ValueError(
            "PDF indirilemedi. Sunucu PDF yerine farklı içerik gönderdi."
        )

    reader = PdfReader(BytesIO(response.content))

    metinler = []

    for page in reader.pages:
        metinler.append(page.extract_text() or "")

    return "\n".join(metinler)

def sayiyi_duzelt(deger):
    if not deger:
        return 0

    try:
        return int(deger)
    except ValueError:
        return 0


def satirlari_ayikla(metin):
    listings = []
    satirlar = metin.splitlines()

    # ÖSYM tercih kodları genellikle 10 hanelidir.
    kod_deseni = re.compile(r"^\s*(\d{10})\s+(.*)$")

    for satir in satirlar:
        eslesme = kod_deseni.match(satir)

        if not eslesme:
            continue

        kod = eslesme.group(1)
        kalan = eslesme.group(2).strip()

        if not kalan:
            continue

        # Sayfa başlıklarını ve tablo dışı satırları atla.
        if "ÖSYM" in kalan.upper():
            continue

        # PDF metninde sütunlar boşluklarla ayrılmış olabilir.
        parcalar = re.split(r"\s{2,}", kalan)

        if len(parcalar) < 3:
            continue

        # Alanlar kesin olarak ayrıştırılamıyorsa
        # yanlış bilgi üretmek yerine ham metni sakla.
        listings.append({
            "preferenceCode": kod,
            "rawText": kalan,
            "institution": None,
            "position": None,
            "city": None,
            "quota": None,
            "scoreType": "KPSSP94",
            "source": "ÖSYM KPSS-2026/3 Tablo 1",
            "sourceUrl": TABLE_URL,
            "verification": "ÖSYM ortaöğretim tablosundan alındı; alanlar kontrol edilmeli."
        })

    return listings


def main():
    data = veri_yukle()

    print("ÖSYM ortaöğretim tablosu kontrol ediliyor...")

    try:
        metin = pdf_indir_ve_oku(TABLE_URL)
        print("\nPDF METIN ONIZLEME:")
        print(repr(metin[:3000]))
        if "ORTAÖĞRETİM" not in metin.upper():
            raise ValueError(
                "PDF içinde ortaöğretim başlığı doğrulanamadı."
            )

        yeni_listings = satirlari_ayikla(metin)

        if not yeni_listings:
            raise ValueError(
                "PDF okundu ancak tercih kodu bulunamadı."
            )

        # Aynı tercih kodunu ikinci kez ekleme.
        mevcut = {
            str(item.get("preferenceCode"))
            for item in data.get("listings", [])
        }

        eklenen = 0

        for ilan in yeni_listings:
            if ilan["preferenceCode"] not in mevcut:
                data.setdefault("listings", []).append(ilan)
                mevcut.add(ilan["preferenceCode"])
                eklenen += 1

        data["lastUpdated"] = simdi()

        data.setdefault("statistics", {})
        data["statistics"]["activeListings"] = len(
            data.get("listings", [])
        )

        data["statistics"]["totalQuota"] = sum(
            item.get("quota") or 0
            for item in data.get("listings", [])
        )

        data["statistics"]["confirmedP94Announcements"] = sum(
            1
            for item in data.get("announcements", [])
            if item.get("p94Status") == "confirmed"
        )

        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(
                data,
                f,
                ensure_ascii=False,
                indent=2
            )

        print("PDF başarıyla okundu.")
        print("Bulunan tercih kodu:", len(yeni_listings))
        print("Yeni eklenen kayıt:", eklenen)
        print("Toplam kayıt:", len(data["listings"]))

    except Exception as hata:
        print("HATA:", str(hata))
        raise


if __name__ == "__main__":
    main()
