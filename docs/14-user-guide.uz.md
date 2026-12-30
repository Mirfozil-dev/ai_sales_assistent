# 14. Botdan qanday foydalanish — mijoz uchun yo‘riqnoma

Xaridor uchun amaliy qo‘llanma: tilni qanday tanlash, buyurtmani qanday rasmiylashtirish, yakuniy shartlarni qanday qabul qilish, holatni qanday kuzatish, savol berish va operator bilan bog‘lanish. Tavsif botning joriy ishlashiga mos keladi; menyu tugmalari va xabarlar tanlangan tilga tarjima qilinadi (`uz`, `ru`, `en`, `ar`; arab tili — o‘ngdan chapga).

> Ruscha versiya: [14-user-guide.md](14-user-guide.md).

## 1. Boshlash

1. Bot bilan shaxsiy chatni oching va `/start` yuboring.
2. Birinchi murojaatda bot to‘rtta tugma bilan til tanlashni so‘raydi: **O‘zbekcha**, **Русский**, **English**, **العربية**. Til siz uchun saqlanadi va barcha xabarlar hamda tugmalarga qo‘llanadi.
3. Til tanlangandan keyin salomlashuv keladi va kiritish maydoni ostida doimiy menyu paydo bo‘ladi:

   | Tugma | Nima qiladi |
   |---|---|
   | **Buyurtma berish** | Mahsulotlar menyusini ochadi; buyurtma allaqachon boshlangan bo‘lsa — joriy qadamdan davom ettiradi |
   | **Buyurtmalarim** | Hozircha «Bu bo‘lim tez orada ishga tushadi» degan vaqtinchalik javob — holat haqida bot alohida xabarlar bilan xabar beradi. Bosilganda tugallanmagan rasmiylashtirish bekor qilinadi, savat saqlanib qoladi |
   | **Til** | Istalgan vaqtda til tanlash |
   | **Yordam** | Operatorga murojaat yaratadi |
   | **Biz haqimizda** | Hozircha «Bu bo‘lim tez orada ishga tushadi» degan vaqtinchalik javob. Tugallanmagan rasmiylashtirish bekor qilinadi, savat saqlanib qoladi |

4. Tilni istalgan vaqtda almashtirish mumkin: **Til** tugmasi yoki `/language`. Bot to‘rtta tugmani ko‘rsatadi; bosilgach interfeys darhol o‘zgaradi.

Bot faqat shaxsiy chatda ishlaydi. Operator bilan chatdan tashqarida ovozli xabarlar, rasmlar, stikerlar va boshqa ilovalar qayta ishlanmaydi — bot matn yuborishni yoki tugmalardan foydalanishni so‘raydi.

## 2. Buyruqlar

| Buyruq | Amal |
|---|---|
| `/start` | Salomlashuv va menyu. **Tugallanmagan buyurtmani bekor qiladi va savatni tozalaydi** |
| `/menu` | Salomlashuv va menyuni ochadi, savatni **tozalamaydi** |
| `/order` | Boshlangan buyurtmani joriy qadamdan davom ettiradi yoki mahsulotlar menyusini ochadi |
| `/cancel` | Tugallanmagan rasmiylashtirishni bekor qiladi va savatni tozalaydi («Buyurtma bekor qilindi. Savat tozalandi.») |
| `/language` | Til tanlash |
| `/help` | Asosiy amallar bo‘yicha qisqa maslahat |
| `/privacy` | Maxfiylik va AI: ma’lumot, AI ga rozilikni yoqish/bekor qilish tugmasi |
| `/support` | Operator bilan bog‘lanish (xuddi **Yordam** tugmasi kabi) |

## 3. Buyurtmani rasmiylashtirish

### 1-qadam. Mahsulot va miqdor

1. **Buyurtma berish** tugmasini bosing. Bot menyuni ko‘rsatadi: birlik narxlari bilan mahsulotlar ro‘yxati va **Savat** tugmasi.
2. Kerakli mahsulotni bosing — kartochka ochiladi: nomi, tavsifi, birlik narxi, qadoqlash va miqdor bo‘yicha maslahatlar.
3. Miqdorni **−** va **+** tugmalari bilan o‘zgartiring (kartochka ochilganda miqdor 0 ga teng; **+** bitta samsa paketini yoki 1 l sharbatni qo‘shadi), so‘ng **Savatga qo‘shish** tugmasini bosing — mahsulot savatga tushadi va savat ochiladi. Kartochka pastida **Orqaga** (mahsulotlar ro‘yxatiga) va **Savat** ham bor.

Mahsulotlar va sotish qoidalari (joriy narxlar va mavjudlikni bot har doim katalogdan ko‘rsatadi):

| Mahsulot | Narx | Sotish birligi | Qanday buyurtma qilish |
|---|---|---|---|
| Mol go‘shtli samsa | 110.00 EGP | 1 paket (4 dona) | Faqat paketlar bilan, 4 donaga karra: 1 paket = 4 dona, 2 paket = 8 dona |
| Tovuq go‘shtli samsa | 85.00 EGP | 1 paket (4 dona) | Xuddi shunday: faqat paketlar bilan, 4 donaga karra |
| Uy pomidor sharbati | 85.00 EGP | 1 l | 1 litrdan, qadam 1 l |

- Narxlar samsa paketi (4 dona) yoki 1 l sharbat uchun ko‘rsatilgan; valyuta — **EGP**.
- Samsani donalab (1, 2 yoki 3 dona) buyurtma qilib bo‘lmaydi — faqat 4 donadan; **+** tugmasi bitta paket qo‘shadi.
- Savatda har bir pozitsiya miqdorini **− Nomi** va **+ Nomi** tugmalari bilan o‘zgartirish, menyuga qaytish (**Menyu**) yoki rasmiylashtirishga o‘tish (**Sanani tanlash**) mumkin.
- Savatda pozitsiyalar, miqdor, birliklar va summa, shuningdek mahsulotlar bo‘yicha umumiy jami ko‘rinadi.

### 2-qadam. Sana

Savatda **Sanani tanlash** tugmasini bosing. Inline-kalendar ochiladi:

- **Bitta sana — butun buyurtma uchun.** Vaqt va oraliqlar tanlanmaydi.
- Oylarni **‹** / **›** strelkalari bilan varaqlang. **Bugun** va **Ertaga** tezkor tugmalari mos kun mavjud bo‘lsa paydo bo‘ladi. **Yopish** tugmasi savatga qaytaradi.
- Mavjud kunlar bosiladi va qabul qilish usulini tanlashni ochadi. Band sana raqamdan keyin nuqta bilan belgilanadi (masalan, `15•`) — bosilganda bot «Sana band» deb javob beradi. Mavjud bo‘lmagan sana — «Sana mavjud emas».
- Kalendar Qohira vaqti (`Africa/Cairo`) bo‘yicha yuritiladi: «bugun» — Qohiradagi joriy ish kuni. Oldindan buyurtma gorizonti cheklangan (sukut bo‘yicha 60 kun): undan nariga kalendar varaqlanmaydi, gorizontdan tashqaridagi sanalar mavjud emas.
- Sana **mavjud emas**, agar administrator uni ochmagan bo‘lsa, u o‘tib ketgan bo‘lsa yoki shu sanaga qabul muddati o‘tgan bo‘lsa. Sana **band**, agar kunlik buyurtmalar limiti yoki shu sanaga mahsulot limiti (sharbat uchun — litrlar) tugagan bo‘lsa.
- **Bugungi sharbatni** faqat administrator bugunga qoldiqni ochgan bo‘lsa va litrlar yetarli bo‘lsa buyurtma qilish mumkin. Savatda sharbat bo‘lsa, kalendar ostida bot «Bugun mavjud: N l» deb ko‘rsatadi; qoldiq bo‘lmasa — «Bugun sharbat mavjud emas. Boshqa sanani tanlashingiz mumkin.». Kelgusi sanaga sharbat oldindan buyurtma sifatida — ochilgan sana va limitlar bo‘yicha buyurtma qilinadi.

### 3-qadam. Qabul qilish usuli

Uchta variant paydo bo‘ladi (shuningdek **Orqaga** va **Bekor qilish** tugmalari):

| Variant | Nimani bilish muhim |
|---|---|
| **Yetkazib berish — Nasr City (taxminan 100.00 EGP)** | Bu faqat tushunish uchun taxminiy narx; **buyurtma summasiga kirmaydi**. Yetkazib berishning aniq narxini administrator buyurtmani tekshirgandan keyin belgilaydi |
| **Yetkazib berish — Nasr City tashqarisida (narx kelishiladi)** | Yetkazib berish narxini administrator belgilaydi; taxminiy narx yo‘q |
| **Olib ketish** | Har doim bepul; xulosada bot «Olib ketish bepul. Tafsilotlarni administrator tasdiqlaydi.» deb yozadi va agar administrator to‘ldirgan bo‘lsa, manzil va vaqtni qo‘shadi (ular yakuniy shartlarda ham bo‘ladi) |

**Orqaga** kalendarga qaytaradi, **Bekor qilish** rasmiylashtirishni bekor qiladi va savatni tozalaydi.

### 4-qadam. Geolokatsiya (faqat yetkazib berish uchun)

1. Yetkazib berish uchun **Telegram geolokatsiyasini** yuborish shart: kiritish maydoni ostidagi **Lokatsiya yuborish** tugmasini bosing yoki uni skrepka → «Geolokatsiya» orqali biriktiring.
2. Bu qadamda matnli xabarlar qabul qilinmaydi — bot lokatsiya yuborishni qayta so‘raydi.
3. Qabul qilingandan keyin bot koordinatalarni ko‘rsatadi: «Lokatsiya qabul qilindi: … Nuqta to‘g‘ri ekanligini tekshiring.». Bot koordinatalar bo‘yicha manzilni aniqlamaydi va masofani hisoblamaydi — u faqat nuqtani administratorga uzatadi.
4. Fikringizdan qaytdingizmi yoki xato ketdimi? **Orqaga** qabul qilish usulini tanlashga qaytaradi, **Bekor qilish** rasmiylashtirishni bekor qiladi va savatni tozalaydi. Keyinroq nuqtani xulosadagi **Lokatsiyani o‘zgartirish** tugmasi bilan o‘zgartirish mumkin.

### 5-qadam. Aloqa uchun telefon va Telegram

Telefon menejer siz bilan buyurtma bo‘yicha bog‘lanishi uchun kerak — usiz buyurtma yuborilmaydi.

- Kiritish maydoni ostidagi **Kontaktni yuborish** tugmasini bosing (Telegram raqamingizni o‘zi qo‘yadi) yoki raqamni xabar qilib yozing: 7–15 raqam, `+`, bo‘sh joy, qavs va chiziqchalar bilan bo‘lishi mumkin.
- Faqat **sizning** kontaktingiz qabul qilinadi. Boshqa odamning kontaktini yuborsangiz, bot «Bu boshqa odamning kontakti…» deb javob beradi va yana o‘z raqamingizni so‘raydi; raqam aniqlanmasa — «Raqamni aniqlab bo‘lmadi…».
- Qadam **Olib ketish** tanlangandan keyin darhol ochiladi (yetkazib berish uchun — geolokatsiyadan keyin); usiz buyurtmani yuborib bo‘lmaydi.
- Telegram hisobingizni bot o‘zi eslab qoladi (`@username`, username bo‘lmasa — raqamli Telegram ID). Telefon va Telegram buyurtma xulosasida va administratorning buyurtma kartochkasida ko‘rinadi.

### 6-qadam. Buyurtmani tekshirish

Bot «Buyurtmani tekshiring» xulosasini ko‘rsatadi:

- mahsulotlar (nomi, miqdori, birligi, summasi; bugungi sharbat uchun — «bugungi sharbat» belgisi);
- sana;
- qabul qilish usuli; yetkazib berish uchun — koordinatalar va narx haqida izoh (Nasr City uchun — taxminiy narx, qolganlar uchun — «Yetkazib berish narxini administrator belgilaydi»); olib ketish uchun — to‘ldirilgan bo‘lsa, manzil va vaqt;
- aloqa uchun telefon va Telegram (`@username` yoki Telegram ID);
- jami: olib ketish uchun — aniq (faqat mahsulotlar); yetkazib berish uchun — «Jami summa administrator tomonidan tasdiqlanadi»;
- «Naqd pul bilan qabul qilganda to‘lash».

Tugmalar: **Tekshiruvga yuborish**, **Savatni o‘zgartirish**, **Lokatsiyani o‘zgartirish** (yetkazib berish uchun), **Bekor qilish**.

- **Savatni o‘zgartirish** savatga qaytaradi; qoralama o‘sha sanaga qayta hisoblanadi, davom etish uchun yana **Sanani tanlash** tugmasini bosing — sana, qabul qilish usuli va telefon qaytadan tasdiqlanadi.
- **Bekor qilish** (yoki `/cancel`) qoralamani bekor qiladi va savatni tozalaydi.
- **Tekshiruvga yuborish** buyurtmani administratorga yuboradi: «Buyurtma administratorga yuborildi. Javobni kutib turing.». Buyurtma holati — **Administrator tekshiruvida**. Telefon bo‘lmasa, bot avval uni so‘raydi.

### 7-qadam. Administrator tomonidan tekshirish

- Administrator buyurtmani tekshiradi. Yetkazib berishli buyurtma uchun u **yetkazib berish narxini belgilaydi**; olib ketish uchun jami allaqachon yakuniy.
- Buyurtma tekshiruvni va sizning qaroringizni kutayotganda sana va sharbat qoldig‘i siz uchun band qilingan. Tasdiqlashga ulgurmasangiz, bandlik muddati tugaydi: «Buyurtma muddati tugadi.».
- Agar administrator shartlarni o‘zgartirsa, «… buyurtmasining shartlari administrator tomonidan o‘zgartirildi. Yangi tasdiqlashni kuting.» xabari va yangilangan «Yakuniy shartlar» xabari keladi.

### 8-qadam. Yakuniy shartlar: «Qabul qilish» yoki «Rad etish»

Bot buyurtma raqami, tarkibi, sanasi, qabul qilish usuli, yetkazib berish narxi (agar bo‘lsa) va naqd pul bilan to‘lanadigan jami bilan **«Yakuniy shartlar»** xabarini yuboradi. Uning ostida tugmalar:

- **Qabul qilish** → «Buyurtma tasdiqlandi.». Buyurtma **Tasdiqlangan** holatiga o‘tadi, administrator uni tayyorlashni boshlaydi.
- **Rad etish** → «Buyurtmadan voz kechdingiz.». Bandlik va sharbat qoldig‘i bo‘shatiladi.
- Agar administrator buyurtmani rad etsa, sabab bilan xabar keladi: «Administrator … buyurtmasini rad etdi. Sabab: …». Tugmalar orqali yangi buyurtma rasmiylashtirish yoki operator bilan bog‘lanish mumkin.

Sukut bo‘yicha muddatlar: administrator tekshiruvi va sizning tasdiqlashingiz uchun cheklangan vaqt beriladi (odatda tekshiruvga 24 soat va tasdiqlashga 2 soat; qabul muddati bor sana uchun — muddatdan kechikmasdan). Aniq muddatlarni biznes sozlamalarda belgilaydi. Vaqt tugasa, tugma bosilganda «Buyurtma muddati tugadi.» javobi qaytadi — **Buyurtma berish** orqali yangi buyurtma rasmiylashtiring.

## 4. Buyurtma holatlari

Holat o‘zgarganda bot «… buyurtmasi: <holat>» xabarini yuboradi.

| Botdagi holat | Ma’nosi |
|---|---|
| **Administrator tekshiruvida** | Buyurtma yuborilgan, tekshiruvni va (yetkazib berish uchun) yetkazib berish narxini kutmoqda |
| **Tasdiqlashingiz kutilmoqda** | Administrator yakuniy shartlarni yubordi — **Qabul qilish** yoki **Rad etish** tugmasini bosing |
| **Tasdiqlangan** | Siz shartlarni qabul qildingiz; buyurtma ishga topshirildi |
| **Tayyorlanmoqda** | Buyurtma tayyorlanmoqda |
| **Tayyor** | Buyurtma berishga yoki yetkazib berishga topshirishga tayyor |
| **Yetkazib berilmoqda** | Buyurtma yetkazib berishga topshirildi (faqat yetkazib berish uchun) |
| **Yakunlangan** | Buyurtma berildi (olib ketish) yoki yetkazib berildi |
| **Rad etilgan** | Administrator buyurtmani rad etdi; sabab xabarda |
| **Mijoz rad etdi** | Siz buyurtmadan voz kechdingiz |
| **Bekor qilingan** | Buyurtma administrator tomonidan bekor qilindi; raqam va sabab xabarda |
| **Muddati o‘tgan** | Kutish vaqti tugadi, bandlik bo‘shatildi |

## 5. To‘lov

- To‘lov **faqat qabul qilganda naqd pul bilan** — olib ketishda yoki yetkazib berishda. Onlayn to‘lov talab qilinmaydi.
- Naqd pul olingandan keyin administrator buyurtmani **«To‘langan»** deb belgilaydi. Buyurtma holatining o‘zgarishi to‘lovni o‘z-o‘zidan o‘zgartirmaydi.
- **Qaytarish** faqat buyurtma to‘langan deb belgilangandan keyin mumkin; uni administrator (Owner/Admin) sababni ko‘rsatib rasmiylashtiradi. Qaytarish kerak bo‘lsa — **Yordam** orqali operatorga yozing.

## 6. Bekor qilish va o‘zgartirish

- **Tekshiruvga yuborishdan oldin:** tarkibni savatda o‘zgartiring (**Savatni o‘zgartirish**), sana, qabul qilish usuli va lokatsiyani o‘zgartiring; `/cancel` yoki **Bekor qilish** savat va qoralamani tozalaydi.
- **Tekshiruvga yuborilgandan keyin:** buyurtma tarkibini o‘zgartirish mumkin emas (na siz, na administrator). Xato qilsangiz — operator buyurtmani bekor qilishini so‘rang yoki rad etilishini kutib, **Buyurtma berish** orqali yangi buyurtma rasmiylashtiring.
- **Administrator tomonidan bekor qilish** buyurtma yetkazib berishga topshirilmaguncha/yakunlanmaguncha mumkin; siz raqam va sabab bilan xabar olasiz. Bandlik va sharbat qoldig‘i bo‘shatiladi.
- Administrator tomonidan kalendar yoki sharbat qoldig‘ining o‘zgarishi mavjud buyurtmalarni **bekor qilmaydi**.

## 7. Erkin matn va AI yordamchisi

Tugmalardan tashqari botga oddiy matn bilan yozish mumkin. Masalan: «Sizda nima bor?», «Mol go‘shtli samsadan 2 paket xohlayman», «Bugun qancha litr sharbat bor?», «Tovuqli samsa olib ketish uchun», «Rahmat!». Erkin matn siz tugmali qadam o‘rtasida bo‘lmaganingizda qabul qilinadi: kalendar, qabul qilish usuli, buyurtmani tekshirish, geolokatsiya va telefon qadamlarida bot variantni tugma bilan tanlashni so‘raydi (geolokatsiya qadamida — lokatsiya yuborishni qayta so‘raydi, telefon qadamida — raqamni so‘raydi).

Bu qanday ishlaydi:

- Erkin matn AI xizmatlari tomonidan faqat rozilikdan keyin qayta ishlanadi. Rozilik avtomatik qayd etiladi: ish boshida tilni birinchi tanlaganda (agar AI yoqilgan bo‘lsa) yoki birinchi erkin xabarda. Bot bu haqda salomlashuvda va `/privacy` da ogohlantiradi.
- AI savolni tushunishga va javobni **tekshirilgan bilimlar bazasidan** tanlashga yordam beradi. Narxlar, mavjudlik, sanalar, limitlar, buyurtma holatlari, to‘lov va huquqlarni har doim tizimning o‘zi (backend) yoki administrator belgilaydi, AI emas.
- Agar AI buyurtma bermoqchi ekaningizni tushunsa, tugmalar bilan variantlarni taklif qiladi (masalan, «Mol go‘shtli samsa: 1 × 1 paket (4 dona) — 110.00 EGP»). Pozitsiya savatga faqat tugma bosilgandan keyin tushadi — AI buyurtmani o‘zi o‘zgartirmaydi va miqdorni yaxlitlamaydi.
- **Xabardan darhol olib ketish.** Agar xabarda mahsulot, miqdor va «olib ketish» so‘zi bo‘lsa, masalan «Tovuqli samsa olib ketish uchun», bot oraliq tugmalarni ko‘rsatmaydi: darhol olib ketish uchun qoralama tuzadi, mahsulotni paketlarda qo‘shadi (2 dona samsa — 1 paket 4 dona; sharbat uchun — 1 l), sanani tanlaydi (siz sana aytgan bo‘lsangiz — o‘shani, aks holda birinchi mavjud sanani) va telefon raqamingizni so‘raydi. Raqam yuborilgach darhol buyurtma xulosasi ochiladi. Mos sana bo‘lmasa, bot bu haqda xabar beradi va buyurtma yaratilmaydi. Miqdorni har doim backend tekshiradi, AI emas.
- **Chatga shaxsiy ma’lumotlarni yubormang**: manzillar, telefonlar, e-mail, ismlar, to‘lov rekvizitlari. Ular bo‘lgan xabar AI ga yuborilmaydi — bot «Xabaringizda shaxsiy ma’lumotlar (telefon, manzil, pochta yoki raqam) borligi uchun uni AI ga yubormadim. Tugmalardan foydalaning yoki shaxsiy ma’lumotlarsiz yozing.» deb javob beradi.
- Agar bilimlar bazasida javob bo‘lmasa, bot halol aytadi: «Bu savolga javobni bilmayman…» — va **Yordam** yoki `/support` ni taklif qiladi.
- Agar AI vaqtincha mavjud bo‘lmasa yoki siz rozilikni bekor qilgan bo‘lsangiz, bot bu haqda xabar beradi; **tugmalar orqali buyurtma berish to‘liq ishlaydi**.

**Rozilikni boshqarish:** `/privacy` → **AI roziligini bekor qilish** tugmasi (yoki qayta yoqish uchun **AI ga ruxsat berish**). Bekor qilingandan keyin erkin matn AI tomonidan qayta ishlanmaydi; tugmalar, buyurtma, yordam va kalendar ishlashda davom etadi. Xuddi shu `/privacy` buyrug‘i qaysi AI xizmatlari faol ekanini va xabarlar qancha muddat saqlanishini ko‘rsatadi.

## 8. Til

- To‘rtta til: o‘zbek, rus, ingliz, arab. Tildan tanlashda til nomlari har doim o‘z tilida yozilgan.
- Arab tili uchun interfeys va kalendar o‘ngdan chapga ko‘rsatiladi.
- Tilni almashtirish: menyudagi **Til** tugmasi yoki `/language`. Tilning o‘zgarishi savat va buyurtmani bekor qilmaydi.

## 9. Yordam va operator

1. **Yordam** tugmasini bosing, `/support` yuboring yoki botga yozing, masalan «operatorni chaqiring». Bot darhol `T…` ko‘rinishidagi raqam bilan murojaat yaratadi: «Murojaat T… yaratildi. Operator shu chatda javob beradi.».
2. Suhbat operatorga o‘tadi. U suhbatni yuritayotganda:
   - bot buyurtmani boshlamaydi, buyruqlarni bajarmaydi va avtomatik javob bermaydi;
   - eski xabarlarning inline-tugmalari bosilganda «Suhbatni operator yuritmoqda.» ko‘rsatiladi va hech narsa o‘zgarmaydi; pastki menyu tugmalari bosilganda ular oddiy matn sifatida operatorga boradi;
   - sizning xabarlaringiz (matn va geolokatsiya) operatorga uzatiladi; matnsiz ilovalarni u «Matnsiz xabar» sifatida ko‘radi.
3. Operator sizga shu chatning o‘zida bot nomidan javob beradi; siz matn yozishingiz va geolokatsiya yuborishingiz mumkin.
4. Tugmalar va AI bilan odatiy rejimga administrator qaytaradi: «Botga qaytarish» tugmasi (murojaat ochiq qoladi) yoki «Murojaatni yopish». Shundan keyin menyu, buyurtma va erkin matn (AI — agar rozilik bekor qilinmagan bo‘lsa) yana ishlaydi.

## 10. Maxfiylik

`/privacy` buyrug‘i quyidagilarni ko‘rsatadi:

- yozishmalar cheklangan muddat saqlanadi (sukut bo‘yicha 30 kungacha; aniq muddat — buyruq matnida);
- buyurtma ma’lumotlari va geolokatsiya buyurtmani bajarish uchun ishlatiladi;
- erkin matn faol AI xizmatlariga (ular xabarda sanab o‘tilgan) faqat sizning roziligingiz bilan uzatiladi; manzillar, geolokatsiya, telefonlar va buyurtma tarkibi AI ga yuborilmaydi;
- rozilikni istalgan vaqtda xabar ostidagi tugma bilan bekor qilish mumkin;
- ma’lumotlarni o‘chirish uchun administrator bilan bog‘laning.

## 11. Tez-tez uchraydigan xabarlar va nima qilish kerak

| Bot xabari | Ma’nosi | Nima qilish kerak |
|---|---|---|
| «Tugma eskirgan. Menyuni qaytadan oching.» | Eski xabardagi tugma endi holatga mos kelmaydi (buyurtma, sana yoki qadam o‘zgargan) | **Buyurtma berish** ni bosing yoki `/menu` yuboring |
| «Buyurtmalarni qabul qilish vaqtincha to‘xtatilgan.» | Biznes buyurtmalarni tanaffusga qo‘ydi | Keyinroq urinib ko‘ring yoki **Yordam** ga yozing |
| «Sana mavjud emas» | Sana yopilgan, o‘tib ketgan yoki qabul muddatidan keyin | Kalendarda boshqa sana tanlang |
| «Sana band» | Sanaga buyurtmalar yoki mahsulot limiti tugagan | Boshqa sana tanlang |
| «Bugun sharbat mavjud emas. Boshqa sanani tanlashingiz mumkin.» | Bugungi sharbat qoldig‘i ochilmagan yoki tugagan | Kelgusi sanani tanlang (sharbat — oldindan buyurtma) |
| «Samsa miqdori 4 ga karra bo‘lishi kerak.» | Samsa faqat 4 donali paketlarda sotiladi | 4 ga karra miqdorni tanlang |
| «Avval lokatsiyani yuboring.» / «Bu qadamda geolokatsiya kerak…» | Yetkazib berish uchun nuqta kerak | **Lokatsiya yuborish** ni bosing yoki geolokatsiyani skrepka orqali biriktiring |
| «Iltimos, matn yuboring yoki tugmalardan foydalaning.» | Ovozli xabarlar, rasmlar, stikerlar va boshqa ilovalar operator chatidan tashqarida qo‘llab-quvvatlanmaydi | Matn yozing yoki tugmalardan foydalaning; noodatiy savol uchun **Yordam** ni bosing |
| «Bu bo‘lim tez orada ishga tushadi.» | «Buyurtmalarim» yoki «Biz haqimizda» bo‘limi hali ishlab chiqilmoqda | Holatlar xabarlar bilan keladi; savollar — **Yordam** orqali |
| «Noma’lum buyruq. Menyuni ochish uchun /menu yuboring.» | Buyruq tanilmadi | `/menu` yoki `/help` yuboring |
| «AI vaqtincha mavjud emas. Buyurtmani tugmalar orqali davom ettirishingiz yoki operatorni chaqirishingiz mumkin.» | AI xizmatlari hozir mavjud emas yoki AI o‘chirilgan | Buyurtmani tugmalar orqali rasmiylashtiring yoki **Yordam** ni bosing |
| «AI o‘chirilgan. Buyurtmani tugmalar orqali bering; AI ni yoqish uchun /privacy.» | Siz AI ga rozilikni bekor qildingiz yoki undan voz kechdingiz | Yana savollarni matn bilan yozmoqchi bo‘lsangiz — `/privacy` → **AI ga ruxsat berish** |
| «Xabaringizda shaxsiy ma’lumotlar…» | Matn telefon, manzil, e-mail va shunga o‘xshashlarga o‘xshaydi va AI ga yuborilmadi | Shaxsiy ma’lumotlarsiz yozing yoki tugmalardan foydalaning |
| «Bu savolga javobni bilmayman…» | Tekshirilgan bilimlar bazasida mos javob yo‘q | **Yordam** ni bosing yoki `/support` yuboring |
| «Buyurtma muddati tugadi.» | Bandlik muddati tugadi, sana/qoldiq bo‘shatildi | **Buyurtma berish** orqali yangi buyurtma rasmiylashtiring |
| «Suhbatni operator yuritmoqda.» | Hozir siz bilan operator muloqotda | Unga xabar yozing; javobni kuting |

## 12. Joriy versiya cheklovlari

- Faqat bot bilan shaxsiy chat; bitta buyurtma — bitta sana, vaqt va oraliqlar tanlanmaydi.
- To‘lov faqat qabul qilganda naqd pul bilan; onlayn to‘lov, promokod, chegirma va bonuslar yo‘q.
- Yetkazib berishli har bir buyurtma uchun yetkazib berish narxini administrator qo‘lda belgilaydi; Nasr City taxminiy narxi jami summaga kirmaydi.
- Tekshiruvga yuborilgan buyurtmaning tarkibini o‘zgartirish mumkin emas — faqat bekor qilish/rad etish va yangi buyurtma rasmiylashtirish.
- «Buyurtmalarim» va «Biz haqimizda» hozircha «Bu bo‘lim tez orada ishga tushadi» deb ko‘rsatadi.
- Ilovalar (rasmlar, ovozli xabarlar, hujjatlar) operator chatidan tashqarida qayta ishlanmaydi; operator chati ichida matnsiz ilovalar «Matnsiz xabar» sifatida uzatiladi.
- Erkin matn va AI rozilik bekor qilinganda yoki AI o‘chirilganda mavjud emas — tugmalar orqali buyurtma berish esa to‘liq ishlaydi.
