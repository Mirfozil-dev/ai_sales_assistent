# 11. Черновики контента и переводов

Статус: **черновик исполнителя**. Бизнес проверит и при необходимости поправит тексты в коде (`app/i18n/locales/{uz,ru,en,ar}.json` и таблицы переводов БД) позже. До проверки тексты считаются рабочими черновиками, а не юридически утверждёнными формулировками.

Правила для всех строк:

- ключи одинаковы во всех 4 локалях; плейсхолдеры `{...}` не переводятся и не теряются;
- `EGP` выводится как валюта, обозначение «j» из меню не используется;
- названия товаров и единиц — из `product_translations`, UI-кнопки — из JSON-словарей;
- арабские строки полностью на арабском (без английских обрывков), RTL проверяется на реальных клиентах;
- бизнес-факты (состав, аллергены, сроки хранения, часы работы, адрес самовывоза) в этих черновиках не выдумываются и будут добавлены из настроек админки и данных бизнеса (см. [09](09-open-questions.md) и [12](12-accounts-and-setup-checklist.md)).

## 1. Язык и первый контакт

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `language.choose` | Tilni tanlang | Выберите язык | Choose a language | اختر اللغة |
| `language.uz` | O‘zbekcha | O‘zbekcha | O‘zbekcha | O‘zbekcha |
| `language.ru` | Русский | Русский | Русский | Русский |
| `language.en` | English | English | English | English |
| `language.ar` | العربية | العربية | العربية | العربية |
| `welcome` | Assalomu alaykum! Buyurtmani tugmalar orqali rasmiylashtirishingiz mumkin. Tilni istalgan vaqtda o‘zgartirish mumkin. | Здравствуйте! Заказ можно оформить кнопками ниже. Язык можно сменить в любой момент. | Hello! You can place an order using the buttons below. You can change the language at any time. | مرحبًا! يمكنك تقديم الطلب باستخدام الأزرار أدناه. يمكنك تغيير اللغة في أي وقت. |
| `language.changed` | Til o‘zgartirildi. | Язык изменён. | Language changed. | تم تغيير اللغة. |
| `welcome.ai_hint` | Tugmani bosishingiz yoki xabar yozishingiz mumkin — erkin matnga AI javob beradi. Batafsil — /privacy. | Можно нажать кнопку или написать сообщение — на свободный текст ответит AI. Подробнее — /privacy. | You can tap a button or write a message — AI will answer free-text messages. Details — /privacy. | يمكنك الضغط على زر أو كتابة رسالة — سيجيب الذكاء الاصطناعي على الرسائل النصية. التفاصيل — /privacy. |

## 2. Главное меню и общие кнопки

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `menu.order` | Buyurtma berish | Заказать | Order | اطلب الآن |
| `menu.catalog` | Menyu | Меню | Menu | القائمة |
| `menu.orders` | Buyurtmalarim | Мои заказы | My orders | طلباتي |
| `menu.language` | Til | Язык | Language | اللغة |
| `menu.support` | Yordam | Помощь | Help | المساعدة |
| `menu.about` | Biz haqimizda | О нас | About us | من نحن |
| `common.back` | Orqaga | Назад | Back | رجوع |
| `common.close` | Yopish | Закрыть | Close | إغلاق |
| `common.cancel` | Bekor qilish | Отмена | Cancel | إلغاء |
| `common.continue` | Davom etish | Продолжить | Continue | متابعة |
| `common.confirm` | Tasdiqlash | Подтвердить | Confirm | تأكيد |
| `common.yes` | Ha | Да | Yes | نعم |
| `common.no` | Yo‘q | Нет | No | لا |
| `common.done` | Tayyor | Готово | Done | تم |
| `menu.title` | Asosiy menyu | Главное меню | Main menu | القائمة الرئيسية |

## 3. Каталог и корзина

### Товары (черновик для `product_translations`)

| SKU / поле | uz | ru | en | ar |
|---|---|---|---|---|
| `samosa_beef.name` | Mol go‘shtli samsa | Самса с говядиной | Beef samosa | سمبوسة باللحم البقري |
| `samosa_beef.short_name` | Mol go‘shtli | С говядиной | Beef | باللحم |
| `samosa_beef.description` | Qo‘lda tayyorlangan klassik samsa, mol go‘shtli. | Классическая самса с говядиной ручной лепки. | Handmade classic samosa with beef. | سمبوسة كلاسيكية محضرة يدويًا باللحم البقري. |
| `samosa_chicken.name` | Tovuq go‘shtli samsa | Самса с курицей | Chicken samosa | سمبوسة بالدجاج |
| `samosa_chicken.short_name` | Tovuq go‘shtli | С курицей | Chicken | بالدجاج |
| `samosa_chicken.description` | Qo‘lda tayyorlangan samsa, tovuq go‘shtli. | Самса с курицей ручной лепки. | Handmade samosa with chicken. | سمبوسة محضرة يدويًا بالدجاج. |
| `tomato_juice_1l.name` | Uy pomidor sharbati | Домашний томатный сок | Homemade tomato juice | عصير طماطم منزلي |
| `tomato_juice_1l.short_name` | Pomidor sharbati | Томатный сок | Tomato juice | عصير طماطم |
| `tomato_juice_1l.description` | Uyda tayyorlangan pomidor sharbati. | Домашний томатный сок. | Homemade tomato juice. | عصير طماطم منزلي. |
| `unit.samosa` | 1 paket (4 dona) | упаковка 4 шт. | pack of 4 pcs | عبوة 4 قطع |
| `unit.juice` | 1 l | 1 л | 1 L | 1 لتر |

Аллергены, состав и сроки хранения в описания добавляются только после подтверждения бизнесом.

### UI каталога и корзины

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `catalog.title` | Menyu | Меню | Menu | القائمة |
| `catalog.samosa` | Samsa | Самса | Samosa | سمبوسة |
| `catalog.drinks` | Ichimliklar | Напитки | Drinks | المشروبات |
| `catalog.add_to_cart` | Savatga qo‘shish | Добавить в корзину | Add to cart | أضف إلى السلة |
| `catalog.quantity` | Miqdor | Количество | Quantity | الكمية |
| `catalog.less` | Kamroq | Меньше | Less | أقل |
| `catalog.more` | Ko‘proq | Больше | More | أكثر |
| `catalog.pack_hint` | Samsa faqat 4 donadan (1 paket) sotiladi. | Самса продаётся только по 4 шт. (1 упаковка). | Samosa is sold only in packs of 4 pcs. | تُباع السمبوسة فقط في عبوات من 4 قطع. |
| `cart.title` | Savat | Корзина | Cart | السلة |
| `cart.empty` | Savat bo‘sh. | Корзина пуста. | Your cart is empty. | سلتك فارغة. |
| `cart.total` | Jami | Итого | Total | المجموع |
| `cart.checkout` | Sanani tanlash | Выбрать дату | Choose a date | اختر التاريخ |
| `cart.item` | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} |

## 4. Дата и доступность сока

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `calendar.title` | Sana tanlang | Выберите дату | Choose a date | اختر التاريخ |
| `calendar.today` | Bugun | Сегодня | Today | اليوم |
| `calendar.tomorrow` | Ertaga | Завтра | Tomorrow | غدًا |
| `calendar.unavailable` | Sana mavjud emas | Дата недоступна | Date unavailable | التاريخ غير متاح |
| `calendar.full` | Sana band | Дата занята | Date is full | التاريخ ممتلئ |
| `calendar.selected` | Tanlangan sana: {date} | Выбранная дата: {date} | Selected date: {date} | التاريخ المحدد: {date} |
| `calendar.one_date_hint` | Bitta sana butun buyurtma uchun tanlanadi. | Одна дата выбирается на весь заказ. | One date is selected for the whole order. | يتم اختيار تاريخ واحد للطلب بأكمله. |
| `juice.today_available` | Bugun mavjud: {qty} l | На сегодня доступно: {qty} л | Available today: {qty} L | المتاح اليوم: {qty} لتر |
| `juice.today_unavailable` | Bugun sharbat mavjud emas. Boshqa sanani tanlashingiz mumkin. | Сока на сегодня нет. Можно выбрать другую дату. | No juice available for today. You can choose another date. | لا يوجد عصير متاح اليوم. يمكنك اختيار تاريخ آخر. |
| `juice.preorder_hint` | Tanlangan sana uchun buyurtma administrator tomonidan tasdiqlanadi. | Заказ на выбранную дату подтверждает администратор. | The order for the selected date is confirmed by the administrator. | يتم تأكيد الطلب للتاريخ المحدد من قبل المسؤول. |

## 5. Способ получения и геолокация

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `fulfillment.title` | Qabul qilish usuli | Способ получения | Fulfillment method | طريقة الاستلام |
| `fulfillment.nasr_city` | Yetkazib berish — Nasr City (taxminan {fee} EGP) | Доставка — Nasr City (примерно {fee} EGP) | Delivery — Nasr City (approx. {fee} EGP) | توصيل — مدينة نصر (حوالي {fee} EGP) |
| `fulfillment.outside_nasr_city` | Yetkazib berish — Nasr City tashqarisida (narx kelishiladi) | Доставка — за пределами Nasr City (цена договорная) | Delivery — outside Nasr City (price to be agreed) | توصيل — خارج مدينة نصر (السعر بالاتفاق) |
| `fulfillment.pickup` | Olib ketish | Самовывоз | Pickup | الاستلام من الفرع |
| `fulfillment.pickup_hint` | Olib ketish bepul. Tafsilotlarni administrator tasdiqlaydi. | Самовывоз бесплатный. Детали подтвердит администратор. | Pickup is free. The administrator will confirm the details. | الاستلام من الفرع مجاني. سيؤكد المسؤول التفاصيل. |
| `fulfillment.pickup_address` | Olib ketish manzili: {address} | Адрес самовывоза: {address} | Pickup address: {address} | عنوان الاستلام: {address} |
| `fulfillment.pickup_hours` | Olib ketish vaqti: {hours} | Часы самовывоза: {hours} | Pickup hours: {hours} | ساعات الاستلام: {hours} |
| `location.ask` | «Lokatsiya yuborish» tugmasini bosing yoki joylashuvni skrepka orqali biriktiring. | Нажмите «Отправить локацию» или прикрепите геолокацию через скрепку. | Tap “Send location” or attach your location using the paperclip. | اضغط «إرسال الموقع» أو أرفق موقعك عبر مشبك الورق. |
| `location.button` | Lokatsiya yuborish | Отправить локацию | Send location | إرسال الموقع |
| `location.received` | Lokatsiya qabul qilindi: {lat}, {lng}. Nuqta to‘g‘ri ekanligini tekshiring. | Локация получена: {lat}, {lng}. Проверьте, что точка указана верно. | Location received: {lat}, {lng}. Please check that the pin is correct. | تم استلام الموقع: {lat}, {lng}. يرجى التحقق من صحة الدبوس. |
| `location.invalid` | Bu qadamda geolokatsiya kerak. «Lokatsiya yuborish» tugmasini bosing yoki uni skrepka orqali biriktiring. | На этом шаге нужна геолокация. Нажмите «Отправить локацию» или прикрепите её через скрепку. | This step requires a location. Tap “Send location” or attach it using the paperclip. | تتطلب هذه الخطوة الموقع الجغرافي. اضغط «إرسال الموقع» أو أرفقه عبر مشبك الورق. |
| `location.change` | Lokatsiyani o‘zgartirish | Изменить локацию | Change location | تغيير الموقع |
| `location.actions_hint` | Davom etish uchun lokatsiyani yuboring. Quyidagi tugmalar — orqaga qaytish yoki bekor qilish uchun. | Отправьте геолокацию, чтобы продолжить. Кнопки ниже — вернуться назад или отменить. | Send your location to continue. Use the buttons below to go back or cancel. | أرسل موقعك للمتابعة. استخدم الأزرار أدناه للرجوع أو الإلغاء. |

### Телефон и контакт

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `contact.ask` | Quyidagi tugma orqali telefon raqamingizni yuboring yoki xabar qilib yozing — menejer buyurtma bo‘yicha siz bilan bog‘lanadi. | Отправьте номер телефона кнопкой ниже или напишите его сообщением — менеджер свяжется с вами по заказу. | Send your phone number with the button below or type it in a message — the manager will contact you about the order. | أرسل رقم هاتفك عبر الزر أدناه أو اكتبه في رسالة — سيتواصل معك المدير بخصوص الطلب. |
| `contact.button` | Kontaktni yuborish | Отправить контакт | Send contact | إرسال جهة الاتصال |
| `contact.foreign` | Bu boshqa odamning kontakti. O‘z raqamingizni quyidagi tugma orqali yuboring yoki xabar qilib yozing. | Это чужой контакт. Отправьте свой номер кнопкой ниже или напишите его сообщением. | This contact belongs to someone else. Send your own number with the button below or type it in a message. | جهة الاتصال هذه تعود لشخص آخر. أرسل رقمك عبر الزر أدناه أو اكتبه في رسالة. |
| `contact.invalid` | Raqamni aniqlab bo‘lmadi. Telefonni quyidagi tugma orqali yuboring yoki raqamni kiriting (7–15 raqam, + bilan bo‘lishi mumkin). | Не удалось распознать номер. Отправьте телефон кнопкой ниже или введите номер (7–15 цифр, можно с +). | Could not recognize the number. Send your phone with the button below or type it (7–15 digits, + allowed). | تعذّر التعرف على الرقم. أرسل هاتفك عبر الزر أدناه أو اكتبه (7–15 رقمًا، ويمكن استخدام +). |
| `contact.telegram_id` | Telegram ID: {id} | Telegram ID: {id} | Telegram ID: {id} | معرّف تيليجرام: {id} |

## 6. Резюме, отправка и подтверждение

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `review.title` | Buyurtmani tekshiring | Проверьте заказ | Review your order | راجع طلبك |
| `review.items` | Mahsulotlar | Товары | Items | المنتجات |
| `review.date` | Sana | Дата | Date | التاريخ |
| `review.fulfillment` | Qabul qilish usuli | Способ получения | Fulfillment method | طريقة الاستلام |
| `review.delivery_fee` | Yetkazib berish | Доставка | Delivery | التوصيل |
| `review.delivery_nasr_estimate` | Nasr City bo‘yicha taxminan: {fee} EGP. Aniq narxni administrator tasdiqlaydi. | Примерно по Nasr City: {fee} EGP. Точную стоимость подтвердит администратор. | Approx. Nasr City delivery: {fee} EGP. The administrator will confirm the exact fee. | تقدير التوصيل داخل مدينة نصر: حوالي {fee} EGP. سيؤكد المسؤول الرسوم النهائية. |
| `review.delivery_negotiated` | Yetkazib berish narxini administrator belgilaydi | Стоимость доставки определит администратор | The administrator will set the delivery fee | سيحدد المسؤول رسوم التوصيل |
| `review.delivery_estimate_note` | Bu taxminiy narx, u jami summaga kirmaydi. | Это ориентир, он не входит в итог. | This is only an estimate and is not included in the total. | هذا تقدير فقط ولا يدخل ضمن المجموع. |
| `review.delivery_free` | Bepul | Бесплатно | Free | مجاني |
| `review.total_pending` | Jami summa administrator tomonidan tasdiqlanadi | Итог будет подтверждён администратором | Total will be confirmed by the administrator | سيتم تأكيد المجموع من قبل المسؤول |
| `review.pay_on_receipt` | Naqd pul bilan qabul qilganda to‘lash | Оплата наличными при получении | Cash payment on receipt | الدفع نقدًا عند الاستلام |
| `review.pending_note` | Buyurtma hali tasdiqlanmagan: uni administrator tekshiradi. | Заказ предварительный и ждёт подтверждения администратора. | This order is preliminary and awaits administrator approval. | الطلب مبدئي وبانتظار موافقة المسؤول. |
| `review.today_stock_tag` | bugungi sharbat | сок на сегодня | juice today | عصير اليوم |
| `review.location_line` | Lokatsiya: {lat}, {lng} | Геолокация: {lat}, {lng} | Location: {lat}, {lng} | الموقع: {lat}, {lng} |
| `review.phone` | Telefon: {phone} | Телефон: {phone} | Phone: {phone} | الهاتف: {phone} |
| `review.telegram` | Telegram: {telegram} | Telegram: {telegram} | Telegram: {telegram} | تيليجرام: {telegram} |
| `review.submit` | Tekshiruvga yuborish | Отправить на проверку | Send for review | إرسال للمراجعة |
| `review.edit` | Savatni o‘zgartirish | Изменить корзину | Edit cart | تعديل السلة |
| `flow.cancelled` | Buyurtma bekor qilindi. Savat tozalandi. | Заказ отменён. Корзина очищена. | Order cancelled. Your cart has been cleared. | تم إلغاء الطلب. تم تفريغ سلتك. |
| `review.sent` | Buyurtma administratorga yuborildi. Javobni kutib turing. | Заказ отправлен администратору. Ожидайте ответа. | Your order has been sent to the administrator. Please wait. | تم إرسال طلبك إلى المسؤول. يرجى الانتظار. |
| `final.title` | Yakuniy shartlar | Окончательные условия | Final terms | الشروط النهائية |
| `final.accept` | Qabul qilish | Принять | Accept | قبول |
| `final.decline` | Rad etish | Отказаться | Decline | رفض |
| `final.expired` | Buyurtma muddati tugadi. | Срок заказа истёк. | This order has expired. | انتهت صلاحية هذا الطلب. |
| `order.confirmed` | Buyurtma tasdiqlandi. | Заказ подтверждён. | Order confirmed. | تم تأكيد الطلب. |
| `order.declined` | Buyurtmadan voz kechdingiz. | Вы отказались от заказа. | You declined the order. | لقد رفضت الطلب. |
| `final.number` | Buyurtma {number} | Заказ {number} | Order {number} | الطلب {number} |
| `final.rejected` | Administrator {number} buyurtmasini rad etdi. Sabab: {reason}. Yangi buyurtmani tugmalar orqali rasmiylashtirishingiz yoki operator bilan bog‘lanishingiz mumkin. | Администратор отклонил заказ {number}. Причина: {reason}. Вы можете оформить новый заказ кнопками или связаться с оператором. | The administrator rejected order {number}. Reason: {reason}. You can place a new order with the buttons or contact an operator. | رفض المسؤول الطلب {number}. السبب: {reason}. يمكنك تقديم طلب جديد عبر الأزرار أو التواصل مع موظف. |
| `order.cancelled_by_admin` | Administrator {number} buyurtmasini bekor qildi. Sabab: {reason}. | Администратор отменил заказ {number}. Причина: {reason}. | The administrator cancelled order {number}. Reason: {reason}. | ألغى المسؤول الطلب {number}. السبب: {reason}. |
| `final.terms_updated` | {number} buyurtmasining shartlari administrator tomonidan o‘zgartirildi. Yangi tasdiqlashni kuting. | Условия заказа {number} изменены администратором. Ожидайте новое подтверждение. | The terms of order {number} were changed by the administrator. Please wait for a new confirmation. | تم تغيير شروط الطلب {number} من قبل المسؤول. يرجى انتظار تأكيد جديد. |
| `order.status_changed` | {number} buyurtmasi: {status} | Заказ {number}: {status} | Order {number}: {status} | الطلب {number}: {status} |

## 7. Статусы заказа и оплаты

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `order.status.pending_admin_approval` | Administrator tekshiruvida | На проверке у администратора | Awaiting admin review | بانتظار مراجعة المسؤول |
| `order.status.awaiting_customer_acceptance` | Tasdiqlashingiz kutilmoqda | Ожидает вашего подтверждения | Awaiting your confirmation | بانتظار تأكيدك |
| `order.status.confirmed` | Tasdiqlangan | Подтверждён | Confirmed | مؤكد |
| `order.status.in_preparation` | Tayyorlanmoqda | Готовится | In preparation | قيد التحضير |
| `order.status.ready` | Tayyor | Готов | Ready | جاهز |
| `order.status.out_for_delivery` | Yetkazib berilmoqda | В доставке | Out for delivery | قيد التوصيل |
| `order.status.completed` | Yakunlangan | Завершён | Completed | مكتمل |
| `order.status.rejected` | Rad etilgan | Отклонён | Rejected | مرفوض |
| `order.status.declined_by_customer` | Mijoz rad etdi | Отказ клиента | Declined by customer | مرفوض من العميل |
| `order.status.cancelled` | Bekor qilingan | Отменён | Cancelled | ملغى |
| `order.status.expired` | Muddati o‘tgan | Истёк | Expired | منتهي الصلاحية |
| `payment.unpaid` | To‘lanmagan | Не оплачено | Unpaid | غير مدفوع |
| `payment.paid` | To‘langan | Оплачено | Paid | مدفوع |
| `payment.refunded` | Qaytarilgan | Возвращено | Refunded | مسترد |

## 8. Поддержка, ошибки и AI

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `support.contact` | Operator bilan bog‘lanish | Связаться с оператором | Contact an operator | التواصل مع موظف |
| `support.human_mode` | Suhbatni operator yuritmoqda. | Диалог ведёт оператор. | An operator is handling this chat. | يتولى موظف هذه المحادثة. |
| `error.stale_button` | Tugma eskirgan. Menyuni qaytadan oching. | Кнопка устарела. Откройте меню заново. | This button has expired. Please open the menu again. | انتهت صلاحية هذا الزر. يرجى فتح القائمة مرة أخرى. |
| `error.phone_required` | Aloqa uchun telefon raqamini ko‘rsating: buyurtmani tasdiqlash uchun kerak. | Укажите телефон для связи: он нужен, чтобы подтвердить заказ. | Provide a contact phone number: it is needed to confirm the order. | أدخل رقم هاتف للتواصل: فهو مطلوب لتأكيد الطلب. |
| `error.multiple_of_4` | Samsa miqdori 4 ga karra bo‘lishi kerak. | Количество самсы должно быть кратно 4 шт. | The quantity of samosa must be a multiple of 4 pcs. | يجب أن تكون كمية السمبوسة من مضاعفات 4 قطع. |
| `error.text_only` | Iltimos, matn yuboring yoki tugmalardan foydalaning. | Пришлите текст или пользуйтесь кнопками. | Please send text or use the buttons. | يرجى إرسال نص أو استخدام الأزرار. |
| `error.ai_unavailable` | AI vaqtincha mavjud emas. Buyurtmani tugmalar orqali davom ettirishingiz yoki operatorni chaqirishingiz mumkin. | AI временно недоступен. Можно оформить заказ кнопками или позвать оператора. | AI is temporarily unavailable. You can order using the buttons or contact an operator. | الذكاء الاصطناعي غير متاح مؤقتًا. يمكنك الطلب عبر الأزرار أو التواصل مع موظف. |
| `error.unknown_command` | Noma’lum buyruq. Menyuni ochish uchun /menu yuboring. | Неизвестная команда. Отправьте /menu, чтобы открыть меню. | Unknown command. Send /menu to open the menu. | أمر غير معروف. أرسل /menu لفتح القائمة. |
| `error.open_menu` | Menyudan kerakli bo‘limni tanlang yoki /menu yuboring. | Выберите нужный раздел в меню или отправьте /menu. | Choose a section in the menu or send /menu. | اختر القسم المطلوب من القائمة أو أرسل /menu. |
| `error.section_unavailable` | Bu bo‘lim tez orada ishga tushadi. | Этот раздел скоро заработает. | This section is coming soon. | هذا القسم سيتوفر قريبًا. |
| `error.product_unavailable` | Mahsulot hozir mavjud emas. | Товар сейчас недоступен. | This product is currently unavailable. | هذا المنتج غير متاح حاليًا. |
| `error.invalid_quantity` | Miqdor noto‘g‘ri. | Некорректное количество. | Invalid quantity. | كمية غير صالحة. |
| `error.location_required` | Avval lokatsiyani yuboring. | Сначала отправьте геолокацию. | Please send your location first. | يرجى إرسال موقعك أولًا. |
| `error.orders_paused` | Buyurtmalarni qabul qilish vaqtincha to‘xtatilgan. | Приём заказов временно приостановлен. | Ordering is temporarily paused. | استقبال الطلبات متوقف مؤقتًا. |
| `help.text` | Buyurtma berish uchun «Buyurtma berish» tugmasini bosing yoki /menu buyrug‘ini yuboring. Tilni /language buyrug‘i orqali o‘zgartirishingiz mumkin. Operator bilan bog‘lanish uchun «Yordam» tugmasini bosing. Maxfiylik va AI haqida — /privacy. | Чтобы оформить заказ, нажмите «Заказать» или отправьте /menu. Язык можно сменить командой /language. Для связи с оператором нажмите «Помощь». О приватности и AI — /privacy. | To place an order, tap “Order” or send /menu. You can change the language with /language. To contact an operator, tap “Help”. About privacy and AI — /privacy. | لطلب الشراء اضغط «اطلب الآن» أو أرسل /menu. يمكنك تغيير اللغة عبر /language. للتواصل مع موظف اضغط «المساعدة». للخصوصية والذكاء الاصطناعي — /privacy. |
| `ai.consent.title` | AI yordamidan foydalanish | Использование AI | Using AI | استخدام الذكاء الاصطناعي |
| `ai.consent.text` | Erkin matningizni tushunish uchun u AI xizmatlariga yuborilishi mumkin: {active_providers}. Chatga manzil, geolokatsiya, telefon, ism va boshqa shaxsiy ma’lumotlarni yubormang. Narxlar, mavjudlik, sanalar, buyurtmalar va to‘lovni har doim bot belgilaydi, AI emas. Umumiy savollarga javoblar tekshirilgan bazadan tanlanadi. AI bilan davom etamizmi? | Чтобы быстрее понимать ваши вопросы, свободный текст может обрабатываться сервисами AI: {active_providers}. Не отправляйте в чат адреса, геолокацию, телефоны, имена и другие личные данные. Цены, наличие, даты, заказы и оплату всегда определяет наш бот, а не AI. Ответы на общие вопросы подбираются из проверенной базы. Продолжить с AI? | To better understand your questions, free text may be processed by AI services: {active_providers}. Please do not send addresses, location data, phone numbers, names, or other personal data in the chat. Prices, availability, dates, orders, and payment are always determined by our bot, not by AI. Answers to general questions are selected from a verified knowledge base. Continue with AI? | لفهم أسئلتك بشكل أفضل، قد تتم معالجة النص الحر بواسطة خدمات الذكاء الاصطناعي: {active_providers}. يرجى عدم إرسال العناوين أو بيانات الموقع أو أرقام الهواتف أو الأسماء أو غيرها من البيانات الشخصية في المحادثة. الأسعار والتوفر والتواريخ والطلبات والدفع يحددها دائمًا البوت وليس الذكاء الاصطناعي. يتم اختيار إجابات الأسئلة العامة من قاعدة معرفة موثقة. هل تريد المتابعة مع الذكاء الاصطناعي؟ |
| `ai.consent.accept` | AI bilan davom etish | Продолжить с AI | Continue with AI | المتابعة مع الذكاء الاصطناعي |
| `ai.consent.buttons_only` | Faqat tugmalar | Только кнопки | Buttons only | الأزرار فقط |
| `ai.provider.gemini` | Google Gemini | Google Gemini | Google Gemini | Google Gemini |
| `ai.provider.cloudflare` | Cloudflare Workers AI | Cloudflare Workers AI | Cloudflare Workers AI | Cloudflare Workers AI |
| `ai.provider.openrouter` | OpenRouter | OpenRouter | OpenRouter | OpenRouter |
| `ai.provider.groq` | Groq | Groq | Groq | Groq |
| `ai.consent.granted` | Rozilik qabul qilindi. Endi savollarni matn bilan yozishingiz mumkin. | Согласие получено. Теперь можно писать вопросы текстом. | Consent received. You can now ask questions by text. | تم استلام الموافقة. يمكنك الآن كتابة أسئلتك نصيًا. |
| `ai.consent.needs_resend` | Rozilik qabul qilindi. Iltimos, savolingizni qayta yozing. | Согласие принято. Повторите, пожалуйста, ваш вопрос. | Consent accepted. Please send your question again. | تم قبول الموافقة. يرجى إرسال سؤالك مرة أخرى. |
| `ai.consent.declined` | Yaxshi, AI o‘chirildi. Buyurtmani tugmalar orqali berishingiz mumkin; fikringizni /privacy orqali o‘zgartirish mumkin. | Хорошо, AI отключён. Заказывать можно кнопками; передумать можно командой /privacy. | Okay, AI is disabled. You can order with buttons; you can change this later with /privacy. | حسنًا، تم إيقاف الذكاء الاصطناعي. يمكنك الطلب عبر الأزرار، ويمكنك التغيير لاحقًا عبر /privacy. |
| `ai.consent.revoked` | AI uchun rozilik bekor qilindi. Tugmalar ishlaydi; AI ni /privacy orqali qayta yoqish mumkin. | Согласие на обработку AI отозвано. Работают кнопки; включить AI снова можно командой /privacy. | AI consent has been withdrawn. Buttons keep working; you can enable AI again with /privacy. | تم سحب الموافقة على الذكاء الاصطناعي. تستمر الأزرار في العمل، ويمكنك إعادة تفعيل الذكاء الاصطناعي عبر /privacy. |
| `ai.buttons_mode` | AI o‘chirilgan. Buyurtmani tugmalar orqali bering; AI ni yoqish uchun /privacy. | AI отключён. Оформить заказ можно кнопками; включить AI — /privacy. | AI is disabled. You can order with buttons; enable AI with /privacy. | الذكاء الاصطناعي معطّل. يمكنك الطلب عبر الأزرار، ولتفعيل الذكاء الاصطناعي استخدم /privacy. |
| `ai.pii_blocked` | Xabaringizda shaxsiy ma’lumotlar (telefon, manzil, pochta yoki raqam) borligi uchun uni AI ga yubormadim. Tugmalardan foydalaning yoki shaxsiy ma’lumotlarsiz yozing. | В сообщении есть личные данные (телефон, адрес, почта или номер), поэтому я не отправляю его в AI. Пользуйтесь кнопками или напишите без личных данных. | Your message appears to contain personal data (phone, address, email, or a number), so I did not send it to AI. Please use the buttons or write without personal data. | يبدو أن رسالتك تحتوي على بيانات شخصية (هاتف أو عنوان أو بريد إلكتروني أو رقم)، لذلك لم أرسلها إلى الذكاء الاصطناعي. يرجى استخدام الأزرار أو الكتابة دون بيانات شخصية. |
| `ai.not_understood` | Bu savolga javobni bilmayman. Operator bilan bog‘lanish uchun «Yordam» tugmasini bosing yoki /support yuboring. | Я не знаю ответа на этот вопрос. Чтобы связаться с оператором, нажмите «Помощь» или отправьте /support. | I don’t know the answer to this question. To contact an operator, press “Help” or send /support. | لا أعرف الإجابة على هذا السؤال. للتواصل مع موظف، اضغط «المساعدة» أو أرسل /support. |
| `ai.faq_not_found` | Bu savolga javobni bilmayman: tasdiqlangan bilimlar bazasida hozircha mos yozuv yo‘q. Operator bilan bog‘lanish uchun «Yordam» tugmasini bosing yoki /support yuboring. | Я не знаю ответа на этот вопрос: в проверенной базе знаний пока нет подходящей записи. Чтобы связаться с оператором, нажмите «Помощь» или отправьте /support. | I don’t know the answer to this question: there is no matching verified entry in the knowledge base yet. To contact an operator, press “Help” or send /support. | لا أعرف الإجابة على هذا السؤال: لا يوجد بعد سجل موثّق مطابق في قاعدة المعرفة. للتواصل مع موظف، اضغط «المساعدة» أو أرسل /support. |
| `ai.greeting` | Assalomu alaykum! Qanday yordam bera olaman? Savolingizni yozing yoki menyudan bo‘limni tanlang. | Здравствуйте! Чем могу помочь? Напишите вопрос или выберите раздел в меню. | Hello! How can I help? Write your question or choose a section in the menu. | مرحبًا! كيف يمكنني مساعدتك؟ اكتب سؤالك أو اختر قسمًا من القائمة. |
| `ai.thanks` | Arzimaydi! Yana biror narsa kerak bo‘lsa — yozing yoki menyudan bo‘limni tanlang. | Пожалуйста! Если нужно что-то ещё — напишите или выберите раздел в меню. | You’re welcome! If you need anything else, write to me or choose a section in the menu. | على الرحب والسعة! إذا احتجت إلى أي شيء آخر، اكتب لي أو اختر قسمًا من القائمة. |
| `ai.goodbye` | Xayr! Buyurtmangizni mamnuniyat bilan tayyorlaymiz. | До свидания! Будем рады вашему заказу. | Goodbye! We will be glad to prepare your order. | إلى اللقاء! يسعدنا تحضير طلبك. |
| `ai.operator` | Operator bilan bog‘lanish uchun «Yordam» tugmasini bosing yoki /support yuboring. | Чтобы связаться с оператором, нажмите «Помощь» или отправьте /support. | To contact an operator, press “Help” or send /support. | للتواصل مع موظف، اضغط «المساعدة» أو أرسل /support. |
| `ai.add_option` | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} | {name}: {qty} × {unit} — {total} |
| `ai.add_clarify` | Qancha olishni xohlaysiz? Variantni tanlang: | Уточните количество — выберите подходящий вариант: | Please choose the quantity: | يرجى اختيار الكمية: |
| `privacy.title` | Maxfiylik va AI | Конфиденциальность и AI | Privacy and AI | الخصوصية والذكاء الاصطناعي |
| `privacy.text` | Biz yozishmalarni {retention_days} kungacha, buyurtma ma’lumotlari va geolokatsiyani buyurtmani bajarish uchun saqlaymiz. Erkin matn AI xizmatlari ({active_providers}) tomonidan faqat sizning roziligingiz bilan qayta ishlanadi; manzil, geolokatsiya, telefon va buyurtma tarkibi AI ga yuborilmaydi. Rozilikni istalgan vaqtda bekor qilish mumkin. Ma’lumotlarni o‘chirish uchun administrator bilan bog‘laning. | Мы храним сообщения переписки до {retention_days} дней, данные заказа и геолокацию — для выполнения заказа. Свободный текст обрабатывается AI-сервисами ({active_providers}) только с вашего согласия; адреса, геолокация, телефоны и состав заказа в AI не отправляются. Согласие можно отозвать в любой момент. Для удаления данных свяжитесь с администратором. | We keep chat messages for up to {retention_days} days, and order details and location data to fulfil your order. Free text is processed by AI services ({active_providers}) only with your consent; addresses, location, phone numbers, and order contents are not sent to AI. You can withdraw consent at any time. To request data deletion, contact the administrator. | نحتفظ برسائل المحادثة لمدة تصل إلى {retention_days} يومًا، وبيانات الطلب والموقع لتنفيذ طلبك. تتم معالجة النص الحر بواسطة خدمات الذكاء الاصطناعي ({active_providers}) بموافقتك فقط؛ لا تُرسل العناوين أو الموقع أو أرقام الهاتف أو محتويات الطلب إلى الذكاء الاصطناعي. يمكنك سحب الموافقة في أي وقت. لطلب حذف البيانات تواصل مع المسؤول. |
| `privacy.ai_enable` | AI ga ruxsat berish | Разрешить AI | Allow AI | السماح بالذكاء الاصطناعي |
| `privacy.ai_revoke` | AI roziligini bekor qilish | Отозвать согласие на AI | Withdraw AI consent | سحب الموافقة على الذكاء الاصطناعي |

## 9. Административные строки (черновик)

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `admin.menu.title` | Administrator menyusi | Меню администратора | Administrator menu | قائمة المسؤول |
| `admin.orders` | Buyurtmalar | Заказы | Orders | الطلبات |
| `admin.tickets` | Murojaatlar | Обращения | Tickets | التذاكر |
| `admin.catalog` | Katalog | Каталог | Catalog | الكتالوج |
| `admin.delivery` | Yetkazib berish | Доставка | Delivery | التوصيل |
| `admin.calendar` | Kalendar | Календарь | Calendar | التقويم |
| `admin.juice_today` | Bugungi sharbat | Сок на сегодня | Juice today | عصير اليوم |
| `admin.knowledge` | Bilimlar bazasi | База знаний | Knowledge base | قاعدة المعرفة |
| `admin.admins` | Administratorlar | Администраторы | Administrators | المسؤولون |
| `admin.health` | Tizim holati | Состояние системы | System health | حالة النظام |
| `admin.language` | Til | Язык | Language | اللغة |
| `admin.admins.add` | Administrator qo‘shish | Добавить администратора | Add administrator | إضافة مسؤول |
| `admin.admins.telegram_id` | Telegram ID kiriting | Введите Telegram ID | Enter Telegram ID | أدخل معرف تيليجرام |
| `admin.admins.name` | Ismni kiriting | Введите имя | Enter a name | أدخل الاسم |
| `admin.admins.role` | Rolni tanlang | Выберите роль | Choose a role | اختر الدور |
| `admin.admins.language` | Interfeys tilini tanlang | Выберите язык интерфейса | Choose interface language | اختر لغة الواجهة |
| `admin.role.owner` | Egasi | Владелец | Owner | المالك |
| `admin.role.admin` | Administrator | Администратор | Admin | مسؤول |
| `admin.role.operator` | Operator | Оператор | Operator | موظف |
| `admin.admins.added` | Administrator qo‘shildi: {name} ({role}) | Администратор добавлен: {name} ({role}) | Administrator added: {name} ({role}) | تمت إضافة المسؤول: {name} ({role}) |
| `admin.admins.deactivate` | Faolsizlantirish | Деактивировать | Deactivate | إلغاء التفعيل |
| `admin.admins.activate` | Faollashtirish | Активировать | Activate | تفعيل |
| `admin.delivery.nasr_city_fee` | Nasr City yetkazib berish taxminiy narxi | Ориентир доставки по Nasr City (примерно) | Nasr City delivery estimate (approx.) | تقدير التوصيل داخل مدينة نصر (تقريبي) |
| `admin.delivery.estimate_note` | Bu faqat mijoz uchun taxminiy narx. Buyurtma summasiga kirmaydi — har bir buyurtma narxini administrator kiritadi. | Это только ориентир для клиента. В итог заказа не входит — цену каждого заказа вводит администратор. | This is only a guide for the customer. It is not included in the order total — the administrator enters the fee for each order. | هذا تقدير للمستخدم فقط. لا يدخل في مجموع الطلب — يدخل المسؤول رسوم كل طلب. |
| `admin.delivery.set_fee` | Yetkazib berish narxini belgilash | Назначить стоимость доставки | Set delivery fee | تحديد رسوم التوصيل |
| `admin.delivery.reason` | Narx sababi yoki izohi | Причина или комментарий к цене | Reason or comment for the fee | سبب الرسوم أو تعليق |
| `admin.delivery.quote_required` | Avval yetkazib berish narxini va sababini kiriting — aks holda buyurtmani tasdiqlab bo‘lmaydi. | Сначала укажите стоимость доставки и причину — без этого заказ нельзя одобрить. | Enter the delivery fee and a reason first — the order cannot be approved without them. | أدخل رسوم التوصيل والسبب أولًا — لا يمكن الموافقة على الطلب بدونهما. |
| `admin.order.location` | Mijoz lokatsiyasi | Геолокация клиента | Customer location | موقع العميل |
| `admin.order.contact` | Mijoz kontakti | Контакты клиента | Customer contact | بيانات اتصال العميل |
| `admin.order.phone` | Telefon: {phone} | Телефон: {phone} | Phone: {phone} | الهاتف: {phone} |
| `admin.order.telegram` | Telegram: {telegram} | Telegram: {telegram} | Telegram: {telegram} | تيليجرام: {telegram} |
| `admin.order.open_map` | Xaritada ochish | Открыть на карте | Open in maps | فتح على الخريطة |
| `admin.order.fee_pending` | Yetkazib berish narxi belgilanmagan | Цена доставки не назначена | Delivery fee not set | لم يتم تحديد رسوم التوصيل |
| `admin.order.approve` | Tasdiqlash | Одобрить | Approve | موافقة |
| `admin.order.reject` | Rad etish | Отклонить | Reject | رفض |
| `admin.order.change_delivery` | Yetkazib berishni o‘zgartirish | Изменить доставку | Change delivery | تغيير التوصيل |
| `admin.order.mark_paid` | To‘langan deb belgilash | Отметить «оплачено» | Mark as paid | تحديد كمدفوع |
| `admin.order.refund` | Pulni qaytarish | Возврат | Refund | استرداد |
| `admin.juice_today.open` | Bugun uchun ochish | Открыть на сегодня | Open for today | فتح لليوم |
| `admin.juice_today.qty` | Litr miqdorini kiriting | Введите количество литров | Enter quantity in liters | أدخل الكمية باللترات |
| `admin.calendar.max_orders` | Kunlik buyurtmalar limiti | Дневной лимит заказов | Daily order limit | الحد اليومي للطلبات |
| `admin.section_unavailable` | Bu bo‘lim hozircha ishlab chiqilmoqda. | Этот раздел пока в разработке. | This section is coming soon. | هذا القسم قيد التطوير حاليًا. |
| `admin.access_denied` | Bu amal uchun ruxsat yo‘q. | Недостаточно прав для этого действия. | You do not have permission to do this. | ليس لديك صلاحية لهذا الإجراء. |
| `admin.admins.list_title` | Administratorlar | Администраторы | Administrators | المسؤولون |
| `admin.admins.card` | Ism: {name} · Telegram ID: {telegram_id} · Rol: {role} · Til: {language} · Holat: {status} | Имя: {name} · Telegram ID: {telegram_id} · Роль: {role} · Язык: {language} · Статус: {status} | Name: {name} · Telegram ID: {telegram_id} · Role: {role} · Language: {language} · Status: {status} | الاسم: {name} · معرف تيليجرام: {telegram_id} · الدور: {role} · اللغة: {language} · الحالة: {status} |
| `admin.admins.status_active` | Faol | Активен | Active | نشط |
| `admin.admins.status_inactive` | Faolsizlantirilgan | Деактивирован | Deactivated | غير مفعّل |
| `admin.admins.invalid_telegram_id` | Telegram ID musbat son bo‘lishi kerak. | Telegram ID должен быть положительным числом. | Telegram ID must be a positive number. | يجب أن يكون معرف تيليجرام رقمًا موجبًا. |
| `admin.admins.already_exists` | Bu Telegram ID bilan administrator allaqachon mavjud. | Администратор с таким Telegram ID уже существует. | An administrator with this Telegram ID already exists. | يوجد مسؤول بهذا المعرف بالفعل. |
| `admin.admins.invalid_name` | Ism bo‘sh bo‘lmasligi va 100 belgidan oshmasligi kerak. | Имя не должно быть пустым или длиннее 100 символов. | The name must not be empty or longer than 100 characters. | يجب ألا يكون الاسم فارغًا أو أطول من 100 حرف. |
| `admin.admins.change_role` | Rolni o‘zgartirish | Изменить роль | Change role | تغيير الدور |
| `admin.admins.change_name` | Ismni o‘zgartirish | Изменить имя | Change name | تغيير الاسم |
| `admin.admins.change_language` | Tilni o‘zgartirish | Изменить язык | Change language | تغيير اللغة |
| `admin.admins.last_owner` | Oxirgi faol egasini o‘chirib bo‘lmaydi yoki rolini pasaytirib bo‘lmaydi. | Нельзя деактивировать или понизить последнего активного владельца. | The last active owner cannot be deactivated or demoted. | لا يمكن إلغاء تفعيل آخر مالك نشط أو خفض دوره. |
| `admin.order.card_title` | Buyurtma {number} | Заказ {number} | Order {number} | الطلب {number} |
| `admin.order.open` | Buyurtmani ochish | Открыть заказ | Open order | فتح الطلب |
| `admin.order.list_title` | So‘nggi buyurtmalar | Последние заказы | Recent orders | أحدث الطلبات |
| `admin.order.list_empty` | Hozircha buyurtmalar yo‘q. | Заказов пока нет. | There are no orders yet. | لا توجد طلبات بعد. |
| `admin.order.new` | Yangi buyurtma {number} tekshiruvni kutmoqda. | Новый заказ {number} ждёт проверки. | New order {number} is awaiting review. | طلب جديد {number} بانتظار المراجعة. |
| `admin.order.status` | Holat: {status} | Статус: {status} | Status: {status} | الحالة: {status} |
| `admin.order.payment` | To‘lov: {status} | Оплата: {status} | Payment: {status} | الدفع: {status} |
| `admin.order.item_line` | • {name} — {units} × {unit} — {total} | • {name} — {units} × {unit} — {total} | • {name} — {units} × {unit} — {total} | • {name} — {units} × {unit} — {total} |
| `admin.order.item_line_pieces` | • {name} — {units} × {unit} ({qty} dona) — {total} | • {name} — {units} × {unit} ({qty} шт.) — {total} | • {name} — {units} × {unit} ({qty} pcs) — {total} | • {name} — {units} × {unit} ({qty} قطعة) — {total} |
| `admin.order.subtotal` | Mahsulotlar summasi: {subtotal} | Сумма по товарам: {subtotal} | Items subtotal: {subtotal} | مجموع المنتجات: {subtotal} |
| `admin.order.total` | Jami: {total} | Итог: {total} | Total: {total} | المجموع: {total} |
| `admin.order.zone` | Zona: {zone} | Зона: {zone} | Zone: {zone} | المنطقة: {zone} |
| `admin.order.fee_reason` | Sabab: {reason} | Причина: {reason} | Reason: {reason} | السبب: {reason} |
| `admin.order.fulfillment.nasr_city` | Yetkazib berish — Nasr City | Доставка — Nasr City | Delivery — Nasr City | توصيل — مدينة نصر |
| `admin.order.fulfillment.outside_nasr_city` | Yetkazib berish — Nasr City tashqarisida | Доставка — за пределами Nasr City | Delivery — outside Nasr City | توصيل — خارج مدينة نصر |
| `admin.order.fulfillment.pickup` | Olib ketish | Самовывоз | Pickup | الاستلام من الفرع |
| `admin.order.estimate` | Nasr City bo‘yicha taxminiy narx: {fee}. Jami summaga kirmaydi. | Ориентир по Nasr City: примерно {fee}. В итог не входит. | Nasr City guide price: approx. {fee}. Not included in the total. | السعر التقريبي داخل مدينة نصر: حوالي {fee}. لا يدخل في المجموع. |
| `admin.order.notes` | Izohlar: | Заметки: | Notes: | ملاحظات: |
| `admin.order.assigned` | Ishda: {name} | В работе: {name} | Assigned to: {name} | المسؤول: {name} |
| `admin.order.note` | Izoh | Заметка | Note | ملاحظة |
| `admin.order.takeover` | Ishga olish | Взять в работу | Take in work | أخذ الطلب |
| `admin.order.assign` | Ijrochini tayinlash | Назначить исполнителя | Assign executor | تعيين منفذ |
| `admin.order.reassign` | Ijrochini o‘zgartirish | Изменить исполнителя | Change assignee | تغيير المنفذ |
| `admin.order.assign_title` | {number} buyurtmasi uchun ijrochini tanlang: | Выберите исполнителя заказа {number}: | Choose an assignee for order {number}: | اختر منفذ الطلب {number}: |
| `admin.order.assign_empty` | Tayinlash uchun mavjud ijrochilar yo‘q. | Нет доступных исполнителей для назначения. | No assignees are available. | لا يوجد منفذون متاحون للتعيين. |
| `admin.order.assignee_unavailable` | Ijrochi mavjud emas yoki faolsizlantirilgan. | Исполнитель недоступен или деактивирован. | The assignee is unavailable or deactivated. | المنفذ غير متاح أو معطّل. |
| `admin.order.assigned_done` | Ijrochi tayinlandi: {name} | Исполнитель назначен: {name} | Assignee set: {name} | تم تعيين المنفذ: {name} |
| `admin.order.assigned_to_you` | Sizga {number} buyurtmasi tayinlandi. | Вам назначен заказ {number}. | Order {number} has been assigned to you. | تم تعيين الطلب {number} لك. |
| `admin.order.cancel` | Buyurtmani bekor qilish | Отменить заказ | Cancel order | إلغاء الطلب |
| `admin.order.refresh` | Yangilash | Обновить | Refresh | تحديث |
| `admin.order.note_prompt` | Izoh matnini kiriting (1000 belgigacha): | Введите текст заметки (до 1000 символов): | Enter the note text (up to 1000 characters): | أدخل نص الملاحظة (حتى 1000 حرف): |
| `admin.order.fee_prompt` | Yetkazib berish narxini EGP da kiriting (manfiy bo‘lmagan son, nuqtadan keyin ikki xona, masalan 100.00): | Введите стоимость доставки в EGP (неотрицательное число, две цифры после точки, например 100.00): | Enter the delivery fee in EGP (a non-negative number with two decimal places, e.g. 100.00): | أدخل رسوم التوصيل بالجنيه المصري (رقم غير سالب بخانتين عشريتين، مثل 100.00): |
| `admin.order.fee_reason_prompt` | Yetkazib berish narxi uchun sabab yoki izoh kiriting: | Укажите причину или комментарий к цене доставки: | Enter a reason or comment for the delivery fee: | أدخل سببًا أو تعليقًا على رسوم التوصيل: |
| `admin.order.reject_prompt` | Buyurtmani rad etish sababini kiriting: | Укажите причину отклонения заказа: | Enter the reason for rejecting the order: | أدخل سبب رفض الطلب: |
| `admin.order.cancel_prompt` | Buyurtmani bekor qilish sababini kiriting: | Укажите причину отмены заказа: | Enter the reason for cancelling the order: | أدخل سبب إلغاء الطلب: |
| `admin.order.refund_prompt` | Pulni qaytarish sababini kiriting: | Укажите причину возврата денег: | Enter the reason for the refund: | أدخل سبب استرداد المبلغ: |
| `admin.order.change_delivery_title` | Yangi qabul qilish usuli yoki zonani tanlang: | Выберите новый способ получения или зону: | Choose the new fulfillment method or zone: | اختر طريقة الاستلام أو المنطقة الجديدة: |
| `admin.order.change_delivery_reason_prompt` | Qabul qilish usuli yoki zonani o‘zgartirish sababini kiriting: | Укажите причину изменения способа получения или зоны: | Enter the reason for changing the fulfillment method or zone: | أدخل سبب تغيير طريقة الاستلام أو المنطقة: |
| `admin.order.invalid_fee` | Yetkazib berish narxi noto‘g‘ri. EGP da manfiy bo‘lmagan sonni nuqtadan keyin ikki xona bilan kiriting. | Некорректная стоимость доставки. Введите неотрицательное число в EGP с двумя знаками после точки. | Invalid delivery fee. Enter a non-negative number in EGP with two decimal places. | رسوم التوصيل غير صالحة. أدخل رقمًا غير سالب بالجنيه المصري بخانتين عشريتين. |
| `admin.order.invalid_reason` | Sabab bo‘sh bo‘lmasligi va 500 belgidan oshmasligi kerak. | Причина должна быть непустой и не длиннее 500 символов. | The reason must not be empty or longer than 500 characters. | يجب ألا يكون السبب فارغًا أو أطول من 500 حرف. |
| `admin.order.invalid_note` | Izoh bo‘sh bo‘lmasligi va 1000 belgidan oshmasligi kerak. | Заметка должна быть непустой и не длиннее 1000 символов. | The note must not be empty or longer than 1000 characters. | يجب ألا تكون الملاحظة فارغة أو أطول من 1000 حرف. |
| `admin.order.delivery_requires_location` | Olib ketishdan yetkazib berishga o‘tish faqat mijoz yangi geolokatsiya yuborgandan keyin mumkin. | Переход с самовывоза на доставку возможен только после новой геолокации клиента. | Switching from pickup to delivery is possible only after the customer sends a new location. | التحويل من الاستلام من الفرع إلى التوصيل ممكن فقط بعد إرسال العميل موقعًا جديدًا. |
| `admin.order.nothing_to_change` | Hech narsa o‘zgarmadi: xuddi shu qabul qilish usuli yoki zona tanlangan. | Ничего не изменилось: выбран тот же способ получения или зона. | Nothing changed: the same fulfillment method or zone is selected. | لم يتغير شيء: تم اختيار نفس طريقة الاستلام أو المنطقة. |
| `admin.order.paid_too_early` | To‘lovni faqat buyurtma tayyor bo‘lgandan yoki naqd pul olingandan keyin belgilash mumkin. | Отметить оплату можно только после готовности заказа или получения наличных. | Payment can be marked only after the order is ready or cash is received. | يمكن تحديد الدفع فقط بعد جهوزية الطلب أو استلام النقد. |
| `admin.order.already_paid` | Buyurtma allaqachon to‘langan deb belgilangan. | Заказ уже отмечен оплаченным. | The order is already marked as paid. | تم تحديد الطلب كمدفوع بالفعل. |
| `admin.order.not_paid` | Pulni qaytarish faqat «to‘langan» belgisidan keyin mumkin. | Возврат возможен только после отметки «оплачено». | A refund is possible only after the order is marked as paid. | الاسترداد ممكن فقط بعد تحديد الطلب كمدفوع. |
| `admin.order.advance.in_preparation` | Tayyorlashni boshlash | Начать приготовление | Start preparation | بدء التحضير |
| `admin.order.advance.ready` | Buyurtma tayyor | Заказ готов | Order is ready | الطلب جاهز |
| `admin.order.advance.out_for_delivery` | Yetkazib berishga topshirish | Передать в доставку | Out for delivery | إرسال للتوصيل |
| `admin.order.advance.completed_pickup` | Buyurtma topshirildi | Заказ выдан | Order handed over | تم تسليم الطلب |
| `admin.order.advance.completed_delivery` | Yetkazib berildi | Доставлен | Delivered | تم التوصيل |
| `admin.order.customer_accepted` | Mijoz {number} buyurtmasini qabul qildi. Holat: {status}. | Клиент принял заказ {number}. Статус: {status}. | The customer accepted order {number}. Status: {status}. | قبل العميل الطلب {number}. الحالة: {status}. |
| `admin.order.customer_declined` | Mijoz {number} buyurtmasidan voz kechdi. Holat: {status}. | Клиент отказался от заказа {number}. Статус: {status}. | The customer declined order {number}. Status: {status}. | رفض العميل الطلب {number}. الحالة: {status}. |
| `admin.order.revise` | Qayta ko‘rib chiqish | Пересмотреть | Revise | مراجعة |
| `support.ticket_opened` | Murojaat {number} yaratildi. Operator shu chatda javob beradi. | Обращение {number} создано. Оператор ответит здесь в чате. | Ticket {number} created. An operator will reply here in this chat. | تم إنشاء التذكرة {number}. سيرد الموظف هنا في المحادثة. |
| `support.client_location` | Mijoz joylashuvini yubordi | Клиент отправил геолокацию | The customer sent a location | أرسل العميل موقعه الجغرافي |
| `support.client_non_text` | Matnsiz xabar | Сообщение без текста | Message without text | رسالة بدون نص |
| `admin.tickets.empty` | Hozircha faol murojaatlar yo‘q. | Активных обращений нет. | No active tickets. | لا توجد تذاكر نشطة. |
| `admin.tickets.card_title` | Murojaat {number} | Обращение {number} | Ticket {number} | التذكرة {number} |
| `admin.tickets.status` | Holat: {status} | Статус: {status} | Status: {status} | الحالة: {status} |
| `admin.tickets.status.open` | Ochiq | Открыт | Open | مفتوحة |
| `admin.tickets.status.assigned` | Ishda | В работе | In progress | قيد المعالجة |
| `admin.tickets.status.waiting_customer` | Mijoz javobini kutmoqda | Ожидает клиента | Waiting for customer | بانتظار العميل |
| `admin.tickets.status.closed` | Yopilgan | Закрыт | Closed | مغلقة |
| `admin.tickets.assigned` | Tayinlangan: {name} | Назначен: {name} | Assigned to: {name} | مسند إلى: {name} |
| `admin.tickets.unassigned` | Tayinlanmagan | Не назначен | Unassigned | غير مسند |
| `admin.tickets.client_language` | Mijoz tili: {language} | Язык клиента: {language} | Customer language: {language} | لغة العميل: {language} |
| `admin.tickets.messages_title` | So‘nggi xabarlar: | Последние сообщения: | Latest messages: | آخر الرسائل: |
| `admin.tickets.no_messages` | Hozircha xabarlar yo‘q. | Сообщений пока нет. | No messages yet. | لا توجد رسائل بعد. |
| `admin.tickets.sender.customer` | Mijoz | Клиент | Customer | العميل |
| `admin.tickets.sender.admin` | Administrator {name} | Администратор {name} | Administrator {name} | الموظف {name} |
| `admin.tickets.sender.bot` | Bot | Бот | Bot | البوت |
| `admin.tickets.sender.system` | Tizim | Система | System | النظام |
| `admin.tickets.reply` | Javob berish | Ответить | Reply | الرد |
| `admin.tickets.take` | Suhbatni olish | Взять диалог | Take over chat | تولي المحادثة |
| `admin.tickets.return_bot` | Botga qaytarish | Вернуть боту | Return to bot | إعادة إلى البوت |
| `admin.tickets.close` | Murojaatni yopish | Закрыть тикет | Close ticket | إغلاق التذكرة |
| `admin.tickets.refresh` | Yangilash | Обновить | Refresh | تحديث |
| `admin.tickets.back` | Ro‘yxatga | К списку | Back to list | العودة إلى القائمة |
| `admin.tickets.open` | Murojaatni ochish | Открыть тикет | Open ticket | فتح التذكرة |
| `admin.tickets.cancel_reply` | Javobni bekor qilish | Отмена ответа | Cancel reply | إلغاء الرد |
| `admin.tickets.new_ticket` | Yangi murojaat {number}. Mijoz javob kutmoqda. | Новое обращение {number}. Клиент ждёт ответа. | New ticket {number}. The customer is waiting for a reply. | تذكرة جديدة {number}. العميل بانتظار الرد. |
| `admin.tickets.message_from_client` | {number} murojaati bo‘yicha xabar: {text} | Сообщение по обращению {number}: {text} | Message on ticket {number}: {text} | رسالة بخصوص التذكرة {number}: {text} |
| `admin.tickets.reply_prompt` | {number} murojaati bo‘yicha mijozga javob matnini yuboring. | Отправьте текст ответа клиенту по обращению {number}. | Send the reply text to the customer for ticket {number}. | أرسل نص الرد إلى العميل بخصوص التذكرة {number}. |
| `admin.tickets.reply_cancelled` | Javob bekor qilindi. | Ответ отменён. | Reply cancelled. | تم إلغاء الرد. |
| `admin.tickets.reply_sent` | {number} murojaati bo‘yicha javob mijozga yetkazildi. | Ответ по обращению {number} доставлен клиенту. | The reply for ticket {number} was delivered to the customer. | تم تسليم الرد بخصوص التذكرة {number} إلى العميل. |
| `admin.tickets.reply_undeliverable` | {number} murojaati bo‘yicha javobni yetkazib bo‘lmadi: mijoz botni bloklagan. | Не удалось доставить ответ по обращению {number}: клиент заблокировал бота. | The reply for ticket {number} could not be delivered: the customer blocked the bot. | تعذر تسليم الرد بخصوص التذكرة {number}: قام العميل بحظر البوت. |
| `admin.tickets.reply_failed` | {number} murojaati bo‘yicha javobni Telegram xatosi sababli yetkazib bo‘lmadi. | Не удалось доставить ответ по обращению {number} из-за ошибки Telegram. | The reply for ticket {number} could not be delivered due to a Telegram error. | تعذر تسليم الرد بخصوص التذكرة {number} بسبب خطأ في Telegram. |
| `admin.tickets.reply_invalid` | Javob matni bo‘sh yoki juda uzun (4096 belgigacha). | Текст ответа пуст или слишком длинный (до 4096 символов). | The reply is empty or too long (up to 4096 characters). | نص الرد فارغ أو طويل جداً (حتى 4096 حرفاً). |
| `admin.tickets.reply_session_expired` | Javob sessiyasi muddati tugadi. «Javob berish» tugmasini qayta bosing. | Сессия ответа истекла. Нажмите «Ответить» ещё раз. | The reply session has expired. Press "Reply" again. | انتهت صلاحية جلسة الرد. اضغط "الرد" مرة أخرى. |
| `admin.tickets.reply_conflict` | Sizda {number} murojaati bo‘yicha faol javob bor. Bu murojaat bo‘yicha javobni boshlash uchun avvalgisini almashtirasizmi? | У вас уже есть активный ответ по обращению {number}. Начать ответ по этому обращению вместо него? | You already have an active reply for ticket {number}. Start replying to this ticket instead? | لديك بالفعل رد نشط على التذكرة {number}. هل تريد بدء الرد على هذه التذكرة بدلاً منه؟ |
| `admin.tickets.reply_replace` | Javobni almashtirish | Заменить ответ | Replace reply | استبدال الرد |
| `admin.tickets.taken` | Suhbat olindi: {number}. | Диалог взят: обращение {number}. | Chat taken over: ticket {number}. | تم تولي المحادثة: التذكرة {number}. |
| `admin.tickets.taken_other` | Murojaatni allaqachon boshqa administrator olgan. | Обращение уже взял другой администратор. | Another administrator has already taken this ticket. | قام موظف آخر بتولي هذه التذكرة بالفعل. |
| `admin.tickets.closed` | Murojaat yopilgan. | Обращение закрыто. | The ticket is closed. | التذكرة مغلقة. |
| `admin.tickets.returned_bot` | Suhbat botga qaytarildi ({number}). | Диалог возвращён боту (обращение {number}). | The chat was returned to the bot (ticket {number}). | تمت إعادة المحادثة إلى البوت (التذكرة {number}). |
| `admin.tickets.closed_done` | {number} murojaati yopildi. | Обращение {number} закрыто. | Ticket {number} closed. | تم إغلاق التذكرة {number}. |
| `admin.tickets.list_title` | Murojaatlar | Обращения | Tickets | التذاكر |

## 10. Администрирование каталога и доставки

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `admin.catalog.list_title` | Katalog mahsulotlari | Каталог товаров | Product catalog | كتالوج المنتجات |
| `admin.catalog.card_title` | Mahsulot: {name} ({sku}) | Товар: {name} ({sku}) | Product: {name} ({sku}) | المنتج: {name} ({sku}) |
| `admin.catalog.price` | Narx: {price} | Цена: {price} | Price: {price} | السعر: {price} |
| `admin.catalog.pack_size` | Paket: {value} dona | Упаковка: {value} шт. | Pack: {value} pcs | العبوة: {value} قطعة |
| `admin.catalog.min_qty` | Minimal: {value} | Минимум: {value} | Minimum: {value} | الحد الأدنى: {value} |
| `admin.catalog.qty_step` | Qadam: {value} | Шаг: {value} | Step: {value} | الخطوة: {value} |
| `admin.catalog.lead_time_days` | Tayyorlash muddati: {value} kun | Срок изготовления: {value} дн. | Lead time: {value} days | مدة التحضير: {value} يوم |
| `admin.catalog.same_day_ready_stock` | Bugungi qoldiq: {value} | Остаток на сегодня: {value} | Same-day stock: {value} | مخزون اليوم: {value} |
| `admin.catalog.active` | Holat: {value} | Статус: {value} | Status: {value} | الحالة: {value} |
| `admin.catalog.status_active` | Faol | Активен | Active | نشط |
| `admin.catalog.status_inactive` | O‘chirilgan | Выключен | Disabled | معطّل |
| `admin.catalog.translations` | Tarjimalar: {value} | Переводы: {value} | Translations: {value} | الترجمات: {value} |
| `admin.catalog.translations_complete` | barcha 4 til | все 4 языка | all 4 languages | جميع اللغات الأربع |
| `admin.catalog.translations_missing` | yetishmaydi: {locales} | не хватает: {locales} | missing: {locales} | الناقص: {locales} |
| `admin.catalog.edit_price` | Narxni o‘zgartirish | Изменить цену | Change price | تغيير السعر |
| `admin.catalog.edit_pack_size` | Paketni o‘zgartirish | Изменить упаковку | Change pack size | تغيير حجم العبوة |
| `admin.catalog.edit_min_qty` | Minimalni o‘zgartirish | Изменить минимум | Change minimum | تغيير الحد الأدنى |
| `admin.catalog.edit_qty_step` | Qadamni o‘zgartirish | Изменить шаг | Change step | تغيير الخطوة |
| `admin.catalog.edit_lead_time` | Muddatni o‘zgartirish | Изменить срок | Change lead time | تغيير المدة |
| `admin.catalog.toggle_stock` | Bugungi qoldiqni almashtirish | Переключить остаток на сегодня | Toggle same-day stock | تبديل مخزون اليوم |
| `admin.catalog.toggle_active` | Faollikni almashtirish | Включить/выключить товар | Enable/disable product | تفعيل/تعطيل المنتج |
| `admin.catalog.translations_button` | Tarjimalar | Переводы | Translations | الترجمات |
| `admin.catalog.back_to_list` | Katalogga | К каталогу | Back to catalog | العودة إلى الكتالوج |
| `admin.catalog.translations_title` | «{name}» uchun tarjima tilini tanlang: | Выберите язык перевода для «{name}»: | Choose a translation language for “{name}”: | اختر لغة الترجمة لـ «{name}»: |
| `admin.catalog.translation_locale_title` | «{name}» ({lang}) tarjimasi: | Перевод «{name}» ({lang}): | Translation of “{name}” ({lang}): | ترجمة «{name}» ({lang}): |
| `admin.catalog.field.name` | Nomi | Название | Name | الاسم |
| `admin.catalog.field.short_name` | Qisqa nom | Короткое название | Short name | الاسم المختصر |
| `admin.catalog.field.description` | Tavsif | Описание | Description | الوصف |
| `admin.catalog.field.unit_label` | O‘lchov birligi | Единица измерения | Unit | وحدة القياس |
| `admin.catalog.prompt_price` | Yangi narxni EGP da kiriting (manfiy bo‘lmagan son, nuqtadan keyin ikki xona, masalan 110.00): | Введите новую цену в EGP (неотрицательное число, две цифры после точки, например 110.00): | Enter the new price in EGP (a non-negative number with two decimal places, e.g. 110.00): | أدخل السعر الجديد بالجنيه المصري (رقم غير سالب بخانتين عشريتين، مثل 110.00): |
| `admin.catalog.prompt_pack_size` | Paket hajmini kiriting (0 dan katta butun son): | Введите размер упаковки (целое число больше 0): | Enter the pack size (an integer greater than 0): | أدخل حجم العبوة (عدد صحيح أكبر من 0): |
| `admin.catalog.prompt_min_qty` | Minimal miqdorni kiriting (0 dan katta butun son, qadamga karrali): | Введите минимальное количество (целое число больше 0, кратно шагу): | Enter the minimum quantity (an integer greater than 0, a multiple of the step): | أدخل الحد الأدنى للكمية (عدد صحيح أكبر من 0 ومضاعف للخطوة): |
| `admin.catalog.prompt_qty_step` | Miqdor qadamini kiriting (0 dan katta butun son, paketga karrali): | Введите шаг количества (целое число больше 0, кратно упаковке): | Enter the quantity step (an integer greater than 0, a multiple of the pack): | أدخل خطوة الكمية (عدد صحيح أكبر من 0 ومضاعف للعبوة): |
| `admin.catalog.prompt_lead_time` | Tayyorlash muddatini kunlarda kiriting (0 dan boshlab butun son): | Введите срок изготовления в днях (целое число от 0): | Enter the lead time in days (an integer from 0): | أدخل مدة التحضير بالأيام (عدد صحيح من 0): |
| `admin.catalog.prompt_translation` | «{field}» ({lang}) uchun yangi qiymatni kiriting: | Введите новое значение для «{field}» ({lang}): | Enter the new value for “{field}” ({lang}): | أدخل القيمة الجديدة لـ «{field}» ({lang}): |
| `admin.catalog.invalid_price` | Narx noto‘g‘ri. EGP da manfiy bo‘lmagan sonni nuqtadan keyin ikki xona bilan kiriting. | Некорректная цена. Введите неотрицательное число в EGP с двумя знаками после точки. | Invalid price. Enter a non-negative number in EGP with two decimal places. | السعر غير صحيح. أدخل رقمًا غير سالب بالجنيه المصري بخانتين عشريتين. |
| `admin.catalog.invalid_number` | Ruxsat etilgan oraliqda butun son kiriting. | Введите целое число в допустимых пределах. | Enter an integer within the allowed range. | أدخل عددًا صحيحًا ضمن النطاق المسموح. |
| `admin.catalog.invalid_rule` | Qiymatlar mos emas: qadam paketga karrali va undan kichik bo‘lmasligi, minimal esa qadamga karrali va paketdan kichik bo‘lmasligi kerak. | Значения несовместимы: шаг должен быть кратен упаковке и не меньше неё, минимум — кратен шагу и не меньше упаковки. | The values are incompatible: the step must be a multiple of the pack and not smaller, and the minimum must be a multiple of the step and not smaller than the pack. | القيم غير متوافقة: يجب أن تكون الخطوة مضاعفة للعبوة وليست أصغر منها، والحد الأدنى مضاعفًا للخطوة وليس أصغر من العبوة. |
| `admin.catalog.invalid_text` | Matn bo‘sh bo‘lmasligi va ruxsat etilgan uzunlikdan oshmasligi kerak. | Текст не должен быть пустым или длиннее допустимого. | The text must not be empty or longer than allowed. | يجب ألا يكون النص فارغًا أو أطول من المسموح. |
| `admin.catalog.translations_required` | Mahsulotni barcha 4 tilda tarjimalarsiz yoqib bo‘lmaydi. | Нельзя включить товар без переводов на все 4 языка. | A product cannot be enabled without translations in all 4 languages. | لا يمكن تفعيل المنتج بدون ترجمات لجميع اللغات الأربع. |
| `admin.catalog.saved` | Saqlandi. | Сохранено. | Saved. | تم الحفظ. |
| `admin.delivery.title` | Yetkazib berish va olib ketish | Доставка и самовывоз | Delivery and pickup | التوصيل والاستلام |
| `admin.delivery.zones_title` | Yetkazib berish zonalari: | Зоны доставки: | Delivery zones: | مناطق التوصيل: |
| `admin.delivery.zone_estimate` | • {name} — taxminan {fee} (jami summaga kirmaydi) | • {name} — ориентир примерно {fee} (в итог не входит) | • {name} — guide price approx. {fee} (not included in the total) | • {name} — سعر تقريبي حوالي {fee} (لا يدخل في المجموع) |
| `admin.delivery.zone_negotiated` | • {name} — narx kelishiladi, taxminiy narx yo‘q | • {name} — цена договорная, без ориентира | • {name} — negotiated price, no guide price | • {name} — السعر بالتفاوض، بدون سعر تقريبي |
| `admin.delivery.zone_disabled` | o‘chirilgan | выключена | disabled | معطّلة |
| `admin.delivery.pickup_title` | Olib ketish: | Самовывоз: | Pickup: | الاستلام من الفرع: |
| `admin.delivery.pickup_address_line` | Manzil: {value} | Адрес: {value} | Address: {value} | العنوان: {value} |
| `admin.delivery.pickup_hours_line` | Vaqt: {value} | Часы: {value} | Hours: {value} | الساعات: {value} |
| `admin.delivery.not_set` | ko‘rsatilmagan | не указано | not set | غير محدد |
| `admin.delivery.change_estimate` | Nasr City taxminiy narxini o‘zgartirish | Изменить ориентир Nasr City | Change the Nasr City guide price | تغيير السعر التقريبي لمدينة نصر |
| `admin.delivery.change_pickup_address` | Olib ketish manzilini o‘zgartirish | Изменить адрес самовывоза | Change the pickup address | تغيير عنوان الاستلام |
| `admin.delivery.change_pickup_hours` | Olib ketish vaqtini o‘zgartirish | Изменить часы самовывоза | Change the pickup hours | تغيير ساعات الاستلام |
| `admin.delivery.estimate_prompt` | Nasr City bo‘yicha yangi taxminiy narxni EGP da kiriting (manfiy bo‘lmagan son, nuqtadan keyin ikki xona, masalan 100.00): | Введите новый ориентир доставки по Nasr City в EGP (неотрицательное число, две цифры после точки, например 100.00): | Enter the new Nasr City delivery guide price in EGP (a non-negative number with two decimal places, e.g. 100.00): | أدخل السعر التقريبي الجديد للتوصيل داخل مدينة نصر بالجنيه المصري (رقم غير سالب بخانتين عشريتين، مثل 100.00): |
| `admin.delivery.pickup_address_prompt` | Olib ketish manzilini kiriting (500 belgigacha): | Введите адрес самовывоза (до 500 символов): | Enter the pickup address (up to 500 characters): | أدخل عنوان الاستلام (حتى 500 حرف): |
| `admin.delivery.pickup_hours_prompt` | Olib ketish vaqtini kiriting (500 belgigacha): | Введите часы самовывоза (до 500 символов): | Enter the pickup hours (up to 500 characters): | أدخل ساعات الاستلام (حتى 500 حرف): |
| `admin.delivery.invalid_fee` | Noto‘g‘ri taxminiy narx. EGP da manfiy bo‘lmagan sonni nuqtadan keyin ikki xona bilan kiriting. | Некорректный ориентир. Введите неотрицательное число в EGP с двумя знаками после точки. | Invalid guide price. Enter a non-negative number in EGP with two decimal places. | السعر التقريبي غير صحيح. أدخل رقمًا غير سالب بالجنيه المصري بخانتين عشريتين. |
| `admin.delivery.invalid_text` | Matn bo‘sh bo‘lmasligi va 500 belgidan oshmasligi kerak. | Текст не должен быть пустым или длиннее 500 символов. | The text must not be empty or longer than 500 characters. | يجب ألا يكون النص فارغًا أو أطول من 500 حرف. |
| `admin.delivery.saved` | Saqlandi. | Сохранено. | Saved. | تم الحفظ. |

## 11. Администрирование календаря и сока на сегодня

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `admin.calendar.month_title` | Kalendar: {month} | Календарь: {month} | Calendar: {month} | التقويم: {month} |
| `admin.calendar.month_card` | Belgilar: ✓ — ochiq, ! — to‘lib ketgan, · — ochilmagan, belgisiz — yopiq | Легенда: ✓ — открыта, ! — переполнена, · — не открыта, без значка — закрыта | Legend: ✓ — open, ! — overbooked, · — not opened, no mark — closed | الرموز: ✓ — مفتوح، ! — ممتلئ، · — غير مفتوح، بدون رمز — مغلق |
| `admin.calendar.card_title` | Sana: {date} ({tz}) | Дата: {date} ({tz}) | Date: {date} ({tz}) | التاريخ: {date} ({tz}) |
| `admin.calendar.status` | Holat: {status} | Статус: {status} | Status: {status} | الحالة: {status} |
| `admin.calendar.status_open` | ochiq | открыта | open | مفتوح |
| `admin.calendar.status_closed` | yopiq | закрыта | closed | مغلق |
| `admin.calendar.status_none` | ochilmagan | не открыта | not opened | غير مفتوح |
| `admin.calendar.max_orders_line` | Kunlik buyurtmalar limiti: {max} | Дневной лимит заказов: {max} | Daily order limit: {max} | الحد اليومي للطلبات: {max} |
| `admin.calendar.max_orders_unset` | belgilanmagan | не задан | not set | غير محدد |
| `admin.calendar.active_orders_line` | Faol buyurtmalar: {count} | Активных заказов: {count} | Active orders: {count} | الطلبات النشطة: {count} |
| `admin.calendar.overbooked_warning` | Diqqat: faol buyurtmalar kunlik limitdan ko‘p. Yangi bronlar bloklanadi, mavjud buyurtmalar bekor qilinmaydi. | Внимание: активных заказов больше дневного лимита. Новые брони блокируются, существующие заказы не отменяются. | Warning: active orders exceed the daily limit. New bookings are blocked; existing orders are not cancelled. | تنبيه: الطلبات النشطة تتجاوز الحد اليومي. الحجوزات الجديدة محظورة والطلبات الحالية لا تُلغى. |
| `admin.calendar.product_overbooked_warning` | {product}: band {used} limitdan {limit} ko‘p. Yangi bronlar bloklanadi, mavjud buyurtmalar bekor qilinmaydi. | {product}: занято {used} больше лимита {limit}. Новые брони блокируются, существующие заказы не отменяются. | {product}: used {used} exceeds the limit {limit}. New bookings are blocked; existing orders are not cancelled. | {product}: المحجوز {used} يتجاوز الحد {limit}. الحجوزات الجديدة محظورة والطلبات الحالية لا تُلغى. |
| `admin.calendar.product_limits_title` | Sana uchun mahsulot limitlari (oldindan buyurtma): | Лимиты товаров на дату (предзаказ): | Product limits for the date (preorder): | حدود المنتجات لهذا التاريخ (طلب مسبق): |
| `admin.calendar.product_limit_line` | • {product}: limit {limit}, band {used} | • {product}: лимит {limit}, занято {used} | • {product}: limit {limit}, used {used} | • {product}: الحد {limit}، المحجوز {used} |
| `admin.calendar.no_limit` | limitsiz | без лимита | no limit | بلا حد |
| `admin.calendar.deadline_line` | Qabul muddati (deadline): {value} | Дедлайн приёма: {value} | Order deadline: {value} | آخر موعد للطلب: {value} |
| `admin.calendar.deadline_none` | belgilanmagan | не задан | not set | غير محدد |
| `admin.calendar.note_line` | Izoh: {value} | Заметка: {value} | Note: {value} | ملاحظة: {value} |
| `admin.calendar.note_none` | yo‘q | нет | none | لا توجد |
| `admin.calendar.edit_max_orders` | Kunlik buyurtmalar limiti | Дневной лимит заказов | Daily order limit | الحد اليومي للطلبات |
| `admin.calendar.edit_product_limit` | Limit: {product} | Лимит: {product} | Limit: {product} | الحد: {product} |
| `admin.calendar.edit_deadline` | Qabul muddati | Дедлайн приёма | Order deadline | آخر موعد للطلب |
| `admin.calendar.edit_note` | Izoh | Заметка | Note | ملاحظة |
| `admin.calendar.open` | Sanani ochish | Открыть дату | Open date | فتح التاريخ |
| `admin.calendar.close` | Sanani yopish | Закрыть дату | Close date | إغلاق التاريخ |
| `admin.calendar.bulk_button` | Butun oyni ochish | Открыть весь месяц | Open the whole month | فتح الشهر كله |
| `admin.calendar.prompt_max_orders` | {date} sanasi uchun kunlik buyurtmalar limitini kiriting (0 dan boshlab butun son): | Введите дневной лимит заказов на {date} (целое число от 0): | Enter the daily order limit for {date} (integer from 0): | أدخل الحد اليومي للطلبات لتاريخ {date} (عدد صحيح من 0): |
| `admin.calendar.prompt_product_limit` | {date} sanasi uchun «{product}» limitini kiriting (0 dan boshlab butun son; samsa donada, sharbat litrda) yoki limitni olib tashlash uchun «-»: | Введите лимит для «{product}» на {date} (целое число от 0; для самсы в штуках, для сока в литрах) или «-», чтобы снять лимит: | Enter the limit for “{product}” on {date} (integer from 0; samosa in pieces, juice in litres) or “-” to remove the limit: | أدخل حد «{product}» لتاريخ {date} (عدد صحيح من 0؛ السمبوسة بالقطعة والعصير باللتر) أو «-» لإزالة الحد: |
| `admin.calendar.prompt_deadline` | {date} sanasi uchun qabul muddatini Africa/Cairo vaqti bilan SS:MM ko‘rinishida kiriting (masalan, 20:00) yoki muddatni olib tashlash uchun «-»: | Введите дедлайн приёма на {date} по времени Africa/Cairo в формате ЧЧ:ММ (например, 20:00) или «-», чтобы снять дедлайн: | Enter the order deadline for {date} in Africa/Cairo time as HH:MM (e.g. 20:00) or “-” to remove the deadline: | أدخل آخر موعد للطلب لتاريخ {date} بتوقيت Africa/Cairo بصيغة HH:MM (مثل 20:00) أو «-» لإزالة الموعد: |
| `admin.calendar.prompt_note` | {date} sanasiga izoh kiriting (255 belgigacha) yoki o‘chirish uchun «-»: | Введите заметку к дате {date} (до 255 символов) или «-», чтобы удалить: | Enter a note for {date} (up to 255 characters) or “-” to delete it: | أدخل ملاحظة لتاريخ {date} (حتى 255 حرفًا) أو «-» لحذفها: |
| `admin.calendar.prompt_bulk` | {month} oyining barcha kunlarini ochish? Kunlik buyurtmalar limitini kiriting (1 dan boshlab butun son): | Открыть все дни месяца {month}? Введите дневной лимит заказов (целое число от 1): | Open all days of {month}? Enter the daily order limit (integer from 1): | فتح جميع أيام {month}؟ أدخل الحد اليومي للطلبات (عدد صحيح من 1): |
| `admin.calendar.invalid_number` | Ruxsat etilgan oraliqda butun son kiriting. | Введите целое число в допустимых пределах. | Enter an integer within the allowed range. | أدخل عددًا صحيحًا ضمن النطاق المسموح. |
| `admin.calendar.invalid_date` | Sana yoki vaqt noto‘g‘ri. Africa/Cairo vaqti bilan SS:MM yoki «-» dan foydalaning. | Некорректная дата или время. Используйте ЧЧ:ММ по времени Africa/Cairo или «-». | Invalid date or time. Use HH:MM in Africa/Cairo time or “-”. | التاريخ أو الوقت غير صحيح. استخدم HH:MM بتوقيت Africa/Cairo أو «-». |
| `admin.calendar.invalid_text` | Matn bo‘sh bo‘lmasligi va 255 belgidan oshmasligi kerak. | Текст не должен быть пустым или длиннее 255 символов. | The text must not be empty or longer than 255 characters. | يجب ألا يكون النص فارغًا أو أطول من 255 حرفًا. |
| `admin.calendar.saved` | Saqlandi. | Сохранено. | Saved. | تم الحفظ. |
| `admin.calendar.bulk_saved` | Oy ochildi: sanalar — {count}. | Месяц открыт: дат — {count}. | Month opened: dates — {count}. | تم فتح الشهر: عدد الأيام — {count}. |
| `admin.calendar.active_orders_warning` | Sanada faol buyurtmalar bor ({count}). Yopish yangi bronlarni bloklaydi, mavjud buyurtmalar bekor qilinmaydi. Yopishni tasdiqlang. | На дате есть активные заказы ({count}). Закрытие заблокирует новые брони, существующие заказы не отменятся. Подтвердите закрытие. | This date has active orders ({count}). Closing blocks new bookings; existing orders are not cancelled. Confirm closing. | يوجد على هذا التاريخ طلبات نشطة ({count}). الإغلاق يحظر الحجوزات الجديدة والطلبات الحالية لا تُلغى. أكّد الإغلاق. |
| `admin.calendar.confirm_close` | Baribir yopish | Закрыть всё равно | Close anyway | إغلاق على أي حال |
| `admin.calendar.open_first` | Avval sanani oching. | Сначала откройте дату. | Open the date first. | افتح التاريخ أولًا. |
| `admin.calendar.out_of_horizon` | Bu oyda oldindan buyurtma gorizonti ichida sanalar yo‘q. | В этом месяце нет дат в пределах горизонта предзаказа. | No dates within the preorder horizon in this month. | لا توجد تواريخ ضمن أفق الطلب المسبق في هذا الشهر. |
| `admin.calendar.product.samosa_beef` | Mol go‘shtli samsa | Самса с говядиной | Beef samosa | سمبوسة باللحم |
| `admin.calendar.product.samosa_chicken` | Tovuq go‘shtli samsa | Самса с курицей | Chicken samosa | سمبوسة بالدجاج |
| `admin.calendar.product.tomato_juice_1l` | Pomidor sharbati 1 l | Томатный сок 1 л | Tomato juice 1 l | عصير طماطم 1 لتر |
| `admin.juice.title` | Bugungi sharbat ({date}, {tz}) | Сок на сегодня ({date}, {tz}) | Juice for today ({date}, {tz}) | عصير اليوم ({date}, {tz}) |
| `admin.juice.status_line` | Mavjudligi: {value} | Наличие: {value} | Availability: {value} | التوفر: {value} |
| `admin.juice.status_open` | ochiq | открыто | open | مفتوح |
| `admin.juice.status_closed` | yopiq | закрыто | closed | مغلق |
| `admin.juice.qty_line` | Ochilgan litrlar: {value} | Открыто литров: {value} | Litres opened: {value} | اللترات المفتوحة: {value} |
| `admin.juice.qty_none` | belgilanmagan | не задано | not set | غير محدد |
| `admin.juice.occupied_line` | Faol buyurtmalar band qilgan: {value} l | Занято активными заказами: {value} л | Reserved by active orders: {value} l | المحجوز بالطلبات النشطة: {value} لتر |
| `admin.juice.free_line` | Bo‘sh: {value} l | Свободно: {value} л | Free: {value} l | المتاح: {value} لتر |
| `admin.juice.overbooked_warning` | Diqqat: band qilingan miqdor ochilgan miqdordan ko‘p. Bugungi yangi buyurtmalar bloklanadi, mavjud buyurtmalar bekor qilinmaydi. | Внимание: занято больше открытого количества. Новые заказы на сегодня блокируются, существующие заказы не отменяются. | Warning: reserved quantity exceeds the opened quantity. New orders for today are blocked; existing orders are not cancelled. | تنبيه: المحجوز أكثر من الكمية المفتوحة. الطلبات الجديدة لعام اليوم محظورة والطلبات الحالية لا تُلغى. |
| `admin.juice.open_button` | Mavjudlikni ochish | Открыть наличие | Open availability | فتح التوفر |
| `admin.juice.close_button` | Mavjudlikni yopish | Закрыть наличие | Close availability | إغلاق التوفر |
| `admin.juice.qty_button` | Litrlar miqdorini o‘zgartirish | Изменить количество литров | Change litres | تغيير عدد اللترات |
| `admin.juice.prompt_qty` | Bugungi sharbatning umumiy miqdorini litrda kiriting (0 dan boshlab butun son): | Введите общее количество сока на сегодня в литрах (целое число от 0): | Enter the total juice quantity for today in litres (integer from 0): | أدخل إجمالي كمية العصير لهذا اليوم باللتر (عدد صحيح من 0): |
| `admin.juice.prompt_open_qty` | Mavjudlikni ochish uchun bugungi sharbat miqdorini litrda kiriting (1 dan boshlab butun son): | Введите количество сока на сегодня в литрах (целое число от 1), чтобы открыть наличие: | Enter the juice quantity for today in litres (integer from 1) to open availability: | أدخل كمية العصير لهذا اليوم باللتر (عدد صحيح من 1) لفتح التوفر: |
| `admin.juice.invalid_number` | Ruxsat etilgan oraliqda butun son kiriting. | Введите целое число в допустимых пределах. | Enter an integer within the allowed range. | أدخل عددًا صحيحًا ضمن النطاق المسموح. |
| `admin.juice.confirm_lower` | Yangi miqdor ({qty} l) band qilinganidan ({occupied} l) kam. Mavjud buyurtmalar bekor qilinmaydi, qoldiq bo‘shaguncha yangi bronlar bloklanadi. O‘zgartirishni tasdiqlang. | Новое количество ({qty} л) меньше занятого ({occupied} л). Существующие заказы не отменятся, новые брони будут заблокированы до освобождения остатка. Подтвердите изменение. | The new quantity ({qty} l) is less than reserved ({occupied} l). Existing orders are not cancelled, and new bookings are blocked until the stock is freed. Confirm the change. | الكمية الجديدة ({qty} لتر) أقل من المحجوز ({occupied} لتر). الطلبات الحالية لا تُلغى، وستُحظر الحجوزات الجديدة حتى تحرير الكمية. أكّد التغيير. |
| `admin.juice.confirm` | Tasdiqlash | Подтвердить | Confirm | تأكيد |
| `admin.juice.saved` | Saqlandi. | Сохранено. | Saved. | تم الحفظ. |

## 12. Администрирование базы знаний

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `admin.knowledge.add_button` | Yozuv qo‘shish | Добавить запись | Add entry | إضافة سجل |
| `admin.knowledge.list_title` | Bilimlar bazasi | База знаний | Knowledge base | قاعدة المعرفة |
| `admin.knowledge.list_hint` | Bu yerda faqat tekshirilgan faktlar narx va qiymatlarsiz saqlanadi: narxlar, mavjudlik va sanalarni tizim belgilaydi. | Здесь хранятся только проверенные факты без цен и стоимости: цены, наличие и даты определяет система. | Only verified facts without prices or costs are stored here: prices, availability and dates are determined by the system. | تُحفظ هنا الحقائق الموثوقة فقط بدون أسعار أو تكاليف: الأسعار والتوفر والتواريخ يحددها النظام. |
| `admin.knowledge.list_empty` | Hozircha yozuvlar yo‘q. Birinchi yozuvni qo‘shing. | Записей пока нет. Добавьте первую запись. | No entries yet. Add the first entry. | لا توجد سجلات بعد. أضف أول سجل. |
| `admin.knowledge.card_title` | Yozuv: {entry} | Запись: {entry} | Entry: {entry} | السجل: {entry} |
| `admin.knowledge.category_line` | Kategoriya: {value} | Категория: {value} | Category: {value} | الفئة: {value} |
| `admin.knowledge.sort_order_line` | Tartib: {value} | Порядок: {value} | Order: {value} | الترتيب: {value} |
| `admin.knowledge.status_line` | Holat: {value} | Статус: {value} | Status: {value} | الحالة: {value} |
| `admin.knowledge.status_active` | Faol | Активна | Active | نشط |
| `admin.knowledge.status_inactive` | O‘chirilgan | Выключена | Disabled | معطّل |
| `admin.knowledge.translations_line` | Tarjimalar: {value} | Переводы: {value} | Translations: {value} | الترجمات: {value} |
| `admin.knowledge.translations_complete` | barcha 4 til | все 4 языка | all 4 languages | جميع اللغات الأربع |
| `admin.knowledge.translations_missing` | yetishmaydi: {locales} | не хватает: {locales} | missing: {locales} | الناقص: {locales} |
| `admin.knowledge.edit_key` | Kalitni o‘zgartirish | Изменить ключ | Change key | تغيير المفتاح |
| `admin.knowledge.edit_category` | Kategoriyani o‘zgartirish | Изменить категорию | Change category | تغيير الفئة |
| `admin.knowledge.edit_sort` | Tartibni o‘zgartirish | Изменить порядок | Change order | تغيير الترتيب |
| `admin.knowledge.toggle_active` | Faollikni almashtirish | Включить/выключить | Enable/disable | تفعيل/تعطيل |
| `admin.knowledge.translations_button` | Tarjimalar | Переводы | Translations | الترجمات |
| `admin.knowledge.delete_button` | O‘chirish | Удалить | Delete | حذف |
| `admin.knowledge.back_to_list` | Bilimlar bazasiga | К базе знаний | Back to knowledge base | العودة إلى قاعدة المعرفة |
| `admin.knowledge.delete_confirm` | «{entry}» yozuvi va uning barcha tarjimalari o‘chirilsinmi? Amalni ortga qaytarib bo‘lmaydi. | Удалить запись «{entry}» и все её переводы? Действие необратимо. | Delete entry “{entry}” and all its translations? This action cannot be undone. | حذف السجل «{entry}» وجميع ترجماته؟ لا يمكن التراجع عن هذا الإجراء. |
| `admin.knowledge.delete_confirm_button` | Ha, o‘chirish | Да, удалить | Yes, delete | نعم، احذف |
| `admin.knowledge.deleted` | Yozuv o‘chirildi. | Запись удалена. | Entry deleted. | تم حذف السجل. |
| `admin.knowledge.created` | Yozuv yaratildi. Barcha 4 tilga tarjimalarni to‘ldiring va yozuvni yoqing. | Запись создана. Заполните переводы на все 4 языка и включите запись. | Entry created. Fill in translations for all 4 languages and enable the entry. | تم إنشاء السجل. أكمل الترجمات لجميع اللغات الأربع ثم فعّل السجل. |
| `admin.knowledge.saved` | Saqlandi. | Сохранено. | Saved. | تم الحفظ. |
| `admin.knowledge.prompt_new_key` | Yangi yozuv kalitini kiriting (lotin harflari kichik registrda, raqamlar, «_» yoki «-», 64 belgigacha): | Введите ключ новой записи (латиница в нижнем регистре, цифры, «_» или «-», до 64 символов): | Enter the key for the new entry (lowercase Latin letters, digits, “_” or “-”, up to 64 characters): | أدخل مفتاح السجل الجديد (حروف لاتينية صغيرة وأرقام و«_» أو «-» حتى 64 حرفًا): |
| `admin.knowledge.prompt_new_category` | Yozuv kategoriyasini kiriting (64 belgigacha, masalan general, delivery, ordering): | Введите категорию записи (до 64 символов, например general, delivery, ordering): | Enter the entry category (up to 64 characters, e.g. general, delivery, ordering): | أدخل فئة السجل (حتى 64 حرفًا، مثل general أو delivery أو ordering): |
| `admin.knowledge.prompt_key` | Yozuvning yangi kalitini kiriting (lotin harflari kichik registrda, raqamlar, «_» yoki «-», 64 belgigacha): | Введите новый ключ записи (латиница в нижнем регистре, цифры, «_» или «-», до 64 символов): | Enter the new entry key (lowercase Latin letters, digits, “_” or “-”, up to 64 characters): | أدخل مفتاح السجل الجديد (حروف لاتينية صغيرة وأرقام و«_» أو «-» حتى 64 حرفًا): |
| `admin.knowledge.prompt_category` | Yozuvning yangi kategoriyasini kiriting (64 belgigacha): | Введите новую категорию записи (до 64 символов): | Enter the new entry category (up to 64 characters): | أدخل فئة السجل الجديدة (حتى 64 حرفًا): |
| `admin.knowledge.prompt_sort_order` | Saralash tartibini kiriting (0 dan boshlab butun son): | Введите порядок сортировки (целое число от 0): | Enter the sort order (integer from 0): | أدخل ترتيب الفرز (عدد صحيح من 0): |
| `admin.knowledge.translations_title` | «{entry}» yozuvi uchun tarjima tilini tanlang: | Выберите язык перевода для записи «{entry}»: | Choose a translation language for entry “{entry}”: | اختر لغة الترجمة للسجل «{entry}»: |
| `admin.knowledge.translation_locale_title` | «{entry}» ({lang}) tarjimasi: | Перевод «{entry}» ({lang}): | Translation of “{entry}” ({lang}): | ترجمة «{entry}» ({lang}): |
| `admin.knowledge.translation_missing` | Tarjima to‘ldirilmagan. | Перевод не заполнен. | Translation is not filled in. | الترجمة غير مكتملة. |
| `admin.knowledge.question_line` | Savol: {value} | Вопрос: {value} | Question: {value} | السؤال: {value} |
| `admin.knowledge.answer_line` | Javob: {value} | Ответ: {value} | Answer: {value} | الجواب: {value} |
| `admin.knowledge.field.question` | Savol | Вопрос | Question | السؤال |
| `admin.knowledge.field.answer` | Javob | Ответ | Answer | الجواب |
| `admin.knowledge.edit_question` | Savolni o‘zgartirish | Изменить вопрос | Change question | تغيير السؤال |
| `admin.knowledge.edit_answer` | Javobni o‘zgartirish | Изменить ответ | Change answer | تغيير الجواب |
| `admin.knowledge.fill_translation` | Tarjimani to‘ldirish | Заполнить перевод | Fill in translation | إكمال الترجمة |
| `admin.knowledge.prompt_question` | Savol matnini kiriting ({lang}), 500 belgigacha: | Введите текст вопроса ({lang}), до 500 символов: | Enter the question text ({lang}), up to 500 characters: | أدخل نص السؤال ({lang}) حتى 500 حرف: |
| `admin.knowledge.prompt_answer` | Javob matnini kiriting ({lang}), 4000 belgigacha: | Введите текст ответа ({lang}), до 4000 символов: | Enter the answer text ({lang}), up to 4000 characters: | أدخل نص الجواب ({lang}) حتى 4000 حرف: |
| `admin.knowledge.prompt_translation` | «{field}» ({lang}) uchun yangi qiymatni kiriting: | Введите новое значение для «{field}» ({lang}): | Enter the new value for “{field}” ({lang}): | أدخل القيمة الجديدة لـ «{field}» ({lang}): |
| `admin.knowledge.invalid_key` | Kalit noto‘g‘ri. Lotin harflari kichik registrda, raqamlar, «_» yoki «-», 64 belgigacha ishlating. | Некорректный ключ. Используйте латиницу в нижнем регистре, цифры, «_» или «-», до 64 символов. | Invalid key. Use lowercase Latin letters, digits, “_” or “-”, up to 64 characters. | المفتاح غير صحيح. استخدم حروفًا لاتينية صغيرة وأرقامًا و«_» أو «-» حتى 64 حرفًا. |
| `admin.knowledge.key_exists` | Bunday kalitli yozuv allaqachon mavjud. | Запись с таким ключом уже существует. | An entry with this key already exists. | يوجد سجل بهذا المفتاح بالفعل. |
| `admin.knowledge.invalid_text` | Matn bo‘sh bo‘lmasligi va ruxsat etilgan uzunlikdan oshmasligi kerak. | Текст не должен быть пустым или длиннее допустимого. | The text must not be empty or longer than allowed. | يجب ألا يكون النص فارغًا أو أطول من المسموح. |
| `admin.knowledge.invalid_number` | 0 dan boshlab butun son kiriting. | Введите целое число от 0. | Enter an integer from 0. | أدخل عددًا صحيحًا من 0. |
| `admin.knowledge.price_terms` | Matnda narxlar, valyutalar yoki qiymat haqidagi so‘zlar bo‘lmasligi kerak: narxlarni faqat tizim belgilaydi. | Текст не должен содержать цены, валюты или упоминания стоимости: цены определяет только система. | The text must not contain prices, currencies or cost mentions: prices are determined only by the system. | يجب ألا يحتوي النص على أسعار أو عملات أو ذكر للتكلفة: الأسعار يحددها النظام فقط. |
| `admin.knowledge.translations_required` | Barcha 4 tilga tarjimalarsiz yozuvni yoqib bo‘lmaydi. | Нельзя включить запись без переводов на все 4 языка. | An entry cannot be enabled without translations in all 4 languages. | لا يمكن تفعيل السجل بدون ترجمات لجميع اللغات الأربع. |
| `admin.knowledge.translation_exists` | Bu tilga tarjima allaqachon mavjud. | Перевод на этот язык уже существует. | A translation for this language already exists. | توجد ترجمة لهذه اللغة بالفعل. |

### Стартовый набор FAQ (seed)

Проверенные ответы о работе бота лежат в `app/domain/knowledge/seed_data.py` — 22 записи, у каждой вопрос и ответ на 4 языках (`uz`, `ru`, `en`, `ar`). Тексты составлены по фактическому поведению бота ([04](04-telegram-bot.md), [14](14-user-guide.md)) и подтверждённым правилам ([05](05-delivery-and-calendar.md)): без цен, валют, адресов, часов работы, составов и аллергенов; если подтверждённого факта нет, ответ направляет к оператору («Помощь» / `/support`). В таблицы `knowledge_entries` и `knowledge_translations` записи записывает идемпотентный скрипт `scripts/seed_knowledge.py` (повторный запуск обновляет записи с теми же `key` и переводы по `(key, locale)` и включает запись; записи, созданные в админке с другими ключами, не трогает). Важно: ручные правки в админке для записей из seed при следующем запуске скрипта перезапишутся — меняйте тексты в `seed_data.py` или создавайте свои записи с новым `key`.

| Порядок | `key` | Категория | Вопрос (ru) | О чём ответ |
|---|---|---|---|---|
| 10 | `how_to_order` | Заказ | Как сделать заказ в боте? | Пошагово: `/start`, «Заказать» или `/order`, товар и количество, корзина, дата, способ получения, геолокация (для доставки), телефон для связи кнопкой «Отправить контакт» или текстом (телефон и Telegram видны в предпросмотре и у менеджера), «Отправить на проверку», «Окончательные условия» и «Принять»; оплата наличными; старт заказа свободным текстом («хочу самсу с курицей самовывоз») сразу ведёт к шагу телефона и предпросмотру; `/cancel`. |
| 15 | `products` | Товары | Какие товары есть в меню и как они продаются? | Три товара: самса с говядиной и с курицей (ручная лепка, упаковка 4 шт.), домашний томатный сок (1 л); карточка товара, «−»/«+», «Добавить в корзину», «Заказать» или `/order`. |
| 20 | `bot_menu_and_commands` | Общее | Как пользоваться ботом и какие есть команды? | Только личный чат; постоянное меню («Заказать», «Язык», «Помощь»; «Мои заказы» и «О нас» — заглушки); команды `/start`, `/menu`, `/order`, `/cancel`, `/language`, `/help`, `/privacy`, `/support`; `/menu` сбрасывает черновик, но сохраняет корзину; вложения вне чата с оператором не обрабатываются. |
| 30 | `change_language` | Язык | Как сменить язык общения в боте? | Кнопка «Язык» или `/language`, четыре языка (O‘zbekcha, Русский, English, العربية); язык сохраняется за клиентом; смена языка не отменяет заказ и не очищает корзину. |
| 40 | `delivery` | Доставка и самовывоз | Куда вы доставляете, как оформить доставку и указать адрес? | «Доставка — Nasr City» или «Доставка — за пределами Nasr City»; обязательна геолокация Telegram («Отправить локацию» или вложение), текст адреса не принимается; «Назад»/«Отмена»; плату за доставку и итоговые условия подтверждает администратор, «Изменить локацию» в резюме. |
| 45 | `delivery_time` | Доставка и самовывоз | Можно ли выбрать время доставки? Когда привезут заказ? | Время и интервалы не выбираются — только одна дата на заказ; точное время бот не назначает и не гарантирует; уточнять у оператора до отправки. |
| 50 | `pickup` | Доставка и самовывоз | Как забрать заказ самовывозом? | «Самовывоз» бесплатно и без геолокации; адрес и часы самовывоза из настроек показываются в резюме и «Окончательных условиях», иначе их подтверждает администратор. |
| 55 | `working_hours_location` | Доставка и самовывоз | Когда вы работаете и где находится самовывоз? | Постоянный график не публикуется; адрес и часы — из настроек самовывоза, если заполнены; иначе уточнять у оператора до заказа. |
| 60 | `payment` | Оплата | Как оплатить заказ? Можно ли оплатить онлайн? | Только наличные при получении; онлайн-оплаты и предоплаты нет; «Оплачено» отмечает администратор; возврат — через поддержку. |
| 70 | `order_dates` | Даты и календарь | На какую дату можно заказать? Можно ли заказать на сегодня? | Одна дата на весь заказ, календарь `Africa/Cairo`; самса — на сегодня (если дата открыта) и на будущее; сок на сегодня — только из открытого остатка, иначе предзаказ на будущую дату; «Сегодня»/«Завтра», «‹»/«›», горизонт предзаказа. |
| 80 | `date_unavailable` | Даты и календарь | Почему дата недоступна или занята? | Дата не открыта, прошла, истёк дедлайн, закрыт остаток сока на сегодня; лимит заказов или товара исчерпан; выбрать другую дату или уточнить у оператора. |
| 90 | `samosa_pack` | Товары | Почему самсу нельзя заказать поштучно? Сколько самсы можно заказать? | Самса только упаковками по 4 шт. («+» добавляет упаковку: 4, 8, 12 шт.); сок — по 1 л с шагом 1 л. |
| 100 | `ingredients_allergens` | Товары | Из чего состоит самса? Есть ли аллергены и какой срок хранения? | Подтверждённых данных о составе, аллергенах и сроках хранения нет — «Помощь» или `/support`. |
| 110 | `order_statuses` | Статусы заказа | Где посмотреть статус заказа и что значат статусы? | Уведомления «Заказ …: статус»; «Мои заказы» — заглушка; расшифровка всех статусов: «На проверке у администратора», «Ожидает вашего подтверждения», «Подтверждён», «Готовится», «Готов», «В доставке», «Завершён», «Отклонён», «Отказ клиента», «Отменён», «Истёк». |
| 120 | `final_terms` | Статусы заказа | Что значит «Окончательные условия» и кнопки «Принять» и «Отказаться»? | Состав сообщения (номер, состав, дата, способ получения, доставка, итог, наличные); «Принять» → «Подтверждён», «Отказаться» освобождает бронь; ограниченное время; при изменении условий — ожидать новое подтверждение и обновлённые «Окончательные условия». |
| 130 | `cancel_or_change_order` | Заказ | Как отменить или изменить заказ? | До отправки — «Изменить корзину», «Изменить локацию», «Отмена» или `/cancel`; после отправки состав не меняется — оператор или решение администратора (отклонить на проверке, отменить до доставки/выдачи); `/start` и `/menu` сбрасывают черновик, корзину очищают `/start` и `/cancel`. |
| 140 | `contact_operator` | Помощь | Как связаться с оператором или поддержкой? | «Помощь» или `/support`; обращение с номером; в режиме оператора бот не отвечает автоматически, сообщения и геолокация передаются оператору, вложения без текста — как «Сообщение без текста»; старые кнопки — «Диалог ведёт оператор»; вернуть бота может администратор. |
| 150 | `ai_assistant` | AI и приватность | Что умеет AI-помощник и как задать вопрос текстом? | Свободный текст в обычном состоянии, меню товаров и корзине; на шагах даты, способа получения, проверки и геолокации не принимается; согласие при первом выборе языка или первом свободном сообщении; ответ из базы знаний; товар — только по кнопке; наличие, даты, статусы и оплату определяет система. |
| 160 | `ai_privacy` | AI и приватность | Как включить или отозвать согласие на AI и что происходит с моими данными? | `/privacy`: «Отозвать согласие на AI» / «Разрешить AI»; после отзыва свободный текст не идёт в AI, кнопки и заказ работают; срок хранения переписки (по умолчанию 30 дней, точный — в `/privacy`); в AI не уходят адреса, геолокация, телефоны и состав заказа. |
| 170 | `personal_data` | AI и приватность | Можно ли отправлять боту адрес, телефон или другие личные данные? | Не отправлять личные данные в чат; сообщение с PII не уходит в AI, бот предупреждает; для доставки — геолокация кнопкой «Отправить локацию», смена точки — «Изменить локацию». |
| 180 | `bot_not_responding` | Помощь | Почему бот пишет «Кнопка устарела» или долго не отвечает? | «Кнопка устарела» → `/menu` или «Заказать» и новые кнопки; бот только в личном чате; после паузы подождать около минуты и отправить `/start` ещё раз; если ответа нет — попробовать позже. |
| 190 | `orders_paused` | Заказ | Почему бот пишет «Приём заказов временно приостановлен»? | Приём новых заказов на паузе; попробовать позже или связаться с оператором; уже отправленные заказы не отменяются. |

## 13. Администрирование: состояние системы

| Ключ | uz | ru | en | ar |
|---|---|---|---|---|
| `admin.health.title` | Tizim holati | Состояние системы | System health | حالة النظام |
| `admin.health.generated_at` | Yangilangan: {at} | Обновлено: {at} | Updated: {at} | آخر تحديث: {at} |
| `admin.health.section_orders` | Buyurtmalar va bronlar | Заказы и брони | Orders and reservations | الطلبات والحجوزات |
| `admin.health.orders_paused_on` | Buyurtmalarni qabul qilish: TO‘XTATILGAN (orders_paused) | Приём заказов: НА ПАУЗЕ (orders_paused) | Order intake: PAUSED (orders_paused) | استقبال الطلبات: متوقف مؤقتًا (orders_paused) |
| `admin.health.orders_paused_off` | Buyurtmalarni qabul qilish: ochiq | Приём заказов: открыт | Order intake: open | استقبال الطلبات: مفتوح |
| `admin.health.active_bookings` | Faol bronlar: {count} | Активные брони: {count} | Active reservations: {count} | الحجوزات النشطة: {count} |
| `admin.health.orders_today` | Bugun yaratilgan buyurtmalar ({tz}): {count} | Заказов создано за сегодня ({tz}): {count} | Orders created today ({tz}): {count} | الطلبات التي أُنشئت اليوم ({tz}): {count} |
| `admin.health.section_db` | Baza va yetkazib berish | База данных и доставка | Database and delivery | قاعدة البيانات والتوصيل |
| `admin.health.db_size` | Baza hajmi: {used} MB / {limit} MB ({percent}%) | Размер БД: {used} МБ из {limit} МБ ({percent}%) | Database size: {used} MB of {limit} MB ({percent}%) | حجم قاعدة البيانات: {used} ميجابايت من {limit} ميجابايت ({percent}%) |
| `admin.health.outbox_errors` | Outbox xatolari: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} | Ошибки outbox: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} | Outbox errors: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} | أخطاء outbox: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} |
| `admin.health.section_ai` | AI | AI | AI | AI |
| `admin.health.ai_enabled` | AI: yoqilgan | AI: включён | AI: enabled | AI: مفعّل |
| `admin.health.ai_disabled` | AI: o‘chirilgan | AI: выключен | AI: disabled | AI: معطّل |
| `admin.health.chain_version` | Provayderlar zanjiri versiyasi: {version} | Версия цепочки провайдеров: {version} | Provider chain version: {version} | إصدار سلسلة المزوّدين: {version} |
| `admin.health.providers_active` | Faol provayderlar: {providers} | Активные провайдеры: {providers} | Active providers: {providers} | المزوّدون النشطون: {providers} |
| `admin.health.providers_none` | Faol provayderlar: yo‘q | Активные провайдеры: нет | Active providers: none | المزوّدون النشطون: لا يوجد |
| `admin.health.provider_usage` | {provider}: {used}/{limit} so‘rov, qoldi {remaining}, xatolar {failures} | {provider}: {used}/{limit} запросов, осталось {remaining}, ошибок {failures} | {provider}: {used}/{limit} requests, {remaining} left, {failures} errors | {provider}: {used}/{limit} طلبًا، المتبقي {remaining}، الأخطاء {failures} |
| `admin.health.provider_not_configured` | {provider}: sozlanmagan | {provider}: не настроен | {provider}: not configured | {provider}: غير مهيأ |
| `admin.health.breakers_none` | Ochiq saqlagichlar: yo‘q | Открытые предохранители: нет | Open circuit breakers: none | قواطع الحماية المفتوحة: لا يوجد |
| `admin.health.breakers_open` | Ochiq saqlagichlar: {items} | Открытые предохранители: {items} | Open circuit breakers: {items} | قواطع الحماية المفتوحة: {items} |
| `admin.health.breaker_item` | {provider} — {until} gacha ({reason}) | {provider} до {until} ({reason}) | {provider} until {until} ({reason}) | {provider} حتى {until} ({reason}) |
| `admin.health.recent_errors_none` | AI bo‘yicha oxirgi xatolar: yo‘q | Последние ошибки AI: нет | Recent AI errors: none | أحدث أخطاء AI: لا يوجد |
| `admin.health.recent_errors_title` | AI bo‘yicha oxirgi xatolar: | Последние ошибки AI: | Recent AI errors: | أحدث أخطاء AI: |
| `admin.health.error_item` | • {provider} · {model} · {status} · {code} · {at} | • {provider} · {model} · {status} · {code} · {at} | • {provider} · {model} · {status} · {code} · {at} | • {provider} · {model} · {status} · {code} · {at} |
| `admin.health.section_limits` | Limitlar | Лимиты | Limits | الحدود |
| `admin.health.limits_ai` | AI: provayderga sutkasiga {daily} so‘rov · {rpm} so‘rov/daq · taymaut {timeout} ms · mijoz: sutkasiga {customer_daily}, tanaffus {cooldown} s · ogohlantirish {alert} s da bir marta | AI: {daily} запр./сутки на провайдера · {rpm} запр./мин · таймаут {timeout} мс · клиент: {customer_daily}/сутки, пауза {cooldown} с · алерт раз в {alert} с | AI: {daily} requests/day per provider · {rpm} requests/min · timeout {timeout} ms · customer: {customer_daily}/day, cooldown {cooldown} s · alert once per {alert} s | AI: {daily} طلبًا/يوم لكل مزوّد · {rpm} طلبًا/دقيقة · المهلة {timeout} مللي ثانية · العميل: {customer_daily}/يوم، تهدئة {cooldown} ث · تنبيه مرة كل {alert} ث |
| `admin.health.refresh` | Yangilash | Обновить | Refresh | تحديث |
| `admin.ai_alert.all_open` | ⚠️ AI vaqtincha mavjud emas: barcha provayderlar saqlagich tomonidan yopilgan ({providers}). Mijozlar buyurtmani tugmalar orqali bera oladi. Batafsil — «Tizim holati» bo‘limida. | ⚠️ AI временно недоступен: все провайдеры открыты предохранителем ({providers}). Клиенты могут оформить заказ кнопками. Подробности — в разделе «Состояние системы». | ⚠️ AI is temporarily unavailable: all providers are open in the circuit breaker ({providers}). Customers can still order with buttons. Details are in “System health”. | ⚠️ الذكاء الاصطناعي غير متاح مؤقتًا: جميع المزوّدين مفتوحون في قاطع الحماية ({providers}). يمكن للعملاء الطلب عبر الأزرار. التفاصيل في «حالة النظام». |
| `admin.daily_summary.text` | 📊 {date} ({tz}) kunlik hisobot · Yangi buyurtmalar: {orders} · Faol bronlar: {bookings} · Outbox xatolari: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} · Baza: {db_mb} MB / {limit_mb} MB | 📊 Дневная сводка за {date} ({tz}) · Новых заказов: {orders} · Активных броней: {bookings} · Ошибки outbox: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} · БД: {db_mb} МБ из {limit_mb} МБ | 📊 Daily summary for {date} ({tz}) · New orders: {orders} · Active reservations: {bookings} · Outbox errors: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} · DB: {db_mb} MB of {limit_mb} MB | 📊 الملخص اليومي ليوم {date} ({tz}) · الطلبات الجديدة: {orders} · الحجوزات النشطة: {bookings} · أخطاء outbox: failed {failed} · undeliverable {undeliverable} · uncertain {uncertain} · قاعدة البيانات: {db_mb} ميغابايت من {limit_mb} ميغابايت |

## 14. Что проверить бизнесу перед запуском

1. Узбекские названия и написание (`Mol go‘shtli`, `Tovuq go‘shtli`, `samsa`/`somса`) — носителем языка.
2. Арабские формулировки и RTL на iOS/Android/Desktop; не заменять `EGP` и латинские плейсхолдеры.
3. Единицы: «упаковка 4 шт.» / «1 л» — так, как бизнес хочет видеть в чеке и резюме.
4. Тексты про самовывоз (адрес/часы), геолокацию и сок на сегодня — после заполнения настроек; адрес/часы самовывоза бизнес добавит позже (см. [09](09-open-questions.md)).
5. Уведомление об AI и `/privacy` — юридически значимые формулировки; контакты для удаления данных добавляются позже.
