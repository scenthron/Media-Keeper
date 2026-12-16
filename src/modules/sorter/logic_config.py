
import os
import configparser
import logging
from config import APP_DESIGN


def get_sort_options(is_ru: bool = True) -> list[tuple[str, str]]:
    """Единый список режимов сортировки файлов в Сортировщике."""
    return [
        ("name_asc", "Имя (А-Я)" if is_ru else "Name (A-Z)"),
        ("name_desc", "Имя (Я-А)" if is_ru else "Name (Z-A)"),
        ("type_asc", "Тип файла" if is_ru else "File Type"),
        ("size_desc", "Размер (По убыванию)" if is_ru else "Size (Large to Small)"),
        ("size_asc", "Размер (По возрастанию)" if is_ru else "Size (Small to Large)"),
        ("mtime_desc", "Дата изменения (Новые)" if is_ru else "Date Modified (Newest)"),
        ("mtime_asc", "Дата изменения (Старые)" if is_ru else "Date Modified (Oldest)"),
        ("ctime_desc", "Дата создания (Новые)" if is_ru else "Date Created (Newest)"),
        ("ctime_asc", "Дата создания (Старые)" if is_ru else "Date Created (Oldest)"),
    ]


class ConfigManager:
    DEFAULT_CONFIG = {
        "path_unsort": "", # Empty by default for safety
        "path_sort": "",
        "path_todel": "",
        "max_nesting_depth": 5,
        "scan_subfolders": True, 
        "filter_mode": "include",
        "filter_extensions": "", 
        "affix_mode": "prefix",
        "affix_separator": "_",
        "affix_text": "<Work>, <Family>, <Humor>, <%date_%time>",
        "temp_roots": "",
        "sort_type": "type_asc",
        "session_loop": False,
        "session_segment_view": False,
        "auto_collapse_groups": True,
        "pagination_size": 1000,
        "list_view_delay": 0.0,
        "hover_delay": 0.4,
        "hover_popup_w": 640,
        "hover_popup_h": 520,
        "view_mode": 0,
        "use_directml": False
    }
    
    @staticmethod
    def get_config_path():
        from logic_paths import get_app_data_dir
        return os.path.join(get_app_data_dir(), "settings.ini")

    @staticmethod
    def get_base_dir():
        from logic_paths import get_app_data_dir
        return os.path.dirname(get_app_data_dir())

    @staticmethod
    def load(sync_appcontext=True):
        config = ConfigManager.DEFAULT_CONFIG.copy()
        path = ConfigManager.get_config_path()
        logging.info(f"Загрузка конфигурации из файла: {path}")
        
        if os.path.exists(path):
            cp = configparser.ConfigParser(interpolation=None)
            try:
                cp.read(path, encoding='utf-8')
                if "Main" in cp:
                    for k, v in cp["Main"].items():
                        if k in config:
                            if k == "scan_subfolders":
                                config[k] = (v.lower() == "true")
                            elif k in ("max_nesting_depth", "pagination_size", "view_mode", "hover_popup_w", "hover_popup_h"):
                                try: 
                                    config[k] = int(v)
                                except ValueError: 
                                    config[k] = ConfigManager.DEFAULT_CONFIG.get(k, 0)
                                    logging.warning(f"Некорректное значение для '{k}' в settings.ini: '{v}'. Используется значение по умолчанию {config[k]}.")
                            elif k == "hover_delay":
                                try: 
                                    config[k] = float(v)
                                except ValueError: 
                                    config[k] = 0.25
                            elif k == "list_view_delay":
                                try:
                                    config[k] = float(v)
                                except ValueError:
                                    config[k] = 0.0
                            elif k == "session_loop":
                                config[k] = (v.lower() == "true")
                            elif k == "use_directml":
                                config[k] = (v.lower() == "true")
                            elif k == "session_all_videos_active":
                                config[k] = (v.lower() == "true")
                            elif k == "session_segment_view":
                                config[k] = (v.lower() == "true")
                            elif k == "auto_collapse_groups":
                                config[k] = (v.lower() == "true")
                            elif k == "pagination_size":
                                try:
                                    config[k] = int(v)
                                except ValueError:
                                    config[k] = 1000
                            else:
                                config[k] = v
                
                # Если у пользователя старая версия конфига, применяем новую по умолчанию
                if not cp.has_option("Main", "auto_collapse_groups"):
                    config["auto_collapse_groups"] = True
                if not cp.has_option("Main", "pagination_size"):
                    config["pagination_size"] = 1000
                
                # Загружаем другие секции (например, переопределения горячих клавиш)
                for section in cp.sections():
                    if section.lower().startswith("hotkeys_"):
                        scope = section[len("hotkeys_"):].lower()
                        config[f"hotkeys_{scope}"] = dict(cp[section])
                        
                logging.info("Файл settings.ini успешно загружен и обработан.")
            except Exception as e:
                logging.error(f"Ошибка при чтении settings.ini: {e}", exc_info=True)
        else:
            logging.warning("Файл settings.ini не найден. Будут использованы настройки по умолчанию.")
        
        # Reset paths if they don't exist instead of creating them
        for k in ["path_unsort", "path_sort", "path_todel"]:
            if config[k] and not os.path.exists(config[k]):
                logging.warning(f"Директория из конфигурации не существует и будет сброшена: {config[k]}")
                config[k] = ""
        
        # Clean up temp_roots
        if config.get("temp_roots"):
            valid = []
            for p in config["temp_roots"].split("|"):
                p = p.strip()
                if p and os.path.exists(p):
                    valid.append(p)
            config["temp_roots"] = "|".join(valid)
            
        return config

    @staticmethod
    def save(config):
        
        path = ConfigManager.get_config_path()
        logging.info(f"Сохранение конфигурации в файл: {path}")
        cp = configparser.ConfigParser(interpolation=None)
        old_path_unsort = ""
        if os.path.exists(path):
            try:
                cp.read(path, encoding='utf-8')
                if "Main" in cp and "path_unsort" in cp["Main"]:
                    old_path_unsort = cp["Main"]["path_unsort"]
            except Exception as e:
                logging.error(f"Ошибка чтения settings.ini перед сохранением: {e}")
                
        # Пользователь попросил не сбрасывать галочку "учитывать подпапки" при смене папки
        new_path_unsort = config.get("path_unsort", "")
        if old_path_unsort != new_path_unsort:
            logging.info(f"Входящая папка изменилась ('{old_path_unsort}' -> '{new_path_unsort}'). Настройка scan_subfolders сохранена по запросу пользователя.")
        
        # Разделяем основные настройки и секции горячих клавиш
        main_settings = {}
        hotkeys_sections = {}
        
        for k, v in config.items():
            if k.startswith("hotkeys_"):
                scope = k[len("hotkeys_"):]
                if isinstance(v, dict) and v:
                    hotkeys_sections[f"Hotkeys_{scope}"] = v
            else:
                main_settings[k] = v
                
        # Очистим старые секции горячих клавиш из файла
        for s in list(cp.sections()):
            if s.lower().startswith("hotkeys_"):
                cp.remove_section(s)
                
        cp["Main"] = {k: str(v) for k, v in main_settings.items()}
        
        for section_name, section_dict in hotkeys_sections.items():
            cp[section_name] = {k: str(v) for k, v in section_dict.items()}
            
        try:
            with open(path, 'w', encoding='utf-8') as f:
                cp.write(f)
            logging.info("Конфигурация успешно сохранена.")
        except Exception as e:
            logging.error(f"Ошибка при сохранении settings.ini: {e}", exc_info=True)

