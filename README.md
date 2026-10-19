# GTU Lab Otomasyon

attoDRY2100 (kriyostat + vektör mıknatıs) ve Agilent E8364B VNA için PySide6 arayüzü:
Field, Vector |B|, Theta-Phi, Power ve Temperature deneyleri, kuyruk, seriler, Telegram bildirimleri.

**Kullanım kılavuzu: [KULLANIM.md](KULLANIM.md)**

## Kurulum

```
python -m pip install -r requirements.txt
copy lab\gizli_ornek.py lab\gizli.py      (Telegram istiyorsan içini doldur; boş kalırsa Telegram kapalı)
```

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
