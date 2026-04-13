import pandas as pd
import glob
import os

def merge_flight_reports(base_dir="06_05_day", output_name="FINAL_COMBINED_REPORT_06_05.csv"):
    # 1. Используем паттерн '**/*.csv' для рекурсивного поиска во всех подпапках
    # Это найдет файлы типа one_day/URA/URA_SCO_20260422.csv и т.д.
    search_pattern = os.path.join(base_dir, "**", "*.csv")
    
    # recursive=True позволяет искать глубже чем на один уровень
    all_files = glob.glob(search_pattern, recursive=True)
    
    if not all_files:
        print(f"❌ Файлы не найдены в папке {base_dir}. Проверьте путь.")
        return

    print(f"📂 Найдено файлов для объединения: {len(all_files)}")
    
    li = []
    for filename in all_files:
        try:
            # Читаем CSV. Используем utf-8-sig для корректного отображения кириллицы
            df = pd.read_csv(filename, index_col=None, header=0, encoding='utf-8-sig')
            
            # Полезно добавить колонку с именем файла, чтобы знать источник данных
            # df['source_file'] = os.path.basename(filename)
            
            li.append(df)
            print(f"✅ Прочитан: {filename}")
        except Exception as e:
            print(f"⚠️ Ошибка при чтении {filename}: {e}")

    # 3. Склеиваем всё в одну таблицу
    if li:
        frame = pd.concat(li, axis=0, ignore_index=True)
        
        # Удаляем дубликаты
        initial_count = len(frame)
        frame.drop_duplicates(inplace=True)
        
        # 4. Сохраняем финальный результат
        frame.to_csv(output_name, index=False, encoding='utf-8-sig')
        
        print("\n" + "="*30)
        print(f"📊 Обработано папок: {len(next(os.walk(base_dir))[1])}")
        print(f"💎 Итого строк в отчете: {len(frame)} (удалено {initial_count - len(frame)} дублей)")
        print(f"💾 Файл сохранен: {output_name}")
        print("="*30)
    else:
        print("ℹ️ Нет данных для объединения.")

if __name__ == "__main__":
    # Запускаем, указывая папку 'one_day' как начальную точку
    merge_flight_reports("06_05_day")