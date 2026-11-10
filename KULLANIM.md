# GTU Lab Otomasyon: Nasıl Kullanılır

attoDRY2100 (kriyostat + vektör mıknatıs) ve Agilent E8364B VNA ile FMR ölçümleri için arayüz.
Notebook'lardaki 5 deneyin aynısını yapar: **Field**, **Vector |B|**, **Theta-Phi**, **Power**, **Temperature**.

> Ayarların ne işe yaradığını unutursan: formdaki her ayarın yanındaki mavi **ⓘ** üzerine fareyi getir.
> Butonlar da aynı şekilde ne yaptıklarını söyler.

---

## 1. Kurulum (her bilgisayarda bir kez)

İki yol var; ikisinde de önce projeyi indir (`git clone https://github.com/mnoxu/lab-otomasyon.git`).

**A) Anaconda / Miniconda varsa (önerilen):** **`KURULUM.bat`**'a çift tıkla. `lab-otomasyon` adında ayrı bir
conda ortamı kurar (`environment.yml`; hepsi conda-forge'dan, Qt DLL'leri karışmaz), paketleri ve testleri dener,
`lab\gizli.py`'yi oluşturur. Paketler değişince tekrar çalıştır (günceller). Notebook'ların kullandığı ortama dokunmaz.

**B) Normal Python (python.org, 3.12 ya da 3.13, 64-bit, "Add to PATH" işaretli):** program klasöründe:

```
python -m pip install -r requirements.txt
copy lab\gizli_ornek.py lab\gizli.py
```

Bütün `.bat` dosyaları (GUI, GIT_GONDER) önce `lab-otomasyon` conda ortamını arar, yoksa normal Python'u kullanır.

Bilgisayar her iki cihaza da ağdan erişebilmeli (notebook'ları hangi bilgisayardan çalıştırıyorsan orası):
attoDRY `192.168.1.1`, VNA `10.1.13.62`. Adresler değişirse kodu değil, GUI'deki **Bağlantı / Çıktı** sekmesini düzelt.

## 2. Açmak

| Dosya | Ne yapar |
|---|---|
| `GUI.bat` | Gerçek cihazlarla açar |
| `GUI_SIMULASYON.bat` | Cihaz olmadan, sahte attoDRY + VNA ile açar. Öğrenmek ve denemek için bunu kullan. |

Çift tıkla, sadece arayüz penceresi açılır (Jupyter vb. açılmaz). Hiçbir şey açılmıyorsa klasördeki
`gui_error.log` dosyasına bak; çoğunlukla 1. adımdaki kurulum eksiktir.

> ⚠️ GUI ile notebook'ları **aynı anda** cihazlara bağlama. İkisi aynı anda komut gönderirse birbirini bozar.

## 3. Ekran

```
┌ Ana Sayfa   Dosya   Deney   Pencere   Cihaz   Ayarlar ─────────────────────────────────────────────────────────┐  ← menüler
├ [Bağlan] [Bağlantıyı kes] ● attoDRY ● VNA ● RF ● Deney ● Alarm   İş 2/5 ▓▓▓░░          [⏸ PAUSE] [■ ABORT] ┤  ← her sayfada sabit
├ Deney › Field ───────────────────────────────────────────────────────────────────────────────────────┤  ← şu an açık sayfa
│                                (seçili sayfanın içeriği)                                             │
└─────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

Sayfalar en üstteki menülerden açılır; farenin bir menü başlığının üstüne gelmesi yeter, tıklamak gerekmez:

| Menü | İçinde |
|---|---|
| **Ana Sayfa** | Tıklayınca Ana Sayfa |
| **Dosya** | Ayar yükle / kaydet, Çık |
| **Deney** | Field, Vector \|B\|, Theta-Phi, Power, Temperature: seçtiğin deneyin ayar sayfası açılır (deney sürerken tür değişmez) |
| **Pencere** | Grafikler, Kuyruk, Veri, Geçmiş |
| **Cihaz** | Bağlan, Bağlantıyı kes, Manuel |
| **Ayarlar** | Tıklayınca Ayarlar sayfası |

Aşağıda "sekme" geçen yerler bu sayfalar demek.

| Sekme | Ne var |
|---|---|
| **Ana Sayfa** | Kriyostat şeması (her parça kendi sıcaklığıyla etiketli; renk: mavi soğuk → kırmızı sıcak), 3B alan göstergesi (X-Y-Z'de alan oku, \|B\|, θ, φ ve son yönlerin pembe izi), büyük göstergeler (Sample T, Mıknatıs T, \|B\|, RF), Setpoint/VTI/Isıtıcı/Bx/By/Bz, alarmlar, **Şu an** (adım şeridi) ve sıcaklık grafiği (sağ üstteki listeden: son 3 saat, 24 saat ya da 7 gün; uzun aralıklar kriyostat kayıt defterinden okunur). Sadece bakmak için; ayar yok. |
| **Deney** | Deney menüsünden seçilen deney: numune → o deneyin ayarları → temel VNA (merkez, span, nokta, IFBW, güç). Sağda: hazır ayar, ön izleme, **ARM + START**, **+ Kuyruğa ekle**, **Seri üret…**, **Dizini görüntüle** (ölçülecek noktaların grafiği: x = nokta #, y = alan / açı / güç / sıcaklık), son ölçümü aç. |
| **Grafikler** | Canlı trace, harita ve rezonans takibi. |
| **Kuyruk** | Solda sıradaki işler, ▲▼ Sil, **ARM + KUYRUĞU BAŞLAT**. Sağda **Adım ekle**: Bekle, Sıcaklığa git, Alanı sıfırla, RF kapat (seçili işin arkasına eklenir). |
| **Manuel** | Elle sıcaklık, alan ve RF. |
| **Veri** | Eski ölçümleri açıp aynı grafiklerle incelemek. |
| **Ayarlar** | Seyrek değişenler: VNA (zayıflatıcılar, averaging, state), Sıcaklık, Mıknatıs (sınırlar!), Alarmlar, Bağlantı / Çıktı, Log. |

**ABORT, PAUSE, ışıklar ve ilerleme her sekmede en üstte durur**; acil durumda sekme aramazsın.

**Işıklar:** attoDRY / VNA bağlı (yeşil), RF açık (sarı), Deney çalışıyor (sarı), Alarm (kırmızı).

## 4. Gerçek cihazla ilk gün: güvenli kontrol listesi

1. **Bağlan**'a bas. Bağlanmak hiçbir ayarı değiştirmez. **Ana Sayfa**'daki sıcaklıkların ve Bx/By/Bz'nin
   attoDRY ekranıyla aynı olduğunu kontrol et.
   Sonra **Manuel → Cihaz testini çalıştır**: her satır ✅ olmalı; ⚠/❌ varsa yanında ne olduğu yazar.
2. **Mıknatıs sınırları.** Donanım sınırları (9-1-1 T mıknatıs) koda gömülü ve **her zaman** uygulanır:
   tek eksen X/Y en fazla **1 T** (10000 Oe), Z en fazla **9 T** (90000 Oe); birden fazla eksen sıfırdan farklıysa
   (vektör alan) toplam |B| en fazla **1 T**. İstersen **Ayarlar → Mıknatıs**'ta daha küçük sınırlar ver, ör.
   `{'X': 500, 'Y': 500, 'Z': 1000}` ve **Toplam |B| sınırı (Oe)**. None / yazılmayan eksen = donanım sınırı.
   Donanımdan büyük sınır yazılamaz. Toplam |B| sınırı tek eksenli hedefe uygulanmaz (Z tek başına 9 T'ye çıkabilir).
   Bu sınırları aşan hiçbir komut (deney ya da manuel) mıknatısa gitmez; tek ekseni değiştirirken diğer eksenlerin
   o anki hedefleri de hesaba katılır.
3. **Manuel** sekmesi (komutlar onay sorar):
   - Bz = `10` → **Alanı uygula**. Bz göstergesinin 10 Oe'ye gittiğini izle.
   - **Bütün eksenleri sıfırla**. Üçünün de 0'a döndüğünü gör.
   - **RF ON**, sonra **RF OFF**. VNA ön panelinden de kontrol et.
4. Küçük bir deney: **Deney** sekmesinde **Field**, tabloda tek satır Z 0 → 20 adım 10,
   **Sıcaklık modu** = CHECK_ONLY. 3 nokta ölçüp bitmeli; mıknatıs 0'a dönmeli, RF kapanmalı.

## 5. Tek bir deney çalıştırmak

1. **Deney** menüsünden deneyi seç; sadece o deneyin ayarları görünür.
2. Ayarları ve temel VNA değerlerini gir. Seyrek değişenler **Ayarlar** sekmesinde:
   **VNA** (zayıflatıcılar, averaging, state), **Sıcaklık** (tolerans, bekleme süreleri),
   **Mıknatıs** (tolerans, sınırlar), **Bağlantı / Çıktı** (klasör, dosya adı).
3. **Trace seçimi** (Deney sekmesi → VNA kutusu, S11/S21/S12/S22 × MLOG…POL tablosu), en fazla 8:
   - **Hiçbiri işaretli değil** → VNA'da o an hangi trace'ler varsa (state yüklendiyse ondan sonra) onlar okunur.
   - **İşaretliyse** → deney başında state yüklendikten sonra VNA'daki **bütün trace'ler silinir**, seçilenler
     Channel 1'de kurulup formatları doğrulanır. Dosya kolonları tablodaki sırayla (S11 satırı önce). Silinecek trace'ler
     START / kuyruk onay penceresinde ⚠ ile listelenir, oradan vazgeçebilirsin.
4. **Dosya adı**'ı **boş bırak** → otomatik ad (`field_20261008_143012.txt` gibi). Var olan dosyanın üzerine asla yazılmaz.
5. Sağdaki ön izlemeye bak (kırmızı ⚠ yoksa) → **ARM**'ı işaretle → **START**. Çıkan özeti kontrol et → **Yes**.

### Deneylerin kendine özgü ayarları

| Deney | Ne tarar | Önemli ayarlar |
|---|---|---|
| **Field** | Eksenleri sırayla; taranmayan eksenler 0 Oe | **Tarama parçaları** tablosu: her satır bir eksen, yanına önce başlangıç, sonra adım, bitir (dahil) ikilileri yazılır; her parça bir öncekinin bittiği yerden devam eder. Ör. `0,50,1000,100,3000` = 0'dan 1000'e 50'şer, sonra 3000'e 100'er Oe (1000 iki kez ölçülmez, toplam 41 nokta). İleri-geri: `0,10,100,-10,0`. Ondalık için nokta: `0,0.1,0.5`. Yazdıktan sonra **Dizini görüntüle** ile kontrol et. **+ Eksen** tabloda olmayan ekseni ekler; eksenler tablodaki sırayla taranır (▲▼ ile sırayı değiştir). **Adaptive ince adım** (0 = kapalı): aşağıya bak. |
| **Vector \|B\|** | Sabit yönde \|B\| büyüklüğü | **\|B\| tarama parçaları**: Field ile aynı yazım, ör. `0,50,1000,100,3000`; **θ (theta)** (+Z'den), **φ (phi)** (+X'ten +Y'ye) |
| **Theta-Phi** | Sabit \|B\|'de açılar; θ dış, φ iç döngü | **|B| (sabit)**, `theta_*`, `phi_*`. Bir açıyı sabit tutmak için başla = bitir |
| **Power** | Sabit sıcaklıkta VNA gücü | `power_start/stop/step`, **Maks. kaynak gücü** (güvenlik sınırı) |
| **Temperature** | Sıcaklık aralığı | **Sıcaklık başlangıç / bitiş (dahil) / adım** (Power gibi). Soğutarak taramak için adımı negatif ver (10 → 2 K, adım -0.5); tek sıcaklık için başlangıç = bitiş. **Bitince geri dön**. Eski kayıtlardaki eşit aralıklı listeler otomatik çevrilir; düzensiz eski listeler kuyrukta aynen çalışır. |

Field / Vector / Theta-Phi için **Sıcaklık modu**:
**SET_AND_WAIT** = önce **Hedef sıcaklık**'ya gidip oturmasını bekler; **CHECK_ONLY** = sıcaklığa dokunmaz, sadece kontrol eder.
Her ölçüm noktasında sıcaklık **Sıcaklık toleransı** dışına çıkarsa deney güvenli şekilde durur.

### Adaptive alan taraması (Field)

Geniş aralığı hızlı tarayıp rezonansın olduğu yeri sık ölçmek için. **Adaptive ince adım** > 0 yap (ör. kaba
adım 100 Oe, ince adım 20 Oe):

1. Önce tablodaki **kaba** tarama yapılır.
2. Her iki komşu kaba nokta arasına bakılır: rezonans frekansı hızlı kayıyorsa (100 Oe başına ≥ 1.5 MHz),
   derinliği belirgin değişiyorsa (%30'dan fazla) ya da rezonans bir noktada var diğerinde yoksa o aralık
   **ince adımla** yeniden ölçülür. İki noktada da rezonans yoksa o aralık atlanır.
3. İnce noktalar **aynı dosyaya** eklenir; mıknatıs son kaba noktaya yakın uçtan başlar.

- Karar ilk **MLOG** trace'e göre verilir (yoksa ilk trace).
- İnce adım kaba adımdan küçük olmalı; değilse başlamadan uyarır. Ön izleme kaba nokta sayısını yazar;
  ince noktalar sonradan eklenir, toplam süre daha uzun olur.
- Dosyada noktalar ölçüm sırasıyla durur (kaba, sonra ince). Grafikler, harita ve Seri özeti onları alana göre sıralar.
- Eşikler `lab/sweeps.py` başında (`ADAPT_DF_MHZ_PER_100OE`, `ADAPT_DEPTH_CHANGE`); numuneye göre ayarlanabilir.
  Fikir arkadaşının GTU QLab programından (SENTEZ) alındı.

## 6. Deney sürerken

- **Adım şeridi** hangi aşamada olunduğunu gösterir, yanında canlı detay yazar
  (`1.712 → 1.650 K | lock 2/3`, `termal denge: 18 s`, `Z +9.98 → +10.00 Oe | stable 3/3` …).
- **İlerleme çubuğu** ve kalan süre en üstteki şeritte (her sekmede); adım şeridi **Ana Sayfa**'da.
  Kalan süre son 10 noktanın gerçek süresinden hesaplanır (başlangıçtaki bekleme şişirmez); yanında **bitiş saati**,
  kuyrukta başka iş varsa **kuyruk bitişi** de yazar.
- **Alan rampası** sürerken adım şeridinde ilerleme ve kalan süre görünür:
  `rampa 40 Oe/s | Z +2400 → +0 Oe | ~1 dk kaldı`.
- **Alan rampa hızı** (Ayarlar → Mıknatıs, varsayılan ve en fazla 40 Oe/s): Alanı program kendisi sürer; hedefi her
  0.5 s'de küçük adımlarla ilerletir (40 Oe/s'de 20 Oe, 10 Oe/s'de 5 Oe). attoDRY'nin rampa tablosuna dokunulmaz;
  mıknatıs her küçük adımı kendi hızıyla (~50 Oe/s) hemen tamamlar. Birden fazla eksen birlikte, düz bir çizgi
  üzerinde değişir. Deney, Manuel, kuyruk ve güvenli kapanış bu hızla gider.
- Rampa sırasında **ABORT** rampayı o anda keser; ardından güvenli kapanış alanı aynı hızla sıfıra indirir.
  Güvenli kapanış sırasında **ikinci ABORT** bu rampayı da keser ve sıfır doğrudan gönderilir (mıknatıs kendi
  ~50 Oe/s hızıyla iner). Program rampanın ortasında kapanırsa mıknatıs son ara hedefte kalır.
- **⏸ PAUSE:** o anki nokta bitince bekler; tekrar bas → devam. Duraklarken alan, sıcaklık ve
  **RF açık** olduğu gibi kalır.
- **■ ABORT** (ya da **F12**): mevcut bekleme biter bitmez durur → önce RF OFF → deney mıknatısa komut gönderdiyse bütün
  eksenler 0 Oe (**Bitince alanı sıfırla** kapalı olsa da). Kuyruk varsa o da durur.
  O ana kadar ölçülen noktalar dosyada kalır. Bir iş biterken (güvenli kapanış sırasında) basılan ABORT da geçerlidir:
  o iş tamamlanır, kuyruk sonraki işe geçmez.
- **Temperature taraması yarıda kalırsa** (hata ya da ABORT) ve **Bitince geri dön** açıksa setpoint **Dönüş sıcaklığına**
  yazılır; oturması beklenmez. Kapalıysa setpoint son hedefte kalır: numune o sıcaklıkta ısıtılmaya devam eder.
- **Geçen / kalan süre** sayfa adının sağında yazar: kalan süre, tahmini bitiş saati, nokta sayısı, geçen süre.
- Deney sürerken pencere kapatılamaz; önce ABORT et.

### Grafikler sekmesi

- **Trace:** son ölçüm parlak, önceki 5 ölçüm soluk iz. Üstten trace'i seç.
  **Sarı imleci** sürükle → altta frekans ve değer yazar.
- **Rezonans** (`auto` / `dip` / `peak` / `kapalı`): her trace'te rezonans otomatik bulunur, pembe kesikli çizgiyle
  işaretlenir; altta f₀, FWHM ve Q yazar. Tek rezonans varsayar; birden fazla mod varsa sonuçlara güvenme.
- **Lorentz fit** kutusu: yarı yükseklik yerine doğrusal arka plan + Lorentz eğrisi oturtur. Arka plan eğimliyse ya da
  veri gürültülüyse f₀, FWHM ve Q daha doğru çıkar. Oturan eğri trace'in üstüne pembe kesikli çizilir: gözle kontrol et.
  Fit oturmazsa altta "fit oturmadı: yarı yükseklik" yazar ve eski yöntemin sonucu gösterilir. Tek Lorentz varsayar;
  Fano biçimli ya da çift modlu rezonansta güvenme. Adaptive tarama kararını değiştirmez (o yarı yükseklikle çalışır).
- **Harita:** sweep değişkeni × frekans. Pembe noktalar her ölçümün rezonansı.
- **Rezonans takibi:** f_res, FWHM ya da Q'nun sweep değişkenine göre değişimi. **Rezonans → CSV** ile kaydet.
- Grafiklerde sağ tık → pyqtgraph menüsü (yakınlaştırma, PNG/SVG olarak dışa aktarma).

## 7. Kuyruk: deneyleri sıraya koymak

1. **Deney** sekmesinde deneyi ve ayarları hazırla → **+ Kuyruğa ekle**. Tekrarla.
2. Satırlar: ⏳ bekliyor, ▶ çalışıyor, ✅ bitti, ❌ hata, ■ abort.
3. **ARM** → **▶ KUYRUĞU BAŞLAT**. İşler yukarıdan aşağı sırayla çalışır.
   ⚠ Deney sekmesindeki **▶ START** kuyruğu çalıştırmaz, sadece formdaki tek deneyi çalıştırır.
   Bitişte çıkan "Bitti ✅ … .txt" penceresi sadece bilgidir; işler o anda zaten bitmiştir, Tamam'a basmak
   hiçbir şeyi bekletmez. Kuyrukta ⏳ iş kaldıysa pencere bunu da yazar.
4. **Bir iş hata verir ya da ABORT edilirse kuyruk durur**, sonrakilere geçmez.
   Sorunu düzeltip **Diğer ▾ → Hatalıları tekrar beklemeye al** → tekrar başlat (baştan, yeni dosya).
5. **Kaldığı yerden devam:** yarıda kalan ❌ / ■ ölçümü seç → **Diğer ▾ → Kaldığı yerden devam**. Program
   veri dosyasında kaç nokta olduğunu sayar ve hemen arkasına "↻ Devam" işi ekler. Bu iş aynı ayarlarla,
   **aynı dosyanın sonuna** sonraki noktadan devam eder; önceki noktalara mıknatıs ya da VNA komutu gitmez.
   Kuyruğu başlatınca çalışır. Kullanılamadığı durumlar:
   - Field'da **Adaptive ince adım** açıksa (ince noktalar ilk çalışmanın sonuçlarına göre seçilmişti).
   - Dosyanın herhangi bir noktası yarım yazılmışsa (çökme anında); program dokunmaz, dosyaya elle bakılmalı.
   - Dosya bu ayarlarla uyuşmuyorsa: nokta sayısı, frekans ekseni, deney türü, hedef sırası, trace'ler ya da kayıtlı
     ölçüm ayarları (IFBW, ortalama, güç, sıcaklık) farklıysa. Dosya hiç değişmez, cihaza da komut gitmez.
   - Trace'ler değiştiyse (kolonlar uyuşmaz).
   VNA koptuysa önce **Cihaz → Bağlantıyı kes → Bağlan** ile bağlantıyı yenile.

Düzenleme: çift tık (ayarlar **Deney** sekmesine gelir) → değiştir → **Kuyruk → Diğer ▾ → Seçiliyi formla güncelle**.
**▲ / ▼** sırayı değiştirir. Kuyruk çalışırken düzenlenemez.
Kuyruk diske kaydedilir; GUI kapanıp açılınca geri gelir.

**Planlar:** **Diğer ▾ → Kuyruğu plan olarak kaydet…** kuyruktaki bütün işleri ve adımları bir dosyaya yazar
(`planlar/` klasörü; durumlar ve elle verilmiş dosya adları kaydedilmez). **Diğer ▾ → Plan yükle (sona ekle)…**
o işleri kuyruğun sonuna ⏳ olarak ekler. Her iş eklenmeden önce kontrol edilir; biri hatalıysa hiçbiri eklenmez.
Aynı plan tekrar yüklenirse seri adlarının sonuna saat eklenir (seriler karışmasın).
Aynı ölçüm dizisini haftaya tekrar kurmak ya da plan dosyasını arkadaşınla paylaşmak için.

### Yardımcı adımlar (Kuyruk sayfasının sağı: Adım ekle)

Deney olmayan adımlar; seçili işin arkasına eklenir:

| Adım | Ne yapar |
|---|---|
| **Bekle…** | Verilen dakika kadar bekler. |
| **Sıcaklığa git…** | Setpoint'i yazar, sıcaklık oturana kadar bekler (tolerans/süreler: Ayarlar → Sıcaklık). |
| **Alanı sıfırla** | Bütün eksenleri 0 Oe'ye indirir ve oturduğunu doğrular. |
| **RF kapat** | VNA RF'yi kapatır ve doğrular. |

Örnek gece kuyruğu: `Field @1.65 K` → `Sıcaklığa git 10 K` → `Bekle 30 dk` → `Power @10 K` → `Sıcaklığa git 1.65 K`.
ABORT ve PAUSE adımlarda da çalışır. Adım başarısız olursa (ör. sıcaklık oturmazsa) kuyruk durur.

### Seri üret (iç içe tarama)

Aynı deneyi farklı değerlerle çok kez çalıştırmak için. Ör. 4 sıcaklıkta birer Field sweep:

1. **Deney** sekmesinde Field deneyini hazırla.
2. **Seri üret…** → Parametre 1: **Hedef sıcaklık**, değerler: `1.65, 3, 5, 10`
   (ya da aralık: `2:10:2` = 2, 4, 6, 8, 10).
3. İstersen Parametre 2 ve 3 (sonraki parametre içteki döngü), ör. **RF güç** = `-30, -20`.
   Önizleme kaç iş üretileceğini yazar (en fazla 200).
4. **Seri adı** otomatik gelir (ör. `seri_1015_1430`); istersen değiştir. Aynı ad iki kez kullanılamaz.
5. **OK** → işler kuyruğa eklenir. Kuyrukta başlarında `⟨seri_1015_1430 #3⟩` yazar.

Field / Vector / Theta-Phi'de **Hedef sıcaklık** taranıyorsa mod otomatik **SET_AND_WAIT** yapılır.

Serinin dosyaları seri adını ve sırasını taşır: `YIG-3_seri_1015_1430-03_field_Z_20261015_143200.txt`.
Seri adı, sırası ve değişen ayarlar `_config.json`'a da yazılır.
Çok eksenli Field'de her eksen kendi serisi olur (`seri_1015_1430_Z`, `seri_1015_1430_X`); 3 değer × 3 eksen = 9 iş.

### Seri özeti

**Deney** sekmesi → **📊 Seri özeti…**: kayıt klasöründeki serileri bulur (en yenisi üstte). Seçilen serinin her
ölçümü için rezonansı bulur ve hepsini **tek grafikte üst üste** çizer. Her eğri bir iş, x ekseni o ölçümün kendi
tarama değişkenidir (ör. Bz). Lejantta değişen ayarlar yazar (ör. `Hedef sıcaklık=3, RF güç=-20`).
**Lorentz fit** kutusu rezonansları fit ile bulur (Grafikler sekmesindekiyle aynı).

- **Trace / Rezonans (auto, dip, peak) / f_res, FWHM, Q** seçilebilir.
- **CSV kaydet…** → bütün rezonanslar tek tabloda: `sira, <değişen ayarlar>, x, f0_Hz, FWHM_Hz, Q`.
- Yarıda kalmış (ABORT) ölçümler de, ölçebildiği kadarıyla gösterilir. Rezonansı bulunamayan ya da okunamayan
  dosyalar grafiğin altında ⚠ ile yazılır.
- Ölçüm sürerken de açık kalabilir; yeni biten işler için **↻ Yenile**. **Klasör…** başka bir klasöre bakar.
- Rezonans bulma, Grafikler sekmesindeki ile aynıdır: tek rezonans, medyan baz çizgisi (fit değil).

### Geçmiş sekmesi ve ölçüm notları

**Geçmiş** sekmesi kayıt klasöründeki (ve alt klasörlerindeki) bütün ölçümleri tek tabloda gösterir: tarih, numune,
deney, seri, durum (✅ bitti / ❌ hata / ■ abort), süre, nokta sayısı, notlar, dosya. Sekmeye her geçişte yeniden taranır.

- **Ara** kutusu: numune, not, operatör, tarih… (ör. `YIG-3 kablo` → ikisini de içerenler). Deney ve durum süzgeci.
- Sütun başlığına tıklayınca sıralar. **Çift tık** → ölçüm Veri sekmesinde açılır.
- **Not (sonra)** sütunu: çift tıkla, yaz, Enter. **Ayar notu** = deneyden önce Numune kutusuna yazılan not.
- **Seçilenleri karşılaştır…**: Ctrl / Shift ile birkaç ölçüm seç → rezonansları (f_res / FWHM / Q) tek grafikte
  üst üste (dünkü ve bugünkü ölçüm gibi). Tarama değişkenleri farklıysa grafiğin altında uyarır.
- **Bitince not:** deney ya da kuyruk bitince **tek bir** "Ölçüm nasıldı?" penceresi açılır; kuyruktaki her ölçüm
  için bir kutu. **Kuyruk sırasında hiç sorulmaz**, pencere de hiçbir şeyi bekletmez (gece kuyruğu kimseyi beklemez,
  yeni kuyruk başlatılabilir). Boş bırakılan not yazılmaz; **Sonra** → Geçmiş sekmesinden eklersin.
- Sonuç ve not, veri dosyasının yanındaki `<ad>_sonuc.json`'da durur (klasörü taşısan da veriyle gider).
  Bu özellikten önceki ölçümler **? (eski)** görünür; onlara da not yazabilirsin.
- **Bu ayarlarla tekrar ölç**: seçili ölçümün deney türü ve bütün ayarları Deney formuna gelir (dosya adı boşaltılır,
  seri bilgisi silinir). Formu kontrol et, sonra START ya da kuyruğa ekle.
- **Ayarları karşılaştır…**: Ctrl ile **iki** ölçüm seç → hangi ayarların farklı olduğu yan yana tabloda
  ("dün neden farklı çıktı?").

## 8. Manuel sekmesi (deney yokken)

- **Cihaz testi:** hiçbir ayarı değiştirmeden kontrol eder: attoDRY durumu, hata kodu, quench, sıcaklıklar,
  alan okuması, etkin mıknatıs sınırları (mıknatıs sıcaklığının yanında acil durdurma ve quench eşikleri); VNA kimliği, hata kuyruğu, RF, kaynak gücü; kayıt klasörüne
  yazılabiliyor mu ve boş yer. Her laboratuvar gününün başında bir kez çalıştır.
  (Tek yan etki: VNA hata kuyruğu okunurken boşalır; okunan hatalar listede yazar.)
- **Sample sıcaklığı:** hedef K → setpoint yazılır ve kontrol başlar. Oturmasını beklemez.
- **Vektör mıknatıs:** Bx/By/Bz → **Alanı uygula** (önce sınır kontrolü). **Bütün eksenleri sıfırla** oturana kadar bekler.
- **RF ON / OFF:** geri okuyarak doğrular.
- Her kutunun yanındaki **Şu an** sütunu cihazdan okunan değeri gösterir (2 s'de bir); Ana Sayfa'ya gitmeden bakabilirsin.

## 9. Alarmlar ve kriyostat kayıt defteri

**Kayıt defteri:** bağlıyken deney olsun olmasın her 10 s'de bir (**Kayıt defteri aralığı**)
`kriyostat_log/GÜN.csv` dosyasına sıcaklıklar, alanlar, ısıtıcı, RF ve çalışan iş yazılır.
"Dün gece ne oldu?" sorusunun cevabı buradadır.

**Alarmlar** (**Ayarlar → Alarmlar**). Aktif alarm **Ana Sayfa**'da kırmızı yazar:

| Her zaman alarm | Ayarlanabilir |
|---|---|
| Quench | **Sample maks. (K)**, **Mıknatıs maks. (K)**, **VTI maks. (K)** (None = kapalı) |
| attoDRY hata kodu | **Veri gelmezse alarm**: attoDRY bu kadar süre durum göndermezse |
| attoDRY bağlantısı koptu | **Alarmda ABORT et**: alarmda deneyi ABORT et |

Alarmda: kırmızı ışık + log + (açıksa) bip sesi + Telegram mesajı. **Alarm sesini sustur** yeni bir alarm gelene kadar susturur.

## 10. Telegram (@kubitlab_bot)

Program açıkken bot kendiliğinden çalışır; arayüzde Telegram ayarı **yoktur**. Token ve yetkili kişiler
sadece `lab/gizli.py` dosyasında durur (`TOKEN`, `CHAT_IDS`). Değiştirmek için orayı düzenle.
`gizli.py` **git'e girmez**; depodan yeni indiren `lab/gizli_ornek.py`'yi `lab/gizli.py` olarak kopyalayıp
doldurur. Dosya yoksa ya da token boşsa Telegram kapalıdır, program normal çalışır.

**Yeni kişi eklemek:** o kişi bota herhangi bir mesaj atar → bot ona *"Sohbet id: 123456789"* yazar →
bu sayıyı `lab/gizli.py` içindeki `CHAT_IDS = [...]` listesine ekle → programı yeniden aç.
Listede olmayanların komutları **çalıştırılmaz**.

**Ara rapor:** deney sürerken her deney yarıya (%50) gelince bir kez ve **Ayarlar → Alarmlar → Telegram ara raporu**
kadar saatte bir (varsayılan 2 saat, 0 = kapalı) durum + canlı grafik gelir.

**Kendiliğinden gelen mesajlar** (simülasyonda başında `[SİM]` yazar):

| Ne zaman | Mesaj |
|---|---|
| Deney / kuyruk başlayınca | ▶ iş listesi ve en az süre |
| Kuyrukta her iş bitince | ✅ / ❌ / ■ + süre (tek deneyde sadece son mesaj) |
| Her deney bitince | Ölçüm grafiğinin resmi |
| Hepsi bitince / hata / ABORT | ✅ ya da ❌ + dosya adları ya da hata |
| Alarm başlayınca / bitince | ⚠️ alarm metni / ✅ Alarm bitti |
| Program çöktükten sonra açılınca | ⚠️ önceki deney yarıda kaldı |

**Komutlar** (Telegram'da `/` yazınca liste çıkar):

| Komut | Ne yapar |
|---|---|
| `/durum` | Sıcaklıklar, alan, RF, çalışan iş, adım, kalan süre, alarmlar |
| `/kuyruk` | Kuyruktaki işler ve durumları |
| `/grafik` | Canlı ölçüm grafiğinin resmi |
| `/sicaklik` | Ana Sayfa'daki sıcaklık grafiği (seçili aralıkla) |
| `/log` | Log'un son 30 satırı |
| `/pause` · `/devam` | Duraklat / sürdür |
| `/abort` | Deneyi durdurur: alan 0, RF OFF (onay sormaz) |
| `/sustur` | Alarm sesini susturur |
| `/yardim` | Komut listesi |

**Şimdilik kapalı:** `/pause`, `/devam`, `/abort` ve `/sustur` sistemi değiştirdiği için kapalı; Telegram sadece izleme için. Gönderilirse bot "kapalı" diye cevap verir. Açmak için `lab/notify.py` içinde `ALLOW_WRITE = True` yapılır.

Program açılmadan **önce** gönderilmiş komutlar yok sayılır (sabah açınca dünkü `/abort` çalışmaz).
Deney başlatmak Telegram'dan **yapılamaz**, sadece bilgisayardan, ARM ile.
İnternet yoksa log'a bir kez uyarı düşer; deney etkilenmez, bağlantı gelince bot kendiliğinden devam eder.

## 11. Veri dosyaları

Birden çok tarama içeren ölçüm otomatik olarak işlere bölünür, her tarama kendi dosyasına yazılır:

- **Field:** eksen başına bir iş: `YIG-3_field_Z_tarih.txt`, `YIG-3_field_X_tarih.txt`.
- **Theta-Phi** (θ ve φ ikisi de taranıyorsa): θ başına bir iş: `YIG-3_theta_phi_th30_tarih.txt`. φ sabitse tek dosya kalır.

Elle dosya adı verdiysen adın sonuna eklenir (`olcum_Z.txt`, `olcum_th30.txt`). İşler arasında RF kapanıp açılır,
VNA yeniden ayarlanır ve mod `SET_AND_WAIT` ise sıcaklık yeniden beklenir. **Mıknatıs sıcaklık artışı** sınırı her
işin başından yeniden sayılır. Field her eksenden sonra alanı sıfırlar. Theta-Phi'de **Bitince alanı sıfırla** açıksa
alan her θ'dan sonra 0'a iner ve her θ'a 0'dan çıkılır; kapalıysa alan θ'lar arasında korunur.
Gidiş-dönüş taramaları (ör. `0,10,3000,-10,0`) histerezis bozulmasın diye tek dosyada kalır.

Her deney **Kayıt klasörü** (varsayılan `Belgeler\olcumler`) içine şunları yazar; klasörde sadece ölçüm verisi görünür:

| Dosya | İçerik |
|---|---|
| `<ad>.txt` | Ölçüm verisi; notebook'larla **aynı format**. Her ölçüm noktası = **Nokta sayısı** satır (her frekans bir satır). Her noktadan hemen sonra diske yazılır. |
| `_kayitlar\<ad>_config.json` | O deneyin bütün ayarları. **Dosya → Ayar yükle…** ile geri yüklenebilir. |
| `_kayitlar\<ad>_log.txt` | O deneyin bütün log'u (hatalar dahil). Sorun olursa bu dosyayı gönder. |
| `_kayitlar\<ad>_sonuc.json` | Sonuç, süre ve ölçüm notu; Geçmiş sekmesi bunu okur. |

Ölçümü başka yere taşırken `_kayitlar` klasörünü de taşı; yoksa ayarları ve notu Geçmiş'te görünmez. Eski ölçümlerin
yan dosyaları verinin yanında kalır ve aynı şekilde çalışır.

**Veri** sekmesi: eski bir TXT'yi açar. Altta o dosyanın `_config.json`'u görünür. İki görünüm vardır:

- **Serbest grafik:** X, Y ve renk kolonunu dosyadan seçersin. **X ↔ Y** eksenleri değiştirir. **Harita** seçilen kolonu
  renkle çizer (renk tablosu ve min/max seçilebilir); **Çizgi** tek kesit gösterir, **Kesit** kaydırıcısıyla gezersin.
  Fareyle yakınlaştırılır, sağ tık → **View All** bütün grafiğe döner. **Grafiği kaydet…** PNG ya da PDF yazar.
  **Arka plan çıkar:** trace kolonundan bir referans taramayı çıkarır (ilk tarama, son tarama ya da her frekans
  noktasında bütün taramaların ortancası). Sabit arka plan gider, alanla ya da sıcaklıkla değişen kısım kalır; zayıf
  rezonans haritada belirginleşir. Sadece görüntüyü değiştirir, dosyaya dokunmaz. dB kolonunda fark dB cinsindendir (oran).
  Yeni dosya açınca elle seçtiğin kolonlar korunur; otomatik seçilen kolon yeni dosyanınkine geçer (Z dosyasından X dosyasına `Bz` → `Bx`).
- **Ölçüm noktaları:** canlı ekranla aynı grafikler. **Nokta** kaydırıcısıyla ölçümler arasında gezersin; x ekseni
  otomatik seçilir, listeden değiştirilebilir.

**Dosya → Ayar yükle / kaydet:** bir deneyin ayarlarını JSON olarak sakla, sonra geri yükle.
Eski bir deneyi aynen tekrarlamak için onun `_config.json`'unu yükleyebilirsin, ama içinde o deneyin dosya adı
dolu gelir; tekrar çalıştırmadan önce ****Dosya adı**'ı boşalt** (yoksa "dosya zaten var" der).
Her START'ta ayarlar `last_config.json`'a da yazılır; GUI açılışta bunları geri getirir.

## 12. Sorun giderme

| Belirti | Ne yap |
|---|---|
| Çift tıklayınca hiçbir şey açılmıyor | `gui_error.log`'a bak. Genelde `pip install -r requirements.txt` eksiktir. |
| "PySide6 (Qt) yüklenemedi" / `DLL load failed while importing QtCore: Belirtilen yordam bulunamadı` | Python kurulumu sorunu, kod değil. 1) [Visual C++ Redistributable x64](https://aka.ms/vs/17/release/vc_redist.x64.exe) en son sürümünü kur, yeniden başlat. 2) `python -m pip install --force-reinstall --no-cache-dir PySide6`. 3) Anaconda'daysan python.org Python'u ile dene. |
| Bağlantı hatası | Ağ kablosu / IP. Notebook'lar bu bilgisayardan bağlanabiliyor mu? Notebook'lar şu an açık ve bağlı mı (kapat)? Adresler: **Bağlantı / Çıktı** sekmesi. |
| "Veri dosyası zaten var" | **Dosya adı**'ı boş bırak (otomatik ad) ya da başka ad ver. |
| "Sample temperature outside allowed range" | Sıcaklık hedefte değil. `SET_AND_WAIT` kullan ya da önce Manuel kontrolden sıcaklığa git. |
| "… ekseni sınırını aşıyor" / "Vektör hedef … sınır" | Hedef bir sınırı aşıyor; mesaj hangisi olduğunu söyler (donanım ya da kullanıcı). Kullanıcı sınırıysa büyütebilirsin, donanım sınırı değişmez. |
| Alan oturmuyor (timeout) | **Alan toleransı** çok küçük ya da **Zaman aşımı** kısa olabilir. attoDRY ekranını kontrol et. |
| RF ışığı kırmızı | RF durumu okunamadı. VNA ön panelini kontrol et; gerekirse **Bağlantıyı kes** → **Bağlan**. |
| Ayar kutusu değeri kendi değişti | Değer izin verilen aralık dışındaydı, sınıra çekildi; log'da UYARI yazar. |
| "Zaten açık" penceresi | Program zaten açık (görev çubuğuna bak). Aynı anda tek kopya çalışır. Çoğunlukla: ilk açılış 10–20 sn sürer, açılmadı sanıp tekrar çift tıklanmıştır; bekle, ilk kopya açılır. Hiç pencere görünmüyorsa mesajdaki süreç numarasını Görev Yöneticisi'nde (Ayrıntılar) bulup sonlandır. |
| "VNA ayarı deney sırasında değişmiş" | Biri VNA ön panelinden (ya da notebook'tan) ayar değiştirdi. Ölçüm kaydedilmedi; o ana kadarki veri dosyada. |
| "VNA RF OUTPUT kapalı" | RF deney sırasında kapatılmış. Kim kapattı, kontrol et; deneyi yeniden başlat. |
| "alanı …, hedef … attoDRY'den biri alanı mı değiştirdi?" | Ölçülen alan hedeften çok uzak. attoDRY WebApp'inden müdahale ya da mıknatıs sorunu. |
| "RF OFF doğrulanamadı … Bağlantı yine de bırakılsın mı?" | VNA'ya ulaşılamıyor. **Önce ön panelden RF'nin kapalı olduğunu gör**, sonra Evet. |
| Deney sekmesindeki ön izlemede kırmızı ⚠ | Ayarlarda başlamayı engelleyen bir hata var (sınır, güç, nokta sayısı…); yazan şeyi düzelt. |
| `queue.json okunamadı` | Kuyruk dosyası bozulmuş; eskisi `queue.json.bozuk_…` olarak saklandı, kuyruk boş açıldı. |

### VNA'yı başkalarıyla paylaşmak (LabVIEW vb.)

Aynı VNA'yı başka gruplar LabVIEW ile kullanıyor. Bu program deney başlatırken VNA'yı baştan kurar
(trace'leri siler, frekans/gücü değiştirir); o anda başkası ölçüm alıyorsa işi bozulur. Bunu önlemek için:

- **Başlamadan bakar:** START, KUYRUĞU BAŞLAT ve manuel RF AÇ'tan önce VNA'yı hiçbir ayarı değiştirmeden okur.
  Sürekli tarama açıksa, RF açıksa, başka programın trace'leri varsa ya da ekranda başkasının notu varsa
  **"VNA kullanımda olabilir"** diye sorar (varsayılan: Hayır). Önce kullanan kişiye sor.
- **Ekrana not yazar:** deney / kuyruk boyunca VNA'nın ekran başlığında `KULLANIMDA mert@LABPC Field 20.10 14:05`
  yazar (Operatör adı, yoksa Windows kullanıcısı @ bilgisayar). VNA başına gelen de görür; başka bir bilgisayardaki
  bu program da okur ve uyarır. İş bitince ya da Bağlantıyı kes'te not kalkar. Program çökerse not kalabilir;
  üstündeki tarih/saat eski olduğunu gösterir.
- **Deney boyunca kilitler** (Ayarlar → Bağlantı / Çıktı → **VNA'yı deney boyunca kilitle**, varsayılan açık):
  VISA kilidiyle LabVIEW'in komutları reddedilir, ölçümün bozulmaz. Ağ geçidi kilidi desteklemiyorsa log'a yazar,
  kilitsiz devam eder. Kilit başkasındaysa deney başlamaz.
- **Kuyrukta işler arasında** tekrar bakar: o arada biri VNA'yı aldıysa onun trace'leri silinmesin diye kuyruk durur.
- **Deney ortasında** biri ayarları değiştirirse (her ölçümde kontrol edilir) deney güvenli şekilde durur;
  mesajda ekrandaki not ya da "LabVIEW / ön panel olabilir" yazar, Telegram'a da gider.
- **Bağlıyken ama boştayken** 15 saniyede bir bakar: VNA başka biri tarafından değiştirildiyse ekranda bildirim
  çıkar (programı bekletmez) ve Telegram'a mesaj gider ("VNA'yı başka biri kullanmaya başladı").
- **Ana Sayfa → VNA paneli:** 🟢 Serbest / 🟠 Başkası kullanıyor olabilir (nedenleriyle) / 🟢 Bizde: deney sürüyor;
  altında merkez frekans, span, nokta, güç, RF, sürekli tarama, trace'ler, ekran notu ve son kontrol saati.
- **attoDRY de izlenir:** deney yokken **sample setpoint**'i ya da **X/Y/Z alan hedefi** dışarıdan değişirse
  (attoDRY WebApp'i, LabVIEW, notebook, başka bir bilgisayardaki bu program) aynı şekilde bildirim + Telegram.
  Bu programın kendi komutlarından sonraki 10 saniye sayılmaz (kendi değişikliğimiz 'dışarıdan' sanılmasın).
- **Bağlantıyı kes** ön paneli de serbest bırakır (Remote kilidi kalkar), VNA başındaki kişi düğmeleri kullanabilir.

LabVIEW tarafı bu notu okumaz; onlara VNA ekranındaki **KULLANIMDA** satırına bakmalarını söyle.

## 13. Güvenlik kuralları: özet

- **Mıknatıs donanım sınırları her zaman korunur** (X/Y 1 T, Z 9 T, vektör 1 T); istersen Ayarlar → Mıknatıs'ta
  daha küçük sınır ver.
- **Mıknatıs sıcaklığı 7.0 K'yi geçerse** deney her durumda durur (quench ~7.9 K). **Mıknatıs maks. sıcaklık**
  ayarı bundan küçük olmalı. Bütün deneylerde; rampa, bekleme ve duraklama sırasında
  da en çok 2 s'de bir bakılır (tepki ~3 s + cihazın cevabı). VNA sweep'i bölünemez: sweep'ten hemen önce ve hemen sonra bakılır,
  sweep sırasında ihlal olduysa o nokta kaydedilmez. attoDRY durumu 15 s'den eskiyse, sıcaklık eksik ya da geçersizse
  (NaN, sonsuz) deney durur. Güvenli kapanışta bu denetim alanı sıfıra indirmeyi engellemez.
- **Alan rampası** Alan rampa hızıyla (varsayılan 40 Oe/s): bekleme süresi otomatik uzar (9 T'den sıfıra ~40 dk; zaman aşımı = ayar + rampa x 1.5).
- **ARM** her başlatmadan sonra kendiliğinden kalkar; her deney bilinçli olarak başlatılır.
- Deney nasıl biterse bitsin (normal / hata / ABORT): **önce RF kapanır**, sonra alan iner. Normal bitişte Field her
  zaman, Vector ve Theta-Phi **Bitince alanı sıfırla** açıksa (varsayılan açık) sıfırlar. Hata ve ABORT'ta deney mıknatısa
  komut gönderdiyse alan bu ayardan bağımsız sıfırlanır. Power ve Temperature mıknatısa komut göndermez, alana dokunmaz.
- Yarıda kalan **Temperature** taramasında **Bitince geri dön** açıksa setpoint Dönüş sıcaklığına yazılır (beklemeden).
  Yazılamazsa log'a uyarı düşer; bu, kuyruğu "güvensiz" saydırmaz (mıknatıs güvenliği değil).
- Güvenli kapanış sırasında basılan **ABORT kaybolmaz**: iş normal bittiyse bile kuyruk durur.
- **RF kapanışı ya da alan sıfırlaması doğrulanamazsa iş başarılı sayılmaz:** kuyruk durur, başarı bildirimi gitmez, program
  sonraki açılışta güvenli kapanış önerir. Bu durumda VNA ve attoDRY ön panellerini kontrol et.
- **RF ayarlar doğrulandıktan sonra açılır.** Kurulum boyunca RF kapalıdır; güç ya da başka bir ayar okunan değerle
  uyuşmazsa RF hiç açılmaz. State dosyası RF'yi ya da sürekli taramayı açmışsa hemen kapatılır.
- **Alan komutundan önce mıknatıstaki güncel hedefler okunur.** Biri WebApp'ten ya da LabVIEW'den hedefi değiştirdiyse
  deney durur; sınır kontrolü eski bir hedef birleşimiyle yapılmaz. Rampanın bütün yolu baştan denetlenir: yolda vektör
  sınırı aşılacaksa (ör. Z 1 T'nin üstündeyken X istemek) rampa hiç başlamaz, önce Z'yi indir.
- **Ölçüm sırasında trace'in S-parametresi değişirse** (ad ve format aynı kalsa bile) nokta kaydedilmez, deney durur.
- **Ayarlar arayüzden bağımsız denetlenir:** elle düzenlenmiş JSON, plan ya da kuyruk kaydındaki aralık dışı değer (ör. 399 K,
  kararlılık sayısı 0) cihaza komut gitmeden reddedilir. Sıcaklık hedefi her yerde 1.3–300 K.
- **PAUSE'da RF açık kalır.** Uzun duraklama gerekiyorsa ABORT et.
- **Notebook'larla aynı anda bağlanma.** Program bunu engelleyemez; ama ölçüm sırasında VNA ayarı ya da
  mıknatıs alanı dışarıdan değişirse fark eder ve deneyi durdurur (veri yanlış kaydedilmez).
- **Başlamadan kontrol:** sınırları aşan bir hedef, güç sınırının üstünde RF, 0 nokta, seçilmemiş trace,
  1.3–300 K dışında sıcaklık gibi hatalar START'tan / kuyruğa eklemeden önce yakalanır; saatlerce sıcaklık
  bekledikten sonra hata almazsın. Kuyruktaki her iş başlamadan önce de yeniden kontrol edilir.
- **Elle düzenlenmiş / bozuk ayar dosyaları:** `queue.json`, plan, hazır ayar ya da `_config.json` içinde bir
  değerin tipi yanlışsa (ör. `"points": 2.5`, `"averaging_on": "false"`, `NaN`) iş başlamadan reddedilir ve
  hangi ayar olduğu yazılır. `"false"` metni yanlışlıkla "açık" sayılmaz.
- **Manuel alan ve sıcaklık** komutları onay sorar (yanlış yazılan 50000 Oe ya da 165 K'ye karşı).
- **Ondalık ayırıcı:** sayı kutularında nokta kullan (`12.8175`). **Seri üret**'teki değer listelerinde virgül
  AYIRICIDIR: `2,5` iki değer demektir (2 ve 5), 2.5 değil; önizlemedeki iş sayısına bak.
- **Eski ölçüm dosyalarının üzerine hiçbir zaman yazılmaz** (veri, `_config.json`, `_log.txt`).
- Deney sürerken **Windows uyku moduna geçmez** (ekran kapanabilir). Dizüstünde kapağı kapatma; gece
  kuyruğundan önce Windows Update'in yeniden başlatmasını ertele.
- Kısa bir ağ kopmasında attoDRY durumu 3 kez denenir; ancak sonra deney durur.
- **Çökme sonrası kurtarma:** program deney sürerken kapanırsa (çökme, elektrik kesintisi, görev yöneticisi),
  bir sonraki açılışta uyarır ve **Bağlan + güvenli kapanış yap** önerir: RF OFF, bütün eksenler 0 Oe, doğrulama.
  Yarıda kalan kuyruk işi ❌ olarak işaretlenir (veri dosyasında o ana kadarki noktalar durur).
  Gerçek cihaz modunda yarıda kalan bir deney, simülasyon modunda açınca kurtarılmaz; o modda açman istenir.
- Bir şey ters giderse: **ABORT** → log'u oku (Ayarlar → Log) → attoDRY ve VNA ön panellerini kontrol et.

### Ağ güvenliği

- **attoDRY bağlantısı şifresizdir:** varsayılan adres `http://192.168.1.1`, komutlar ve ölçümler Socket.IO ile açık gider.
  VNA'nın VISA bağlantısı da şifrelenmez ve bu program iki cihazda da kimlik doğrulaması yapmaz. Aynı ağa erişen biri
  komut gönderebilir ya da trafiği okuyabilir.
- **Güven sınırı ağın kendisidir.** Cihazları erişimi kontrollü, ayrı bir lab ağında tut; dışarıdan erişim gerekiyorsa VPN
  kullan. Cihazları herkese açık ağa bağlama.
- **HTTPS varsayma:** attoDRY'nin ya da VNA'nın güvenli bir bağlantı sunup sunmadığı doğrulanmadı. Üreticiden öğrenmeden
  adresi `https` yapma; sertifika doğrulamasını kapatarak çözüm üretme. Bu, yazılımla çözülen bir konu değil, ağ altyapısı
  gereksinimidir.

## 14. Küçük kolaylıklar

**Tema** (**Ayarlar → Görünüm**): Sistem / Koyu / Açık / OLED. Programı kapatıp açınca uygulanır.
Sistem, Windows'un koyu/açık ayarına uyar; OLED tam siyah zemindir. Seçim o bilgisayara kaydedilir (`pencere.ini`).
Durum ışıkları, START/ABORT ve kriyostat şeması her temada aynı renktedir.

**Dil / Language** (aynı yerde): English (varsayılan) / Türkçe. Programı kapatıp açınca uygulanır.
Çeviriler `lab/ceviri.py` dosyasındaki sözlükte. Sözlükte olmayan bir metin ekranda Türkçe kalır; program bozulmaz.
Veri dosyaları, `_config.json`, kuyruk ve Telegram mesajları dilden bağımsızdır (Türkçe kalır).

**Ayar formu**
- Her ayarın yanındaki mavi **?** → ne işe yaradığı, aralığı ve JSON'daki iç adı (ör. `target_temp_k`).
- Varsayılandan **farklı** bir ayarın adı **sarı** olur, yanında **↺** çıkar; ↺ o ayarı varsayılana döndürür.
  Bir şeyi değiştirip unuttuysan sarı adlar ele verir.
- Hatalı yazılan kutu (ör. sayı yerine harf) hemen **kırmızı çerçeve** alır; ipucunda hatanın ne olduğu yazar.
- **Sıcaklık modu** açılır liste (SET_AND_WAIT / CHECK_ONLY).

**Ön izleme** (Deney sekmesi, sağda): `312 nokta · en az ≈ 2 sa 40 dk · ~45 MB · dosya adı`.
Süre **en az** süredir: alan rampası (Alan rampa hızıyla) dahildir, ama sıcaklığın oturması bilinmediği için gerçek süre daha uzun olabilir.
Kuyruk sekmesinde de bekleyen işlerin toplam süresi ve tahmini bitiş saati yazar.

**Numune / Operatör / Not** (formun üstünde): `_config.json`'a ve deney log'una yazılır; numune adı
otomatik dosya adının başına eklenir (`YIG-3_field_20261008_143000.txt`).

**Hazır ayarlar**: formu hazırla → **Kaydet…** → ad ver (ör. "12 GHz standart"). Sonra açılır listeden
seçince form (deney türü dahil) dolar; numune / operatör / not değişmez. Dosyalar `hazir_ayarlar/` klasöründe.

**Deney bitince**: pencere görev çubuğunda yanıp söner, bip sesi çalar. **📂 Klasörü aç** ve
**📈 Veri sekmesinde aç** son ölçüm dosyasına götürür. Deney sürerken pencere başlığında ilerleme yazar
(`[45%] Field | …`), görev çubuğundan bile görünür.

**Görüntüleyici**: **Son dosyalar ▾** menüsü son açılan 15 dosyayı tutar.

**Disk kontrolü**: başlamadan önce kayıt klasöründe yer yetecek mi bakılır; yetmeyecekse deney/kuyruk başlamaz.

**F12 = ABORT**: onay sormaz, hangi pencere öndeyse (görüntüleyici dahil) çalışır.

**Kısayollar**: Ctrl+O ayar yükle, Ctrl+S ayar kaydet.

**Pencere boyutu ve konumu** kapanışta hatırlanır (`pencere.ini`).

**Sürüm kontrolü** (üst şeritte, mod etiketinin yanında): açılışta ve sonra 3 saatte bir GitHub'a bakar.
`Sürüm a1b2c3d: güncel ✓` (yeşil) ya da `⬆ Güncelleme var (3 yeni değişiklik)` (turuncu; ilk görüldüğünde
ne değiştiğini listeleyen bir pencere de açılır). Tıkla: ayrıntı + yeniden kontrol. Sadece bakar, kodu değiştirmez:
güncellemek için programı kapat → `GIT_GUNCELLE.bat` → yeniden aç. Klasör ZIP ile indirildiyse ya da internet /
GitHub girişi yoksa gri "kontrol edilemedi" yazar; program normal çalışır.
