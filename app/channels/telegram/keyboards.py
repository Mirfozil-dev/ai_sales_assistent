"""Клавиатуры Telegram: reply-меню, inline-кнопки сценариев и геолокация.

Главное меню — только постоянная reply-клавиатура ``main_reply_keyboard``;
inline-кнопок главного меню в сообщениях нет. Inline-клавиатуры используются
для выбора языка и действий внутри сценария (каталог, корзина, календарь,
согласие/политика, поддержка, админка). Старые callback-данные ``menu:*`` и
``nav:menu`` из ранее отправленных сообщений продолжают обрабатываться
обработчиком, но новые клавиатуры их не содержат. Временная reply-клавиатура
геолокации используется только на шаге адреса (``entering_location``),
контакта — только на шаге телефона (``entering_phone``).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.domain.calendar.availability import DateState
from app.domain.calendar.month import (
    mirror_weeks,
    month_calendar,
    month_title,
    shift_month,
    weekday_headers,
)
from app.i18n.translator import Translator

LANGUAGE_BUTTON_ORDER: tuple[str, ...] = ("uz", "ru", "en", "ar")
LANGUAGE_FLAGS: dict[str, str] = {
    "uz": "🇺🇿",
    "ru": "🇷🇺",
    "en": "🇬🇧",
    "ar": "🇪🇬",
}


def language_inline_keyboard(translator: Translator, locale: str) -> dict[str, Any]:
    """Четыре кнопки выбора языка; названия всегда на самом языке."""
    buttons = [
        {
            "text": f"{LANGUAGE_FLAGS[code]} {translator.t(locale, f'language.{code}')}",
            "callback_data": f"lang:{code}",
        }
        for code in LANGUAGE_BUTTON_ORDER
    ]
    return {"inline_keyboard": [buttons[0:2], buttons[2:4]]}


def main_reply_keyboard(translator: Translator, locale: str) -> dict[str, Any]:
    """Постоянная reply-клавиатура главного меню у поля ввода текста.

    Единственный тип кнопок главного меню. Кнопки отправляют обычный
    текст-метку; обработчик распознаёт метки текущей локали и выполняет
    действие раздела до вызова AI. «Заказать» — единственная кнопка старта
    заказа (раньше она дублировала «Меню»). Старые inline-callback ``menu:*``
    и прежняя reply-метка «Меню» поддерживаются для совместимости.
    """
    rows = (
        ("menu.order",),
        ("menu.orders", "menu.language"),
        ("menu.support", "menu.about"),
    )
    return {
        "keyboard": [
            [{"text": translator.t(locale, key)} for key in row]
            for row in rows
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }


def ai_consent_inline_keyboard(translator: Translator, locale: str) -> dict[str, Any]:
    """Согласие на AI: «Продолжить с AI» / «Только кнопки»."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "ai.consent.accept"),
                    "callback_data": "ai:consent:accept",
                }
            ],
            [
                {
                    "text": translator.t(locale, "ai.consent.buttons_only"),
                    "callback_data": "ai:consent:decline",
                }
            ],
        ]
    }


def privacy_inline_keyboard(
    translator: Translator, locale: str, *, has_consent: bool
) -> dict[str, Any]:
    """Кнопка включения/отзыва согласия AI (главное меню — reply-клавиатура)."""
    action = (
        {
            "text": translator.t(locale, "privacy.ai_revoke"),
            "callback_data": "privacy:ai:revoke",
        }
        if has_consent
        else {
            "text": translator.t(locale, "privacy.ai_enable"),
            "callback_data": "privacy:ai:accept",
        }
    )
    return {"inline_keyboard": [[action]]}


def ai_add_options_inline_keyboard(
    translator: Translator,
    locale: str,
    *,
    sku: str,
    options: list[tuple[int, str]],
) -> dict[str, Any]:
    """Варианты количества, распознанные AI: ``ai:add:{sku}:{units}`` → корзина."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": label,
                "callback_data": f"ai:add:{sku}:{units}",
            }
        ]
        for units, label in options
    ]
    return {"inline_keyboard": rows}


def location_request_keyboard(button_text: str) -> dict[str, Any]:
    """Временная reply-клавиатура с одной кнопкой «Отправить локацию».

    ``request_location=True``, ``one_time_keyboard=True``, ``resize_keyboard=True``.
    После получения координат клавиатура убирается через ``remove_keyboard()``.
    """
    return {
        "keyboard": [[{"text": button_text, "request_location": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }


def contact_request_keyboard(button_text: str) -> dict[str, Any]:
    """Временная reply-клавиатура с одной кнопкой «Отправить контакт».

    ``request_contact=True``, ``one_time_keyboard=True``, ``resize_keyboard=True``.
    Используется только на шаге телефона (``entering_phone``); номер можно
    также написать обычным текстом.
    """
    return {
        "keyboard": [[{"text": button_text, "request_contact": True}]],
        "one_time_keyboard": True,
        "resize_keyboard": True,
    }


def remove_keyboard() -> dict[str, Any]:
    """Убрать reply-клавиатуру у клиента."""
    return {"remove_keyboard": True}


# ---------- Каталог, корзина и оформление заказа ----------

CATALOG_NOOP = "cat:noop"
CALENDAR_NOOP = "cal:noop"


def catalog_inline_keyboard(
    translator: Translator,
    locale: str,
    products: list[tuple[str, str]],
) -> dict[str, Any]:
    """Список товаров: ``(sku, подпись)`` → карточка товара и корзина."""
    rows: list[list[dict[str, str]]] = []
    for sku, label in products:
        rows.append([{"text": label, "callback_data": f"cat:open:{sku}"}])
    rows.append(
        [
            {
                "text": translator.t(locale, "cart.title"),
                "callback_data": "cart:view",
            }
        ]
    )
    return {"inline_keyboard": rows}


def product_inline_keyboard(
    translator: Translator,
    locale: str,
    *,
    sku: str,
    units: int,
) -> dict[str, Any]:
    """Карточка товара: ``− qty +``, «Добавить в корзину», назад/корзина."""
    return {
        "inline_keyboard": [
            [
                {"text": "−", "callback_data": f"cat:dec:{sku}"},
                {"text": str(units), "callback_data": CATALOG_NOOP},
                {"text": "+", "callback_data": f"cat:inc:{sku}"},
            ],
            [
                {
                    "text": translator.t(locale, "catalog.add_to_cart"),
                    "callback_data": f"cat:add:{sku}",
                }
            ],
            [
                {
                    "text": translator.t(locale, "common.back"),
                    "callback_data": "catalog:open",
                },
                {
                    "text": translator.t(locale, "cart.title"),
                    "callback_data": "cart:view",
                },
            ],
        ]
    }


def cart_inline_keyboard(
    translator: Translator,
    locale: str,
    items: list[tuple[str, str, int]],
) -> dict[str, Any]:
    """Корзина: изменение количества по позициям, выбор даты и каталог."""
    rows: list[list[dict[str, str]]] = []
    if items:
        rows.append(
            [
                {
                    "text": translator.t(locale, "cart.checkout"),
                    "callback_data": "cart:checkout",
                }
            ]
        )
        for sku, name, _units in items:
            rows.append(
                [
                    {
                        "text": f"− {name}",
                        "callback_data": f"cart:dec:{sku}",
                    },
                    {
                        "text": f"+ {name}",
                        "callback_data": f"cart:inc:{sku}",
                    },
                ]
            )
    rows.append(
        [
            {
                "text": translator.t(locale, "catalog.title"),
                "callback_data": "catalog:open",
            }
        ]
    )
    return {"inline_keyboard": rows}


def fulfillment_inline_keyboard(
    translator: Translator,
    locale: str,
    *,
    nasr_fee: str,
) -> dict[str, Any]:
    """Три варианта получения, назад к календарю и отмена."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "fulfillment.nasr_city", fee=nasr_fee),
                    "callback_data": "ff:nasr",
                }
            ],
            [
                {
                    "text": translator.t(locale, "fulfillment.outside_nasr_city"),
                    "callback_data": "ff:outside",
                }
            ],
            [
                {
                    "text": translator.t(locale, "fulfillment.pickup"),
                    "callback_data": "ff:pickup",
                }
            ],
            [
                {
                    "text": translator.t(locale, "common.back"),
                    "callback_data": "ff:back",
                },
                {
                    "text": translator.t(locale, "common.cancel"),
                    "callback_data": "flow:cancel",
                },
            ],
        ]
    }


def location_actions_inline_keyboard(
    translator: Translator, locale: str
) -> dict[str, Any]:
    """Inline-кнопки в отдельном сообщении на шаге геолокации (reply-клавиатура отдельно)."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "common.back"),
                    "callback_data": "ff:back",
                },
                {
                    "text": translator.t(locale, "common.cancel"),
                    "callback_data": "flow:cancel",
                },
            ]
        ]
    }


def review_inline_keyboard(
    translator: Translator,
    locale: str,
    *,
    is_delivery: bool,
) -> dict[str, Any]:
    """Резюме: отправить на проверку, изменить корзину/локацию, отмена."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": translator.t(locale, "review.submit"),
                "callback_data": "review:submit",
            }
        ]
    ]
    edit_row = [
        {
            "text": translator.t(locale, "review.edit"),
            "callback_data": "review:edit",
        }
    ]
    if is_delivery:
        edit_row.append(
            {
                "text": translator.t(locale, "location.change"),
                "callback_data": "review:location",
            }
        )
    rows.append(edit_row)
    rows.append(
        [
            {
                "text": translator.t(locale, "common.cancel"),
                "callback_data": "flow:cancel",
            }
        ]
    )
    return {"inline_keyboard": rows}


def calendar_inline_keyboard(
    translator: Translator,
    locale: str,
    *,
    year: int,
    month: int,
    states: dict[date, DateState],
    today: date,
    horizon_days: int,
) -> dict[str, Any]:
    """Inline-календарь на месяц.

    Доступные дни: ``cal:pick:{date}``; занятые: ``cal:full:{date}`` (символ •);
    недоступные: ``cal:unavail:{date}`` (обычное число без значка). Для ``ar``
    колонки дней недели и сетка зеркалируются, ряд навигации разворачивается.
    """
    rtl = locale == "ar"
    weeks = month_calendar(year, month)
    if rtl:
        weeks = mirror_weeks(weeks)
    headers = weekday_headers(locale, mirror=rtl)
    rows: list[list[dict[str, Any]]] = [
        [{"text": label, "callback_data": CALENDAR_NOOP} for label in headers]
    ]
    for week in weeks:
        row: list[dict[str, Any]] = []
        for day in week:
            if day is None:
                row.append({"text": "—", "callback_data": CALENDAR_NOOP})
                continue
            state = states.get(day, DateState.UNAVAILABLE)
            iso = day.isoformat()
            number = str(day.day)
            if state is DateState.AVAILABLE:
                row.append({"text": number, "callback_data": f"cal:pick:{iso}"})
            elif state is DateState.FULL:
                row.append({"text": f"{number}•", "callback_data": f"cal:full:{iso}"})
            else:
                row.append({"text": number, "callback_data": f"cal:unavail:{iso}"})
        rows.append(row)

    first_of_month = date(year, month, 1)
    min_month = date(today.year, today.month, 1)
    max_day = today + timedelta(days=horizon_days)
    max_month = date(max_day.year, max_day.month, 1)
    prev_callback = CALENDAR_NOOP
    next_callback = CALENDAR_NOOP
    if first_of_month > min_month:
        prev_year, prev_month = shift_month(year, month, -1)
        prev_callback = f"cal:nav:{prev_year:04d}-{prev_month:02d}"
    if first_of_month < max_month:
        next_year, next_month = shift_month(year, month, 1)
        next_callback = f"cal:nav:{next_year:04d}-{next_month:02d}"
    nav_row = [
        {"text": "‹", "callback_data": prev_callback},
        {
            "text": month_title(year, month, locale),
            "callback_data": CALENDAR_NOOP,
        },
        {"text": "›", "callback_data": next_callback},
    ]
    if rtl:
        nav_row.reverse()
    rows.append(nav_row)

    quick_row: list[dict[str, Any]] = []
    tomorrow = today + timedelta(days=1)
    if states.get(today) is DateState.AVAILABLE:
        quick_row.append(
            {
                "text": translator.t(locale, "calendar.today"),
                "callback_data": f"cal:pick:{today.isoformat()}",
            }
        )
    if states.get(tomorrow) is DateState.AVAILABLE:
        quick_row.append(
            {
                "text": translator.t(locale, "calendar.tomorrow"),
                "callback_data": f"cal:pick:{tomorrow.isoformat()}",
            }
        )
    if quick_row:
        if rtl:
            quick_row.reverse()
        rows.append(quick_row)
    rows.append(
        [
            {
                "text": translator.t(locale, "common.close"),
                "callback_data": "cal:close",
            }
        ]
    )
    return {"inline_keyboard": rows}


# ---------- Административное меню ----------

ADMIN_MENU_BACK = "adm:menu"
ADMIN_ADMINS_LIST = "adm:admins:list"


def admin_menu_keyboard(
    translator: Translator,
    locale: str,
    sections: list[tuple[str, str]],
) -> dict[str, Any]:
    """Меню администратора: только разделы, разрешённые роли (отображение)."""
    buttons = [
        {"text": translator.t(locale, label_key), "callback_data": callback}
        for callback, label_key in sections
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.close"),
                "callback_data": "adm:close",
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_options_keyboard(
    translator: Translator,
    locale: str,
    *,
    options: list[tuple[str, str]],
    cancel_callback: str | None = None,
    columns: int = 1,
) -> dict[str, Any]:
    """Варианты выбора (роль/язык) с необязательной кнопкой отмены."""
    buttons = [
        {"text": label, "callback_data": callback} for label, callback in options
    ]
    rows = [
        buttons[index : index + columns] for index in range(0, len(buttons), columns)
    ]
    if cancel_callback is not None:
        rows.append(
            [
                {
                    "text": translator.t(locale, "common.cancel"),
                    "callback_data": cancel_callback,
                }
            ]
        )
    return {"inline_keyboard": rows}


def admin_admins_list_keyboard(
    translator: Translator,
    locale: str,
    admins: list[tuple[dict[str, str], str]],
) -> dict[str, Any]:
    """Список администраторов: кнопка на каждого + «Добавить» и меню."""
    rows: list[list[dict[str, str]]] = []
    for button, callback in admins:
        rows.append([{**button, "callback_data": callback}])
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.admins.add"),
                "callback_data": "adm:admins:add",
            }
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": ADMIN_MENU_BACK,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_admin_detail_keyboard(
    translator: Translator,
    locale: str,
    *,
    admin_id: str,
    is_active: bool,
) -> dict[str, Any]:
    """Карточка администратора: роль, имя, язык, активация, назад."""
    toggle_key = "admin.admins.deactivate" if is_active else "admin.admins.activate"
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "admin.admins.change_role"),
                    "callback_data": f"adm:admins:role:{admin_id}",
                },
                {
                    "text": translator.t(locale, "admin.admins.change_language"),
                    "callback_data": f"adm:admins:lang:{admin_id}",
                },
            ],
            [
                {
                    "text": translator.t(locale, "admin.admins.change_name"),
                    "callback_data": f"adm:admins:name:{admin_id}",
                }
            ],
            [
                {
                    "text": translator.t(locale, toggle_key),
                    "callback_data": f"adm:admins:toggle:{admin_id}",
                }
            ],
            [
                {
                    "text": translator.t(locale, "common.back"),
                    "callback_data": ADMIN_ADMINS_LIST,
                },
                {
                    "text": translator.t(locale, "admin.menu.title"),
                    "callback_data": ADMIN_MENU_BACK,
                },
            ],
        ]
    }


# ---------- Административные каталог и доставка ----------

ADMIN_CATALOG_CALLBACK = "adm:catalog"
ADMIN_CATALOG_PREFIX = "adm:cat:"
ADMIN_DELIVERY_CALLBACK = "adm:delivery"
ADMIN_DELIVERY_PREFIX = "adm:dlv:"
PRODUCT_EDIT_CODES: tuple[tuple[str, str], ...] = (
    ("p", "admin.catalog.edit_price"),
    ("k", "admin.catalog.edit_pack_size"),
    ("m", "admin.catalog.edit_min_qty"),
    ("s", "admin.catalog.edit_qty_step"),
    ("l", "admin.catalog.edit_lead_time"),
)
TRANSLATION_FIELD_CODES: tuple[tuple[str, str], ...] = (
    ("n", "name"),
    ("s", "short_name"),
    ("d", "description"),
    ("u", "unit_label"),
)


def admin_catalog_list_keyboard(
    translator: Translator,
    locale: str,
    products: list[tuple[str, str]],
    *,
    menu_callback: str = "adm:menu",
) -> dict[str, Any]:
    """Список товаров: кнопка на каждый товар и возврат в меню."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": label,
                "callback_data": f"{ADMIN_CATALOG_PREFIX}v:{product_id}",
            }
        ]
        for label, product_id in products
    ]
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_product_keyboard(
    translator: Translator, locale: str, *, product_id: str
) -> dict[str, Any]:
    """Карточка товара: редактирование полей, флаги, переводы, назад."""
    rows: list[list[dict[str, str]]] = []
    edit_buttons = [
        {
            "text": translator.t(locale, label_key),
            "callback_data": f"{ADMIN_CATALOG_PREFIX}e:{product_id}:{code}",
        }
        for code, label_key in PRODUCT_EDIT_CODES
    ]
    rows.append(edit_buttons[0:2])
    rows.append(edit_buttons[2:4])
    rows.append(
        [
            edit_buttons[4],
            {
                "text": translator.t(locale, "admin.catalog.toggle_stock"),
                "callback_data": f"{ADMIN_CATALOG_PREFIX}t:{product_id}:s",
            },
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.catalog.toggle_active"),
                "callback_data": f"{ADMIN_CATALOG_PREFIX}t:{product_id}:a",
            },
            {
                "text": translator.t(locale, "admin.catalog.translations_button"),
                "callback_data": f"{ADMIN_CATALOG_PREFIX}tr:{product_id}",
            },
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.catalog.back_to_list"),
                "callback_data": ADMIN_CATALOG_CALLBACK,
            },
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": "adm:menu",
            },
        ]
    )
    return {"inline_keyboard": rows}


def admin_product_translations_keyboard(
    translator: Translator,
    locale: str,
    *,
    product_id: str,
    available: list[str],
    missing: list[str],
) -> dict[str, Any]:
    """Выбор языка перевода товара (отмечает отсутствующие переводы)."""
    buttons: list[dict[str, str]] = []
    for code in LANGUAGE_BUTTON_ORDER:
        mark = "✓" if code in available else "—"
        buttons.append(
            {
                "text": f"{LANGUAGE_FLAGS[code]} {translator.t(locale, f'language.{code}')} {mark}",
                "callback_data": f"{ADMIN_CATALOG_PREFIX}tr:{product_id}:{code}",
            }
        )
    rows = [buttons[0:2], buttons[2:4]]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": f"{ADMIN_CATALOG_PREFIX}v:{product_id}",
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_translation_fields_keyboard(
    translator: Translator,
    locale: str,
    *,
    product_id: str,
    locale_code: str,
) -> dict[str, Any]:
    """Выбор поля перевода для редактирования."""
    labels = {
        "name": "admin.catalog.field.name",
        "short_name": "admin.catalog.field.short_name",
        "description": "admin.catalog.field.description",
        "unit_label": "admin.catalog.field.unit_label",
    }
    buttons = [
        {
            "text": translator.t(locale, labels[field]),
            "callback_data": f"{ADMIN_CATALOG_PREFIX}f:{product_id}:{locale_code}:{code}",
        }
        for code, field in TRANSLATION_FIELD_CODES
    ]
    rows = [buttons[index : index + 2] for index in range(0, len(buttons), 2)]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": f"{ADMIN_CATALOG_PREFIX}tr:{product_id}",
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_delivery_keyboard(
    translator: Translator, locale: str, *, menu_callback: str = "adm:menu"
) -> dict[str, Any]:
    """Раздел доставки: ориентир Nasr City, адрес и часы самовывоза."""
    rows = [
        [
            {
                "text": translator.t(locale, "admin.delivery.change_estimate"),
                "callback_data": f"{ADMIN_DELIVERY_PREFIX}est",
            }
        ],
        [
            {
                "text": translator.t(locale, "admin.delivery.change_pickup_address"),
                "callback_data": f"{ADMIN_DELIVERY_PREFIX}addr",
            },
            {
                "text": translator.t(locale, "admin.delivery.change_pickup_hours"),
                "callback_data": f"{ADMIN_DELIVERY_PREFIX}hours",
            },
        ],
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ],
    ]
    return {"inline_keyboard": rows}


# ---------- Административное состояние системы ----------

ADMIN_HEALTH_CALLBACK = "adm:health"


def admin_health_keyboard(
    translator: Translator, locale: str, *, menu_callback: str = "adm:menu"
) -> dict[str, Any]:
    """Состояние системы: обновить снимок и вернуться в меню администратора."""
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, "admin.health.refresh"),
                    "callback_data": ADMIN_HEALTH_CALLBACK,
                }
            ],
            [
                {
                    "text": translator.t(locale, "admin.menu.title"),
                    "callback_data": menu_callback,
                }
            ],
        ]
    }


# ---------- Административная база знаний ----------

ADMIN_KNOWLEDGE_CALLBACK = "adm:knowledge"
ADMIN_KNOWLEDGE_PREFIX = "adm:kn:"


def admin_knowledge_list_keyboard(
    translator: Translator,
    locale: str,
    entries: list[tuple[str, str]],
    *,
    menu_callback: str = "adm:menu",
) -> dict[str, Any]:
    """Список записей базы знаний: запись → карточка, добавить, меню."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": label,
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}v:{entry_id}",
            }
        ]
        for label, entry_id in entries
    ]
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.knowledge.add_button"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}new",
            }
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_knowledge_entry_keyboard(
    translator: Translator,
    locale: str,
    *,
    entry_id: str,
    menu_callback: str = "adm:menu",
) -> dict[str, Any]:
    """Карточка записи: поля, активность, переводы, удаление, назад."""
    rows = [
        [
            {
                "text": translator.t(locale, "admin.knowledge.edit_key"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}e:{entry_id}:k",
            },
            {
                "text": translator.t(locale, "admin.knowledge.edit_category"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}e:{entry_id}:c",
            },
        ],
        [
            {
                "text": translator.t(locale, "admin.knowledge.edit_sort"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}e:{entry_id}:s",
            },
            {
                "text": translator.t(locale, "admin.knowledge.toggle_active"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}t:{entry_id}",
            },
        ],
        [
            {
                "text": translator.t(locale, "admin.knowledge.translations_button"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}",
            },
            {
                "text": translator.t(locale, "admin.knowledge.delete_button"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}del:{entry_id}",
            },
        ],
        [
            {
                "text": translator.t(locale, "admin.knowledge.back_to_list"),
                "callback_data": ADMIN_KNOWLEDGE_CALLBACK,
            },
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            },
        ],
    ]
    return {"inline_keyboard": rows}


def admin_knowledge_translations_keyboard(
    translator: Translator,
    locale: str,
    *,
    entry_id: str,
    available: list[str],
) -> dict[str, Any]:
    """Выбор языка перевода записи (отмечает незаполненные языки)."""
    buttons: list[dict[str, str]] = []
    for code in LANGUAGE_BUTTON_ORDER:
        mark = "✓" if code in available else "—"
        buttons.append(
            {
                "text": f"{LANGUAGE_FLAGS[code]} {translator.t(locale, f'language.{code}')} {mark}",
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}:{code}",
            }
        )
    rows = [buttons[0:2], buttons[2:4]]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}v:{entry_id}",
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_knowledge_locale_keyboard(
    translator: Translator,
    locale: str,
    *,
    entry_id: str,
    locale_code: str,
    exists: bool,
) -> dict[str, Any]:
    """Карточка перевода: редактирование полей или заполнение с нуля."""
    base = f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}:{locale_code}"
    if exists:
        rows: list[list[dict[str, str]]] = [
            [
                {
                    "text": translator.t(locale, "admin.knowledge.edit_question"),
                    "callback_data": f"{base}:q",
                },
                {
                    "text": translator.t(locale, "admin.knowledge.edit_answer"),
                    "callback_data": f"{base}:a",
                },
            ]
        ]
    else:
        rows = [
            [
                {
                    "text": translator.t(
                        locale, "admin.knowledge.fill_translation"
                    ),
                    "callback_data": f"{base}:fill",
                }
            ]
        ]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": f"{ADMIN_KNOWLEDGE_PREFIX}tr:{entry_id}",
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_knowledge_delete_keyboard(
    translator: Translator,
    locale: str,
    *,
    entry_id: str,
) -> dict[str, Any]:
    """Подтверждение удаления записи базы знаний и всех её переводов."""
    return admin_options_keyboard(
        translator,
        locale,
        options=[
            (
                translator.t(locale, "admin.knowledge.delete_confirm_button"),
                f"{ADMIN_KNOWLEDGE_PREFIX}delok:{entry_id}",
            )
        ],
        cancel_callback=f"{ADMIN_KNOWLEDGE_PREFIX}v:{entry_id}",
    )


# ---------- Административные календарь и сок на сегодня ----------

ADMIN_CALENDAR_CALLBACK = "adm:calendar"
ADMIN_CALENDAR_PREFIX = "adm:cal:"
ADMIN_CALENDAR_NOOP = "adm:cal:noop"
ADMIN_JUICE_CALLBACK = "adm:juice_today"
ADMIN_JUICE_PREFIX = "adm:juice:"
CALENDAR_PRODUCT_CODES: tuple[tuple[str, str], ...] = (
    ("b", "samosa_beef"),
    ("c", "samosa_chicken"),
    ("j", "tomato_juice_1l"),
)
CALENDAR_PRODUCT_BY_CODE: dict[str, str] = dict(CALENDAR_PRODUCT_CODES)
CALENDAR_CODE_BY_PRODUCT: dict[str, str] = {
    sku: code for code, sku in CALENDAR_PRODUCT_CODES
}
CALENDAR_DAY_SYMBOLS: dict[str, str] = {
    "open": "✓",
    "over": "!",
    "closed": "",
    "none": "·",
}


def admin_calendar_month_keyboard(
    translator: Translator,
    locale: str,
    *,
    year: int,
    month: int,
    marks: dict[date, str],
    menu_callback: str = "adm:menu",
) -> dict[str, Any]:
    """Сетка месяца администратора: день → карточка даты, навигация, массово."""
    rtl = locale == "ar"
    weeks = month_calendar(year, month)
    if rtl:
        weeks = mirror_weeks(weeks)
    headers = weekday_headers(locale, mirror=rtl)
    rows: list[list[dict[str, str]]] = [
        [{"text": label, "callback_data": ADMIN_CALENDAR_NOOP} for label in headers]
    ]
    for week in weeks:
        row: list[dict[str, str]] = []
        for day in week:
            if day is None:
                row.append({"text": "—", "callback_data": ADMIN_CALENDAR_NOOP})
                continue
            symbol = CALENDAR_DAY_SYMBOLS.get(marks.get(day, "none"), "·")
            iso = day.isoformat()
            row.append(
                {
                    "text": f"{day.day}{symbol}",
                    "callback_data": f"{ADMIN_CALENDAR_PREFIX}d:{iso}",
                }
            )
        rows.append(row)
    prev_year, prev_month = shift_month(year, month, -1)
    next_year, next_month = shift_month(year, month, 1)
    nav = [
        {
            "text": "‹",
            "callback_data": f"{ADMIN_CALENDAR_PREFIX}m:{prev_year:04d}-{prev_month:02d}",
        },
        {
            "text": month_title(year, month, locale),
            "callback_data": ADMIN_CALENDAR_NOOP,
        },
        {
            "text": "›",
            "callback_data": f"{ADMIN_CALENDAR_PREFIX}m:{next_year:04d}-{next_month:02d}",
        },
    ]
    rows.append(list(reversed(nav)) if rtl else nav)
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.calendar.bulk_button"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}b:{year:04d}-{month:02d}",
            }
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_calendar_date_keyboard(
    translator: Translator,
    locale: str,
    *,
    day: date,
    is_open: bool,
    product_skus: list[str],
) -> dict[str, Any]:
    """Карточка даты: открыть/закрыть, лимиты, дедлайн, заметка."""
    iso = day.isoformat()
    month_key = f"{day.year:04d}-{day.month:02d}"
    toggle_key = "admin.calendar.close" if is_open else "admin.calendar.open"
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": translator.t(locale, toggle_key),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}t:{iso}",
            }
        ],
        [
            {
                "text": translator.t(locale, "admin.calendar.edit_max_orders"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}e:{iso}:m",
            }
        ],
    ]
    product_buttons: list[dict[str, str]] = []
    for sku in product_skus:
        code = CALENDAR_CODE_BY_PRODUCT.get(sku)
        if code is None:
            continue
        product_label = translator.t(locale, f"admin.calendar.product.{sku}")
        product_buttons.append(
            {
                "text": translator.t(
                    locale, "admin.calendar.edit_product_limit", product=product_label
                ),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}e:{iso}:p:{code}",
            }
        )
    rows.extend([button] for button in product_buttons)
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.calendar.edit_deadline"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}e:{iso}:d",
            },
            {
                "text": translator.t(locale, "admin.calendar.edit_note"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}e:{iso}:n",
            },
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.calendar.bulk_button"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}b:{month_key}",
            }
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "common.back"),
                "callback_data": f"{ADMIN_CALENDAR_PREFIX}m:{month_key}",
            },
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": "adm:menu",
            },
        ]
    )
    return {"inline_keyboard": rows}


def admin_juice_keyboard(
    translator: Translator,
    locale: str,
    *,
    has_row: bool,
    is_available: bool,
    menu_callback: str = "adm:menu",
) -> dict[str, Any]:
    """Сок на сегодня: открыть/закрыть наличие и изменить количество литров."""
    toggle_key = (
        "admin.juice.close_button"
        if has_row and is_available
        else "admin.juice.open_button"
    )
    return {
        "inline_keyboard": [
            [
                {
                    "text": translator.t(locale, toggle_key),
                    "callback_data": f"{ADMIN_JUICE_PREFIX}toggle",
                }
            ],
            [
                {
                    "text": translator.t(locale, "admin.juice.qty_button"),
                    "callback_data": f"{ADMIN_JUICE_PREFIX}qty",
                }
            ],
            [
                {
                    "text": translator.t(locale, "admin.menu.title"),
                    "callback_data": menu_callback,
                }
            ],
        ]
    }


# ---------- Административные заказы ----------

ORDER_CALLBACK_PREFIX = "adm:order:"
ORDERS_LIST_CALLBACK = "adm:orders"
DELIVERY_OPTION_CODES: tuple[tuple[str, str], ...] = (
    ("nasr", "admin.order.fulfillment.nasr_city"),
    ("outside", "admin.order.fulfillment.outside_nasr_city"),
    ("pickup", "admin.order.fulfillment.pickup"),
)


def admin_orders_list_keyboard(
    translator: Translator,
    locale: str,
    orders: list[tuple[str, str]],
    *,
    menu_callback: str = ADMIN_MENU_BACK,
) -> dict[str, Any]:
    """Список заказов: кнопка на каждый заказ и возврат в меню."""
    rows: list[list[dict[str, str]]] = [
        [{"text": label, "callback_data": callback}]
        for label, callback in orders
    ]
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_order_delivery_keyboard(
    translator: Translator, locale: str, *, order_id: str
) -> dict[str, Any]:
    """Выбор нового способа получения/зоны для заказа (короткие коды)."""
    rows: list[list[dict[str, str]]] = [
        [
            {
                "text": translator.t(locale, label_key),
                "callback_data": f"adm:order:setff:{order_id}:{code}",
            }
        ]
        for code, label_key in DELIVERY_OPTION_CODES
    ]
    rows.append(
        [
            {
                "text": translator.t(locale, "common.cancel"),
                "callback_data": f"adm:order:view:{order_id}",
            }
        ]
    )
    return {"inline_keyboard": rows}


# ---------- Поддержка: тикеты ----------

TICKETS_LIST_CALLBACK = "adm:tickets"
TICKET_CALLBACK_PREFIX = "adm:ticket:"


def admin_tickets_list_keyboard(
    translator: Translator,
    locale: str,
    tickets: list[tuple[str, str]],
    *,
    menu_callback: str = ADMIN_MENU_BACK,
) -> dict[str, Any]:
    """Список обращений: кнопка на каждый тикет и возврат в меню."""
    rows: list[list[dict[str, str]]] = [
        [{"text": label, "callback_data": callback}]
        for label, callback in tickets
    ]
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": menu_callback,
            }
        ]
    )
    return {"inline_keyboard": rows}


def admin_ticket_keyboard(
    translator: Translator,
    locale: str,
    *,
    ticket_id: str,
    can_reply: bool,
    can_take: bool,
    can_return_bot: bool,
    can_close: bool,
) -> dict[str, Any]:
    """Карточка тикета: ответ, взятие диалога, возврат боту, закрытие."""
    rows: list[list[dict[str, str]]] = []
    first: list[dict[str, str]] = []
    if can_reply:
        first.append(
            {
                "text": translator.t(locale, "admin.tickets.reply"),
                "callback_data": f"adm:ticket:reply:{ticket_id}",
            }
        )
    if can_take:
        first.append(
            {
                "text": translator.t(locale, "admin.tickets.take"),
                "callback_data": f"adm:ticket:takeover:{ticket_id}",
            }
        )
    if first:
        rows.append(first)
    second: list[dict[str, str]] = []
    if can_return_bot:
        second.append(
            {
                "text": translator.t(locale, "admin.tickets.return_bot"),
                "callback_data": f"adm:ticket:bot:{ticket_id}",
            }
        )
    if can_close:
        second.append(
            {
                "text": translator.t(locale, "admin.tickets.close"),
                "callback_data": f"adm:ticket:close:{ticket_id}",
            }
        )
    if second:
        rows.append(second)
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.tickets.refresh"),
                "callback_data": f"adm:ticket:view:{ticket_id}",
            },
            {
                "text": translator.t(locale, "admin.tickets.back"),
                "callback_data": TICKETS_LIST_CALLBACK,
            },
        ]
    )
    rows.append(
        [
            {
                "text": translator.t(locale, "admin.menu.title"),
                "callback_data": ADMIN_MENU_BACK,
            }
        ]
    )
    return {"inline_keyboard": rows}
