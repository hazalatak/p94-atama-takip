
import json
import os
import re
import time
from datetime import datetime, timezone
from io import BytesIO

import requests
from pypdf import PdfReader

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(BASE_DIR, "data.json")

TABLE_URL = (
    "https://dokuman.osym.gov.tr/web/2026/12/"
    "tablo-1-orj7s2-29124503.pdf"
)

TIMEOUT = (15, 60)
MAX_DENEME = 3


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
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/pdf,application/octet-stream,*/*",
        "Referer": "https://www.osym.gov.tr/",
        "Connection": "close"
    }

    son_hata = None

    for deneme in range(1, MAX_DENEME + 1):
        print(f"\nPDF indirme denemesi: {deneme}/{MAX_DENEME}")
        print("Adres:", url)

        try:
            response = requests.get(
                url,
                headers=headers,
                timeout=TIMEOUT
            )

            print("HTTP durumu:", response.status_code)
            print(
                "İçerik türü:",
                response.headers.get("Content-Type")
            )
            print("Dosya boyutu:", len(response.content))

            response.raise_for_status()

            if not response.content.startswith(b"%PDF"):
                raise ValueError(
                    "ÖSYM sunucusu PDF yerine farklı içerik gönderdi."
                )

            reader = PdfReader(
                BytesIO(response.content),
                strict=False
            )

            metinler = []

            for sayfa in reader.pages:
                metinler.append(sayfa.extract_text() or "")

            metin = "\n".join(metinler)

            if not metin.strip():
                raise ValueError("PDF içinden metin okunamadı.")

            print("PDF başarıyla indirildi ve okundu.")
            print("Sayfa sayısı:", len(reader.pages))

            return metin

        except Exception as hata:
            son_hata = hata
            print("İndirme/okuma hatası:", str(hata))

            if deneme < MAX_DENEME:
                bekleme = deneme * 5
                print(f"{bekleme} saniye sonra tekrar denenecek.")
                time.sleep(bekleme)

    raise ValueError(
        f"PDF {MAX_DENEME} denemede alınamadı. Son hata: {son_hata}"
    )


def satirlari_ayikla(metin):
    listings = []
    satirlar = metin.splitlines()

    kod_deseni = re.compile(
        r"^\s*(\d{9})\s+(\d+)\s+(.+?)\s*$"
    )

    for satir in satirlar:
        eslesme = kod_deseni.match(satir)

        if not eslesme:
            continue

        kod = eslesme.group(1)
        sb_kodu = eslesme.group(2)
        kalan = eslesme.group(3).strip()

        if not kalan:
            continue

        listings.append({
            "preferenceCode": kod,
            "institutionCode": sb_kodu,
            "rawText": kalan,
            "institution": None,
            "position": None,
            "city": None,
            "quota": None,
            "scoreType": "KPSSP94",
            "source": "ÖSYM KPSS-2026/3 Tablo 1",
            "sourceUrl": TABLE_URL,
            "verification": (
                "ÖSYM ortaöğretim tablosundan alındı. "
                "Kurum, pozisyon, şehir ve kontenjan "
                "alanları henüz ayrıştırılmadı."
            )
        })

    # Aynı tercih kodunu birden fazla kez alma.
    benzersiz = {}

    for ilan in listings:
        benzersiz[ilan["preferenceCode"]] = ilan

    return list(benzersiz.values())


def main():
    data = veri_yukle()

    print("ÖSYM ortaöğretim tablosu kontrol ediliyor...")

    metin = pdf_indir_ve_oku(TABLE_URL)

    if "ORTAÖĞRETİM" not in metin.upper():
        raise ValueError(
            "PDF indirildi ancak ortaöğretim başlığı doğrulanamadı."
        )

    yeni_listings = satirlari_ayikla(metin)

    print("Bulunan tercih kodu:", len(yeni_listings))

    if not yeni_listings:
        print("PDF metin örneği:", repr(metin[:2000]))
        raise ValueError(
            "PDF okundu ancak tercih kodu bulunamadı."
        )

    data.setdefault("listings", [])

    mevcut = {
        str(item.get("preferenceCode")): index
        for index, item in enumerate(data["listings"])
        if item.get("preferenceCode")
    }

    eklenen = 0
    guncellenen = 0

    for ilan in yeni_listings:
        kod = ilan["preferenceCode"]

        if kod in mevcut:
            index = mevcut[kod]
            data["listings"][index].update(ilan)
            guncellenen += 1
        else:
            data["listings"].append(ilan)
            mevcut[kod] = len(data["listings"]) - 1
            eklenen += 1

    data["lastUpdated"] = simdi()

    data.setdefault("statistics", {})

    data["statistics"]["activeListings"] = len(
        data["listings"]
    )

    data["statistics"]["totalQuota"] = sum(
        item.get("quota") or 0
        for item in data["listings"]
    )

    data["statistics"]["confirmedP94Announcements"] = sum(
        1
        for item in data.get("announcements", [])
        if item.get("p94Status") == "confirmed"
    )

    # Veriyi ancak bütün kontroller başarılı olursa kaydet.
    gecici_dosya = DATA_FILE + ".tmp"

    with open(gecici_dosya, "w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            indent=2
        )

    os.replace(gecici_dosya, DATA_FILE)

    print("\nİŞLEM BAŞARIYLA TAMAMLANDI")
    print("Bulunan tercih kodu:", len(yeni_listings))
    print("Yeni eklenen kayıt:", eklenen)
    print("Güncellenen kayıt:", guncellenen)
    print("Toplam kayıt:", len(data["listings"]))


if __name__ == "__main__":
    main()
