# Magic Pop Oran Okuyucu (v2.0)

Yerel, **çevrimdışı** ve **salt okunur** Silkroad Online `Media.pk2` Magic Pop (`gachaitemset.txt`) oran analiz aracı.

> **Not:** Bu araç istemci (`Media.pk2`) içindeki Magic Pop tablolarını okur. Çekiliş sunucu tarafında yapılır; sunucu istemcidekinden farklı oranlar kullanıyor olabilir.

---

## İndir ve Çalıştır (Windows)

1. [Magic-Pop-Oran-Okuyucu-v2.0.zip](https://github.com/Mgunbatti/Magic-Pop/raw/main/Magic-Pop-Oran-Okuyucu-v2.0.zip) dosyasını indir ve bir klasöre çıkar.
2. `Magic Pop Oran Okuyucu.exe` dosyasını aç. Kurulum gerekmez.
3. **Media.pk2 seç** düğmesine bas ve kendi Silkroad klasöründeki `Media.pk2` dosyasını seç.

Program dosyayı yalnızca okur, değiştirmez ve internete bağlanmaz. Exe imzalı olmadığı için Windows uyarı gösterebilir. İstersen aşağıdaki gibi kaynak koddan da çalıştırabilirsin.

Oranlar istemci dosyasından okunur, sunucu farklı oran kullanıyor olabilir.

---

## Öne Çıkan Özellikler

### Geniş PK2 Uyumluluğu
- **Çoklu Anahtar & Özel Maske:** Standart `169841` dışında bilinen yaygın anahtarları otomatik dener; özel sunucu anahtarları, ham hex (`hex:...`, `raw:...`) ve özel taban maskesi (Base Key) destekler. Şifresiz PK2'leri doğrudan okur.
- **Evrensel Metin Kodlaması:** UTF-16LE (BOM'lu ve BOM'suz), UTF-16BE, UTF-8 (BOM'lu/BOM'suz), CP949 (Korece) ve CP1254 (Türkçe ANSI) dosyalarını otomatik algılar.
- **Eksik/Listelenmemiş `itemdata` Kurtarma:** `itemdata.txt` eksikse arşivdeki `itemdata_*.txt` dosyalarını doğrudan tarar; listeli dosyalarda bulunamayan eşya ID'lerini listelenmemiş dosyalardan ve şifresiz kardeş (`*enc.txt` → `*.txt`) dosyalardan kurtarır.
- **Tüm Gacha Setleri & Oran Ölçekleri:** Set 1 (Kazanma), Set 2 (Kaybetme) ve özel sunuculardaki **Set 3+** kayıtlarını okur; 6+ sütunlu kısa tabloları, başlık satırlarını, alt dosya referanslarını ve 10000 / 100000 / 1000000 oran ölçeklerini destekler.
- **TRSRO / iSRO 20 Sütunlu Format:** Ek 15–19. sütunlardaki alternatif oranları okunabilir yüzdeler halinde gösterir ve birincil oranla farklılık varsa işaretler.
- **Doğru Dil ve CJK Koruması:** Hem klasik (`column == 1`, TR=12 / EN=8) hem modern (`column == 2`, TR=13 / EN=9) `textdata` düzeninde Türkçe/İngilizce önceliği uygular; Korece metin içindeki `HP`/`STR` gibi ifadelerin İngilizce adın önüne geçmesini engeller.
- **Magic Pop UI Ağacı & Doğru Sınıflandırma:** `itemdata` içindeki `TypeID1..4`, `Country`, `Rarity` ve `ItemClass` sütunlarını ve `refgachatreeforclientuidata.txt` dosyasını okuyarak Silah/Kalkan/Zırh/Takı/Avatar/Adv Elixir/Bayrak/Devil/Pet/Simya Taşı ayrımını yapar (etkinlik eşyalarına yanlış derece atamaz).

### Masaüstü Arayüzü (Tkinter)
- **Açık / Koyu Tema** geçişi ve üst KPI özet çubuğu.
- **Özet Sekmesi:** Tıklanabilir dinamik özel ödül kartları (S Devil, S Angel, Gold Dragon Flag, Roc Nişanı, Adv Elixir, Avatar, Luck/Steady taşı vb.) + Eşya Türü ve Irk filtreli Derece × Mühür matrisi.
- **Kazanma / Kaybetme / Diğer Setler:** Çoklu filtreleme (arama, derece, tür, mühür, ırk, durum), sıralama, `%50` ve `%90` kart hesabı, kaybetme seti **etkin pay %**, sağ tıkla kopyalama ve **Canlı Kart Olasılık Simülatörü**.
- **2 PK2 Karşılaştırma:** İki farklı sunucunun `Media.pk2` dosyalarını yan yana karşılaştırır (Oranı Değişen / Sadece A / Sadece B / Aynı) ve farkları CSV olarak dışa aktarır.
- **Okuma Raporu (Tanı):** Okunan dosyalar, kurtarılan kayıtlar, şifreli dosyalar, uyarılar ve atlanan satır örnekleri (satır no + neden).
- **Güvenli Dışa Aktarma:** Excel formül enjeksiyonu korumalı UTF-8 BOM CSV (`;`) ve yapılandırılmış JSON çıktısı.

---

## Kurulum ve Çalıştırma

Python 3.10+ gerektirir:

```bash
pip install -r requirements.txt
python MagicPopOranOkuyucu.py
```

### Komut Satırı (CLI) Kullanımı

```bash
# Blowfish öz testi
python MagicPopOranOkuyucu.py --self-test

# Konsolda özet rapor
python MagicPopOranOkuyucu.py --summary Media.pk2

# CSV ve JSON dışa aktarma
python MagicPopOranOkuyucu.py Media.pk2 --server "TRSRO" --csv oranlar.csv --json oranlar.json

# İki PK2 karşılaştırma
python MagicPopOranOkuyucu.py Media_A.pk2 --compare Media_B.pk2 --diff-csv farklar.csv

# Özel anahtar / dil seçeneği
python MagicPopOranOkuyucu.py Media.pk2 --key "169842" --lang en --summary
```

---

## Testler ve EXE Derleme

```bash
# Birim, sentetik PK2, CLI ve UI testleri
python -m unittest discover -s tests -v

# Tek dosya Windows EXE derleme
pip install -r requirements-dev.txt
pyinstaller --clean --noconfirm build_exe.spec
```

---

## Proje Yapısı

```text
MagicPopOranOkuyucu/
├── MagicPopOranOkuyucu.py     # Giriş noktası (GUI + CLI) ve geriye dönük uyumluluk
├── magic_pop_reader/
│   ├── pk2.py                 # Salt okunur PK2 okuyucu, Blowfish, metin kodlama algılama
│   ├── models.py              # Veri modelleri, sınıflandırma, olasılık hesapları
│   ├── parser.py              # Magic Pop / itemdata / textdata / UI ağacı okuyucu ve diff motoru
│   ├── exporter.py            # CSV, JSON, diff CSV ve pano dışa aktarıcılar
│   ├── cli.py                 # Komut satırı arayüzü
│   └── gui.py                 # Tkinter masaüstü uygulaması
├── tests/
│   └── test_reader.py         # Kapsamlı test paketi
└── build_exe.spec             # PyInstaller yapılandırması
```

---

## English Summary

**Download:** get [the zip](https://github.com/Mgunbatti/Magic-Pop/raw/main/Magic-Pop-Oran-Okuyucu-v2.0.zip), extract it, run the exe and choose your own `Media.pk2`. The rates come from the client file; the server may use different ones.

**Magic Pop Oran Okuyucu** is an offline, read-only desktop & CLI analyzer that extracts Magic Pop (`gachaitemset.txt`) drop rates from any Silkroad Online `Media.pk2` archive. It handles multiple Blowfish keys / custom base keys, UTF-16LE/BE (with or without BOM), UTF-8, CP949, and CP1254 text tables, unlisted/missing `itemdata` recovery, Set 3+ gacha pools, 20-column TRSRO/iSRO extra rates, `refgachatreeforclientuidata.txt` visibility checks, two-PK2 comparison, interactive card probability simulation, and Excel-safe CSV/JSON export.
