import time
import random
import re
import os
import threading
import pandas as pd
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
import undetected_chromedriver as uc          # патченный драйвер — обходит детекторы ботов
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    NoSuchElementException, TimeoutException, WebDriverException, StaleElementReferenceException
)

# ─── Настройки ────────────────────────────────────────────────────────────────
TARGET_DATE = '16.05.2026'  # <-- Измените дату здесь
MAX_TICKETS = 100           # Максимум билетов на маршрут
MAX_WORKERS = 1             # 1 браузер — меньше шансов получить рекапчу

# ─── Аэропорты Казахстана ─────────────────────────────────────────────────────
KAZAKHSTAN_AIRPORTS = {
    "ALA": {"city_ru": "Алматы"},    "AKX": {"city_ru": "Актобе"},
    "DMB": {"city_ru": "Тараз"},     "HSA": {"city_ru": "Туркестан"},
    "URA": {"city_ru": "Уральск"},   "UKK": {"city_ru": "Усть-Каменогорск"},
    "CIT": {"city_ru": "Шымкент"},   "SCO": {"city_ru": "Актау"},
    "KGF": {"city_ru": "Караганда"}, "NQZ": {"city_ru": "Астана"},
    "GUW": {"city_ru": "Атырау"},    "DZN": {"city_ru": "Жезказган"},
    "KSN": {"city_ru": "Костанай"},  "KZO": {"city_ru": "Кызылорда"},
    "PPK": {"city_ru": "Петропавловск"}, "PLX": {"city_ru": "Семей"},
    "TDK": {"city_ru": "Талдыкорган"},
}

# ─── Thread-local хранилище браузеров ─────────────────────────────────────────
# Каждый поток создаёт браузер один раз и переиспользует его для всех своих маршрутов.
# Это исключает дорогостоящую инициализацию/закрытие Chrome при каждом вызове.
_thread_local = threading.local()
_drivers_lock = threading.Lock()
_all_drivers: list = []   # Глобальный список для корректного закрытия в конце


def get_city_name(iata: str, lang: str = 'ru') -> str:
    return KAZAKHSTAN_AIRPORTS.get(iata, {}).get(f'city_{lang}', iata)


def parse_russian_date_string(date_str: str, year: int):
    month_map = {
        'янв': '01', 'фев': '02', 'мар': '03', 'апр': '04',
        'май': '05', 'мая': '05', 'июн': '06', 'июл': '07',
        'авг': '08', 'сен': '09', 'окт': '10', 'ноя': '11', 'дек': '12',
    }
    cleaned = re.sub(r'[\s\xa0\u202f,;]', ' ', date_str).strip()
    parts = cleaned.split()
    if len(parts) >= 2:
        day = parts[0].zfill(2)
        abbr = parts[1].lower()[:3]
        if abbr in month_map:
            return datetime.strptime(f"{day}.{month_map[abbr]}.{year}", "%d.%m.%Y")
    return None


def calculate_duration_minutes(departure_dt, arrival_dt) -> int:
    if departure_dt is None or arrival_dt is None:
        return 0
    if arrival_dt < departure_dt:
        arrival_dt += timedelta(days=1)
    return max(int((arrival_dt - departure_dt).total_seconds() // 60), 0)


# ─── Управление браузерами ────────────────────────────────────────────────────

def _create_driver() -> uc.Chrome:
    """
    Создаёт undetected_chromedriver — патченный Chrome который:
    - убирает navigator.webdriver = true
    - обходит fingerprint-детекторы (Cloudflare, PerimeterX, и др.)
    - не оставляет следов автоматизации в JS-окружении
    """
    options = uc.ChromeOptions()
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    # undetected_chromedriver сам управляет user-agent и патчит бинарник chromedriver
    driver = uc.Chrome(options=options, use_subprocess=True, version_main=146)
    driver.maximize_window()
    return driver


def _get_thread_driver() -> uc.Chrome:
    """
    Возвращает браузер текущего потока.
    Создаётся один раз и переиспользуется для всех маршрутов потока.
    """
    if not hasattr(_thread_local, 'driver') or _thread_local.driver is None:
        driver = _create_driver()
        _thread_local.driver = driver
        with _drivers_lock:
            _all_drivers.append(driver)
    return _thread_local.driver


def _invalidate_thread_driver():
    """Помечает браузер потока как нерабочий — после краша WebDriver."""
    _thread_local.driver = None


def _quit_all_drivers():
    """Закрывает все браузеры по завершении пула потоков."""
    with _drivers_lock:
        for drv in _all_drivers:
            try:
                drv.quit()
            except Exception:
                pass
        _all_drivers.clear()


# ─── Логика парсинга ──────────────────────────────────────────────────────────

def _apply_filters(driver) -> bool:
    """
    Активирует фильтр 'Прямые рейсы'.
    Элемент перечитывается перед click(), чтобы избежать StaleElementReferenceException:
    страница может обновить DOM пока мы ждали появления фильтра.
    """
    FILTER_SEL = '[data-test-id="set-filter-row-0"]'
    try:
        print("🔍 Применяем фильтр 'Прямые рейсы'...")
        # presence_of_element_located — элемент есть в DOM (не требует видимости)
        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, FILTER_SEL))
        )
        filter_row = driver.find_element(By.CSS_SELECTOR, FILTER_SEL)

        # .text в headless часто пустой — читаем текст через JS напрямую из DOM
        text = driver.execute_script("return arguments[0].innerText;", filter_row) or ""
        print(f"   Текст фильтра: {repr(text)}")  # DEBUG

        if "Прям" not in text:
            print(f"⏭️  Первый фильтр не 'Прямые': {repr(text)}")
            return False

        # Перечитываем элемент перед кликом — между чтением текста и кликом DOM мог обновиться
        filter_row = driver.find_element(By.CSS_SELECTOR, FILTER_SEL)
        driver.execute_script("arguments[0].click();", filter_row)
        WebDriverWait(driver, 12).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, '[data-test-id="search-results-items-list"]'))
        )
        return True
    except (TimeoutException, NoSuchElementException, StaleElementReferenceException) as e:
        print(f"⚠️  Фильтр не применён ({type(e).__name__})")
        return False


def _expand_page_results(driver, max_tickets: int):
    """
    Подгружает дополнительные билеты кнопкой 'Показать ещё'.
    После клика ждёт увеличения числа карточек вместо sleep(2+4).
    """
    CARD_SEL = '.s__zW3z5TpW06UmiJLL.s__PXdjO739_Bkd8v0V'
    while True:
        if driver.find_elements(By.CSS_SELECTOR, '[data-test-id="soft-tickets-informer"]'):
            break

        cards = driver.find_elements(By.CSS_SELECTOR, CARD_SEL)[1:]
        if len(cards) >= max_tickets:
            break

        try:
            btn = driver.find_element(By.CSS_SELECTOR, '[data-test-id="pagination-button"] button')
            prev_count = len(cards)
            driver.execute_script("arguments[0].scrollIntoView();", btn)
            # JS-клик — не бросает StaleElementReferenceException в отличие от btn.click()
            driver.execute_script("arguments[0].click();", btn)
            WebDriverWait(driver, 10).until(
                lambda d: len(d.find_elements(By.CSS_SELECTOR, CARD_SEL)) > prev_count + 1
            )
        except (NoSuchElementException, TimeoutException, StaleElementReferenceException):
            break


def scrape_route(origin: str, dest: str, target_date_str: str, max_tickets: int = MAX_TICKETS):
    """
    Парсит один маршрут origin→dest.
    Использует браузер текущего потока без пересоздания.
    """
    date_obj = datetime.strptime(target_date_str, "%d.%m.%Y")
    url = f"https://www.aviasales.kz/search/{origin}{date_obj.strftime('%d%m')}{dest}1"

    driver = _get_thread_driver()
    all_data = []

    try:
        driver.get(url)
        print(f"✈️  {origin} → {dest}  [{target_date_str}]")

        # Случайная пауза сразу после открытия — имитируем что человек смотрит на страницу
        time.sleep(random.uniform(2, 4))

        # Ждём либо список результатов, либо «ничего не нашлось»
        try:
            WebDriverWait(driver, 35).until(
                EC.presence_of_element_located((
                    By.CSS_SELECTOR,
                    '[data-test-id="search-results-items-list"],'
                    '[data-test-id="results-no-tickets-informer"]',
                ))
            )
            time.sleep(random.uniform(1, 2))  # Пауза для прорисовки DOM
        except TimeoutException:
            print(f"❌ Тайм-аут загрузки: {origin}→{dest}")
            return

        if driver.find_elements(By.CSS_SELECTOR, '[data-test-id="results-no-tickets-informer"]'):
            print(f"⏭️  Нет билетов: {origin}→{dest}")
            return

        if not _apply_filters(driver):
            print(f"⏭️  Нет прямых рейсов: {origin}→{dest}")
            return

        CARD_SEL = '.s__zW3z5TpW06UmiJLL.s__PXdjO739_Bkd8v0V'

        # После фильтра ждём появления хотя бы одной карточки — список мог ещё не отрисоваться
        try:
            WebDriverWait(driver, 10).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, CARD_SEL))
            )
        except TimeoutException:
            print(f"⏭️  Карточки не появились после фильтра: {origin}→{dest}")
            return

        _expand_page_results(driver, max_tickets)

        T_SEL = '[data-test-id="text"].s__Vrp7yzAEjVsaSSaI'
        D_SEL = '[data-test-id="text"].s__blfHd85SRkckOwBc'

        all_cards = driver.find_elements(By.CSS_SELECTOR, CARD_SEL)

        # Проверяем первый элемент: если у него нет цены — это шапка, пропускаем его
        # Иначе берём все карточки с индекса 0, чтобы не потерять первый билет
        start_idx = 0
        if all_cards and not all_cards[0].find_elements(By.CSS_SELECTOR, '[data-test-id="price"]'):
            start_idx = 1

        for item in all_cards[start_idx:]:
            if item.find_elements(By.CSS_SELECTOR, '[data-test-id="soft-tickets-informer"]'):
                break
            try:
                price = int(re.sub(r'\D', '', item.find_element(By.CSS_SELECTOR, '[data-test-id="price"]').text))

                dep_c = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__gjVoTtxX7ZMzYBtn')
                arr_c = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__F5NeIsYFcsKK6kFH')

                dep_time = dep_c.find_element(By.CSS_SELECTOR, T_SEL).text
                arr_time = arr_c.find_element(By.CSS_SELECTOR, T_SEL).text
                dep_dt = parse_russian_date_string(dep_c.find_element(By.CSS_SELECTOR, D_SEL).text, date_obj.year)
                arr_dt = parse_russian_date_string(arr_c.find_element(By.CSS_SELECTOR, D_SEL).text, date_obj.year)

                duration = 0
                if dep_dt and arr_dt:
                    d_t = datetime.strptime(dep_time, '%H:%M').time()
                    a_t = datetime.strptime(arr_time, '%H:%M').time()
                    duration = calculate_duration_minutes(
                        dep_dt.replace(hour=d_t.hour, minute=d_t.minute),
                        arr_dt.replace(hour=a_t.hour, minute=a_t.minute),
                    )

                airline = item.find_element(By.TAG_NAME, 'img').get_attribute('alt')
                all_data.append({
                    'Price': price,
                    'From': get_city_name(origin),
                    'To': get_city_name(dest),
                    'Dep_Date': dep_dt.strftime('%d.%m.%Y') if dep_dt else 'N/A',
                    'Dep_Time': dep_time,
                    'Arr_Time': arr_time,
                    'Airline': airline,
                    'Duration_Min': duration,
                })
                if len(all_data) >= max_tickets:
                    break
            except Exception:
                continue

        if all_data:
            # Директория формируется динамически из даты (было захардкожено как "06_05_day")
            dir_name = f"{date_obj.strftime('%d_%m')}_day/{origin}"
            os.makedirs(dir_name, exist_ok=True)
            filename = f"{dir_name}/{origin}_{dest}_{date_obj.strftime('%Y%m%d')}.csv"
            pd.DataFrame(all_data).to_csv(filename, index=False, encoding='utf-8-sig')
            print(f"💾 {len(all_data)} записей → {filename}")

    except WebDriverException as e:
        # Настоящий крэш браузера — сбрасываем, следующий маршрут получит новый экземпляр
        print(f"💥  WebDriver крэш ({origin}→{dest}): {e.msg if hasattr(e, 'msg') else e}")
        _invalidate_thread_driver()


# ─── Точка входа ──────────────────────────────────────────────────────────────

if __name__ == '__main__':
    from itertools import combinations

    codes = list(KAZAKHSTAN_AIRPORTS.keys())
    # 136 уникальных пар — каждая пара даёт 2 направления: A→B и B→A
    pairs = list(combinations(codes, 2))

    print(f"🚀 Дата: {TARGET_DATE} | Пар: {len(pairs)} | Маршрутов всего: {len(pairs) * 2}")
    print(f"   Схема: A→B и B→A запускаются одновременно, потом следующая пара\n")

    try:
        # Ровно 2 потока — всегда работают два браузера: прямой и обратный маршрут
        with ThreadPoolExecutor(max_workers=2) as executor:
            for idx, (a, b) in enumerate(pairs, 1):
                print(f"── Пара {idx}/{len(pairs)}: {a}↔{b} ──")
                # Запускаем оба направления параллельно
                f_ab = executor.submit(scrape_route, a, b, TARGET_DATE)
                f_ba = executor.submit(scrape_route, b, a, TARGET_DATE)
                # Ждём завершения обоих перед переходом к следующей паре
                for f, route in ((f_ab, f"{a}→{b}"), (f_ba, f"{b}→{a}")):
                    try:
                        f.result()
                    except Exception as e:
                        print(f"❌ Необработанная ошибка {route}: {e}")

                # Пауза между парами — чем больше, тем меньше шансов получить рекапчу
                delay = random.uniform(8, 15)
                print(f"   ⏳ Пауза {delay:.1f}s перед следующей парой...")
                time.sleep(delay)
    finally:
        _quit_all_drivers()

    print("\n🏁 Все маршруты обработаны!")
