#!/usr/bin/env python3
"""Помощник скилла GBP-постинга: даты и время слотов, каркас плана, имена файлов, подготовка картинок.

Подкоманды:
  tiers     - предложить ВЧ/СЧ/НЧ по частотности (если в таблице нет колонок «Первый/Второй/Третий месяц»)
  plan      - каркас плана на 4 недели (один месяц цикла): даты, время, главный ключ, гео, кнопка, имя файла
  slots     - что делать с постами недели прямо сейчас: запланировать или публиковать сразу
  check     - проверить текст поста: длина, ключ в первом предложении, телефоны, ссылки, штампы
  utm       - ссылка кнопки с UTM-меткой (одна для всех проектов: utm_source=map)
  filename  - имя файла картинки по ключу (латиница, через дефис)
  image     - сохранить картинку из Google Drive (base64 / JSON-ответ) или файла в JPG без метаданных

Запуск: python3 gbp_tools.py <подкоманда> --help
"""
import argparse
import base64
import csv
import io
import json
import math
import re
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

DAY_CODES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DAY_RU = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
DEFAULT_DAYS = {
    1: ["mon"],
    2: ["tue", "thu"],
    3: ["mon", "wed", "fri"],
    4: ["mon", "tue", "thu", "fri"],
    5: ["mon", "tue", "wed", "thu", "fri"],
    6: ["mon", "tue", "wed", "thu", "fri", "sat"],
    7: DAY_CODES,
}
TIER_ALIASES = {
    "вч": "ВЧ", "hf": "ВЧ", "high": "ВЧ", "1": "ВЧ",
    "сч": "СЧ", "mf": "СЧ", "mid": "СЧ", "2": "СЧ",
    "нч": "НЧ", "lf": "НЧ", "low": "НЧ", "3": "НЧ",
}
DEFAULT_MIX = {
    1: {"ВЧ": 100},
    2: {"СЧ": 60, "ВЧ": 40},
    3: {"НЧ": 40, "СЧ": 30, "ВЧ": 30},
}
POSTING_HEADER = [
    "№", "Месяц цикла", "Неделя", "Дата", "День", "Время", "Главный ключ", "Частота", "Тип",
    "Доп. ключи", "Гео / ориентир", "Тема и контекст", "Кнопка", "URL кнопки", "Имя файла картинки",
    "Заголовок на картинке", "Описание на картинке", "Фото (источник)", "Текст поста", "Статус",
    "Заметки / ссылка на пост",
]

# ---------- транслитерация для имён файлов ----------
UK = {"а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie", "ж": "zh",
      "з": "z", "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
      "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
      "ч": "ch", "ш": "sh", "щ": "shch", "ь": "", "ю": "iu", "я": "ia"}
UK_START = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}
RU = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
      "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
      "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
      "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}
APOSTROPHES = "ʼ’'`´"


def translit(text: str, lang: str = "auto") -> str:
    text = text.lower()
    for a in APOSTROPHES:
        text = text.replace(a, "")
    if lang == "auto":
        lang = "uk" if re.search(r"[іїєґ]", text) else ("ru" if re.search(r"[ыэёъ]", text) else "uk")
    table = UK if lang == "uk" else RU
    out, prev_letter = [], False
    for ch in text:
        if ch in table:
            if lang == "uk" and not prev_letter and ch in UK_START:
                out.append(UK_START[ch])
            else:
                out.append(table[ch])
            prev_letter = True
        else:
            out.append(ch)
            prev_letter = ch.isalpha()
    return "".join(out)


def slugify(text: str, lang: str = "auto") -> str:
    s = translit(text, lang)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


def make_filename(keyword: str, city: str = "", suffix: str = "post", ext: str = "jpg",
                  lang: str = "auto", n: int = 0, geo: str = "") -> str:
    """ключ + город (обязательно) + гео поста (район/соседний город), латиницей."""
    base = slugify(keyword, lang)
    for part in (city, geo):
        if part:
            c = slugify(part, lang)
            if c and c not in base:
                base = f"{base}-{c}"
    if suffix:
        base = f"{base}-{suffix}"
    if n and n > 1:
        base = f"{base}-{n}"
    return f"{base}.{ext}"


# ---------- даты и слоты ----------
def parse_date(s: str) -> date:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise SystemExit(f"Не понял дату: {s} (нужно 2026-12-21 или 21.12.2026)")


def parse_time(s: str) -> time:
    return datetime.strptime(s, "%H:%M").time()


def week_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def parse_days(spec, per_week):
    if spec:
        days = [x.strip().lower()[:3] for x in spec.split(",") if x.strip()]
        bad = [x for x in days if x not in DAY_CODES]
        if bad:
            raise SystemExit(f"Непонятные дни: {bad}. Пиши mon,tue,wed,thu,fri,sat,sun")
        return days
    if per_week not in DEFAULT_DAYS:
        raise SystemExit("Постов в неделю: от 1 до 7")
    return DEFAULT_DAYS[per_week]


def week_label(n: int, monday: date, days) -> str:
    idx = [DAY_CODES.index(d) for d in days]
    first, last = monday + timedelta(days=min(idx)), monday + timedelta(days=max(idx))
    return f"Неделя {n} ({first:%d.%m} – {last:%d.%m})"


def slot_status(slot_local: datetime, now_utc: datetime, lead_minutes: int):
    """schedule — время ещё впереди; publish_now — время прошло или до него меньше lead_minutes."""
    delta = slot_local.astimezone(ZoneInfo("UTC")) - now_utc
    if delta <= timedelta(minutes=lead_minutes):
        return "publish_now"
    return "schedule"


# ---------- ключи ----------
def read_keywords(path: str):
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items() if k}
            kw = r.get("keyword") or r.get("ключ") or r.get("ключевое слово") or r.get("запрос")
            if not kw:
                continue
            vol_raw = (r.get("volume") or r.get("частота") or "").replace(" ", "").replace(",", "")
            vol = int(vol_raw) if vol_raw.isdigit() else None
            tier = TIER_ALIASES.get((r.get("tier") or r.get("тип") or "").lower(), "")
            tracked = (r.get("tracked") or r.get("замер") or "").lower() in ("1", "yes", "да", "true", "+")
            rows.append({"keyword": kw, "volume": vol, "tier": tier, "tracked": tracked,
                         "cluster": r.get("cluster") or r.get("кластер") or ""})
    if not rows:
        raise SystemExit("В CSV нет ключей. Нужны колонки keyword,volume[,tier,tracked,cluster]")
    return rows


def norm(s: str) -> str:
    s = s.lower()
    for a in APOSTROPHES:
        s = s.replace(a, "")
    return re.sub(r"\s+", " ", s).strip()


def cmd_tiers(a):
    rows = read_keywords(a.keywords)
    seen, uniq = set(), []
    for r in rows:
        k = norm(r["keyword"])
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    known = sorted([r for r in uniq if r["volume"] is not None], key=lambda r: -r["volume"])
    unknown = [r for r in uniq if r["volume"] is None]
    ordered = (unknown + known) if a.unknown == "hf" else (known + unknown)
    w = csv.writer(sys.stdout)
    w.writerow(["keyword", "volume", "tier", "tracked", "cluster"])
    for i, r in enumerate(ordered):
        tier = "ВЧ" if i < a.hf else ("СЧ" if i < a.hf + a.mf else "НЧ")
        if a.unknown == "lf" and r["volume"] is None:
            tier = "НЧ"
        w.writerow([r["keyword"], r["volume"] if r["volume"] is not None else "-", tier,
                    "1" if r["tracked"] else "", r["cluster"]])


def parse_mix(spec, month):
    if not spec:
        return dict(DEFAULT_MIX[month])
    mix = {}
    for part in spec.split(","):
        t, v = part.split(":")
        mix[TIER_ALIASES[t.strip().lower()]] = float(v)
    return mix


def largest_remainder(weights: dict, total: int) -> dict:
    s = sum(weights.values())
    raw = {k: total * v / s for k, v in weights.items()}
    base = {k: math.floor(v) for k, v in raw.items()}
    rest = total - sum(base.values())
    for k in sorted(raw, key=lambda k: raw[k] - base[k], reverse=True)[:rest]:
        base[k] += 1
    return base


def interleave(counts: dict):
    """Ровно перемешать типы ключей по слотам (smooth weighted round-robin)."""
    total = sum(counts.values())
    cur = {k: 0.0 for k in counts}
    left = dict(counts)
    seq = []
    for _ in range(total):
        for k in cur:
            if left[k] > 0:
                cur[k] += counts[k]
        k = max((k for k in cur if left[k] > 0), key=lambda k: cur[k])
        cur[k] -= total
        left[k] -= 1
        seq.append(k)
    return seq


def cmd_plan(a):
    rows = read_keywords(a.keywords)
    pools = {"ВЧ": [], "СЧ": [], "НЧ": []}
    seen = set()
    for r in rows:
        k = norm(r["keyword"])
        if k in seen or not r["tier"]:
            continue
        seen.add(k)
        pools[r["tier"]].append(r)
    if not any(pools.values()):
        raise SystemExit("Ни у одного ключа нет типа (tier). Сначала запусти tiers или проставь ВЧ/СЧ/НЧ.")

    days = parse_days(a.days, a.per_week)
    start = week_monday(parse_date(a.start))
    tz = ZoneInfo(a.tz)
    t = parse_time(a.time)
    n_posts = len(days) * a.weeks

    mix = {k: v for k, v in parse_mix(a.mix, a.month).items() if pools.get(k)}
    if not mix:  # в нужном типе нет ключей - берём что есть
        mix = {k: 1 for k, v in pools.items() if v}
    counts = largest_remainder(mix, n_posts)
    seq = interleave(counts)

    usage = {}
    last_used = {}
    if a.history:
        hist = [norm(x) for x in Path(a.history).read_text(encoding="utf-8").splitlines() if x.strip()]
        for i, k in enumerate(hist):
            usage[k] = usage.get(k, 0) + 1
            last_used[k] = i - len(hist)  # отрицательные — прошлое

    areas = [x.strip() for x in (a.areas or "").split(";") if x.strip()]
    geo_by_kw, area_last, weekday_used = {}, {}, set()
    out = []
    prev = None
    week_used = set()
    slot_no = 0
    for w in range(a.weeks):
        monday = start + timedelta(weeks=w)
        week_used = set()
        label = week_label(a.week_offset + w + 1, monday, days)
        for d in days:
            tier = seq[slot_no]
            day = monday + timedelta(days=DAY_CODES.index(d))

            dow = DAY_CODES.index(d)

            def score(r):
                k = norm(r["keyword"])
                hard = 0  # повтор в ту же неделю или подряд — избегаем любой ценой
                if k in week_used:
                    hard += 100
                if prev and k == norm(prev["keyword"]):
                    hard += 1000
                soft = 0  # то же направление подряд или тот же день недели, что в прошлый раз
                if prev and r["cluster"] and r["cluster"] == prev["cluster"]:
                    soft += 2
                if (k, dow) in weekday_used:
                    soft += 1
                return (hard, usage.get(k, 0), soft, last_used.get(k, -10**6), not r["tracked"],
                        -(r["volume"] or 0))

            pick = min(pools[tier], key=score)
            k = norm(pick["keyword"])
            usage[k] = usage.get(k, 0) + 1
            last_used[k] = slot_no
            week_used.add(k)
            weekday_used.add((k, dow))

            geo = ""
            for ar in areas:
                if norm(ar) in k:
                    geo = ar
                    break
            if not geo and areas:
                # гео, которого у этого ключа ещё не было; среди них — давно не использованное
                had = geo_by_kw.setdefault(k, set())
                geo = min(areas, key=lambda ar: (ar in had, area_last.get(ar, -1)))
                had.add(geo)
                area_last[geo] = slot_no

            button = "Learn more" if slot_no % 2 == 0 else "Call now"
            # город обязателен (в США гео поста — это и есть город); район Киева идёт после города
            fname = make_filename(pick["keyword"], a.city if not geo or a.city_always else "", lang=a.lang, geo=geo)
            # заголовок на картинке: ключ + город + гео этого поста (гео чередуется и на картинке, и в тексте)
            parts = [pick["keyword"]]
            if a.city and norm(a.city) not in k and (a.city_always or not geo):
                parts.append(a.city)
            if geo and norm(geo) not in k:
                parts.append(geo)
            title = " ".join(parts)
            out.append([
                "", a.month, label, day.strftime("%d.%m.%Y"), DAY_RU[DAY_CODES.index(d)],
                f"{t:%H:%M} " + ("Киев" if a.tz == "Europe/Kyiv" else a.tz), pick["keyword"],
                pick["volume"] if pick["volume"] is not None else "-", tier, "", geo, "", button, "",
                fname, title, "", "", "", "План", "",
            ])
            prev = pick
            slot_no += 1

    # одинаковые имена файлов внутри плана -> -2, -3
    seen_names = {}
    for row in out:
        name = row[14]
        seen_names[name] = seen_names.get(name, 0) + 1
        if seen_names[name] > 1:
            stem, ext = name.rsplit(".", 1)
            row[14] = f"{stem}-{seen_names[name]}.{ext}"

    if a.format == "json":
        print(json.dumps(out, ensure_ascii=False))
    else:
        w = csv.writer(sys.stdout)
        w.writerow(POSTING_HEADER)
        w.writerows(out)
    summary = {k: sum(1 for r in out if r[8] == k) for k in ("ВЧ", "СЧ", "НЧ")}
    print(f"# постов: {len(out)}; по типам: {summary}", file=sys.stderr)


def cmd_slots(a):
    tz = ZoneInfo(a.tz)
    viewer = ZoneInfo(a.viewer_tz)
    form = ZoneInfo(a.form_tz) if a.form_tz else None
    now = datetime.now(ZoneInfo("UTC")) if not a.now else \
        datetime.fromisoformat(a.now).astimezone(ZoneInfo("UTC"))
    if a.dates:
        dates = [parse_date(x) for x in a.dates.split(",")]
    else:
        monday = week_monday(parse_date(a.week) if a.week else now.astimezone(tz).date())
        dates = [monday + timedelta(days=DAY_CODES.index(d)) for d in parse_days(a.days, a.per_week)]
    t = parse_time(a.time)
    print(f"Сейчас: {now.astimezone(tz):%a %d.%m.%Y %H:%M} ({a.tz}); "
          f"у пользователя {now.astimezone(viewer):%H:%M} ({a.viewer_tz})"
          + (f"; у бизнеса {now.astimezone(form):%H:%M} ({a.form_tz})" if form else ""))
    for d in dates:
        slot = datetime.combine(d, t, tzinfo=tz)
        st = slot_status(slot, now, a.lead)
        what = "ЗАПЛАНИРОВАТЬ" if st == "schedule" else \
            f"ПУБЛИКОВАТЬ СРАЗУ (время прошло или до него меньше {a.lead} мин)"
        form_part = f" | у бизнеса {slot.astimezone(form):%d.%m %H:%M}" if form else ""
        print(f"{DAY_RU[d.weekday()]} {d:%d.%m.%Y} {t:%H:%M} {a.tz}{form_part} | "
              f"у пользователя {slot.astimezone(viewer):%d.%m %H:%M} | "
              f"UTC {slot.astimezone(ZoneInfo('UTC')):%d.%m %H:%M} | {what}")


CLICHES = [
    "в современном мире", "не секрет, что", "давайте разберемся", "давайте разберёмся", "в наше время",
    "у сучасному світі", "не секрет, що", "давайте розберемося", "в наш час",
    "in today's fast-paced world", "look no further", "whether you're", "unlock", "elevate",
    "seamless", "game-changer", "we are the best", "top-rated", "#1", "best in town", "welcome to",
]


def _norm_words(s: str):
    s = s.lower()
    for ap in APOSTROPHES:
        s = s.replace(ap, "")
    return re.findall(r"[\w-]+", s)


def cmd_check(a):
    text = Path(a.file).read_text(encoding="utf-8").strip()
    issues, notes = [], []
    n = len(text)
    if n > 1500:
        issues.append(f"длина {n} > 1500 — Google не примет")
    elif not (a.min <= n <= a.max):
        notes.append(f"длина {n} (цель {a.min}–{a.max})")
    else:
        notes.append(f"длина {n} — ок")
    first = re.split(r"(?<=[?!.])\s", text, maxsplit=1)[0]
    kw = _norm_words(a.keyword)
    fw = _norm_words(first)
    pos, ok = 0, True
    for w in kw:  # слова ключа по порядку в первом предложении (допускаем скобки и запятые между ними)
        try:
            pos = fw.index(w, pos) + 1
        except ValueError:
            ok = False
            break
    if not ok:
        issues.append(f"главный ключ «{a.keyword}» не найден в первом предложении")
    if a.city:
        forms = [f.strip().lower() for f in a.city.split("|") if f.strip()]
        low_text = text.lower()
        if not any(f in low_text for f in forms):
            issues.append(f"нет города ({' / '.join(forms)}) в тексте — город в посте обязателен")
    if "?" not in first:
        notes.append("первое предложение не вопрос — по промпту хук должен быть вопросом о боли клиента")
    if re.search(r"(?:\+?\d[\s().-]?){7,}", text):
        issues.append("похоже на телефон в тексте — Google отклонит, телефон только на картинке")
    if re.search(r"https?://|www\.|\b[\w-]+\.(?:com|net|org|ua|com\.ua|us|io)\b", text, re.I):
        issues.append("ссылка в тексте — ссылка должна быть только в кнопке")
    emoji = re.findall(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", text)
    if len(emoji) > a.max_emoji:
        notes.append(f"эмодзи: {len(emoji)} — многовато (до {a.max_emoji})")
    elif len(emoji) < 2:
        notes.append(f"эмодзи: {len(emoji)} — можно добавить 1–2 по теме")
    if "—" in text:
        issues.append(f"длинное тире «—» ({text.count('—')} шт.) — замени на короткое «–»")
    low = text.lower()
    found = [c for c in CLICHES if c in low]
    if found:
        issues.append("штампы: " + ", ".join(found))
    for extra in [x.strip() for x in (a.extra or "").split(",") if x.strip()]:
        ew = " ".join(_norm_words(extra))
        if ew and ew not in " ".join(_norm_words(text)):
            notes.append(f"доп. ключ «{extra}» не найден в тексте")
    for x in issues:
        print("ОШИБКА:", x)
    for x in notes:
        print("заметка:", x)
    print("ИТОГ:", "исправить" if issues else "ок")
    sys.exit(1 if issues else 0)


UTM_PARAMS = [("utm_source", "map"), ("utm_medium", "organic"), ("utm_campaign", "gbp_post")]


def add_utm(url: str) -> str:
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    parts = urlsplit(url if "://" in url else "https://" + url)
    q = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")] + UTM_PARAMS
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(q), parts.fragment))


def cmd_utm(a):
    for u in a.urls:
        print(add_utm(u))


def cmd_filename(a):
    print(make_filename(a.keyword, a.city or "", a.suffix, a.ext, a.lang, a.n))


def _extract_b64(raw: bytes) -> bytes:
    """Достаёт байты картинки из: файла-картинки, base64-текста или JSON-ответа Drive."""
    if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n" or raw[:4] == b"RIFF":
        return raw
    text = raw.decode("utf-8", errors="ignore").strip()
    candidate = text
    try:
        data = json.loads(text)
        best = ""
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, dict):
                stack.extend(x.values())
            elif isinstance(x, list):
                stack.extend(x)
            elif isinstance(x, str) and len(x) > len(best):
                best = x
        candidate = best
    except ValueError:
        pass
    candidate = re.sub(r"^data:[^,]+,", "", candidate.strip())
    candidate = re.sub(r"\s+", "", candidate)
    try:
        return base64.b64decode(candidate + "=" * (-len(candidate) % 4))
    except Exception:
        return base64.urlsafe_b64decode(candidate + "=" * (-len(candidate) % 4))


def cmd_image(a):
    from PIL import Image, ImageOps
    raw = Path(a.input).read_bytes()
    data = _extract_b64(raw)
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img)  # повернуть по EXIF до удаления метаданных
    if img.mode not in ("RGB",):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1])
        else:
            bg.paste(img.convert("RGB"))
        img = bg
    if max(img.size) > a.max_side:
        img.thumbnail((a.max_side, a.max_side), Image.LANCZOS)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    q = a.quality
    while True:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=False, progressive=False)  # без EXIF/метаданных
        size = buf.tell()
        if size <= a.max_mb * 1024 * 1024 or q <= 60:
            break
        q -= 5
    out.write_bytes(buf.getvalue())
    w, h = img.size
    warn = "" if min(w, h) >= 400 else "  ВНИМАНИЕ: меньше 400px — Google может не принять"
    print(f"{out} | {w}x{h} | {size/1024:.0f} KB | quality {q}{warn}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("tiers", help="предложить ВЧ/СЧ/НЧ по частотности")
    s.add_argument("--keywords", required=True, help="CSV: keyword,volume[,tracked,cluster]")
    s.add_argument("--hf", type=int, default=10, help="сколько ключей в ВЧ (по умолчанию 10)")
    s.add_argument("--mf", type=int, default=10, help="сколько ключей в СЧ (по умолчанию 10)")
    s.add_argument("--unknown", choices=["hf", "lf"], default="hf",
                   help="ключи без частоты ('-'): hf — это базовые ключи ниши, ставим в ВЧ")
    s.set_defaults(func=cmd_tiers)

    s = sub.add_parser("plan", help="каркас плана на месяц цикла")
    s.add_argument("--keywords", required=True, help="CSV: keyword,volume,tier[,tracked,cluster]")
    s.add_argument("--start", required=True, help="дата внутри первой недели месяца (берётся её понедельник)")
    s.add_argument("--month", type=int, choices=[1, 2, 3], required=True, help="месяц цикла: 1 ВЧ, 2 СЧ+ВЧ, 3 НЧ+всё")
    s.add_argument("--per-week", type=int, default=5)
    s.add_argument("--days", default="", help="свои дни: mon,wed,fri")
    s.add_argument("--weeks", type=int, default=4)
    s.add_argument("--week-offset", type=int, default=0, help="с какого номера считать недели (0 → «Неделя 1»)")
    s.add_argument("--time", required=True, help="время публикации по Киеву: 16:00 для США, 09:00 для Украины")
    s.add_argument("--tz", default="Europe/Kyiv", help="пояс, в котором задано время (по умолчанию Киев)")
    s.add_argument("--city", default="",
                   help="главный город: всегда в имени файла и заголовке картинки (напр. Київ). Для США не нужен — гео и есть город")
    s.add_argument("--city-always", action="store_true",
                   help="город + гео вместе (Киев: «київ-оболонь»). Ставь, когда --areas — районы одного города")
    s.add_argument("--areas", default="",
                   help="гео-ротация через ';': США — соседние города, Киев — районы рядом с точкой на карте")
    s.add_argument("--history", default="", help="файл: главные ключи прошлых постов по порядку, по одному в строке")
    s.add_argument("--mix", default="", help="свой микс, напр. 'СЧ:60,ВЧ:40'")
    s.add_argument("--lang", default="auto", help="транслит имён файлов: uk / ru / auto")
    s.add_argument("--format", choices=["csv", "json"], default="csv")
    s.set_defaults(func=cmd_plan)

    s = sub.add_parser("slots", help="запланировать или публиковать сразу")
    s.add_argument("--tz", default="Europe/Kyiv", help="в каком поясе задано время (по умолчанию Киев)")
    s.add_argument("--time", required=True, help="16:00 для США, 09:00 для Украины — по Киеву")
    s.add_argument("--form-tz", default="", help="пояс бизнеса, напр. America/Chicago — покажет время у бизнеса")
    s.add_argument("--week", default="", help="любая дата недели (по умолчанию текущая неделя бизнеса)")
    s.add_argument("--dates", default="", help="конкретные даты через запятую вместо недели")
    s.add_argument("--per-week", type=int, default=5)
    s.add_argument("--days", default="")
    s.add_argument("--viewer-tz", default="Europe/Istanbul", help="часовой пояс компьютера пользователя")
    s.add_argument("--lead", type=int, default=15, help="минут запаса: ближе этого — публикуем сразу")
    s.add_argument("--now", default="", help="для проверки: ISO-время вместо текущего")
    s.set_defaults(func=cmd_slots)

    s = sub.add_parser("check", help="проверка текста поста перед записью")
    s.add_argument("--file", required=True, help="файл с текстом поста (UTF-8)")
    s.add_argument("--keyword", required=True, help="главный ключ")
    s.add_argument("--extra", default="", help="доп. ключи через запятую")
    s.add_argument("--city", default="", help="город обязателен: формы через |, напр. «Київ|Києві|Києва» или «Katy»")
    s.add_argument("--min", type=int, default=1000)
    s.add_argument("--max", type=int, default=1300)
    s.add_argument("--max-emoji", type=int, default=5)
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("utm", help="ссылка кнопки с UTM-меткой")
    s.add_argument("urls", nargs="+")
    s.set_defaults(func=cmd_utm)

    s = sub.add_parser("filename", help="имя файла картинки")
    s.add_argument("keyword")
    s.add_argument("--city", default="")
    s.add_argument("--suffix", default="post")
    s.add_argument("--ext", default="jpg")
    s.add_argument("--lang", default="auto")
    s.add_argument("--n", type=int, default=0, help="номер для повторного имени (2 → -2)")
    s.set_defaults(func=cmd_filename)

    s = sub.add_parser("image", help="картинка в JPG без метаданных")
    s.add_argument("--in", dest="input", required=True, help="файл картинки, base64 или сохранённый ответ Drive")
    s.add_argument("--out", required=True)
    s.add_argument("--max-side", type=int, default=2400)
    s.add_argument("--quality", type=int, default=90)
    s.add_argument("--max-mb", type=float, default=3.5, help="лимит размера (загрузка в браузер — до 3.8 МБ)")
    s.set_defaults(func=cmd_image)

    a = p.parse_args()
    a.func(a)


if __name__ == "__main__":
    main()
