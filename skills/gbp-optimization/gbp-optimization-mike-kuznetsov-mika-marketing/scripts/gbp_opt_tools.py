#!/usr/bin/env python3
"""Помощник скилла первичной оптимизации GBP.

  check  - проверка текста профиля: описание (750), услуга (300), товар (1000)
  utm    - ссылка на сайт с UTM для профиля
  nap    - сравнение названия, адреса, телефона между источниками (CSV: source,name,address,phone)

Запуск: python3 -I gbp_opt_tools.py <команда> --help
"""
import argparse
import csv
import re
import sys
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

LIMITS = {"description": 750, "service": 300, "product": 1000}
PROMO = ["скидк", "знижк", "акци", "акці", "discount", "% off", "sale", "free ", "безкоштовн", "бесплатн",
         "best", "#1", "лучш", "найкращ", "top-rated", "номер 1"]


def cmd_check(a):
    text = Path(a.file).read_text(encoding="utf-8").strip()
    lim = LIMITS[a.kind]
    issues, notes = [], []
    n = len(text)
    if n > lim:
        issues.append(f"длина {n} > {lim}")
    else:
        notes.append(f"длина {n} из {lim}")
    if a.kind == "description":
        head = text[:250]
        if a.keyword and a.keyword.lower() not in head.lower():
            notes.append(f"в первых 250 символах нет «{a.keyword}» — их видно сразу")
        if a.city and a.city.lower() not in head.lower():
            notes.append(f"в первых 250 символах нет города «{a.city}»")
    if re.search(r"https?://|www\.|\b[\w-]+\.(?:com|net|org|ua|com\.ua|us|io)\b", text, re.I):
        issues.append("ссылка в тексте — в описании и услугах ссылки запрещены")
    if re.search(r"(?:\+?\d[\s().-]?){7,}", text):
        issues.append("телефон в тексте — телефон указывается в своём поле")
    if "—" in text:
        issues.append("длинное тире «—» — замени на короткое «–»")
    low = text.lower()
    promo = [p.strip() for p in PROMO if p in low]
    if promo and a.kind == "description":
        issues.append("рекламные слова или акции в описании: " + ", ".join(promo))
    caps = re.findall(r"\b[A-ZА-ЯІЇЄҐ]{5,}\b", text)
    if len(caps) > 2:
        notes.append("много слов КАПСОМ: " + ", ".join(caps[:5]))
    if a.keyword:
        cnt = low.count(a.keyword.lower())
        if cnt > 4:
            notes.append(f"ключ «{a.keyword}» {cnt} раз — похоже на переспам")
    for x in issues:
        print("ОШИБКА:", x)
    for x in notes:
        print("заметка:", x)
    print("ИТОГ:", "исправить" if issues else "ок")
    sys.exit(1 if issues else 0)


def cmd_utm(a):
    parts = urlsplit(a.url if "://" in a.url else "https://" + a.url)
    q = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")]
    q += [("utm_source", "map"), ("utm_medium", "organic"), ("utm_campaign", a.campaign)]
    print(urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(q), "")))


ABBR = {"street": "st", "st.": "st", "avenue": "ave", "ave.": "ave", "road": "rd", "suite": "ste",
        "#": "ste", "boulevard": "blvd", "drive": "dr", "вулиця": "вул", "вул.": "вул", "улица": "ул",
        "ул.": "ул", "проспект": "просп", "просп.": "просп"}


def norm_addr(s):
    s = s.lower().replace(",", " ")
    words = [ABBR.get(w, w).rstrip(".") for w in s.split()]
    return " ".join(words)


def norm_phone(s):
    d = re.sub(r"\D", "", s)
    return d[-10:] if len(d) >= 10 else d


def norm_name(s):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", s.lower())).strip()


def cmd_nap(a):
    rows = list(csv.DictReader(open(a.csv, encoding="utf-8-sig")))
    if not rows:
        raise SystemExit("Пустой CSV. Колонки: source,name,address,phone; первая строка — Google профиль")
    base = rows[0]
    print(f"Эталон: {base['source']} | {base['name']} | {base['address']} | {base['phone']}")
    print("Источник | Название | Адрес | Телефон | Точное совпадение")
    for r in rows[1:]:
        nm = "ок" if norm_name(r["name"]) == norm_name(base["name"]) else "ОТЛИЧАЕТСЯ"
        ad = "ок" if norm_addr(r["address"]) == norm_addr(base["address"]) else "ОТЛИЧАЕТСЯ"
        ph = "ок" if norm_phone(r["phone"]) == norm_phone(base["phone"]) else "ОТЛИЧАЕТСЯ"
        exact = "да" if (r["name"], r["address"], r["phone"]) == (base["name"], base["address"], base["phone"]) \
            else "нет (написание)"
        print(f"{r['source']} | {nm} | {ad} | {ph} | {exact}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="проверка текста профиля")
    s.add_argument("--file", required=True)
    s.add_argument("--kind", choices=list(LIMITS), default="description")
    s.add_argument("--keyword", default="")
    s.add_argument("--city", default="")
    s.set_defaults(func=cmd_check)
    s = sub.add_parser("utm", help="ссылка на сайт с UTM")
    s.add_argument("url")
    s.add_argument("--campaign", default="gbp_profile")
    s.set_defaults(func=cmd_utm)
    s = sub.add_parser("nap", help="сравнение NAP")
    s.add_argument("--csv", required=True)
    s.set_defaults(func=cmd_nap)
    a = p.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
