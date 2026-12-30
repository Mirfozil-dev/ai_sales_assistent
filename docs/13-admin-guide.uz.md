# 13. Administrator yo‘riqnomasi va pilot

Egasi, administratorlar va operatorlar uchun qisqa amaliy qo‘llanma: bot bilan qanday ishlash, uzilishlarda nima qilish va pilotni qanday o‘tkazish. Barcha amallar — faqat Telegram-bot orqali; alohida veb-panel yo‘q.

> Ruscha versiya: [13-admin-guide.md](13-admin-guide.md).

## 1. Rollar va ruxsatlar

| Rol | Nima qila oladi |
|---|---|
| **Owner** | Hammasi: administratorlar, buyurtmalar, yordam, katalog, yetkazib berish, kalendar, bugungi sharbat, bilimlar bazasi, tizim holati |
| **Admin** | Administratorlarni boshqarishdan tashqari hammasi: buyurtmalar, yordam, katalog, yetkazib berish, kalendar, sharbat, bilimlar bazasi, tizim holati |
| **Operator** | Faqat o‘ziga tayinlangan buyurtmalar va murojaatlar: ko‘rish, tayinlangan buyurtmaning tayyorlash/berish holatlarini yuritish, yordamda javob berish |

- Ruxsat faqat `admin_users` dagi faol yozuvlarga ega shaxslarda bor. Noma’lum Telegram ID huquqqa ega emas; boshqa joyga uzatilgan tugma ham huquq bermaydi — `from.id` tekshiriladi. Har qanday amal qo‘shimcha ravishda serverda DB dagi rol bo‘yicha tekshiriladi, hatto tugma chatda qolib ketgan bo‘lsa ham.
- Birinchi egasi ishga tushishda `BOOTSTRAP_OWNER_TELEGRAM_ID` dan `ru` tili bilan yaratiladi. Administrator interfeysi tili uning kartochkasida saqlanadi va mijoz tiliga bog‘liq emas.
- **O‘z interfeys tilingizni almashtirish:** `/admin` → **Til** → **O‘zbekcha** / **Русский** / **English** / **العربية** ni tanlang. Menyu darhol tanlangan tilga o‘tadi; tanlov har qanday rol (Owner, Admin, Operator) uchun mavjud, `admin_users.language_code` da saqlanadi va auditga yoziladi (`admin.update_language`). O‘zbek tili ro‘yxatda birinchi turadi.
- **Owner administrator qo‘shadi:** `/admin` → **Administratorlar** → **Administrator qo‘shish** → Telegram ID → ism → rol → til. Xuddi shu yerda — rolni, ismni, tilni o‘zgartirish, faolsizlantirish/faollashtirish. Oxirgi faol Owner ni faolsizlantirish mumkin emas.
- Barcha o‘zgarishlar muallif va sabab bilan `admin_audit_log` ga yoziladi.

## 2. Admin panelga kirish

- `/admin` buyrug‘i (bot bilan shaxsiy chatda) — huquqlar bo‘yicha bo‘limlarning bosh menyusi. Mijoz tili tanlanmagan bo‘lsa ham ishlaydi: administratorning kartochkasidagi o‘z tili bor.
  - **Owner:** **Buyurtmalar**, **Murojaatlar**, **Katalog**, **Yetkazib berish**, **Kalendar**, **Bugungi sharbat**, **Bilimlar bazasi**, **Tizim holati**, **Administratorlar**, **Til**.
  - **Admin:** **Administratorlar** dan tashqari barcha bo‘limlar (jumladan **Til**).
  - **Operator:** faqat **Buyurtmalar** (o‘ziga tayinlanganlari), **Murojaatlar** (o‘ziga tayinlanganlari) va **Til**.
- Rol menyusida bo‘lim bo‘lmasa ham, amal server tomonidan «Bu amal uchun ruxsat yo‘q.» deb rad etiladi.
- `/admin health` (yoki **Tizim holati** tugmasi) — tizim holati surati (faqat Owner/Admin).
- Admin menyusidagi **Yopish** tugmasi menyu xabarini chatdan o‘chiradi. Bo‘limlar orasida o‘tganda bot yangi xabar yuboradi; tugmali eski xabarlar chat tarixida qoladi.
- Ma’lumot allaqachon o‘zgargan bo‘lsa (buyurtma yangilangan, murojaat yopilgan, tugma boshqa kartochkadan), bot «Tugma eskirgan. Menyuni qaytadan oching.» yoki «Bu amal uchun ruxsat yo‘q.» ogohlantirishi bilan javob beradi va ma’lumotni o‘zgartirmaydi — kartochkani menyudan yoki **Yangilash** tugmasi bilan qaytadan oching. Buyurtma amallari tugmalari bir martalik bo‘lib, ko‘rsatilgan chatga bog‘langan.

## 3. Buyurtmalar bilan kundalik ishlash

1. Yangi buyurtma Owner/Admin chatiga xabar bo‘lib keladi (`orders.view_all` yoki `orders.review` huquqi bor faol administratorlar; Operator xabar olmaydi). Ochish: `/admin` → **Buyurtmalar** → buyurtma kartochkasi. Ro‘yxatda — so‘nggi 15 ta buyurtma; kartochkadagi **Yangilash** tugmasi uning holatini qayta o‘qiydi.
2. **Tarkib, sana, qabul qilish usuli, geolokatsiya va mijoz kontaktlarini tekshiring.** Kartochkada «Mijoz kontakti» bloki bor: aloqa uchun telefon (mijoz uni «Kontaktni yuborish» tugmasi yoki matn bilan yuborgan) va Telegram — ism bilan `@username` havolasi, username bo‘lmasa — raqamli Telegram ID (kontakt saqlanmagan eski buyurtmalarda Telegram mijoz profilidan olinadi). Yetkazib berish koordinatalari kartochkada **Xaritada ochish** (Google Maps) havolasi bilan ko‘rsatiladi. Buyurtma tarkibini administrator o‘zgartirmaydi — faqat mijoz.
3. **Yetkazib berish:** yetkazib berishli har qanday buyurtma uchun **Yetkazib berish narxini belgilash** ni bosing, EGP da summa (nuqtadan keyin ikki xona) va majburiy sabab/izohni kiriting. Nasr City uchun taxminiy «100.00 EGP» — bu faqat mijozga maslahat, jami summaga kirmaydi. Narx belgilanmaguncha tasdiqlash bloklangan («Avval yetkazib berish narxini va sababini kiriting — aks holda buyurtmani tasdiqlab bo‘lmaydi.»). Olib ketish har doim bepul, u bo‘yicha jami allaqachon yakuniy.
4. **Buyurtmani tasdiqlang yoki rad eting.** **Tasdiqlash** mijozga **Qabul qilish** / **Rad etish** tugmalari bilan yakuniy shartlarni yuboradi; **Rad etish** mijozga ketadigan sababni talab qiladi. Buyurtma tekshiruv yoki mijoz javobini kutayotganda sana va sharbat qoldig‘i band qilinadi; rad etilganda, voz kechilganda yoki bandlik muddati tugaganda ular bo‘shatiladi.
   - Mijoz shartlarni hali qabul qilmagan bo‘lsa-yu, ularni o‘zgartirish kerak bo‘lsa, **Qayta ko‘rib chiqish** ni bosing — buyurtma «Administrator tekshiruvida» holatiga qaytadi, mijozga «… buyurtmasining shartlari administrator tomonidan o‘zgartirildi. Yangi tasdiqlashni kuting.» xabari keladi, shundan keyin yetkazib berish narxini/qabul qilish usulini o‘zgartirib, qayta tasdiqlash mumkin.
5. **Ijrochini tayinlang** — **Ijrochini tayinlash** tugmasi (ijrochi hali yo‘q bo‘lsa) yoki **Ijrochini o‘zgartirish**. Nomzodlar — buyurtmalarga kirish huquqi bor faol administratorlar (Owner, Admin, Operator). Tayinlash faqat Owner/Admin uchun (`orders.assign` huquqi) «Administrator tekshiruvida» dan «Yetkazib berilmoqda» gacha bo‘lgan holatlarda mavjud; tayinlangan shaxs xabar oladi. **Ishga olish** tugmasi buyurtmani darhol sizga tayinlaydi (bu ham faqat Owner/Admin).
6. **Tayyorlash/berish holatlarini yuriting** (Owner/Admin, shuningdek buyurtmaga tayinlangan Operator; `orders.update_status` huquqi). Kartochkada faqat ruxsat etilgan keyingi qadam tugmalari ko‘rinadi:
   - **Tayyorlashni boshlash** — tasdiqlangan buyurtma (`confirmed` → `in_preparation`);
   - **Buyurtma tayyor** — (`in_preparation` → `ready`);
   - **Yetkazib berishga topshirish** — faqat yetkazib berishli buyurtmada (`ready` → `out_for_delivery`);
   - **Buyurtma topshirildi** — faqat olib ketishda (`ready` → `completed`);
   - **Yetkazib berildi** — faqat yetkazib berishda (`out_for_delivery` → `completed`).

   Olib ketishli buyurtmada «Yetkazib berilmoqda» qadami yo‘q, yetkazib berishli buyurtmada esa «Tayyor» dan to‘g‘ridan-to‘g‘ri yakunlash mumkin emas.
7. **To‘lov faqat naqd pul bilan.** **To‘langan deb belgilash** tugmasi Owner/Admin ga faqat «Tayyor», «Yetkazib berilmoqda» yoki «Yakunlangan» holatlarida va to‘lov hali belgilanmagan bo‘lsa ko‘rinadi; undan oldin bosishga bot ruxsat bermaydi («To‘lovni faqat buyurtma tayyor bo‘lgandan yoki naqd pul olingandan keyin belgilash mumkin.»). **Pulni qaytarish** — faqat Owner/Admin va faqat «To‘langan» dan keyin, majburiy sabab bilan («Pulni qaytarish faqat «to‘langan» belgisidan keyin mumkin.»). To‘lov holati buyurtma holati o‘zgarganda avtomatik o‘zgarmaydi; har bir o‘zgarish to‘lov tarixiga yoziladi.
8. **Bekor qilish** — faqat Owner/Admin, sabab bilan va faqat «Administrator tekshiruvida», «Tasdiqlashingiz kutilmoqda», «Tasdiqlangan», «Tayyorlanmoqda», «Tayyor» holatlarida. Allaqachon yetkazib berishga topshirilgan yoki yakunlangan buyurtmani bekor qilib bo‘lmaydi. Kalendar yoki sharbat qoldig‘i o‘zgarganda mavjud buyurtmalar bekor qilinmaydi.

### Buyurtma kartochkasi tugmalari

| Tugma | Qachon paydo bo‘ladi | Kim ko‘radi |
|---|---|---|
| **Tasdiqlash**, **Rad etish** | «Administrator tekshiruvida» holati | Owner/Admin |
| **Qayta ko‘rib chiqish** | «Tasdiqlashingiz kutilmoqda» holati | Owner/Admin |
| **Tayyorlashni boshlash**, **Buyurtma tayyor**, **Yetkazib berishga topshirish**, **Yetkazib berildi**, **Buyurtma topshirildi** | mos ruxsat etilgan keyingi holat | Owner/Admin; Operator — faqat o‘ziga tayinlangan buyurtmada |
| **Ijrochini tayinlash** / **Ijrochini o‘zgartirish**, **Ishga olish** | «Administrator tekshiruvida» dan «Yetkazib berilmoqda» gacha | Owner/Admin |
| **Yetkazib berish narxini belgilash**, **Yetkazib berishni o‘zgartirish** | «Administrator tekshiruvida» holati, yetkazib berishli buyurtma | Owner/Admin |
| **Izoh** | har doim | kartochkaga kirish huquqi bor barcha |
| **To‘langan deb belgilash** | «Tayyor», «Yetkazib berilmoqda» yoki «Yakunlangan»; to‘lov hali belgilanmagan | Owner/Admin |
| **Pulni qaytarish** | to‘lov belgilangan | Owner/Admin |
| **Buyurtmani bekor qilish** | yetkazib berishga topshirilgunga qadar va yakunlanmagan | Owner/Admin |
| **Yangilash**, **Orqaga**, **Administrator menyusi** | har doim | kartochkaga kirish huquqi bor barcha |

- **«Yetkazib berishni o‘zgartirish»** yetkazib berish zonasini o‘zgartirish yoki yetkazib berishni olib ketishga o‘tkazish imkonini beradi (faqat «Administrator tekshiruvida» holatida), majburiy sabab bilan. O‘tkazilgandan keyin olib ketish bepul bo‘ladi; o‘zgartirishdan keyin buyurtmani yana tasdiqlash kerak. Teskari o‘tish (olib ketish → yetkazib berish) bu tugma orqali mumkin emas: bot «Olib ketishdan yetkazib berishga o‘tish faqat mijoz yangi geolokatsiya yuborgandan keyin mumkin.» deb javob beradi — yetkazib berish uchun mijoz yangi buyurtma rasmiylashtirishi kerak, joriysini esa rad etish yoki bekor qilish lozim.
- **«Izoh»** — buyurtmaga ichki izoh (1000 belgigacha), mijozga yuborilmaydi.
- Administratorning barcha amallari (tasdiqlash, rad etish, holatni o‘zgartirish, tayinlash, to‘lov, qaytarish, bekor qilish, katalog/yetkazib berish/kalendar/sharbat/bilimlar bazasi/administratorlar tuzatishlari) muallif va vaqt bilan `admin_audit_log` ga yoziladi; sabablar va izohlar buyurtmada saqlanadi.

## 4. Yordam va human takeover

- Mijoz **Yordam** ni bosadi, `/support` yuboradi yoki erkin matnda operatorni chaqirishni so‘raydi (AI `operator` intentini aniqlaydi) → murojaat yaratiladi (yoki shu suhbat bo‘yicha mavjud ochiq murojaat qayta ochiladi), suhbat operator rejimiga (`human`) o‘tadi, administratorlar xabar oladi. Bu rejimda bot jim turadi va AI ni chaqirmaydi; mijozning kiruvchi xabarlari va geolokatsiyasi administratorlarga uzatiladi (matnsiz ilovalar — «Matnsiz xabar» sifatida).
- `/admin` → **Murojaatlar**: ochiq murojaatlar ro‘yxati (so‘nggi 15 ta; Owner/Admin hammasini ko‘radi, Operator — faqat o‘ziga tayinlanganlarni). Murojaat kartochkasida:
  - **Suhbatni olish** — murojaatni o‘zingizga biriktirish va suhbatni operator rejimiga o‘tkazish; Owner/Admin uchun murojaat hech kimga biriktirilmaguncha mavjud. Murojaatni boshqa administrator olgan bo‘lsa, bot «Murojaatni allaqachon boshqa administrator olgan.» deb javob beradi;
  - **Javob berish** — keyingi matningiz mijozga bot nomidan ketadi; javob sessiyasi 15 daqiqa yashaydi (bekor qilish — **Javobni bekor qilish**). Boshqa murojaat bo‘yicha javobingiz allaqachon boshlangan bo‘lsa, bot uni almashtirishni taklif qiladi; javob matni — 4096 belgigacha. Owner/Admin uchun, shuningdek murojaat o‘ziga tayinlangan bo‘lsa Operator uchun mavjud;
  - **Botga qaytarish** — suhbatni avtomatik javoblarga (tugmalar, AI) qaytarish: murojaat «Mijoz javobini kutmoqda» holatida ochiq qoladi, mijozning yangi xabari uni yana ishga o‘tkazadi. Tayinlangan administrator va Owner/Admin uchun mavjud;
  - **Murojaatni yopish** — murojaatni yopish va suhbatni botga qaytarish; mijoz keyingi murojaatida yangi murojaat ochiladi;
  - **Yangilash** va **Ro‘yxatga** — kartochkani qayta o‘qish yoki murojaatlar ro‘yxatiga qaytish.
- Operator faqat o‘ziga tayinlangan murojaatlarni ko‘radi va ular bo‘yicha javob bera oladi. Administratorning shaxsiy kontaktlari mijozga oshkor qilinmaydi: javob bot nomidan ketadi.
- Operator rejimida mijoz tugmalari ishlamaydi — bosilganda bot «Suhbatni operator yuritmoqda.» deb javob beradi. Mijozni tugmalar va AI ga faqat administrator **Botga qaytarish** yoki **Murojaatni yopish** tugmasi bilan qaytaradi; AI mijozning roziligi hisobga olingan holda yana mavjud bo‘ladi.

## 5. Katalog, yetkazib berish, kalendar, sharbat, bilimlar bazasi

- **Katalog:** mahsulotlar ro‘yxati; kartochkada — narx, paket hajmi, minimal, miqdor qadami, tayyorlash muddati (`lead_time_days`), «Bugungi qoldiq» va «Faollikni almashtirish» tugmalari, 4 tilga tarjimalar (nomi, qisqa nomi, tavsifi, o‘lchov birligi). Qiymatlar mos bo‘lishi kerak (qadam paketga karrali va undan kichik emas, minimal esa qadamga karrali), barcha 4 tilga tarjimalarsiz mahsulotni yoqib bo‘lmaydi.
- **Yetkazib berish:** Nasr City bo‘yicha taxminiy narx (faqat mijozga maslahat, jami summaga kirmaydi; tariflar tarixi saqlanadi), olib ketish manzili va vaqti. Alohida «Sozlamalar» bo‘limi yo‘q — bularning barchasi shu yerda.
- **Kalendar** (`Africa/Cairo`, oraliqlarsiz): sanani ochish/yopish, kunlik buyurtmalar limiti, mahsulot limitlari (samsa — dona, sharbat — litr), qabul muddati (masalan, `20:00` yoki olib tashlash uchun `-`), izoh, «Butun oyni ochish» (darhol kunlik buyurtmalar limiti bilan). Limitni allaqachon band qilinganidan pastga tushirish buyurtmalarni bekor qilmaydi va ogohlantirish ko‘rsatadi; faol buyurtmalari bor sanani yopish tasdiqlashni talab qiladi; oldindan buyurtma gorizontidan tashqaridagi sanalar ochilmaydi.
- **Bugungi sharbat:** faqat joriy ish sanasi `Africa/Cairo`; «Mavjudlikni ochish» / «Mavjudlikni yopish», «Litrlar miqdorini o‘zgartirish», faol buyurtmalar qancha band qilgani va qancha bo‘shligi ko‘rinadi. Miqdorni band qilinganidan pastga tushirish tasdiqlashni talab qiladi va mavjud buyurtmalarni bekor qilmaydi. O‘tgan va kelgusi sanalarga bugungi qoldiq ochilmaydi — kelgusi sanalar oldindan buyurtma sifatida ketadi.
- **Bilimlar bazasi:** FAQ yozuvlari (kalit, kategoriya, tartib, 4 tilga tarjimali savol va javob). Yangi yozuv o‘chirilgan holda yaratiladi; uni faqat barcha tillarga tarjimalar bo‘lsa yoqish mumkin. Narxlar, valyutalar va qiymat haqidagi so‘zlar bo‘lgan matnlarni saqlab bo‘lmaydi — narxlarni faqat tizim belgilaydi. AI ga faqat narxsiz faol yozuvlar tushadi; bilimlar bazasida shaxsiy ma’lumotlar va tasdiqlanmagan faktlarni chop etmang. 4 tildagi 22 ta tekshirilgan FAQ dan iborat boshlang‘ich to‘plam `scripts/seed_knowledge.py` skripti bilan yuklanadi; qayta ishga tushirilganda u to‘plamdagi kalitli yozuvlarni yangilaydi (`app/domain/knowledge/seed_data.py`), shuning uchun bunday yozuvlarni «Bilimlar bazasi» bo‘limida qo‘lda tahrirlash bekor qilinadi — o‘z savollaringiz uchun yangi kalit bilan yozuv yarating.

## 6. Tizim holati va rubilniklar

`/admin health` (`settings.manage` huquqi, faqat Owner/Admin) ko‘rsatadi: AI yoqilganmi, faol AI provayderlari va zanjir versiyasi, qaysi provayderlar sozlanmagan, provayderlar bo‘yicha kunlik byudjet qoldig‘i, limitlar (provayderga sutkasiga so‘rovlar, daqiqada, taymaut, mijoz limitlari, ogohlantirish oynasi), ochiq saqlagichlar, AI bo‘yicha oxirgi xatolar (provayder, model, status, kod, vaqt — so‘rov matnisiz), outbox xatolari (`failed`/`undeliverable`/`uncertain`), 1 GB dan DB hajmi, faol bandliklar, ish sutkasidagi buyurtmalar soni va `orders_paused`. Sanalar — `kk.oo.yyyy ss:mm (Africa/Cairo)` formatida. Yangilash — **Yangilash** tugmasi bilan.

**«Buyurtmalarni to‘xtatish» rubilnigi (`orders_paused`)** — Render/Neon bilan muammolar, limitlar oshib ketishi yoki to‘lov xatolarida. Menyuda alohida tugma hozircha yo‘q: egasi sozlamani Neon Console → SQL Editor da o‘zgartiradi:

```sql
-- Yangi buyurtmalarni qabul qilishni to‘xtatish (mavjud buyurtmalar va yordam ishlaydi)
INSERT INTO business_settings (key, value, updated_at)
VALUES ('orders_paused', 'true'::jsonb, now())
ON CONFLICT (key) DO UPDATE SET value = 'true'::jsonb, updated_at = now();

-- Tanaffusni bekor qilish
UPDATE business_settings SET value = 'false'::jsonb, updated_at = now()
WHERE key = 'orders_paused';
```

O‘zgartirgandan keyin `/admin health` ni tekshiring: «Buyurtmalarni qabul qilish» qatorida «TO‘XTATILGAN (orders_paused)» yoki «ochiq» ko‘rinishi kerak. Mijoz buyurtma bermoqchi bo‘lganda vaqtinchalik tanaffus haqida xabar ko‘radi.

**AI rubilniklari (Render → Environment):**
- `AI_PROVIDER_CHAIN` dan provayderni olib tashlash (masalan, `gemini,openrouter` qoldirish) va kerak bo‘lsa `AI_PROVIDER_CHAIN_VERSION` ni oshirish — mijozning roziligi keyingi erkin matnda qaytadan qayd etiladi; zanjir bo‘sh bo‘lsa `DisabledProvider` yoqiladi;
- `AI_ENABLED=false` — AI ni butunlay avariya tarzida o‘chirish; tugmalar orqali buyurtma, kalendar, yordam va admin panel ishlashda davom etadi.
- AI va Telegram kalitlari — faqat Render Environment / mahalliy `.env` da; ularni chatga yubormang va commit qilmang.

**Agar Render mavjud bo‘lmasa yoki to‘xtatilgan bo‘lsa:** Telegram webhookni takrorlaydi (deduplikatsiya dublikatlardan himoya qiladi), lekin mijozlar javob olmaydi. Egasi amallari: `orders_paused` ni qo‘yish (yuqoridagi SQL), Render tiklanishini kutish/Render Dashboard da holatni tekshirish, ko‘tarilgandan keyin tanaffusni bekor qilish va `/admin health`, `/readyz`, `getWebhookInfo` (`scripts/set_webhook.py --info`) ni tekshirish. Mavjud bo‘lmaganda avtomatik tanaffus yo‘q — bu yo‘riqnoma bo‘yicha egasining qo‘lda bajaradigan amali.

**Agar Neon mavjud bo‘lmasa / CU-hours tugasa:** `/healthz` javob berishda davom etadi (DB siz), `/readyz` 503 qaytaradi, buyurtmalar va AI mavjud emas. Imkon bo‘lishi bilan `orders_paused` ni qo‘ying, yangi davr/tiklanishni kuting, `/admin health` da DB hajmi va outbox xatolarini tekshiring.

## 7. `/internal/tick` bo‘yicha xizmat ko‘rsatish

`X-Internal-Tick-Secret` sarlavhasi bilan `POST /internal/tick` (sekret — `INTERNAL_TICK_SECRET`) idempotent tozalashni ishga tushiradi. Kamdan-kam chaqiriladi (qo‘lda yoki bepul rejalashtiruvchi orqali, masalan GitHub Actions), bir necha soatda bir martadan tez emas. Buyurtmalar va yetkazib berishning to‘g‘riligi unga bog‘liq emas: bandliklar dangasalik bilan (lazy) tugaydi, outbox webhook doirasida yetkaziladi.

Tick nima qiladi:
- muddati o‘tgan qoralama/bandliklarni tugatadi (`order_status_history` tarixi bir marta yoziladi, boshqa buyurtmalar bekor qilinmaydi);
- outbox ning **faqat osilib qolgan `pending` xabarlarini** 5 daqiqadan eski bo‘lsa qayta yuboradi (har bir chaqiruvda 20 tagacha); `uncertain`/`sending` qayta yuborilmaydi (retenciyadan eski `sending` texnik axlat sifatida o‘chiriladi);
- retenciya bo‘yicha (`MESSAGE_RETENTION_DAYS`, sukut bo‘yicha 30 kun) eski yozishma xabarlarini, `outbound_messages`, `telegram_updates`, muddati o‘tgan `callback_tokens`, eski `ai_interactions`, `ai_usage_minute` (sutkadan eski), muddati o‘tgan `admin_reply_sessions` ni o‘chiradi. Buyurtmalar, tarix, audit, murojaatlar, sozlamalar, mahsulotlar va mijozlar **o‘chirilmaydi**;
- ish sutkasida (`Africa/Cairo`) bir marta `settings.manage` huquqi bor Owner/Admin ga (va bootstrap-egasiga) qabul qiluvchining tilida kunlik hisobot yuboradi: yangi buyurtmalar, faol bandliklar, outbox xatolari, DB hajmi, «Tizim holati» tugmasi bilan. Ish sanasi o‘zgargandan keyin hisobot tugagan oldingi kun bo‘yicha chiqadi; eng birinchi chaqiruvda — joriy kun uchun. Takroriy yoki parallel tick hisobotni takrorlamaydi.

Qo‘lda chaqirish:

```bash
curl -sS -X POST "$APP_BASE_URL/internal/tick" \
  -H "X-Internal-Tick-Secret: $INTERNAL_TICK_SECRET"
```

Javob faqat hisoblagichlarni o‘z ichiga oladi (`expire_orders`, `retry_outbox`, `cleanup`, `daily_summary`) — ID va matnlarsiz. Sekretsiz yoki noto‘g‘ri sekret bilan — 403; DB xatosida — tafsilotsiz 503.

## 8. Zaxira nusxalash va tiklash

- **Skript:** `scripts/backup.py` (faqat Python standart kutubxonasi; PATH da `pg_dump` va `age` kerak) `DATABASE_DIRECT_URL` orqali `pg_dump --format=custom --compress=9 --no-owner --no-privileges` ni bajaradi, `age` ochiq kaliti (`BACKUP_AGE_RECIPIENT`) bilan shifrlaydi va retenciyani qo‘llaydi: 14 kunning har biri uchun so‘nggi bir dump va 8 ta ISO haftaning har biri uchun bittasi; katalogdagi begona fayllarga tegmaydi. Fayllar — `<prefix>-YYYYMMDD-HHMMSS.dump.age` (UTC vaqti), huquqlar 0600. `age` ning maxfiy kaliti **oflayn** egasida saqlanadi (parol menejeri/fleshka) va GitHub/Render ga tushmaydi.
- **Avtomatik:** `.github/workflows/backup.yml` workflow har kuni 02:17 UTC da va qo‘lda ishga tushadi (`Actions` → `Encrypted database backup` → `Run workflow`). Repozitoriy sekretlari `DATABASE_DIRECT_URL` va `BACKUP_AGE_RECIPIENT` (ochiq kalit) kerak. Workflow `postgresql-client-17` (PGDG) va `age` ni o‘rnatadi. Shifrlangan dump + `SHA256SUMS` 90 kunlik shaxsiy artefakt sifatida saqlanadi (14 daily va 8 weekly ni qoplaydi). Actions harekatsizlik sababli cronni o‘chirib qo‘ysa, qo‘lda ishga tushiring; buni haftada bir marta kuzatib boring.
- **Qo‘lda (mahalliy):**

```bash
# bir marta: age kalitini yaratish; ochiq kalit — GitHub sekretiga, maxfiy kalit — oflayn
age-keygen -o ~/age-backup-key.txt        # maxfiy kalit, oflayn saqlang
# ochiq kalit (age1...) — BACKUP_AGE_RECIPIENT ga

DATABASE_DIRECT_URL='postgresql://...' \
BACKUP_AGE_RECIPIENT='age1...' \
python scripts/backup.py --out-dir backups

# shifrlashsiz mahalliy tekshiruv (faqat ishlab chiqish uchun; production uchun emas)
python scripts/backup.py --no-encrypt --out-dir backups
```

- **O‘quv tiklash (chorakda bir marta va birinchi dumpdan keyin):** dumpni **yangi bo‘sh** PostgreSQL ga tiklang (mahalliy Docker yoki alohida Neon loyihasi), ishchi DB ustiga emas. `pg_restore` serverning major versiyasidan eski bo‘lmasligi kerak (Neon PG 17 uchun — `postgresql-client-17`, masalan `docker run --rm postgres:17` yoki Homebrew `postgresql@17`) va `age` kerak.

```bash
# 1) Actions artefaktidan dump va SHA256SUMS ni yuklab oling; yaxlitlikni tekshiring
shasum -a 256 -c SHA256SUMS   # SHA256SUMS artefaktda dump yonida bo‘ladi, dump joylashgan katalogdan ishga tushiring

# 2) bo‘sh DB ga tiklang (age maxfiy kaliti — faqat mahalliy)
python scripts/backup.py --restore backups/samsa-YYYYMMDD-HHMMSS.dump.age \
  --identity ~/age-backup-key.txt \
  --target-url 'postgresql://user:pass@localhost:5432/samsa_restore'
# shifrlashsiz dump uchun (mahalliy): --allow-unencrypted qo‘shing

# 3) solishtirish (namuna)
# SELECT count(*) FROM orders; SELECT public_number, status, created_at FROM orders ORDER BY created_at DESC LIMIT 5;
# SELECT count(*) FROM admin_users; SELECT max(created_at) FROM ai_interactions;
```

- Maqsadli DB bo‘sh bo‘lishi kerak: `pg_restore --exit-on-error` mavjud obyektlarni o‘chirmaydi. RPO — 24 soatgacha, RTO — yangi Neon loyihasiga qo‘lda tiklash va Render da `DATABASE_URL`/`DATABASE_DIRECT_URL` ni almashtirish (mo‘ljal 1–2 soat). Neon History/snapshots — faqat yordamchi vosita, dumplar o‘rnini bosmaydi. Tekshirilgan tiklashsiz zaxira tayyor hisoblanmaydi.

## 9. Pilot: egasining chek-listi

**Boshlashdan oldin:**
- [ ] GitHub/Render/Neon ga real kirish huquqlari Render Environment ga kiritilgan; `ENVIRONMENT=production`; o‘rinbosarlar almashtirilgan; `/healthz` = 200, `/readyz` = 200.
- [ ] `alembic upgrade head` `DATABASE_DIRECT_URL` bilan bajarilgan (ilova ishga tushishida emas); webhook `python scripts/set_webhook.py` bilan o‘rnatilgan, `getWebhookInfo` xatosiz.
- [ ] Owner va 1–2 administrator/operator yaratilgan, rollar va tillar tekshirilgan; olib ketish manzili/vaqti, yaqin sanalar uchun kalendar, bugungi sharbat qoldig‘i, bilimlar bazasi (narx/PII siz) to‘ldirilgan, tarjimalar biznes tomonidan tekshirilgan.
- [ ] Birinchi shifrlangan zaxira yaratilgan, deshifrlangan va mahalliy tiklash bajarilgan; `age` maxfiy kaliti — oflayn.
- [ ] Rubilniklar tekshirilgan: `orders_paused` (mijoz tanaffusni ko‘radi, mavjud buyurtmalar ishlaydi), `AI_PROVIDER_CHAIN` dan provayderni olib tashlash/`AI_ENABLED=false` (tugmalar ishlaydi), Render mavjud bo‘lmaganda tanaffus (yuqoridagi yo‘riqnoma bo‘yicha).
- [ ] O‘qitish: Owner/Admin/Operator buyurtma, tayinlash, to‘lov/qaytarish, yordam, kalendar, sharbat, `/admin health` senariylarini o‘tgan. Sinovchi mijozlar guruhiga [14](14-user-guide.uz.md) yo‘riqnomasi yuborilgan; mijozlar buyurtma rasmiylashtirish, shartlarni qabul qilish va operatorni chaqirishni biladi.

**Pilot davomida (cheklangan mijozlar va xodimlar guruhi):**
- [ ] Dastlabki ikki hafta **har kuni**: `/admin health` (DB hajmi, faol bandliklar, outbox xatolari, AI xatolari, `orders_paused`), yetkazilgan/yetkazilmagan xabarlar, tanaffusdan keyingi haqiqiy sovuq ishga tushish, mijozlar fikri; muammolar va tuzatishlar jurnali.
- [ ] **Har hafta:** Render Dashboard → Metrics/Billing → Included Usage; Neon Console → CU-hours, storage, egress, compute faolligi; AI provayderlari kabineti; limitlar va prognoz solishtiruvi.
- [ ] **Har oy:** [07](07-free-tier-and-deployment.md#11-месячный-отчёт-о-стоимости) dagi xarajatlar jadvalini to‘ldirish; zaxiralar va tiklashni tekshirish; AI limitlari/retenciyani qayta ko‘rib chiqish.

**Pilotdan chiqish:** [08](08-roadmap-and-testing.md) dagi MVP qabul chek-listining barcha bandlari bajarilgan yoki qabul qilingan cheklovlar sifatida aniq qayd etilgan; Render/Neon/AI ning haqiqiy limitlari va oylik prognoz yozilgan; egasi silliq ochish bo‘yicha qaror qabul qilgan.

## 10. Agar biror narsa xato bo‘lsa

| Alomat | Nima qilish kerak |
|---|---|
| Bot xabarlarga jim | `/healthz` va `/readyz` ni tekshiring; Render Dashboard (servis ishlayaptimi, cold start ~1 daqiqa); `getWebhookInfo`; `/admin health`; Render mavjud bo‘lmasa — `orders_paused` |
| Mijozlar javob olmayapti, buyurtmalar ketyapti | `/admin health` → outbox `failed`/`undeliverable`/`uncertain`; tick ni kuting (`pending` ni qayta yuboradi); `uncertain` avtomatik qayta yuborilmaydi — mijoz bilan qo‘lda bog‘laning; mijoz botni bloklaganini tekshiring |
| AI xatolari `429`/taymautlar | Hech narsa qilmang: fallback va saqlagich ishga tushadi; barcha saqlagichlar ochilsa Owner/Admin oynada bir marta ogohlantirish oladi; tugmalar orqali buyurtma ishlaydi. Muammo uzoq davom etsa — provayderni zanjirdan olib tashlang |
| Buyurtmalar qabul qilinmayapti | `orders_paused` ni tekshiring; kalendar (sana ochiqmi, limitlar tugamaganmi); bugungi sharbat qoldig‘i; `lead_time_days` |
| DB da joy tugadi (1 GB ga yaqin) | `/admin health` → DB hajmi; zudlik bilan `/internal/tick` ni chaqiring (retenciya), `MESSAGE_RETENTION_DAYS=30` ekanini tekshiring; kerak bo‘lsa muddatni qisqartirib, tick ni takrorlang; zaxiralar va ko‘chirish rejasini tekshiring |
| Eskirgan tugmalar | Kartochkani `/admin` dan yoki **Yangilash** tugmasi bilan qaytadan oching; menyu xabarini **Yopish** tugmasi bilan olib tashlash mumkin — tugmali eski xabarlar o‘z-o‘zidan o‘chmaydi |
