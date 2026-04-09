from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import pandas as pd
from datetime import datetime, timedelta
import time
import re
import random

# 🇰🇿 Словарь крупнейших аэропортов Казахстана
KAZAKHSTAN_AIRPORTS = {
    "ALA": {"city_en": "Almaty", "city_ru": "Алматы", "airport": "Almaty International Airport"},
    "AKX": {"city_en": "Aktobe", "city_ru": "Актобе", "airport": "Aktobe International Airport"},
    "NQZ": {"city_en": "Astana", "city_ru": "Астана", "airport": "Astana Nursultan Nazarbayev International Airport"},
    "GUW": {"city_en": "Atyrau", "city_ru": "Атырау", "airport": "Atyrau International Airport"},
    "DZN": {"city_en": "Zhezkazgan", "city_ru": "Жезказган", "airport": "Zhezkazgan Airport"},
    "KGF": {"city_en": "Karaganda", "city_ru": "Караганда", "airport": "Karaganda Sary-Arka Airport"},
    "KOV": {"city_en": "Kokshetau", "city_ru": "Кокшетау", "airport": "Kokshetau Airport"},
    "KSN": {"city_en": "Kostanay", "city_ru": "Костанай", "airport": "Kostanay Airport"},
    "KZO": {"city_en": "Kyzylorda", "city_ru": "Кызылорда", "airport": "Kyzylorda Airport"},
    "PWQ": {"city_en": "Pavlodar", "city_ru": "Павлодар", "airport": "Pavlodar Airport"},
    "PPK": {"city_en": "Petropavlovsk", "city_ru": "Петропавловск", "airport": "Petropavlovsk Airport"},
    "PLX": {"city_en": "Semey", "city_ru": "Семей", "airport": "Semey Airport"},
    "TDK": {"city_en": "Taldykorgan", "city_ru": "Талдыкорган", "airport": "Taldykorgan Airport"},
    "DMB": {"city_en": "Taraz", "city_ru": "Тараз", "airport": "Taraz Airport (Aulie-Ata)"},
    "HSA": {"city_en": "Turkestan", "city_ru": "Туркестан", "airport": "Hazret Sultan International Airport"},
    "URA": {"city_en": "Oral", "city_ru": "Уральск", "airport": "Oral Ak Zhol Airport"},
    "UKK": {"city_en": "Oskemen", "city_ru": "Усть-Каменогорск", "airport": "Oskemen Airport"},
    "CIT": {"city_en": "Shymkent", "city_ru": "Шымкент", "airport": "Shymkent International Airport"},
    "SCO": {"city_en": "Aktau", "city_ru": "Актау", "airport": "Aktau International Airport"}
}

# --- Вспомогательные Функции ---

def get_city_name(iata_code, language='ru'):
    """Получает название города по коду IATA."""
    if iata_code in KAZAKHSTAN_AIRPORTS:
        return KAZAKHSTAN_AIRPORTS[iata_code][f'city_{language}']
    return iata_code

def parse_russian_date_string(date_str, url_year_part):
    """Конвертирует строку '30 окт, чт' в объект datetime."""
    month_map = {
        'янв': '01', 'фев': '02', 'мар': '03', 'апр': '04', 'май': '05', 'июн': '06',
        'июл': '07', 'авг': '08', 'сен': '09', 'окт': '10', 'ноя': '11', 'дек': '12'
    }
    cleaned_str = re.sub(r'[\s\xa0\u202f,;]', ' ', date_str).strip()
    parts = cleaned_str.split()
    
    if len(parts) >= 2:
        day = parts[0]
        month_abbr = parts[1].lower()
        
        if month_abbr in month_map:
            month = month_map[month_abbr]
            date_full_str = f"{day}.{month}.{url_year_part}"
            try:
                return datetime.strptime(date_full_str, "%d.%m.%Y")
            except ValueError:
                return None
    return None

def calculate_duration_minutes(departure_dt, arrival_dt):
    """Рассчитывает продолжительность полета в минутах, учитывая перелет через полночь."""
    # if departure_dt is None or arrival_dt is None:
    #     return 0
        
    # if arrival_dt.date() == departure_dt.date() and arrival_dt.time() <= departure_dt.time():
    #     arrival_dt += timedelta(days=1)
        
    # duration = arrival_dt - departure_dt
    # return int(duration.total_seconds() / 60)
    if departure_dt is None or arrival_dt is None:
        return 0
    if arrival_dt < departure_dt:
        arrival_dt += timedelta(days=1)
    return max(int((arrival_dt - departure_dt).total_seconds() // 60), 0)

# -----------------------------------------------------------------------------

def parse_aviasales_with_js(url, driver, current_search_time, expected_date):
    """Парсит данные с одной страницы, используя существующий driver."""
    
    # --- Извлечение IATA-кодов и года ---
    try:
        url_parts = url.split('/')[-1]
        origin_iata = url_parts[:3]
        destination_iata = url_parts[7:10]
        # url_year_part = "2025" 
        url_year_part = str(expected_date.year)
    except:
        return pd.DataFrame()
        
    city_from_name = get_city_name(origin_iata)
    city_to_name = get_city_name(destination_iata)

    # --- 1. Переход на новый URL ---
    driver.get(url)
    print(f"🌐 Переход: {city_from_name} ({origin_iata}) -> {city_to_name} ({destination_iata})")
    
    all_flights_data = []
    # current_search_time_formatted = current_search_time.strftime("%H:%M")
    current_search_time_formatted = current_search_time.strftime("%Y-%m-%d %H:%M")

    # 2. Ожидание Загрузки Данных
    try:
        wait = WebDriverWait(driver, 30)
        wait.until(
            EC.presence_of_element_located((By.CSS_SELECTOR, 'div[data-test-id="search-results-items-list"]'))
        )
        time.sleep(random.uniform(2, 4)) 
        print("✅ Результаты поиска загружены.")
    except Exception as e:
        print("❌ Ошибка загрузки (возможно, CAPTCHA). Возвращаем пустой DataFrame.")
        return pd.DataFrame()

    # --- 3. Сбор и Парсинг Данных ---
    flight_items = driver.find_elements(By.CSS_SELECTOR, '.s__zW3z5TpW06UmiJLL.s__PXdjO739_Bkd8v0V')[1:]
    print(f"Найдено рейсов: {len(flight_items)}")

    for item in flight_items:
        try:
            # 3.1. Цена
            price_text = item.find_element(By.CSS_SELECTOR, '[data-test-id="price"]').text
            price = int(re.sub(r'\D', '', price_text)) 

            # 3.2. Родительские Блоки
            dep_container = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__gjVoTtxX7ZMzYBtn')
            arr_container = item.find_element(By.CSS_SELECTOR, '.s__TPEe2f9fw2sce6Si.s__F5NeIsYFcsKK6kFH')
            
            TIME_SELECTOR = 'div.s__xagAwtdPFZoQEv9k.s__mXlqDaJeAG0HntKo.s__Vrp7yzAEjVsaSSaI[data-test-id="text"]'
            DATE_SELECTOR = 'div.s__SWoCP6V89bMo15td.s__uRnfhGiRypgq1l27.s__blfHd85SRkckOwBc[data-test-id="text"]'

            # 3.3. Извлечение Времени и Даты
            departure_time = dep_container.find_element(By.CSS_SELECTOR, TIME_SELECTOR).text
            departure_date_str_raw = dep_container.find_element(By.CSS_SELECTOR, DATE_SELECTOR).text
            arrival_time = arr_container.find_element(By.CSS_SELECTOR, TIME_SELECTOR).text
            arrival_date_str_raw = arr_container.find_element(By.CSS_SELECTOR, DATE_SELECTOR).text
            
            departure_dt_date_obj = parse_russian_date_string(departure_date_str_raw, url_year_part)
            arrival_dt_date_obj = parse_russian_date_string(arrival_date_str_raw, url_year_part)
            
            # 3.4. Расчет Продолжительности
            duration_minutes = 0
            departure_date_formatted = 'N/A'
            arrival_date_formatted = 'N/A'

            if departure_dt_date_obj and arrival_dt_date_obj:
                dep_time_obj = datetime.strptime(departure_time, '%H:%M').time()
                arr_time_obj = datetime.strptime(arrival_time, '%H:%M').time()
                
                departure_full_dt = departure_dt_date_obj.replace(hour=dep_time_obj.hour, minute=dep_time_obj.minute)
                arrival_full_dt = arrival_dt_date_obj.replace(hour=arr_time_obj.hour, minute=arr_time_obj.minute)
                
                duration_minutes = calculate_duration_minutes(departure_full_dt, arrival_full_dt)
                
                departure_date_formatted = departure_dt_date_obj.strftime('%d.%m.%Y')
                arrival_date_formatted = arrival_dt_date_obj.strftime('%d.%m.%Y')

            # 3.5. Авиалиния
            logo_container = item.find_element(By.CSS_SELECTOR, '.s__pmSHXdYUHO4DERDY.s__Rdnn5CO9eQAZyy9E')
            avia_line = logo_container.find_element(By.TAG_NAME, 'img').get_attribute('alt')
            
            # 3.6. Добавление в список
            all_flights_data.append({
                'Price': price,
                'From': city_from_name,
                'To': city_to_name,
                'curr_date': current_search_time_formatted,
                'departure_date': departure_date_formatted,
                'arrival_date': arrival_date_formatted,
                'departure_time': departure_time,
                'arrival_time': arrival_time,
                'avia_line': avia_line,
                'duration': duration_minutes
            })
            
        except Exception:
            continue

    # --- 4. Финальная Обработка (только для текущего DF) ---
    df = pd.DataFrame(all_flights_data)
    if not df.empty:
        # Нормализация для time_interval
        normalized_current_time = current_search_time.replace(hour=0, minute=0, second=0, microsecond=0) 
        
        df['departure_datetime'] = pd.to_datetime(
            df['departure_date'] + ' ' + df['departure_time'], 
            format='%d.%m.%Y %H:%M', 
            errors='coerce'
        )
        
        df['time_interval'] = (
            df['departure_datetime'].dt.normalize() - normalized_current_time
        ).dt.days
        
        df['is_weekends'] = df['departure_datetime'].dt.dayofweek.isin([5, 6])
        
        final_cols = [
            'Price', 'From', 'To', 'curr_date', 'departure_date', 'arrival_date', 
            'departure_time', 'arrival_time', 'avia_line', 'duration',
            'is_weekends', 'time_interval'
        ]
        df_final = df[final_cols].copy()
        
        return df_final
    else:
        return pd.DataFrame()

# -----------------------------------------------------------------------------

## 🗓️ Функция для Парсинга Целого Месяца (Оптимизированная и Сохраняющая по Дням)

def run_monthly_scrape(base_url, start_date_str, days_to_scrape):
    """
    Генерирует URL-адреса, переиспользует браузер и сохраняет отдельный CSV для каждой даты.
    """
    
    # 1. Извлечение параметров
    try:
        iata_and_tail = base_url.split('/')[-1]
        origin_iata = iata_and_tail[:3]
        destination_tail = iata_and_tail[7:] 
        base_url_prefix = base_url.rsplit('/', 1)[0] + '/'
        
        start_date = datetime.strptime(start_date_str, "%d.%m.%Y")
    except Exception as e:
        print(f"❌ Ошибка форматирования URL или даты: {e}")
        return pd.DataFrame()

    print("🚀 Начинаем инициализацию браузера (однократно)...")
    
    # --- ИНИЦИАЛИЗАЦИЯ БРАУЗЕРА ПЕРЕД ЦИКЛОМ ---
    options = Options()
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option('useAutomationExtension', False)
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
    driver = webdriver.Chrome(options=options)
    driver.maximize_window()
    # ---------------------------------------------
    
    current_search_time = datetime.now()
    total_files_saved = 0
    
    try:
        for i in range(days_to_scrape):
            current_date = start_date + timedelta(days=i)
            date_part = current_date.strftime("%d%m")
            new_url = f"{base_url_prefix}{origin_iata}{date_part}{destination_tail}"
            
            print(f"\n--- Парсинг данных для даты: {current_date.strftime('%d.%m.%Y')} ({i + 1}/{days_to_scrape}) ---")
            
            # Запуск функции парсинга с передачей активного driver
            # df_new_data = parse_aviasales_with_js(new_url, driver, current_search_time) 
            df_new_data = parse_aviasales_with_js(new_url, driver, current_search_time, current_date)

            # --- ⚠️ КЛЮЧЕВОЕ ИЗМЕНЕНИЕ: Сохранение данных в отдельный файл для каждого дня ---
            if not df_new_data.empty:
                file_date_str = current_date.strftime("%Y%m%d")
                
                # Имя файла: ALA-NQZ_20251030.csv
                output_filename = f"{origin_iata}-{destination_tail[:3]}_{file_date_str}.csv"
                df_new_data.to_csv(output_filename, index=False, encoding='utf-8')
                
                print(f"🎉 Сохранено {len(df_new_data)} записей в файл: {output_filename}")
                total_files_saved += 1
            else:
                print("🛑 Не удалось собрать данные для этой даты. Файл не создан.")
            # ------------------------------------------------------------------------------------
            
            # ⚠️ Пауза остается ОБЯЗАТЕЛЬНОЙ!
            pause_time = random.uniform(10, 20)
            print(f"💤 Пауза {pause_time:.1f} секунд перед следующим запросом...")
            time.sleep(pause_time) 
            
    except Exception as e:
        print(f"\n🛑 Критическая ошибка в цикле: {e}")
        
    finally:
        # --- ЗАКРЫТИЕ БРАУЗЕРА ПОСЛЕ ЦИКЛА ---
        driver.quit()
        print(f"\n✅ Завершено. Браузер закрыт. Всего сохранено файлов: {total_files_saved}")
        # --------------------------------------

# -----------------------------------------------------------------------------

if __name__ == '__main__':
    for i in KAZAKHSTAN_AIRPORTS.keys():
        if i == 'NQZ':
            continue
        # --- Ваши входные данные ---
        # Маршрут: АЛМАТЫ (ALA) -> АСТАНА (NQZ). Дата 30.10.2025
        base_url = f"https://www.aviasales.kz/search/NQZ0111{i}1" 
        start_date_string = datetime.now().strftime("%d.%m.%Y")
        days_to_scrape = 30

        # Запуск цикла парсинга
        run_monthly_scrape(base_url, start_date_string, days_to_scrape)