"""Стартовый набор проверенных FAQ для базы знаний (4 языка).

Тексты описывают только фактическое поведение бота и подтверждённые бизнесом
правила: как оформить заказ, выбрать дату, способ получения и оплату, сменить
язык, связаться с оператором, пользоваться AI и /privacy. Без цен, валют,
адресов, часов работы, составов и аллергенов — эти факты в базе знаний не
публикуются, пока бизнес их не подтвердит.

Ответы отправляются клиенту как обычный текст сообщения (parse_mode=HTML),
поэтому в них нет символов ``<``, ``>`` и ``&``. Записи активны и имеют
переводы на все 4 языка: uz, ru, en, ar.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KnowledgeTranslationSeed:
    question: str
    answer: str


@dataclass(frozen=True, slots=True)
class KnowledgeEntrySeed:
    key: str
    category: str
    sort_order: int
    translations: dict[str, KnowledgeTranslationSeed]


def _tr(question: str, answer: str) -> KnowledgeTranslationSeed:
    return KnowledgeTranslationSeed(question=question, answer=answer)


KNOWLEDGE_SEED: tuple[KnowledgeEntrySeed, ...] = (
    KnowledgeEntrySeed(
        key="how_to_order",
        category="Заказ",
        sort_order=10,
        translations={
            "uz": _tr(
                "Botda buyurtma qanday beriladi?",
                "Buyurtma berish uchun:\n"
                "1. Bot bilan shaxsiy chatni oching va /start yuboring — ro‘yxatdan o‘tish shart "
                "emas.\n"
                "2. Kiritish maydoni ostidagi «Buyurtma berish» tugmasini bosing (yoki /order "
                "yuboring).\n"
                "3. Mahsulotni tanlang, kerakli miqdorni «−» va «+» tugmalari bilan belgilang va "
                "«Savatga qo‘shish» tugmasini bosing.\n"
                "4. Savatda «Sanani tanlash» tugmasini bosing va butun buyurtma uchun bitta "
                "sanani tanlang.\n"
                "5. Qabul qilish usulini tanlang: «Yetkazib berish — Nasr City», "
                "«Yetkazib berish — Nasr City tashqarisida» yoki «Olib ketish». Yetkazib berish "
                "uchun "
                "«Lokatsiya yuborish» tugmasi orqali geolokatsiyani yuboring.\n"
                "6. Aloqa uchun telefon raqamingizni «Kontaktni yuborish» tugmasi orqali "
                "yuboring yoki xabar qilib yozing — menejer buyurtma bo‘yicha siz bilan "
                "bog‘lanadi. Telefon va Telegram hisobingiz buyurtma ko‘rinishida va menejer "
                "kartochkasida ko‘rinadi.\n"
                "7. Buyurtmani tekshirib, «Tekshiruvga yuborish» tugmasini bosing.\n"
                "8. «Yakuniy shartlar» xabarini kuting va «Qabul qilish» yoki «Rad etish» "
                "tugmasini bosing.\n\n"
                "To‘lov qabul qilganda naqd pul bilan amalga oshiriladi. Samsa 4 donadan iborat "
                "paketlarda, sharbat esa 1 litrlik hajmda sotiladi. Buyurtmani xabar bilan ham "
                "boshlash mumkin: masalan, «tovuqli samsa olib ketish uchun» deb yozsangiz, "
                "bot uni darhol olib ketishga moslab, telefon raqamingizni so‘raydi va "
                "buyurtma ko‘rinishini ko‘rsatadi. Rasmiylashtirishni to‘xtatish va savatni "
                "tozalash uchun /cancel buyrug‘ini yuboring.",
            ),
            "ru": _tr(
                "Как сделать заказ в боте?",
                "Чтобы оформить заказ:\n"
                "1. Откройте личный чат с ботом и отправьте /start — регистрация не нужна.\n"
                "2. Нажмите «Заказать» под полем ввода (или отправьте /order).\n"
                "3. Выберите товар, добавьте нужное количество кнопками «−» и «+» и нажмите "
                "«Добавить в корзину».\n"
                "4. В корзине нажмите «Выбрать дату» и выберите одну дату на весь заказ.\n"
                "5. Выберите способ получения: «Доставка — Nasr City», "
                "«Доставка — за пределами Nasr City» или «Самовывоз». Для доставки отправьте "
                "геолокацию кнопкой «Отправить локацию».\n"
                "6. Отправьте номер телефона для связи кнопкой «Отправить контакт» или "
                "напишите его сообщением — менеджер свяжется с вами по заказу. Телефон и ваш "
                "Telegram видны в предпросмотре заказа и в карточке у менеджера.\n"
                "7. Проверьте заказ и нажмите «Отправить на проверку».\n"
                "8. Дождитесь сообщения «Окончательные условия» и нажмите «Принять» или "
                "«Отказаться».\n\n"
                "Оплата — наличными при получении. Самса продаётся упаковками по 4 шт., сок — по "
                "1 л. Начать заказ можно и сообщением: например, «хочу самсу с курицей "
                "самовывоз» — бот сразу оформит его на самовывоз, попросит телефон и покажет "
                "предпросмотр. Прервать оформление и очистить корзину можно командой /cancel.",
            ),
            "en": _tr(
                "How do I place an order in the bot?",
                "To place an order:\n"
                "1. Open a private chat with the bot and send /start — no registration is needed.\n"
                "2. Tap “Order” below the input field (or send /order).\n"
                "3. Choose a product, set the quantity with the “−” and “+” buttons and tap "
                "“Add to cart”.\n"
                "4. In the cart, tap “Choose a date” and pick one date for the whole order.\n"
                "5. Choose a fulfillment method: “Delivery — Nasr City”, "
                "“Delivery — outside Nasr City” or “Pickup”. For delivery, send your location "
                "with the "
                "“Send location” button.\n"
                "6. Send your contact phone number with the “Send contact” button or type it "
                "in a message — the manager will contact you about the order. Your phone and "
                "Telegram are shown in the order preview and on the manager’s card.\n"
                "7. Review your order and tap “Send for review”.\n"
                "8. Wait for the “Final terms” message and tap “Accept” or “Decline”.\n\n"
                "Payment is in cash on receipt. Samosa is sold in packs of 4 pcs, juice in 1 L "
                "units. You can also start an order with a message: for example, “I want "
                "chicken samosa for pickup” — the bot will set pickup right away, ask for your "
                "phone and show the order preview. To cancel the current order draft and clear "
                "the cart, send /cancel.",
            ),
            "ar": _tr(
                "كيف أقوم بتقديم طلب في البوت؟",
                "لتقديم طلب:\n"
                "1. افتح محادثة خاصة مع البوت وأرسل /start — لا حاجة إلى تسجيل.\n"
                "2. اضغط على زر «اطلب الآن» أسفل حقل الإدخال (أو أرسل /order).\n"
                "3. اختر المنتج، وحدد الكمية بزرّي «−» و«+»، ثم اضغط «أضف إلى السلة».\n"
                "4. في السلة اضغط «اختر التاريخ» واختر تاريخًا واحدًا للطلب بأكمله.\n"
                "5. اختر طريقة الاستلام: «توصيل — مدينة نصر» أو «توصيل — خارج مدينة نصر» أو "
                "«الاستلام من الفرع». للتوصيل أرسل موقعك عبر زر «إرسال الموقع».\n"
                "6. أرسل رقم هاتفك للتواصل عبر زر «إرسال جهة الاتصال» أو اكتبه في رسالة — "
                "سيتواصل معك المدير بخصوص الطلب. يظهر هاتفك وحسابك في تيليجرام في معاينة "
                "الطلب وفي بطاقة المدير.\n"
                "7. راجع طلبك واضغط «إرسال للمراجعة».\n"
                "8. انتظر رسالة «الشروط النهائية» ثم اضغط «قبول» أو «رفض».\n\n"
                "الدفع نقدًا عند الاستلام. تُباع السمبوسة في عبوات من 4 قطع، والعصير بوحدات 1 لتر. "
                "يمكنك أيضًا بدء الطلب برسالة: مثلًا «أريد سمبوسة بالدجاج للاستلام من الفرع» — "
                "سيجهّز البوت الطلب للاستلام من الفرع فورًا، ويطلب رقم هاتفك، ثم يعرض معاينة "
                "الطلب. لإلغاء الطلب الحالي وتفريغ السلة أرسل /cancel.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="products",
        category="Товары",
        sort_order=15,
        translations={
            "uz": _tr(
                "Qanday mahsulotlar bor va ular qanday sotiladi?",
                "Menyuda uchta mahsulot bor:\n"
                "• «Mol go‘shtli samsa» — mol go‘shti bilan qo‘lda tayyorlangan klassik samsa, "
                "4 donadan iborat paketlarda sotiladi;\n"
                "• «Tovuq go‘shtli samsa» — tovuq go‘shti bilan qo‘lda tayyorlangan samsa, "
                "4 donadan iborat paketlarda sotiladi;\n"
                "• «Uy pomidor sharbati» — uyda tayyorlangan pomidor sharbati, 1 litrdan "
                "sotiladi.\n\n"
                "Mahsulotlarni alohida yoki birgalikda, kerakli miqdorda buyurtma qilish mumkin. "
                "Mahsulot kartochkasida tavsif, miqdor va «Savatga qo‘shish» tugmasi bor; miqdor "
                "«−» va «+» tugmalari bilan o‘zgaradi. To‘liq ro‘yxatni ochish uchun «Buyurtma "
                "berish» tugmasini bosing yoki /order yuboring.",
            ),
            "ru": _tr(
                "Какие товары есть в меню и как они продаются?",
                "В меню три товара:\n"
                "• «Самса с говядиной» — классическая самса с говядиной ручной лепки, продаётся "
                "упаковками по 4 шт.;\n"
                "• «Самса с курицей» — самса с курицей ручной лепки, продаётся упаковками по 4 "
                "шт.;\n"
                "• «Домашний томатный сок» — домашний томатный сок, продаётся по 1 л.\n\n"
                "Товары можно заказать по отдельности или вместе в нужном количестве. В карточке "
                "товара есть описание, количество и кнопка «Добавить в корзину»; количество "
                "меняется кнопками «−» и «+». Чтобы открыть полный список, нажмите «Заказать» или "
                "отправьте /order.",
            ),
            "en": _tr(
                "What products are on the menu and how are they sold?",
                "The menu has three products:\n"
                "• “Beef samosa” — handmade classic samosa with beef, sold in packs of 4 pcs;\n"
                "• “Chicken samosa” — handmade samosa with chicken, sold in packs of 4 pcs;\n"
                "• “Homemade tomato juice” — homemade tomato juice, sold by 1 L.\n\n"
                "You can order the products separately or together in the quantity you need. The "
                "product screen shows a description, the quantity and the “Add to cart” button; "
                "the quantity is changed with the “−” and “+” buttons. To open the full list, tap "
                "“Order” or send /order.",
            ),
            "ar": _tr(
                "ما المنتجات الموجودة في القائمة وكيف تُباع؟",
                "توجد في القائمة ثلاثة منتجات:\n"
                "• «سمبوسة باللحم البقري» — سمبوسة كلاسيكية محضرة يدويًا باللحم البقري، تُباع في "
                "عبوات من 4 قطع؛\n"
                "• «سمبوسة بالدجاج» — سمبوسة محضرة يدويًا بالدجاج، تُباع في عبوات من 4 قطع؛\n"
                "• «عصير طماطم منزلي» — عصير طماطم منزلي، يُباع بوحدات 1 لتر.\n\n"
                "يمكن طلب المنتجات منفردة أو معًا وبالكمية المطلوبة. تعرض بطاقة المنتج الوصف "
                "والكمية وزر «أضف إلى السلة»؛ وتتغير الكمية بزرّي «−» و«+». لفتح القائمة الكاملة "
                "اضغط «اطلب الآن» أو أرسل /order.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="bot_menu_and_commands",
        category="Общее",
        sort_order=20,
        translations={
            "uz": _tr(
                "Botdan qanday foydalaniladi va qanday buyruqlar bor?",
                "Bot faqat shaxsiy chatda ishlaydi. Kiritish maydoni ostida doimiy menyu mavjud:\n"
                "• «Buyurtma berish» — mahsulotlar menyusini ochish yoki boshlangan buyurtmani "
                "davom ettirish;\n"
                "• «Buyurtmalarim» va «Biz haqimizda» — hozircha «Bu bo‘lim tez orada ishga "
                "tushadi» "
                "degan vaqtinchalik javob, buyurtma holatlari alohida xabarlar bilan keladi;\n"
                "• «Til» — muloqot tilini o‘zgartirish;\n"
                "• «Yordam» — operator bilan bog‘lanish.\n\n"
                "Buyruqlar: /start — salomlashish va menyu (tugallanmagan buyurtmani bekor "
                "qiladi va "
                "savatni tozalaydi); /menu — menyuni ochadi (tugallanmagan buyurtma bekor "
                "qilinadi, savat saqlanadi); /order — "
                "buyurtmani "
                "boshlash yoki davom ettirish; /cancel — rasmiylashtirishni bekor qilish va "
                "savatni "
                "tozalash; /language — tilni tanlash; /help — qisqa yordam; /privacy — maxfiylik "
                "va AI; "
                "/support — operator bilan bog‘lanish.\n\n"
                "Operator chati bo‘lmagan holatda ovozli xabarlar, rasmlar, stikerlar va boshqa "
                "ilovalar "
                "qayta ishlanmaydi — matn yozing yoki tugmalardan foydalaning.",
            ),
            "ru": _tr(
                "Как пользоваться ботом и какие есть команды?",
                "Бот работает только в личном чате. Под полем ввода есть постоянное меню:\n"
                "• «Заказать» — открыть меню товаров или продолжить начатый заказ;\n"
                "• «Мои заказы» и «О нас» — пока заглушки «Этот раздел скоро заработает», статусы "
                "заказов приходят отдельными сообщениями;\n"
                "• «Язык» — сменить язык общения;\n"
                "• «Помощь» — связаться с оператором.\n\n"
                "Команды: /start — приветствие и меню (сбрасывает незавершённый заказ и очищает "
                "корзину); /menu — открыть меню (незавершённый заказ сбрасывается, корзина "
                "сохраняется); /order — начать или "
                "продолжить "
                "заказ; /cancel — отменить оформление и очистить корзину; /language — выбрать "
                "язык; "
                "/help — краткая подсказка; /privacy — приватность и AI; /support — связаться с "
                "оператором.\n\n"
                "Голосовые сообщения, фото, стикеры и другие вложения вне чата с оператором не "
                "обрабатываются — напишите текстом или пользуйтесь кнопками.",
            ),
            "en": _tr(
                "How do I use the bot and what commands are there?",
                "The bot works in private chats only. Below the input field there is a permanent "
                "menu:\n"
                "• “Order” — open the product menu or continue an order in progress;\n"
                "• “My orders” and “About us” — currently placeholders showing “This section is "
                "coming "
                "soon”; order status updates arrive as separate messages;\n"
                "• “Language” — change the chat language;\n"
                "• “Help” — contact an operator.\n\n"
                "Commands: /start — greeting and menu (cancels an unfinished order and clears the "
                "cart); /menu — open the menu (an unfinished order is reset, the cart is kept); "
                "/order — start or "
                "continue "
                "an order; /cancel — cancel the order draft and clear the cart; /language — "
                "choose a "
                "language; /help — short help; /privacy — privacy and AI; /support — contact an "
                "operator.\n\n"
                "Voice messages, photos, stickers and other attachments are not processed "
                "outside the "
                "operator chat — send text or use the buttons.",
            ),
            "ar": _tr(
                "كيف أستخدم البوت وما هي الأوامر المتاحة؟",
                "يعمل البوت في المحادثات الخاصة فقط. أسفل حقل الإدخال توجد قائمة دائمة:\n"
                "• «اطلب الآن» — فتح قائمة المنتجات أو متابعة طلب بدأته؛\n"
                "• «طلباتي» و«من نحن» — حاليًا قسمان مؤقتان برسالة «هذا القسم سيتوفر قريبًا»، "
                "وتصل تحديثات حالة الطلب في رسائل منفصلة؛\n"
                "• «اللغة» — تغيير لغة المحادثة؛\n"
                "• «المساعدة» — التواصل مع موظف.\n\n"
                "الأوامر: /start — الترحيب والقائمة (يلغي الطلب غير المكتمل ويفرغ السلة)؛ "
                "/menu — فتح القائمة (يُلغى الطلب غير المكتمل وتبقى السلة)؛ /order — بدء الطلب أو "
                "متابعته؛ "
                "/cancel — إلغاء الطلب الحالي وتفريغ السلة؛ /language — اختيار اللغة؛ "
                "/help — مساعدة قصيرة؛ /privacy — الخصوصية والذكاء الاصطناعي؛ "
                "/support — التواصل مع موظف.\n\n"
                "لا تتم معالجة الرسائل الصوتية والصور والملصقات والمرفقات الأخرى خارج محادثة "
                "الموظف — أرسل نصًا أو استخدم الأزرار.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="change_language",
        category="Язык",
        sort_order=30,
        translations={
            "uz": _tr(
                "Botda muloqot tilini qanday o‘zgartirish mumkin?",
                "Kiritish maydoni ostidagi menyuda «Til» tugmasini bosing yoki /language "
                "buyrug‘ini "
                "yuboring. Bot to‘rtta tugmani ko‘rsatadi: O‘zbekcha, Русский, English, العربية. "
                "Kerakli tilni tanlang — interfeys darhol almashadi va tanlangan til siz uchun "
                "saqlanadi.\n\n"
                "Birinchi marta ishga tushirganda bot tilni o‘zi tanlashni taklif qiladi. Tilni "
                "o‘zgartirish boshlangan buyurtmani bekor qilmaydi va savatni tozalamaydi.",
            ),
            "ru": _tr(
                "Как сменить язык общения в боте?",
                "Нажмите кнопку «Язык» в меню под полем ввода или отправьте /language. Бот покажет "
                "четыре кнопки: O‘zbekcha, Русский, English, العربية. Выберите нужный язык — "
                "интерфейс переключится сразу, а выбранный язык сохранится за вами.\n\n"
                "При первом запуске бот сам попросит выбрать язык. Смена языка не отменяет начатый "
                "заказ и не очищает корзину.",
            ),
            "en": _tr(
                "How do I change the language in the bot?",
                "Tap “Language” in the menu below the input field or send /language. The bot "
                "will show "
                "four buttons: O‘zbekcha, Русский, English, العربية. Choose the language you "
                "need — "
                "the interface switches immediately and your choice is saved.\n\n"
                "On first launch the bot asks you to choose a language. Changing the language does "
                "not cancel an order in progress and does not clear the cart.",
            ),
            "ar": _tr(
                "كيف أغيّر لغة المحادثة في البوت؟",
                "اضغط زر «اللغة» في القائمة أسفل حقل الإدخال أو أرسل /language. سيعرض البوت أربعة "
                "أزرار: O‘zbekcha وРусский وEnglish والعربية. اختر اللغة المطلوبة — ستتغير الواجهة "
                "فورًا وسيتم حفظ اختيارك.\n\n"
                "عند أول تشغيل يطلب منك البوت اختيار اللغة. تغيير اللغة لا يلغي الطلب الجاري ولا "
                "يفرغ السلة.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="delivery",
        category="Доставка и самовывоз",
        sort_order=40,
        translations={
            "uz": _tr(
                "Qayerga yetkazib berasiz, yetkazib berishni qanday rasmiylashtirish va manzilni "
                "qanday ko‘rsatish kerak?",
                "Buyurtmani rasmiylashtirishda qabul qilish usulini tanlang:\n"
                "• «Yetkazib berish — Nasr City»;\n"
                "• «Yetkazib berish — Nasr City tashqarisida».\n\n"
                "So‘ng Telegram geolokatsiyasini yuboring: kiritish maydoni ostidagi «Lokatsiya "
                "yuborish» tugmasini bosing yoki geolokatsiyani skrepka orqali biriktiring. "
                "Geolokatsiyasiz yetkazib berish buyurtmasini rasmiylashtirish mumkin emas; bu "
                "qadamda manzil matn bilan qabul qilinmaydi. Fikringizdan qaytsangiz, «Orqaga» "
                "yoki "
                "«Bekor qilish» tugmasini bosing.\n\n"
                "Buyurtma tekshirilgandan so‘ng administrator yakuniy yetkazib berish shartlarini, "
                "jumladan yetkazib berish to‘lovini tasdiqlaydi. Nasr City uchun tugmada faqat "
                "taxminiy mo‘ljal ko‘rsatiladi, u jami summaga kirmaydi; Nasr City tashqarisidagi "
                "yetkazib berishda mo‘ljal yo‘q. Buyurtma xulosasida «Lokatsiyani o‘zgartirish» "
                "tugmasini bosib, yangi nuqtani yuborish mumkin.",
            ),
            "ru": _tr(
                "Куда вы доставляете, как оформить доставку и указать адрес?",
                "При оформлении заказа выберите способ получения:\n"
                "• «Доставка — Nasr City»;\n"
                "• «Доставка — за пределами Nasr City».\n\n"
                "Затем отправьте геолокацию Telegram: нажмите кнопку «Отправить локацию» под полем "
                "ввода или прикрепите геолокацию через скрепку. Без геолокации заказ с доставкой "
                "оформить нельзя; текстом адрес на этом шаге не принимается. Передумали — нажмите "
                "«Назад» или «Отмена».\n\n"
                "После проверки заказа администратор подтверждает итоговые условия доставки, в том "
                "числе плату за доставку. Для Nasr City в кнопке показывается только ориентир, он "
                "не входит в итог; для доставки за пределами Nasr City ориентира нет. В резюме "
                "доставки можно нажать «Изменить локацию» и отправить новую точку.",
            ),
            "en": _tr(
                "Where do you deliver, and how do I arrange delivery and share my address?",
                "When placing an order, choose a fulfillment method:\n"
                "• “Delivery — Nasr City”;\n"
                "• “Delivery — outside Nasr City”.\n\n"
                "Then send your Telegram location: tap the “Send location” button below the input "
                "field or attach your location using the paperclip. Delivery orders cannot be "
                "placed "
                "without a location; an address typed as text is not accepted at this step. "
                "Changed "
                "your mind — tap “Back” or “Cancel”.\n\n"
                "After reviewing the order, the administrator confirms the final delivery terms, "
                "including the delivery fee. For Nasr City the button shows only an approximate "
                "guide, which is not included in the total; for delivery outside Nasr City there "
                "is "
                "no guide. In the order summary you can tap “Change location” to send a new pin.",
            ),
            "ar": _tr(
                "إلى أين توصلون الطلبات، وكيف أطلب التوصيل وأشارك موقعي؟",
                "عند تقديم الطلب اختر طريقة الاستلام:\n"
                "• «توصيل — مدينة نصر»؛\n"
                "• «توصيل — خارج مدينة نصر».\n\n"
                "ثم أرسل موقعك الجغرافي عبر تيليجرام: اضغط زر «إرسال الموقع» أسفل حقل الإدخال أو "
                "أرفق الموقع عبر مشبك الورق. لا يمكن تقديم طلب توصيل بدون الموقع الجغرافي؛ ولا "
                "يُقبل "
                "العنوان النصي في هذه الخطوة. إذا غيّرت رأيك اضغط «رجوع» أو «إلغاء».\n\n"
                "بعد مراجعة الطلب يؤكد المسؤول شروط التوصيل النهائية، بما في ذلك رسوم التوصيل. "
                "لمدينة نصر يظهر في الزر تقدير تقريبي فقط ولا يدخل ضمن المجموع؛ وللتوصيل خارج "
                "مدينة "
                "نصر لا يوجد تقدير. في ملخص الطلب يمكنك الضغط على «تغيير الموقع» لإرسال نقطة "
                "جديدة.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="delivery_time",
        category="Доставка и самовывоз",
        sort_order=45,
        translations={
            "uz": _tr(
                "Yetkazib berish vaqtini tanlash mumkinmi? Buyurtma qachon keltiriladi?",
                "Botda yetkazib berish vaqti va intervallari tanlanmaydi: rasmiylashtirishda butun "
                "buyurtma uchun faqat bitta sana tanlanadi. Aniq yetkazib berish vaqtini bot "
                "belgilamaydi va kafolatlamaydi. Qabul qilish vaqti muhim bo‘lsa, buyurtmani "
                "yuborishdan oldin «Yordam» yoki /support orqali operator bilan aniqlashtiring; "
                "yakuniy yetkazib berish shartlarini administrator tasdiqlaydi.",
            ),
            "ru": _tr(
                "Можно ли выбрать время доставки? Когда привезут заказ?",
                "Время и интервалы доставки в боте не выбираются: при оформлении выбирается "
                "только одна дата на весь заказ. Конкретное время доставки бот не назначает и не "
                "гарантирует. Если время получения важно, уточните его у оператора через "
                "«Помощь» или /support до отправки заказа; окончательные условия доставки "
                "подтверждает администратор.",
            ),
            "en": _tr(
                "Can I choose a delivery time? When will my order arrive?",
                "Delivery time and time slots are not selected in the bot: you choose only one "
                "date for the whole order. The bot does not set or guarantee an exact delivery "
                "time. If the time matters, check it with an operator via “Help” or /support "
                "before sending the order; the administrator confirms the final delivery terms.",
            ),
            "ar": _tr(
                "هل يمكنني اختيار وقت التوصيل؟ متى يصل الطلب؟",
                "لا يتم اختيار وقت التوصيل أو فتراته في البوت: عند الطلب يُختار تاريخ واحد فقط "
                "للطلب بأكمله. والبوت لا يحدد وقتًا محددًا للتوصيل ولا يضمنه. إذا كان وقت "
                "الاستلام مهمًا فاستفسر من الموظف عبر «المساعدة» أو /support قبل إرسال الطلب؛ "
                "ويؤكد المسؤول شروط التوصيل النهائية.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="pickup",
        category="Доставка и самовывоз",
        sort_order=50,
        translations={
            "uz": _tr(
                "Buyurtmani «Olib ketish» orqali qanday olish mumkin?",
                "Qabul qilish usuli sifatida «Olib ketish» tugmasini tanlang. Olib ketish bepul, "
                "buning uchun geolokatsiya kerak emas. Bot darhol buyurtma xulosasini "
                "ko‘rsatadi.\n\n"
                "Olib ketish manzili va vaqtini administrator tasdiqlaydi: agar ular to‘ldirilgan "
                "bo‘lsa, bot ularni xulosa va yakuniy shartlarda ko‘rsatadi. Agar manzil va vaqt "
                "ko‘rsatilmagan bo‘lsa, tafsilotlarni administrator buyurtmani tekshirganda "
                "tasdiqlaydi; oldindan aniqlashtirish uchun «Yordam» yoki /support orqali "
                "bog‘laning.",
            ),
            "ru": _tr(
                "Как забрать заказ самовывозом?",
                "Выберите способ получения «Самовывоз». Самовывоз бесплатный, геолокация для него "
                "не нужна. Бот сразу покажет резюме заказа.\n\n"
                "Адрес и часы самовывоза подтверждает администратор: если они заполнены, бот "
                "покажет их в резюме и в окончательных условиях. Если адрес и часы не указаны, "
                "детали подтвердит администратор при проверке заказа; уточнить их заранее можно "
                "через «Помощь» или /support.",
            ),
            "en": _tr(
                "How do I pick up my order?",
                "Choose “Pickup” as the fulfillment method. Pickup is free and does not require a "
                "location. The bot will show the order summary right away.\n\n"
                "The pickup address and hours are confirmed by the administrator: if they are "
                "filled "
                "in, the bot shows them in the summary and in the final terms. If they are not "
                "specified, the administrator will confirm the details while reviewing the order; "
                "to ask in advance, use “Help” or /support.",
            ),
            "ar": _tr(
                "كيف أستلم طلبي من الفرع؟",
                "اختر «الاستلام من الفرع» كطريقة استلام. الاستلام من الفرع مجاني ولا يتطلب الموقع "
                "الجغرافي. سيعرض البوت ملخص الطلب مباشرة.\n\n"
                "عنوان الفرع وساعات الاستلام يؤكدهما المسؤول: إذا كانت مضافة فسيعرضها البوت في "
                "الملخص وفي الشروط النهائية. وإذا لم تكن محددة، سيؤكد المسؤول التفاصيل عند مراجعة "
                "الطلب؛ وللاستفسار مسبقًا استخدم «المساعدة» أو /support.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="working_hours_location",
        category="Доставка и самовывоз",
        sort_order=55,
        translations={
            "uz": _tr(
                "Qachon ishlaysiz va olib ketish qayerda joylashgan?",
                "Botda doimiy ish grafigi e’lon qilinmaydi. Agar administrator olib ketish manzili "
                "va vaqtini to‘ldirgan bo‘lsa, bot ularni «Olib ketish» tanlanganda, buyurtma "
                "xulosasida va «Yakuniy shartlar» xabarida ko‘rsatadi. Agar bu ma’lumotlar "
                "ko‘rsatilmagan "
                "bo‘lsa, buyurtma berishdan oldin manzil, vaqt va ish soatlarini «Yordam» yoki "
                "/support orqali operator bilan aniqlashtiring.",
            ),
            "ru": _tr(
                "Когда вы работаете и где находится самовывоз?",
                "Постоянный график работы в боте не публикуется. Если администратор заполнил "
                "адрес и часы самовывоза, бот показывает их при выборе самовывоза, в резюме "
                "заказа и в сообщении «Окончательные условия». Если этих данных нет, уточните "
                "адрес, "
                "часы и время работы у оператора через «Помощь» или /support до оформления "
                "заказа.",
            ),
            "en": _tr(
                "What are your working hours and where do I pick up my order?",
                "A permanent working schedule is not published in the bot. If the administrator "
                "has filled in the pickup address and hours, the bot shows them when you choose "
                "pickup, in the order review and in the “Final terms” message. If this "
                "information is not "
                "provided, check the address, hours and working time with an operator via “Help” "
                "or /support before placing an order.",
            ),
            "ar": _tr(
                "ما ساعات العمل وأين يتم الاستلام من الفرع؟",
                "لا يوجد جدول عمل دائم منشور في البوت. وإذا أدخل المسؤول عنوان الفرع وساعات "
                "الاستلام، يعرضهما البوت عند اختيار «الاستلام من الفرع» وفي ملخص الطلب وفي "
                "«الشروط النهائية». وإذا لم تتوفر هذه المعلومات فاستفسر عن العنوان والساعات ووقت "
                "العمل من الموظف عبر «المساعدة» أو /support قبل تقديم الطلب.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="payment",
        category="Оплата",
        sort_order=60,
        translations={
            "uz": _tr(
                "Buyurtma uchun qanday to‘lash mumkin? Onlayn to‘lash mumkinmi?",
                "To‘lov faqat qabul qilganda naqd pul bilan amalga oshiriladi — olib ketishda ham, "
                "yetkazib berishda ham. Onlayn to‘lov, kartaga o‘tkazma yoki oldindan to‘lash "
                "yo‘q.\n\n"
                "Naqd pul olingandan so‘ng administrator buyurtmani «To‘langan» deb belgilaydi. "
                "Agar pulni qaytarish kerak bo‘lsa, «Yordam» yoki /support orqali "
                "qo‘llab-quvvatlash "
                "xizmatiga yozing: pulni qaytarishni administrator to‘lovdan keyin "
                "rasmiylashtiradi.",
            ),
            "ru": _tr(
                "Как оплатить заказ? Можно ли оплатить онлайн?",
                "Оплата только наличными при получении — при самовывозе или при доставке. "
                "Онлайн-оплаты, перевода на карту и предоплаты нет.\n\n"
                "После получения наличных администратор отмечает заказ как «Оплачено». Если нужен "
                "возврат, свяжитесь с поддержкой через «Помощь» или /support: возврат оформляет "
                "администратор после оплаты.",
            ),
            "en": _tr(
                "How do I pay for my order? Can I pay online?",
                "Payment is cash only on receipt — both for pickup and for delivery. There is no "
                "online payment, card transfer or prepayment.\n\n"
                "After receiving the cash, the administrator marks the order as “Paid”. If you "
                "need "
                "a refund, contact support via “Help” or /support: the administrator arranges the "
                "refund after payment.",
            ),
            "ar": _tr(
                "كيف أدفع ثمن الطلب؟ هل يمكن الدفع عبر الإنترنت؟",
                "الدفع نقدًا عند الاستلام فقط — سواء عند الاستلام من الفرع أو عند التوصيل. لا يوجد "
                "دفع عبر الإنترنت أو تحويل إلى بطاقة أو دفع مسبق.\n\n"
                "بعد استلام النقد يعلّم المسؤول الطلب بحالة «مدفوع». إذا كنت بحاجة إلى استرداد "
                "المبلغ، تواصل مع الدعم عبر «المساعدة» أو /support: يرتب المسؤول الاسترداد بعد "
                "الدفع.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="order_dates",
        category="Даты и календарь",
        sort_order=70,
        translations={
            "uz": _tr(
                "Buyurtmani qaysi sanaga berish mumkin? Bugunga ham buyurtma berish mumkinmi?",
                "Agar sana kalendarda ochilgan bo‘lsa va kunlik limitlar yetarli bo‘lsa, bugunga "
                "yoki "
                "kelgusi sanaga buyurtma berish mumkin. Kalendar Qohira vaqti (Africa/Cairo) "
                "bo‘yicha "
                "yuritiladi.\n\n"
                "Butun buyurtma uchun bitta sana tanlanadi — yetkazib berish vaqti va intervallari "
                "tanlanmaydi. Kalendarda «Bugun» va «Ertaga» tugmalari bo‘lishi mumkin, agar bu "
                "kunlar mavjud bo‘lsa; oylarni «‹» va «›» strelkalari bilan varaqlash mumkin. "
                "Ochiq "
                "gorizontdan keyingi sanalar mavjud emas.\n\n"
                "Samsani bugunga ham (agar sana kalendarda ochilgan bo‘lsa), kelgusi sanaga ham "
                "buyurtma qilish mumkin. Uy pomidor sharbati "
                "bugunga faqat administrator bugungi qoldiqni ochgan bo‘lsa mavjud; agar bot "
                "«Bugun "
                "sharbat mavjud emas. Boshqa sanani tanlashingiz mumkin.» deb yozsa, kelgusi "
                "sanani "
                "tanlang — sharbat oldindan buyurtma sifatida buyurtma qilinadi.",
            ),
            "ru": _tr(
                "На какую дату можно заказать? Можно ли заказать на сегодня?",
                "Можно заказать на сегодня или на будущую дату, если эта дата открыта в календаре "
                "и на ней хватает лимитов. Календарь ведётся по каирскому времени "
                "(Africa/Cairo).\n\n"
                "На весь заказ выбирается одна дата — время и интервалы доставки не выбираются. В "
                "календаре бывают кнопки «Сегодня» и «Завтра», если эти дни доступны; листать "
                "месяцы можно стрелками «‹» и «›». Дальше открытого горизонта даты недоступны.\n\n"
                "Самсу можно заказать на сегодня (если дата открыта в календаре) и на будущую "
                "дату. Домашний томатный сок на "
                "сегодня доступен, только если администратор открыл остаток на сегодня; если бот "
                "пишет «Сока на сегодня нет. Можно выбрать другую дату.», выберите будущую дату — "
                "сок заказывается как предзаказ.",
            ),
            "en": _tr(
                "What date can I order for? Can I order for today?",
                "You can order for today or a future date if that date is open in the calendar and "
                "has enough capacity. The calendar follows Cairo time (Africa/Cairo).\n\n"
                "One date is selected for the whole order — no delivery time or time slots are "
                "chosen. The calendar may show “Today” and “Tomorrow” buttons when those days are "
                "available; use the “‹” and “›” arrows to browse months. Dates beyond the open "
                "horizon are unavailable.\n\n"
                "Samosa can be ordered for today (if the date is open in the calendar) or a future "
                "date. Homemade tomato juice is "
                "available for today only if the administrator has opened today's stock; if the "
                "bot "
                "says “No juice available for today. You can choose another date.”, choose a "
                "future "
                "date — the juice is ordered as a pre-order.",
            ),
            "ar": _tr(
                "لأي تاريخ يمكنني الطلب؟ هل يمكن الطلب لليوم؟",
                "يمكنك الطلب لليوم أو لتاريخ مستقبلي إذا كان التاريخ مفتوحًا في التقويم وتتوفر له "
                "سعة كافية. يُدار التقويم بتوقيت القاهرة (Africa/Cairo).\n\n"
                "يتم اختيار تاريخ واحد للطلب بأكمله — ولا يتم اختيار وقت أو فترات للتوصيل. قد "
                "يظهر في التقويم زرّا «اليوم» و«غدًا» إذا كانا متاحين؛ ويمكن التنقل بين الأشهر "
                "بالسهمين «‹» و«›». التواريخ بعد الأفق المفتوح غير متاحة.\n\n"
                "يمكن طلب السمبوسة لليوم (إذا كان التاريخ مفتوحًا في التقويم) أو لتاريخ مستقبلي. "
                "عصير الطماطم المنزلي متاح لليوم فقط "
                "إذا فتح المسؤول مخزون اليوم؛ وإذا قال البوت «لا يوجد عصير متاح اليوم. يمكنك "
                "اختيار "
                "تاريخ آخر.» فاختر تاريخًا مستقبليًا — يُطلب العصير كطلب مسبق.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="date_unavailable",
        category="Даты и календарь",
        sort_order=80,
        translations={
            "uz": _tr(
                "Nega sana mavjud emas yoki band?",
                "Sana mavjud emas, agar administrator uni ochmagan bo‘lsa, u o‘tib ketgan bo‘lsa "
                "yoki bu sanaga buyurtma qabul qilish muddati tugagan bo‘lsa. Bugungi sharbat "
                "uchun "
                "sana, shuningdek, bugungi qoldiq ochilmagan bo‘lsa ham mavjud emas.\n\n"
                "Sana band, agar unga kunlik buyurtmalar limiti yoki mahsulot limiti (sharbat "
                "uchun — "
                "litrlar) allaqachon tugagan bo‘lsa.\n\n"
                "Kalendarda boshqa sanani tanlang. Kerakli sana bo‘lmasa, «Yordam» yoki /support "
                "orqali operator bilan aniqlashtiring.",
            ),
            "ru": _tr(
                "Почему дата недоступна или занята?",
                "Дата недоступна, если администратор её не открыл, она уже прошла или истёк срок "
                "приёма заказов на эту дату. Для сока на сегодня дата также недоступна, если "
                "остаток на сегодня не открыт.\n\n"
                "Дата занята, если на неё уже исчерпан дневной лимит заказов или лимит по товару "
                "(для сока — литры).\n\n"
                "Выберите другую дату в календаре. Если нужной даты нет, уточните у оператора "
                "через «Помощь» или /support.",
            ),
            "en": _tr(
                "Why is a date unavailable or full?",
                "A date is unavailable if the administrator has not opened it, it is in the past, "
                "or the order deadline for that date has passed. For juice today, the date is also "
                "unavailable if today's stock has not been opened.\n\n"
                "A date is full if the daily order limit or the product limit (liters for juice) "
                "has already been reached for that date.\n\n"
                "Choose another date in the calendar. If the date you need is not there, ask an "
                "operator via “Help” or /support.",
            ),
            "ar": _tr(
                "لماذا التاريخ غير متاح أو ممتلئ؟",
                "يكون التاريخ غير متاح إذا لم يفتحه المسؤول أو كان في الماضي أو انتهت مهلة استقبال "
                "الطلبات لذلك التاريخ. وبالنسبة لعصير اليوم يكون التاريخ غير متاح أيضًا إذا لم "
                "يُفتح مخزون اليوم.\n\n"
                "يكون التاريخ ممتلئًا إذا استُنفد الحد اليومي للطلبات أو حد المنتج (اللترات "
                "للعصير) لذلك التاريخ.\n\n"
                "اختر تاريخًا آخر في التقويم. وإذا لم تجد التاريخ المطلوب فاستفسر من الموظف عبر "
                "«المساعدة» أو /support.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="samosa_pack",
        category="Товары",
        sort_order=90,
        translations={
            "uz": _tr(
                "Nega samsani dona-dona buyurtma qilib bo‘lmaydi? Qancha samsa buyurtma qilish "
                "mumkin?",
                "Mol go‘shtli samsa va tovuq go‘shtli samsa faqat 4 donadan iborat paketlarda "
                "sotiladi. Bitta paket — 4 dona, ikkita paket — 8 dona, uchtasi — 12 dona va "
                "hokazo. "
                "1, 2 yoki 3 dona buyurtma qilib bo‘lmaydi: mahsulot kartochkasidagi «+» tugmasi "
                "bitta paket qo‘shadi.\n\n"
                "Uy pomidor sharbati 1 litrdan sotiladi; miqdor 1 litr qadam bilan o‘zgaradi.",
            ),
            "ru": _tr(
                "Почему самсу нельзя заказать поштучно? Сколько самсы можно заказать?",
                "Самса с говядиной и самса с курицей продаются только упаковками по 4 шт. Одна "
                "упаковка — это 4 шт., две упаковки — 8 шт., три — 12 шт. и так далее. Заказать 1, "
                "2 или 3 шт. нельзя: кнопка «+» в карточке товара добавляет одну упаковку.\n\n"
                "Домашний томатный сок продаётся по 1 л; количество меняется с шагом 1 л.",
            ),
            "en": _tr(
                "Why can't I order samosa by the piece? How many samosas can I order?",
                "Beef samosa and chicken samosa are sold only in packs of 4 pcs. One pack is 4 "
                "pcs, "
                "two packs are 8 pcs, three packs are 12 pcs, and so on. You cannot order 1, 2 "
                "or 3 "
                "pcs: the “+” button on the product screen adds one pack.\n\n"
                "Homemade tomato juice is sold by 1 L; the quantity changes in steps of 1 L.",
            ),
            "ar": _tr(
                "لماذا لا يمكن طلب السمبوسة بالقطعة؟ كم سمبوسة يمكنني طلبها؟",
                "تُباع السمبوسة باللحم البقري والسمبوسة بالدجاج فقط في عبوات من 4 قطع. العبوة "
                "الواحدة 4 قطع، والعبوتان 8 قطع، وثلاث عبوات 12 قطعة، وهكذا. لا يمكن طلب 1 أو 2 أو "
                "3 قطع: زر «+» في بطاقة المنتج يضيف عبوة واحدة.\n\n"
                "يُباع عصير الطماطم المنزلي بوحدات 1 لتر؛ وتتغير الكمية بخطوة 1 لتر.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="ingredients_allergens",
        category="Товары",
        sort_order=100,
        translations={
            "uz": _tr(
                "Samsa tarkibida nimalar bor? Allergenlar va saqlash muddati qanday?",
                "Botda tarkib, allergenlar va saqlash muddati haqida tasdiqlangan ma’lumot "
                "hozircha "
                "yo‘q. Bu ma’lumotlarni aniqlashtirish uchun «Yordam» tugmasini bosing yoki "
                "/support "
                "yuboring.",
            ),
            "ru": _tr(
                "Из чего состоит самса? Есть ли аллергены и какой срок хранения?",
                "Подтверждённой информации о составе, аллергенах и сроках хранения в боте пока "
                "нет. Чтобы уточнить эти сведения, нажмите «Помощь» или отправьте /support.",
            ),
            "en": _tr(
                "What are the ingredients of the samosa? Are there allergens and what is the "
                "shelf life?",
                "Verified information about ingredients, allergens and shelf life is not available "
                "in the bot yet. To clarify these details, tap “Help” or send /support.",
            ),
            "ar": _tr(
                "ما مكونات السمبوسة؟ هل توجد مسببات للحساسية وما مدة الصلاحية؟",
                "لا تتوفر في البوت حتى الآن معلومات موثقة عن المكونات أو مسببات الحساسية أو مدة "
                "الصلاحية. للاستفسار عن هذه التفاصيل اضغط «المساعدة» أو أرسل /support.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="order_statuses",
        category="Статусы заказа",
        sort_order=110,
        translations={
            "uz": _tr(
                "Buyurtma holatini qayerdan bilish mumkin va holatlar nimani anglatadi?",
                "Holat o‘zgarganda bot alohida «… buyurtmasi: holat» xabarini yuboradi. Alohida "
                "ekran yo‘q: «Buyurtmalarim» tugmasi hozircha vaqtinchalik, shuning uchun holatni "
                "shu chatdagi xabarlardan kuzatib boring. Holatlar:\n"
                "• «Administrator tekshiruvida» — buyurtma yuborilgan va tekshiruvni kutmoqda "
                "(yetkazib berish uchun administrator uning shartlarini tasdiqlaydi);\n"
                "• «Tasdiqlashingiz kutilmoqda» — «Yakuniy shartlar» keldi, «Qabul qilish» yoki "
                "«Rad etish» tugmasini bosing;\n"
                "• «Tasdiqlangan» — shartlarni qabul qildingiz, buyurtma ishda;\n"
                "• «Tayyorlanmoqda» — buyurtma tayyorlanmoqda;\n"
                "• «Tayyor» — buyurtma berishga yoki yetkazib berishga tayyor;\n"
                "• «Yetkazib berilmoqda» — buyurtma yetkazib berishga topshirildi (yetkazib "
                "berish uchun);\n"
                "• «Yakunlangan» — buyurtma berildi yoki yetkazib berildi;\n"
                "• «Rad etilgan» — administrator buyurtmani rad etdi, sababi xabarda keladi;\n"
                "• «Mijoz rad etdi» — siz buyurtmadan voz kechdingiz;\n"
                "• «Bekor qilingan» — buyurtmani administrator bekor qildi, sababi xabarda "
                "keladi;\n"
                "• «Muddati o‘tgan» — kutish vaqti tugadi, bron bo‘shatildi.",
            ),
            "ru": _tr(
                "Где посмотреть статус заказа и что значат статусы?",
                "О смене статуса бот присылает отдельное сообщение «Заказ …: статус». Отдельного "
                "экрана со списком заказов пока нет: кнопка «Мои заказы» — заглушка, поэтому "
                "следите за уведомлениями в этом чате. Статусы:\n"
                "• «На проверке у администратора» — заказ отправлен и ждёт проверки (для доставки "
                "администратор подтверждает её условия);\n"
                "• «Ожидает вашего подтверждения» — пришли «Окончательные условия», нажмите "
                "«Принять» или «Отказаться»;\n"
                "• «Подтверждён» — вы приняли условия, заказ в работе;\n"
                "• «Готовится» — заказ готовится;\n"
                "• «Готов» — заказ готов к выдаче или передаче в доставку;\n"
                "• «В доставке» — заказ передан на доставку (для доставки);\n"
                "• «Завершён» — заказ выдан или доставлен;\n"
                "• «Отклонён» — администратор отклонил заказ, причина приходит в сообщении;\n"
                "• «Отказ клиента» — вы отказались от заказа;\n"
                "• «Отменён» — заказ отменил администратор, причина приходит в сообщении;\n"
                "• «Истёк» — время ожидания истекло, бронь освобождена.",
            ),
            "en": _tr(
                "Where can I see my order status and what do the statuses mean?",
                "When the status changes, the bot sends a separate message “Order …: status”. "
                "There is no separate order list screen yet: the “My orders” button is a "
                "placeholder, so follow the notifications in this chat. Statuses:\n"
                "• “Awaiting admin review” — the order has been sent and is awaiting review (for "
                "delivery, the administrator confirms its terms);\n"
                "• “Awaiting your confirmation” — the “Final terms” have arrived; tap “Accept” or "
                "“Decline”;\n"
                "• “Confirmed” — you accepted the terms and the order is in progress;\n"
                "• “In preparation” — the order is being prepared;\n"
                "• “Ready” — the order is ready for pickup or handover to delivery;\n"
                "• “Out for delivery” — the order has been handed to delivery (for delivery);\n"
                "• “Completed” — the order has been picked up or delivered;\n"
                "• “Rejected” — the administrator rejected the order; the reason is sent in the "
                "message;\n"
                "• “Declined by customer” — you declined the order;\n"
                "• “Cancelled” — the administrator cancelled the order; the reason is sent in "
                "the message;\n"
                "• “Expired” — the waiting time ran out and the reservation was released.",
            ),
            "ar": _tr(
                "من أين أتابع حالة الطلب وما معنى الحالات؟",
                "عند تغيّر الحالة يرسل البوت رسالة منفصلة «الطلب …: الحالة». لا توجد بعد شاشة "
                "منفصلة لقائمة الطلبات: زر «طلباتي» مؤقت، لذا تابع الإشعارات في هذه المحادثة. "
                "الحالات:\n"
                "• «بانتظار مراجعة المسؤول» — تم إرسال الطلب وهو بانتظار المراجعة (وللتوصيل يؤكد "
                "المسؤول شروطه)؛\n"
                "• «بانتظار تأكيدك» — وصلت «الشروط النهائية»، اضغط «قبول» أو «رفض»؛\n"
                "• «مؤكد» — قبلت الشروط والطلب قيد التنفيذ؛\n"
                "• «قيد التحضير» — يجري تحضير الطلب؛\n"
                "• «جاهز» — الطلب جاهز للاستلام أو للتسليم إلى التوصيل؛\n"
                "• «قيد التوصيل» — تم تسليم الطلب إلى التوصيل (للتوصيل)؛\n"
                "• «مكتمل» — تم استلام الطلب أو توصيله؛\n"
                "• «مرفوض» — رفض المسؤول الطلب، ويصل السبب في الرسالة؛\n"
                "• «مرفوض من العميل» — رفضت الطلب؛\n"
                "• «ملغى» — ألغى المسؤول الطلب، ويصل السبب في الرسالة؛\n"
                "• «منتهي الصلاحية» — انتهت مدة الانتظار وأُطلق الحجز.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="final_terms",
        category="Статусы заказа",
        sort_order=120,
        translations={
            "uz": _tr(
                "«Yakuniy shartlar» va «Qabul qilish» hamda «Rad etish» tugmalari nimani "
                "anglatadi?",
                "Buyurtma tekshirilgandan so‘ng administrator «Yakuniy shartlar» xabarini "
                "yuboradi: "
                "buyurtma raqami, tarkibi, sanasi, qabul qilish usuli, yetkazib berish to‘lovi "
                "(agar "
                "mavjud bo‘lsa) va naqd pul bilan to‘lanadigan yakuniy summa.\n\n"
                "Buyurtmani tasdiqlash uchun «Qabul qilish» tugmasini bosing: u «Tasdiqlangan» "
                "holatiga o‘tadi. Buyurtmani bekor qilish uchun «Rad etish» tugmasini bosing — "
                "bron "
                "va sharbat qoldig‘i bo‘shatiladi. Tekshirish va tasdiqlash uchun cheklangan vaqt "
                "beriladi; agar u tugagan bo‘lsa, tugma «Buyurtma muddati tugadi.» deb javob "
                "beradi — "
                "yangi buyurtma rasmiylashtiring. Agar administrator shartlarni o‘zgartirsa, bot "
                "bu "
                "haqda xabar beradi va yangi tasdiqlashni kutishni so‘raydi; administrator "
                "shartlarni qayta tasdiqlagach, yangi tugmalar bilan yangilangan «Yakuniy "
                "shartlar» xabari keladi.",
            ),
            "ru": _tr(
                "Что значит «Окончательные условия» и кнопки «Принять» и «Отказаться»?",
                "После проверки заказа администратор присылает сообщение «Окончательные условия»: "
                "номер заказа, состав, дату, способ получения, плату за доставку (если она есть) и "
                "итог к оплате наличными.\n\n"
                "Нажмите «Принять», чтобы подтвердить заказ: он перейдёт в статус «Подтверждён». "
                "Нажмите «Отказаться», чтобы отменить заказ — бронь и остаток сока освободятся. "
                "На проверку и подтверждение даётся ограниченное время; если оно истекло, кнопка "
                "вернёт «Срок заказа истёк.» — оформите новый заказ. Если администратор изменил "
                "условия, бот сообщит об этом и попросит ожидать новое подтверждение; после "
                "повторного подтверждения придёт обновлённое сообщение «Окончательные условия» "
                "с новыми кнопками.",
            ),
            "en": _tr(
                "What do “Final terms” and the “Accept” and “Decline” buttons mean?",
                "After reviewing the order, the administrator sends a “Final terms” message: order "
                "number, items, date, fulfillment method, delivery fee (if any) and the total "
                "payable in cash.\n\n"
                "Tap “Accept” to confirm the order: it moves to “Confirmed”. Tap “Decline” to "
                "cancel "
                "the order — the reservation and juice stock are released. Review and confirmation "
                "are limited in time; if the time runs out, the button replies “This order has "
                "expired.” — place a new order. If the administrator changes the terms, the bot "
                "will notify you and ask you to wait for a new confirmation; once the "
                "administrator confirms again, an updated “Final terms” message arrives with new "
                "buttons.",
            ),
            "ar": _tr(
                "ما معنى «الشروط النهائية» وزرّي «قبول» و«رفض»؟",
                "بعد مراجعة الطلب يرسل المسؤول رسالة «الشروط النهائية»: رقم الطلب، والمحتويات، "
                "والتاريخ، وطريقة الاستلام، ورسوم التوصيل (إن وُجدت)، والمجموع النهائي المستحق "
                "نقدًا.\n\n"
                "اضغط «قبول» لتأكيد الطلب: سينتقل إلى حالة «مؤكد». واضغط «رفض» لإلغاء الطلب — "
                "سيُحرّر الحجز ومخزون العصير. هناك وقت محدود للمراجعة والتأكيد؛ وإذا انتهى سيرد "
                "الزر "
                "«انتهت صلاحية هذا الطلب.» — قدّم طلبًا جديدًا. وإذا غيّر المسؤول الشروط، "
                "سيخبرك البوت بذلك ويطلب منك انتظار تأكيد جديد؛ وبعد أن يؤكد المسؤول الشروط مرة "
                "أخرى، تصل رسالة «الشروط النهائية» محدّثة بأزرار جديدة.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="cancel_or_change_order",
        category="Заказ",
        sort_order=130,
        translations={
            "uz": _tr(
                "Buyurtmani qanday bekor qilish yoki o‘zgartirish mumkin?",
                "Tekshiruvga yuborishdan oldin buyurtmani o‘zgartirish mumkin: xulosada «Savatni "
                "o‘zgartirish» yoki «Lokatsiyani o‘zgartirish» (yetkazib berish uchun) tugmasini "
                "bosing, rasmiylashtirishni butunlay bekor qilish va savatni tozalash uchun esa "
                "«Bekor qilish» yoki /cancel dan foydalaning.\n\n"
                "Tekshiruvga yuborilgandan so‘ng buyurtma tarkibini o‘zgartirib bo‘lmaydi — na "
                "siz, na "
                "administrator. Xato qilgan bo‘lsangiz, operator («Yordam» yoki /support) orqali "
                "buyurtmani bekor qilishni so‘rang yoki administrator qarorini kuting: "
                "tekshiruvda u "
                "buyurtmani rad etishi, yetkazib berishga topshirilgunga qadar (olib ketishda — "
                "berilgunga qadar) esa bekor qilishi mumkin, sababi xabar bilan keladi. Shundan "
                "so‘ng yangi buyurtma rasmiylashtiring.\n\n"
                "/start buyrug‘i ham tugallanmagan buyurtmani bekor qiladi va savatni tozalaydi. "
                "/menu buyrug‘i ham tugallanmagan buyurtmani bekor qiladi, lekin savatni saqlab "
                "qoladi.",
            ),
            "ru": _tr(
                "Как отменить или изменить заказ?",
                "До отправки на проверку заказ можно менять: в резюме нажмите «Изменить корзину» "
                "или «Изменить локацию» (для доставки), а чтобы полностью отменить оформление и "
                "очистить корзину — «Отмена» или /cancel.\n\n"
                "После отправки на проверку состав заказа изменить нельзя — ни вам, ни "
                "администратору. Если ошиблись, попросите оператора отменить заказ («Помощь» или "
                "/support) или дождитесь решения администратора: на проверке он может отклонить "
                "заказ, а до передачи в доставку (для самовывоза — до выдачи) — отменить его; "
                "причина придёт сообщением. После этого оформите новый заказ.\n\n"
                "Команда /start тоже сбрасывает незавершённый заказ и очищает корзину. Команда "
                "/menu тоже сбрасывает незавершённый заказ, но корзину сохраняет.",
            ),
            "en": _tr(
                "How do I cancel or change my order?",
                "Before sending the order for review, you can change it: in the review screen tap "
                "“Edit cart” or “Change location” (for delivery); to cancel the draft completely "
                "and "
                "clear the cart, tap “Cancel” or send /cancel.\n\n"
                "After the order is sent for review, its contents cannot be changed — neither by "
                "you "
                "nor by the administrator. If you made a mistake, ask an operator to cancel the "
                "order (“Help” or /support) or wait for the administrator's decision: during "
                "review "
                "they may reject the order, and before it is handed to delivery (for pickup — "
                "before it is handed over) they may cancel it; the reason will arrive in a "
                "message. "
                "Then place a new order.\n\n"
                "The /start command also cancels an unfinished order and clears the cart. The "
                "/menu "
                "command also cancels an unfinished order but keeps the cart.",
            ),
            "ar": _tr(
                "كيف ألغي الطلب أو أعدّله؟",
                "قبل إرسال الطلب للمراجعة يمكنك تعديله: في شاشة المراجعة اضغط «تعديل السلة» أو "
                "«تغيير الموقع» (للتوصيل)؛ ولإلغاء الطلب بالكامل وتفريغ السلة اضغط «إلغاء» أو أرسل "
                "/cancel.\n\n"
                "بعد إرسال الطلب للمراجعة لا يمكن تغيير محتوياته — لا من قبلك ولا من قبل المسؤول. "
                "إذا أخطأت فاطلب من الموظف إلغاء الطلب («المساعدة» أو /support) أو انتظر قرار "
                "المسؤول: أثناء المراجعة يمكنه رفض الطلب، وقبل تسليمه للتوصيل (أو قبل تسليمه في "
                "الاستلام من الفرع) يمكنه إلغاؤه، وسيصل السبب في رسالة. بعد ذلك قدّم طلبًا "
                "جديدًا.\n\n"
                "الأمر /start أيضًا يلغي الطلب غير المكتمل ويفرغ السلة. والأمر /menu أيضًا يلغي "
                "الطلب غير المكتمل لكنه يحتفظ بالسلة.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="contact_operator",
        category="Помощь",
        sort_order=140,
        translations={
            "uz": _tr(
                "Operator yoki yordam xizmati bilan qanday bog‘lanish mumkin?",
                "Kiritish maydoni ostidagi menyuda «Yordam» tugmasini bosing yoki /support "
                "yuboring. "
                "Bot raqamli murojaat yaratadi (masalan, T…) va «Murojaat … yaratildi. Operator "
                "shu "
                "chatda javob beradi.» deb xabar beradi.\n\n"
                "Suhbatni operator yuritayotganda bot buyurtmani boshlamaydi va avtomatik javob "
                "bermaydi; sizning xabarlaringiz va geolokatsiyangiz operatorga uzatiladi, matnsiz "
                "ilovalarni u «Matnsiz xabar» sifatida ko‘radi. Eski tugmalarga bot «Suhbatni "
                "operator yuritmoqda.» deb javob beradi.\n\n"
                "Operator shu chatning o‘zida bot nomidan javob beradi. Botning odatiy rejimiga "
                "administrator qaytaradi.",
            ),
            "ru": _tr(
                "Как связаться с оператором или поддержкой?",
                "Нажмите кнопку «Помощь» в меню под полем ввода или отправьте /support. Бот "
                "создаст "
                "обращение с номером (например, T…) и сообщит: «Обращение … создано. Оператор "
                "ответит здесь в чате.»\n\n"
                "Пока диалог ведёт оператор, бот не запускает заказ и не отвечает автоматически; "
                "ваши сообщения и геолокация передаются оператору, а вложения без текста он видит "
                "как «Сообщение без текста». На старые кнопки бот отвечает «Диалог ведёт "
                "оператор».\n\n"
                "Оператор отвечает в этом же чате от имени бота. Вернуть обычный режим работы "
                "бота может администратор.",
            ),
            "en": _tr(
                "How do I contact an operator or support?",
                "Tap “Help” in the menu below the input field or send /support. The bot creates a "
                "ticket with a number (for example, T…) and replies: “Ticket … created. An "
                "operator "
                "will reply here in this chat.”\n\n"
                "While an operator is handling the chat, the bot does not start orders or reply "
                "automatically; your messages and location are passed to the operator, and "
                "attachments without text are shown as “Message without text”. Old buttons reply "
                "“An operator is handling this chat.”\n\n"
                "The operator replies in this same chat on behalf of the bot. An administrator can "
                "return the chat to the bot's normal mode.",
            ),
            "ar": _tr(
                "كيف أتواصل مع موظف أو الدعم؟",
                "اضغط زر «المساعدة» في القائمة أسفل حقل الإدخال أو أرسل /support. سينشئ البوت "
                "تذكرة "
                "برقم (مثل T…) ويرد: «تم إنشاء التذكرة … سيرد الموظف هنا في المحادثة.»\n\n"
                "أثناء تولّي الموظف للمحادثة لا يبدأ البوت الطلبات ولا يرد تلقائيًا؛ تُمرَّر "
                "رسائلك "
                "وموقعك إلى الموظف، ويرى المرفقات التي بلا نص كـ«رسالة بدون نص». أما الأزرار "
                "القديمة "
                "فيرد عليها البوت «يتولى موظف هذه المحادثة.»\n\n"
                "يرد الموظف في المحادثة نفسها باسم البوت. ويمكن للمسؤول إعادة المحادثة إلى الوضع "
                "العادي للبوت.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="ai_assistant",
        category="AI и приватность",
        sort_order=150,
        translations={
            "uz": _tr(
                "AI yordamchi nimalarni biladi va matn bilan savol qanday yoziladi?",
                "Tugmalardan tashqari botga erkin matn yozish mumkin: masalan, «Sizda nimalar "
                "bor?», "
                "«Mol go‘shtli samsadan 2 paket xohlayman», «Bugun qancha litr sharbat bor?». "
                "Erkin "
                "matn oddiy holatda, mahsulotlar menyusida va savatda qabul qilinadi; sana "
                "tanlash, "
                "qabul qilish usuli, buyurtmani tekshirish va geolokatsiya qadamlarida esa qabul "
                "qilinmaydi — avval qadamni tugmalar bilan yakunlang.\n\n"
                "Erkin matn AI tomonidan faqat rozilikdan keyin qayta ishlanadi. Rozilik tilni "
                "birinchi marta tanlaganda (agar AI yoqilgan bo‘lsa) yoki birinchi erkin xabarda "
                "avtomatik qayd etiladi. AI savolni tushunadi va javobni tasdiqlangan bilimlar "
                "bazasidan tanlaydi; yakuniy javob bazadan keladi, model to‘qib chiqarmaydi. "
                "Agar AI "
                "mahsulot qo‘shishni taklif qilsa, u savatga faqat tugma bosilgandan keyin "
                "tushadi.\n\n"
                "Mavjudlik, sanalar, limitlar, buyurtma holatlari, to‘lov va yetkazib berish "
                "shartlarini har doim tizimning o‘zi yoki administrator belgilaydi, AI emas. "
                "Agar AI "
                "javobni bilmasa yoki vaqtincha ishlamasa, bot buni halol aytadi; buyurtma "
                "tugmalar "
                "orqali to‘liq ishlaydi.",
            ),
            "ru": _tr(
                "Что умеет AI-помощник и как задать вопрос текстом?",
                "Помимо кнопок боту можно писать свободным текстом: например, «Что у вас есть?», "
                "«Хочу 2 упаковки самсы с говядиной», «Сколько литров сока на сегодня?». Свободный "
                "текст принимается в обычном состоянии, в меню товаров и в корзине; на шагах "
                "выбора даты, способа получения, проверки заказа и геолокации он не принимается — "
                "сначала завершите шаг кнопками.\n\n"
                "Свободный текст обрабатывается AI только после согласия. Согласие фиксируется "
                "автоматически при первом выборе языка (если AI включён) или при первом свободном "
                "сообщении. AI понимает вопрос и подбирает ответ из проверенной базы знаний; "
                "итоговый ответ приходит из базы, а не придумывается моделью. Если AI предлагает "
                "добавить товар, в корзину он попадёт только после нажатия кнопки.\n\n"
                "Наличие, даты, лимиты, статусы заказов, оплату и условия доставки всегда "
                "определяет сама система или администратор, а не AI. Если AI не знает ответа или "
                "временно недоступен, бот честно сообщит об этом; заказ кнопками работает "
                "полностью.",
            ),
            "en": _tr(
                "What can the AI assistant do and how do I ask a question by text?",
                "Besides the buttons, you can write free text to the bot: for example, “What do "
                "you "
                "have?”, “I want 2 packs of beef samosa”, “How much juice is available today?”. "
                "Free text is accepted in the normal state, in the product menu and in the cart; "
                "at "
                "the date, fulfillment, order review and location steps it is not accepted — "
                "finish "
                "the step with the buttons first.\n\n"
                "Free text is processed by AI only after consent. Consent is recorded "
                "automatically "
                "when you first choose a language (if AI is enabled) or on your first free-text "
                "message. AI understands the question and selects an answer from the verified "
                "knowledge base; the final answer comes from the database, not generated by the "
                "model. If AI suggests adding a product, it is added to the cart only after you "
                "tap "
                "the button.\n\n"
                "Availability, dates, limits, order statuses, payment and delivery terms are "
                "always "
                "determined by the system itself or the administrator, not by AI. If AI does not "
                "know the answer or is temporarily unavailable, the bot will say so honestly; "
                "ordering with buttons works in full.",
            ),
            "ar": _tr(
                "ماذا يستطيع مساعد الذكاء الاصطناعي أن يفعل وكيف أطرح سؤالًا نصيًا؟",
                "إلى جانب الأزرار يمكنك كتابة نص حر للبوت: مثل «ماذا لديكم؟» أو «أريد عبوتين من "
                "السمبوسة باللحم البقري» أو «كم لترًا من العصير متاح اليوم؟». يُقبل النص الحر في "
                "الحالة العادية وفي قائمة المنتجات وفي السلة؛ أما في خطوات اختيار التاريخ وطريقة "
                "الاستلام ومراجعة الطلب والموقع الجغرافي فلا يُقبل — أكمل الخطوة أولًا "
                "بالأزرار.\n\n"
                "تتم معالجة النص الحر بواسطة الذكاء الاصطناعي فقط بعد الموافقة. تُسجَّل الموافقة "
                "تلقائيًا عند أول اختيار للغة (إذا كان الذكاء الاصطناعي مفعّلًا) أو عند أول رسالة "
                "نصية حرة. يفهم الذكاء الاصطناعي السؤال ويختار الإجابة من قاعدة المعرفة الموثقة؛ "
                "وتأتي الإجابة النهائية من القاعدة وليست من تأليف النموذج. وإذا اقترح الذكاء "
                "الاصطناعي إضافة منتج فلن يُضاف إلى السلة إلا بعد الضغط على الزر.\n\n"
                "التوفر والتواريخ والحدود وحالات الطلب والدفع وشروط التوصيل يحددها دائمًا النظام "
                "نفسه أو المسؤول، وليس الذكاء الاصطناعي. وإذا لم يعرف الذكاء الاصطناعي الإجابة أو "
                "كان غير متاح مؤقتًا فسيقول البوت ذلك بصراحة؛ ويعمل الطلب بالأزرار بشكل كامل.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="ai_privacy",
        category="AI и приватность",
        sort_order=160,
        translations={
            "uz": _tr(
                "AI roziligini qanday yoqish yoki bekor qilish mumkin va ma’lumotlarim bilan "
                "nima bo‘ladi?",
                "/privacy buyrug‘ini yuboring — bot «Maxfiylik va AI» bo‘limini «AI roziligini "
                "bekor "
                "qilish» yoki «AI ga ruxsat berish» tugmasi bilan ko‘rsatadi. Bekor qilingandan "
                "so‘ng "
                "erkin matn AI ga yuborilmaydi, lekin tugmalar, buyurtma, yordam va kalendar "
                "ishlashda davom etadi. AI ni xuddi shu yerda qayta yoqish mumkin.\n\n"
                "Yozishmalar cheklangan muddat saqlanadi (standart bo‘yicha 30 kungacha; aniq "
                "muddat "
                "/privacy da ko‘rsatilgan), buyurtma ma’lumotlari va geolokatsiya buyurtmani "
                "bajarish "
                "uchun ishlatiladi. Erkin matn faol AI xizmatlariga (ular /privacy da "
                "ko‘rsatilgan) "
                "faqat sizning roziligingiz bilan uzatiladi; manzil, geolokatsiya, telefon va "
                "buyurtma tarkibi AI ga yuborilmaydi. Ma’lumotlarni o‘chirish uchun administrator "
                "bilan bog‘laning.",
            ),
            "ru": _tr(
                "Как включить или отозвать согласие на AI и что происходит с моими данными?",
                "Отправьте /privacy — бот покажет раздел «Конфиденциальность и AI» с кнопкой "
                "«Отозвать согласие на AI» или «Разрешить AI». После отзыва свободный текст больше "
                "не отправляется в AI, но кнопки, заказ, поддержка и календарь продолжают "
                "работать. "
                "Включить AI обратно можно там же.\n\n"
                "Сообщения переписки хранятся ограниченное время (по умолчанию до 30 дней; точный "
                "срок указан в /privacy), данные заказа и геолокация используются для выполнения "
                "заказа. Свободный текст передаётся активным AI-сервисам (они перечислены в "
                "/privacy) только с вашего согласия; адреса, геолокация, телефоны и состав заказа "
                "в AI не отправляются. Для удаления данных обратитесь к администратору.",
            ),
            "en": _tr(
                "How do I allow or withdraw AI consent and what happens to my data?",
                "Send /privacy — the bot shows the “Privacy and AI” section with a “Withdraw AI "
                "consent” or “Allow AI” button. After withdrawal, free text is no longer sent to "
                "AI, "
                "but the buttons, ordering, support and calendar keep working. You can enable AI "
                "again in the same place.\n\n"
                "Chat messages are stored for a limited time (up to 30 days by default; the exact "
                "period is shown in /privacy), and order details and location data are used to "
                "fulfil your order. Free text is sent to the active AI services (listed in "
                "/privacy) "
                "only with your consent; addresses, location, phone numbers and order contents are "
                "not sent to AI. To request data deletion, contact the administrator.",
            ),
            "ar": _tr(
                "كيف أسمح بالذكاء الاصطناعي أو أسحب الموافقة وماذا يحدث لبياناتي؟",
                "أرسل /privacy — سيعرض البوت قسم «الخصوصية والذكاء الاصطناعي» مع زر «سحب الموافقة "
                "على الذكاء الاصطناعي» أو «السماح بالذكاء الاصطناعي». بعد سحب الموافقة لا يُرسل "
                "النص الحر إلى الذكاء الاصطناعي، لكن الأزرار والطلب والدعم والتقويم تستمر في "
                "العمل. "
                "ويمكنك إعادة تفعيل الذكاء الاصطناعي من المكان نفسه.\n\n"
                "تُحفظ رسائل المحادثة لمدة محدودة (حتى 30 يومًا افتراضيًا؛ والمدة الدقيقة معروضة "
                "في "
                "/privacy)، وتُستخدم بيانات الطلب والموقع لتنفيذ طلبك. ويُرسل النص الحر إلى خدمات "
                "الذكاء الاصطناعي النشطة (المذكورة في /privacy) بموافقتك فقط؛ ولا تُرسل العناوين "
                "أو "
                "الموقع الجغرافي أو أرقام الهاتف أو محتويات الطلب إلى الذكاء الاصطناعي. لطلب حذف "
                "البيانات تواصل مع المسؤول.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="personal_data",
        category="AI и приватность",
        sort_order=170,
        translations={
            "uz": _tr(
                "Botga manzil, telefon yoki boshqa shaxsiy ma’lumotlarni yuborish mumkinmi?",
                "Chatga shaxsiy ma’lumotlarni yubormang: manzillar, telefon raqamlar, e-mail, "
                "ismlar, to‘lov rekvizitlari va raqamlar. Shaxsiy ma’lumotlar bor xabar AI ga "
                "yuborilmaydi — bot «Xabaringizda shaxsiy ma’lumotlar (telefon, manzil, pochta "
                "yoki "
                "raqam) borligi uchun uni AI ga yubormadim. Tugmalardan foydalaning yoki shaxsiy "
                "ma’lumotlarsiz yozing.» deb javob beradi.\n\n"
                "Yetkazib berish uchun manzil matn bilan yozilmaydi, balki «Lokatsiya yuborish» "
                "tugmasi (yoki skrepka) orqali geolokatsiya yuboriladi. Nuqtani o‘zgartirish uchun "
                "xulosada «Lokatsiyani o‘zgartirish» tugmasi bor.",
            ),
            "ru": _tr(
                "Можно ли отправлять боту адрес, телефон или другие личные данные?",
                "Не отправляйте в чат личные данные: адреса, телефоны, e-mail, имена, платёжные "
                "реквизиты и номера. Сообщение с личными данными не уходит в AI — бот ответит: «В "
                "сообщении есть личные данные (телефон, адрес, почта или номер), поэтому я не "
                "отправляю его в AI. Пользуйтесь кнопками или напишите без личных данных.»\n\n"
                "Для доставки адрес не печатают текстом, а отправляют геолокацию кнопкой "
                "«Отправить "
                "локацию» (или через скрепку). Для смены точки в резюме есть кнопка «Изменить "
                "локацию».",
            ),
            "en": _tr(
                "Can I send my address, phone number or other personal data to the bot?",
                "Do not send personal data in the chat: addresses, phone numbers, email addresses, "
                "names, payment details or numbers. A message containing personal data is not sent "
                "to AI — the bot replies: “Your message appears to contain personal data (phone, "
                "address, email, or a number), so I did not send it to AI. Please use the "
                "buttons or "
                "write without personal data.”\n\n"
                "For delivery, an address is not typed as text: send your location with the “Send "
                "location” button (or via the paperclip). To change the pin, use the “Change "
                "location” button in the order review.",
            ),
            "ar": _tr(
                "هل يمكنني إرسال العنوان أو رقم الهاتف أو بيانات شخصية أخرى إلى البوت؟",
                "لا ترسل بيانات شخصية في المحادثة: العناوين أو أرقام الهاتف أو البريد الإلكتروني "
                "أو الأسماء أو بيانات الدفع أو الأرقام. الرسالة التي تحتوي على بيانات شخصية لا "
                "تُرسل إلى الذكاء الاصطناعي — سيرد البوت: «يبدو أن رسالتك تحتوي على بيانات شخصية "
                "(هاتف أو عنوان أو بريد إلكتروني أو رقم)، لذلك لم أرسلها إلى الذكاء الاصطناعي. "
                "يرجى "
                "استخدام الأزرار أو الكتابة دون بيانات شخصية.»\n\n"
                "للتوصيل لا يُكتب العنوان نصًا، بل يُرسل الموقع الجغرافي عبر زر «إرسال الموقع» (أو "
                "عبر مشبك الورق). ولتغيير النقطة استخدم زر «تغيير الموقع» في مراجعة الطلب.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="bot_not_responding",
        category="Помощь",
        sort_order=180,
        translations={
            "uz": _tr(
                "Nega bot «Tugma eskirgan» deb yozadi yoki uzoq vaqt javob bermaydi?",
                "«Tugma eskirgan. Menyuni qaytadan oching.» degani eski xabardagi tugma buyurtma "
                "yoki qadamning hozirgi holatiga mos kelmasligini bildiradi. /menu yuboring yoki "
                "kiritish maydoni ostidagi menyuda «Buyurtma berish» tugmasini bosing va yangi "
                "tugmalar bilan davom eting.\n\n"
                "Bot faqat shaxsiy chatda ishlaydi. Agar u uzoq vaqt javob bermasa, taxminan bir "
                "daqiqa kuting — tanaffusdan so‘ng xizmat «uyg‘onishi» mumkin — va /start ni qayta "
                "yuboring. Shundan keyin ham javob bo‘lmasa, keyinroq urinib ko‘ring.",
            ),
            "ru": _tr(
                "Почему бот пишет «Кнопка устарела» или долго не отвечает?",
                "«Кнопка устарела. Откройте меню заново.» значит, что кнопка из старого сообщения "
                "уже не подходит к текущему состоянию заказа или шага. Отправьте /menu или нажмите "
                "«Заказать» в меню под полем ввода и продолжите с новыми кнопками.\n\n"
                "Бот работает только в личном чате. Если он долго не отвечает, подождите около "
                "минуты — после паузы сервис может «просыпаться» — и отправьте /start ещё раз. "
                "Если ответа всё равно нет, попробуйте позже.",
            ),
            "en": _tr(
                "Why does the bot say “This button has expired” or take a long time to reply?",
                "“This button has expired. Please open the menu again.” means that a button from "
                "an "
                "old message no longer matches the current state of the order or step. Send /menu "
                "or tap “Order” in the menu below the input field and continue with the new "
                "buttons.\n\n"
                "The bot works in private chats only. If it does not reply for a while, wait about "
                "a minute — after a pause the service may be “waking up” — and send /start "
                "again. If "
                "there is still no reply, try again later.",
            ),
            "ar": _tr(
                "لماذا يقول البوت «انتهت صلاحية هذا الزر» أو يتأخر في الرد؟",
                "عبارة «انتهت صلاحية هذا الزر. يرجى فتح القائمة مرة أخرى.» تعني أن الزر الموجود في "
                "رسالة قديمة لم يعد يطابق الحالة الحالية للطلب أو للخطوة. أرسل /menu أو اضغط «اطلب "
                "الآن» في القائمة أسفل حقل الإدخال وتابع بالأزرار الجديدة.\n\n"
                "يعمل البوت في المحادثات الخاصة فقط. وإذا لم يرد لفترة، فانتظر نحو دقيقة — فقد "
                "تستيقظ الخدمة بعد التوقف — ثم أرسل /start مرة أخرى. وإذا لم يصل رد بعد ذلك، فحاول "
                "لاحقًا.",
            ),
        },
    ),
    KnowledgeEntrySeed(
        key="orders_paused",
        category="Заказ",
        sort_order=190,
        translations={
            "uz": _tr(
                "Nega bot «Buyurtmalarni qabul qilish vaqtincha to‘xtatilgan» deb yozadi?",
                "Biz yangi buyurtmalarni qabul qilishni vaqtincha to‘xtatdi. Keyinroq buyurtma "
                "berishga urinib ko‘ring yoki «Yordam» yoxud /support orqali operator bilan "
                "bog‘laning. Allaqachon yuborilgan buyurtmalar bekor qilinmaydi.",
            ),
            "ru": _tr(
                "Почему бот пишет «Приём заказов временно приостановлен»?",
                "Бизнес временно поставил приём новых заказов на паузу. Попробуйте оформить заказ "
                "позже или свяжитесь с оператором через «Помощь» или /support. Уже отправленные "
                "заказы при этом не отменяются.",
            ),
            "en": _tr(
                "Why does the bot say “Ordering is temporarily paused”?",
                "The business has temporarily paused new orders. Try placing your order later or "
                "contact an operator via “Help” or /support. Orders that have already been sent "
                "are "
                "not cancelled.",
            ),
            "ar": _tr(
                "لماذا يقول البوت «استقبال الطلبات متوقف مؤقتًا»؟",
                "أوقف النشاط مؤقتًا استقبال الطلبات الجديدة. حاول تقديم الطلب لاحقًا أو تواصل مع "
                "موظف عبر «المساعدة» أو /support. الطلبات المرسلة بالفعل لا تُلغى.",
            ),
        },
    ),
)
