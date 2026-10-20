# GTU Lab Otomasyon

attoDRY2100 (kriyostat + vektör mıknatıs) ve Agilent E8364B VNA için PySide6 arayüzü:
Field, Vector |B|, Theta-Phi, Power ve Temperature deneyleri, kuyruk, seriler, Telegram bildirimleri.

**Kullanım kılavuzu: [KULLANIM.md](KULLANIM.md)**

## Kurulum

- **Anaconda / Miniconda:** `KURULUM.bat`'a çift tıkla → `lab-otomasyon` conda ortamı (`environment.yml`) kurulur, test edilir.
- **Normal Python (3.12 / 3.13):**
  ```
  python -m pip install -r requirements.txt
  copy lab\gizli_ornek.py lab\gizli.py      (Telegram istiyorsan içini doldur; boş kalırsa Telegram kapalı)
  ```

`.bat` dosyaları önce `lab-otomasyon` conda ortamını arar (`lab\python_bul.bat`), yoksa PATH'teki Python'u kullanır.

- `GUI_SIMULASYON.bat` — cihaz olmadan, sahte attoDRY + VNA ile.
- `GUI.bat` — gerçek cihazlarla.
- `python test_sim.py` — pencere açmadan simülasyon testleri. Değişiklikten sonra çalıştır.

## Yapı

| Dosya | Ne |
|---|---|
| `gui.py` | Arayüz (sekmeler, kuyruk, Telegram komutları) |
| `plots.py` | Canlı grafikler, Veri sekmesi, Seri özeti |
| `lab/config.py` | Bütün ayarlar (tek yer), etiketler, ipuçları, birimler |
| `lab/sweeps.py` | Deney motorları, ön kontrol (preflight), adaptive tarama |
| `lab/attodry.py`, `lab/vna.py` | Cihaz sürücüleri |
| `lab/analysis.py` | Rezonans bulma, TXT okuma, seri özeti |
| `lab/sim.py` | Sahte cihazlar |
| `lab/check.py` | Cihaz testi (Manuel sekmesi) |
| `lab/notify.py` | Telegram (token `lab/gizli.py`'de, git'e girmez) |

Bilgisayardaki klasörde ayrıca (git'e girmez):

| Klasör / dosya | Ne |
|---|---|
| `referans/notebooklar/` | Orijinal Jupyter notebook'lar (dokunulmaz, sadece okumak için) |
| `referans/belgeler/` | Kriyostat kurulum notları, rapor (PDF) |
| `referans/SENTEZ/` | Arkadaşın ayrı yazdığı GTU QLab programı (iyi parçaları buraya taşındı) |
| `_arsiv/` | Eski kopya klasörü ve .rar (içlerinde token var; git'e geçildi, silinebilir) |
| `last_config.json`, `queue.json`, `pencere.ini`, `kriyostat_log/`, `gui_error.log` | Programın kendi durum dosyaları; program kök klasörde arar, taşıma |

## Git ile çalışmak (tıklayarak)

- **`GIT_GUNCELLE.bat`** — çalışmaya başlamadan önce: GitHub'daki en son hali indirir (diğerinin değişiklikleri).
- **`GIT_GONDER.bat`** — iş bitince: testleri çalıştırır → ne değiştirdiğini sorar → commit atar →
  diğerinin değişikliklerini alır → GitHub'a gönderir. Testler geçmezse ya da gönderilecek dosyalarda
  Telegram token'ına benzeyen bir şey varsa **hiçbir şey göndermez**.
- Program açılınca üst şeritte **sürüm durumu** yazar (güncel ✓ / ⬆ güncelleme var); `lab/surum.py`.
- Çakışma çıkarsa (ikiniz aynı satırı değiştirdiyseniz) bat durur, commit bilgisayarında kalır, hiçbir şey kaybolmaz.
- İlk seferde git ad/e-posta sorar; push'ta GitHub girişi için tarayıcı açılabilir.

Aynı dosyada aynı anda çalışmamaya dikkat edin; kim neyi yapıyorsa GitHub'da bir issue açıp üstlenin.
