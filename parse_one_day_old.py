import time
import random
import re
import os
import pandas as pd
from datetime import datetime, timedelta
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException, TimeoutException

# 🇰🇿 Словарь аэропортов
KAZAKHSTAN_AIRPORTS = { 
    "ALA": {"city_ru": "Алматы"}, "AKX": {"city_ru": "Актобе"},
    "DMB": {"city_ru": "Тараз"}, "HSA": {"city_ru": "Туркестан"}, 
    "URA": {"city_ru": "Уральск"}, "UKK": {"city_ru": "Усть-Каменогорск"}, 
    "CIT": {"city_ru": "Шымкент"}, "SCO": {"city_ru": "Актау"},
    "KGF": {"city_ru": "Караганда"},
    "NQZ": {"city_ru": "Астана"}, "GUW": {"city_ru": "Атырау"},
    "DZN": {"city_ru": "Жезказган"}, "KSN": {"city_ru": "Костанай"},
    "KZO": {"city_ru": "Кызылорда"}, "PPK": {"city_ru": "Петропавловск"}, 
    "PLX": {"city_ru": "Семей"}, "TDK": {"city_ru": "Талдыкорган"},
}

def get_city_name(iata, lang='ru'):
    return KAZAKHSTAN_AIRPORTS.get(iata, {}).get(f'city_{lang}', iata)

def parse_russian_date_string(date_str, year):
    month_map = {
        'янв': '01', 'фев': '02', 'мар': '03', 'апр': '04', 'май': '05', 'мая': '05', 'июн': '06',
        'июл': '07', 'авг': '08', 'сен': '09', 'окт': '10', 'ноя': '11', 'дек': '12'
    }
    cleaned_str = re.sub(r'[\s\xa0\u202f,;]', ' ', date_str).strip()
    parts = cleaned_str.split()
    if len(parts) >= 2:
        day = parts[0].zfill(2)
        month_abbr = parts[1].lower()[:3]
        if month_abbr in month_map:
            return datetime.strptime(f"{day}.{month_map[month_abbr]}.{year}", "%d.%m.%Y")
    return None

def calculate_duration_minutes(departure_dt, arrival_dt):
    if departure_dt is None or arrival_dt is None: return 0
    if arrival_dt < departure_dt:
        arrival_dt += timedelta(days=1)
    return max(int((arrival_dt - departure_dt).total_seconds() // 60), 0)

def apply_filters(driver):
    """Активирует фильтр 'Прямые рейсы'. Возвращает False, если фильтра нет."""
    try:
        # Ждем появления боковой панели фильтров
        filter_row = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, '[data-test-id="set-filter-row-0"]'))
        )
        # Проверяем, что это именно "Прямые рейсы"
        if "Прям" in filter_row.text:
            filter_row.click()
            print("✅ Фильтр 'Прямые рейсы' активирован.")
            time.sleep(5) # Ждем обновления результатов
            return True
        else:
            print("🛑 В списке фильтров нет 'Прямых рейсов'.")
            return False
    except (TimeoutException, NoSuchElementException):
        print("⚠️ Блок фильтров не найден.")
        return False

def expand_page_results(driver, max_tickets):
    """Прокручивает страницу до лимита или появления информера о конце прямых рейсов."""
    while True:
        # Проверка "совы" (информатор: "Убрали часть фильтров...")
        if driver.find_elements(By.CSS_SELECTOR, '[data-test-id="soft-tickets-informer"]'):
            print("🏁 Прямые рейсы закончились (появился мягкий информатор).")
            break

        tickets = driver.find_elements(By.CSS_SELECTOR, '.s__zW3z5TpW06UmiJLL.s__PXdjO739_Bkd8v0V')[1:]
        if len(tickets) >= max_tickets:
            print(f"✅ Достигнут лимит {max_tickets} билетов.")
            break
            
        try:
            more_button = driver.find_element(By.CSS_SELECTOR, '[data-test-id="pagination-button"] button')
            driver.execute_script("arguments[0].scrollIntoView();", more_button)
            time.sleep(2)
            more_button.click()
            time.sleep(4) # Время на подгрузку новых карточек
        except NoSuchElementException:
            print("🏁 Кнопка 'Показать ещё' отсутствует (все билеты на экране).")
            break

def scrape_aviasales(origin, dest, target_date_str, max_tickets=100):
    date_obj = datetime.strptime(target_date_str, "%d.%m.%Y")
    url_date = date_obj.strftime("%d%m")
    url = f"https://www.aviasales.kz/search/{origin}{url_date}{dest}1"
    
    options = Options()
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
    
    driver = webdriver.Chrome(options=options)
    driver.maximize_window()
    
    all_data = []
    try:
        driver.get(url)
        print(f"\n✈️ Проверка: {origin} -> {dest} на {target_date_str}")
        
        # Ожидание загрузки (билеты ИЛИ сообщение "Ничего не нашлось")
        try:
            WebDriverWait(driver, 35).until(
                EC.presence_of_element_located((
                    By.CSS_SELECTOR, '[data-test-id="search-results-items-list"], [data-test-id="results-no-tickets-informer"]'
                ))
            )
            time.sleep(3) # Даем экрану прорисоваться полностью
        except TimeoutException:
            print(f"❌ Тайм-аут загрузки страницы для {dest}.")
            return

        # 1. Проверка на "Ничего не нашлось" (грустный смайлик)
        if driver.find_elements(By.CSS_SELECTOR, '[data-test-id="results-no-tickets-informer"]'):
            print(f"⏭️ Скип: Билеты на {dest} отсутствуют в базе (информер 'Ничего не нашлось').")
            return

        # 2. Проверка и нажатие на чекбокс "Прямые рейсы"
        if not apply_filters(driver):
            print(f"⏭️ Скип: На этом направлении нет прямых рейсов.")
            return

        # 3. Раскрытие списка до упора или лимита
        expand_page_results(driver, max_tickets)
        
        # 4. Сбор данных
        items = driver.find_elements(By.CSS_SELECTOR, '.s__zW3z5TpW06UmiJLL.s__PXdjO739_Bkd8v0V')[1:]
        
        for item in items:
            # Если в списке встретили информатор (сову) — прекращаем парсинг текущего списка
            if item.find_elements(By.CSS_SELECTOR, '[data-test-id="soft-tickets-informer"]'):
                break

            try:
                price = int(re.sub(r'\D', '', item.find_element(By.CSS_SELECTOR, '[data-test-id="price"]').text))
                
                # Извлечение контейнеров времени
                dep_container = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__gjVoTtxX7ZMzYBtn')
                arr_container = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__F5NeIsYFcsKK6kFH')
                
                t_sel, d_sel = '[data-test-id="text"].s__Vrp7yzAEjVsaSSaI', '[data-test-id="text"].s__blfHd85SRkckOwBc'
                
                dep_time = dep_container.find_element(By.CSS_SELECTOR, t_sel).text
                dep_date_raw = dep_container.find_element(By.CSS_SELECTOR, d_sel).text
                arr_time = arr_container.find_element(By.CSS_SELECTOR, t_sel).text
                arr_date_raw = arr_container.find_element(By.CSS_SELECTOR, d_sel).text

                dep_dt = parse_russian_date_string(dep_date_raw, date_obj.year)
                arr_dt = parse_russian_date_string(arr_date_raw, date_obj.year)
                
                # Расчет длительности
                duration = 0
                if dep_dt and arr_dt:
                    d_t, a_t = datetime.strptime(dep_time, '%H:%M').time(), datetime.strptime(arr_time, '%H:%M').time()
                    duration = calculate_duration_minutes(dep_dt.replace(hour=d_t.hour, minute=d_t.minute), 
                                                        arr_dt.replace(hour=a_t.hour, minute=a_t.minute))
                
                airline = item.find_element(By.TAG_NAME, 'img').get_attribute('alt')
                
                all_data.append({
                    'Price': price, 'From': get_city_name(origin), 'To': get_city_name(dest),
                    'Dep_Date': dep_dt.strftime('%d.%m.%Y') if dep_dt else 'N/A',
                    'Dep_Time': dep_time, 'Arr_Time': arr_time, 'Airline': airline, 'Duration_Min': duration
                })
                if len(all_data) >= max_tickets: break
            except: continue
                
        # 5. Сохранение в вложенные папки
        if all_data:
            dir_name = f"06_05_day/{origin}"
            os.makedirs(dir_name, exist_ok=True)
            filename = f"{dir_name}/{origin}_{dest}_{date_obj.strftime('%Y%m%d')}.csv"
            pd.DataFrame(all_data).to_csv(filename, index=False, encoding='utf-8-sig')
            print(f"💾 Успешно сохранено {len(all_data)} строк в {filename}")

    finally:
        driver.quit()
        print(f"🔌 Сессия закрыта. Подготовка к следующему городу...")

if __name__ == '__main__':
    # START_CITY = 'NQZ'         # Вылет только из Астаны
    TARGET_DATE = '06.05.2026' # Укажите нужную дату
    
    print(f"🚀 Начало глобального поиска на {TARGET_DATE}")
    
    for START_CITY in KAZAKHSTAN_AIRPORTS.keys():  # Вылет только из Астаны
        for city_code in KAZAKHSTAN_AIRPORTS.keys():
            if city_code == START_CITY: continue
            
            scrape_aviasales(START_CITY, city_code, TARGET_DATE, max_tickets=100)
            
            # Пауза между городами для имитации поведения человека
            time.sleep(random.uniform(7, 12))

    print("\n🏁 Обработка всех городов завершена!")