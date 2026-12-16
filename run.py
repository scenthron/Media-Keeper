import os
import sys
import hashlib
import shutil
import subprocess

# ==================================================================================
# НАСТРОЙКИ ОКРУЖЕНИЯ И СБОРЩИКА
# ==================================================================================

REQUIRED_PY = (3, 11)
ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(ROOT_DIR, 'venv')
REQ_FILE = os.path.join(ROOT_DIR, 'requirements.txt')
REQ_DEV_FILE = os.path.join(ROOT_DIR, 'requirements-dev.txt')
REQ_STAMP = os.path.join(VENV_DIR, '.requirements.sha256')
VENV_PY = os.path.join(VENV_DIR, 'Scripts', 'python.exe') if os.name == 'nt' else os.path.join(VENV_DIR, 'bin', 'python')
PY_DOWNLOAD_URL = 'https://www.python.org/downloads/release/python-3119/'

SOURCE_DIR_NAME = 'src'
IGNORE_DIRS = {'docs', 'manuals', '__pycache__', '.git', '.idea', 'assets', 'logs', '.mediakeeper'}

REQ_VER_STR = f"{REQUIRED_PY[0]}.{REQUIRED_PY[1]}"


def fail(message):
    print(f"\n[ОШИБКА] {message}\n")
    if sys.stdin and sys.stdin.isatty():
        try:
            input("Нажмите Enter, чтобы закрыть окно...")
        except Exception:
            pass
    sys.exit(1)


def python_version_of(exe):
    try:
        out = subprocess.run(
            [exe, '-c', 'import sys; print(sys.version_info[0], sys.version_info[1])'],
            capture_output=True, text=True, timeout=30
        )
        if out.returncode == 0:
            major, minor = out.stdout.split()
            return int(major), int(minor)
    except Exception:
        pass
    return None


def find_required_python():
    if sys.version_info[:2] == REQUIRED_PY:
        return sys.executable

    candidates = []
    if os.name == 'nt':
        try:
            out = subprocess.run(
                ['py', f'-{REQ_VER_STR}', '-c', 'import sys; print(sys.executable)'],
                capture_output=True, text=True, timeout=30
            )
            if out.returncode == 0 and out.stdout.strip():
                candidates.append(out.stdout.strip())
        except Exception:
            pass
        folder = f"Python{REQUIRED_PY[0]}{REQUIRED_PY[1]}"
        for base in (os.environ.get('LOCALAPPDATA', ''), os.environ.get('ProgramFiles', ''), 'C:\\'):
            if base:
                candidates.append(os.path.join(base, 'Programs', 'Python', folder, 'python.exe'))
                candidates.append(os.path.join(base, folder, 'python.exe'))
    else:
        candidates.append(shutil.which(f'python{REQ_VER_STR}') or '')

    for exe in candidates:
        if exe and os.path.isfile(exe) and python_version_of(exe) == REQUIRED_PY:
            return exe
    return None


def is_inside_project_venv():
    return os.path.normcase(os.path.abspath(sys.prefix)) == os.path.normcase(os.path.abspath(VENV_DIR))


def read_venv_cfg():
    cfg = {}
    cfg_path = os.path.join(VENV_DIR, 'pyvenv.cfg')
    if os.path.isfile(cfg_path):
        with open(cfg_path, 'r', encoding='utf-8') as f:
            for line in f:
                if '=' in line:
                    key, value = line.split('=', 1)
                    cfg[key.strip().lower()] = value.strip()
    return cfg


def venv_command(args, extra_env=None):
    # Windows: запускаем базовый python.exe напрямую, а не через переходник venv\Scripts\python.exe.
    # Переходник блокируется антивирусами (360 Total Security и др.): нет доступа к %TEMP%, падает загрузка DLL.
    # __PYVENV_LAUNCHER__ — тот же механизм, которым сам переходник активирует окружение.
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    if os.name == 'nt':
        cfg = read_venv_cfg()
        base = cfg.get('executable') or os.path.join(cfg.get('home', ''), 'python.exe')
        if base and os.path.isfile(base):
            env['__PYVENV_LAUNCHER__'] = VENV_PY
            return [base] + args, env
    return [VENV_PY] + args, env


def venv_version():
    version = read_venv_cfg().get('version', '')
    parts = version.split('.')
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        return int(parts[0]), int(parts[1])
    return None


def install_pip_into_venv(base_python):
    bundled = os.path.join(os.path.dirname(base_python), 'Lib', 'ensurepip', '_bundled')
    wheels = [f for f in os.listdir(bundled) if f.startswith('pip-') and f.endswith('.whl')] if os.path.isdir(bundled) else []
    if not wheels:
        return False
    pip_wheel = os.path.join(bundled, sorted(wheels)[-1])
    cmd, env = venv_command(
        ['-m', 'pip', 'install', '--no-index', '--find-links', bundled, 'pip', 'setuptools'],
        extra_env={'PYTHONPATH': pip_wheel}
    )
    return subprocess.run(cmd, env=env).returncode == 0


def ensure_venv():
    if os.path.isfile(VENV_PY) and os.path.isfile(os.path.join(VENV_DIR, '.bootstrap_ok')):
        if venv_version() == REQUIRED_PY:
            return
        print(f"[ENV] Найдено окружение venv на другой версии Python. Пересоздаю под Python {REQ_VER_STR}...")
        shutil.rmtree(VENV_DIR, ignore_errors=True)
    elif os.path.exists(VENV_DIR):
        print("[ENV] Папка venv повреждена или не достроена. Пересоздаю...")
        shutil.rmtree(VENV_DIR, ignore_errors=True)

    base_python = find_required_python()
    if not base_python:
        fail(
            f"Не найден Python {REQ_VER_STR}, необходимый для запуска Media Keeper.\n"
            f"Текущий интерпретатор: Python {sys.version_info[0]}.{sys.version_info[1]} ({sys.executable}).\n"
            f"Установите Python {REQ_VER_STR} (64-bit) отсюда: {PY_DOWNLOAD_URL}\n"
            f"При установке отметьте галочку 'py launcher', затем снова запустите run.py."
        )

    print(f"[ENV] Создаю виртуальное окружение: {VENV_DIR}")
    print(f"[ENV] Базовый интерпретатор: {base_python}")
    result = subprocess.run([base_python, '-m', 'venv', '--without-pip', VENV_DIR])
    if result.returncode != 0 or not os.path.isfile(VENV_PY):
        fail("Не удалось создать виртуальное окружение venv.")

    print("[ENV] Установка pip в виртуальное окружение...")
    if not install_pip_into_venv(base_python):
        fail("Не удалось установить pip в виртуальное окружение. Проверьте, не блокирует ли антивирус папку проекта.")

    with open(os.path.join(VENV_DIR, '.bootstrap_ok'), 'w', encoding='utf-8') as f:
        f.write(base_python)


def file_sha256(paths):
    h = hashlib.sha256()
    for path in paths:
        if os.path.isfile(path):
            with open(path, 'rb') as f:
                h.update(f.read())
    return h.hexdigest()


def ensure_requirements():
    if not os.path.isfile(REQ_FILE):
        print("[ENV] requirements.txt не найден, установка зависимостей пропущена.")
        return

    target_req = REQ_DEV_FILE if os.path.isfile(REQ_DEV_FILE) else REQ_FILE
    req_hash = file_sha256([REQ_FILE, REQ_DEV_FILE])
    if os.path.isfile(REQ_STAMP):
        with open(REQ_STAMP, 'r', encoding='utf-8') as f:
            if f.read().strip() == req_hash:
                return

    print(f"[ENV] Установка зависимостей из {os.path.basename(target_req)} (первый запуск может занять несколько минут)...")
    cmd, env = venv_command(['-m', 'pip', 'install', '--upgrade', 'pip'])
    subprocess.run(cmd, env=env)
    cmd, env = venv_command(['-m', 'pip', 'install', '-r', target_req])
    result = subprocess.run(cmd, env=env)
    if result.returncode != 0:
        fail("Не удалось установить зависимости. Проверьте подключение к интернету и сообщения pip выше.")

    with open(REQ_STAMP, 'w', encoding='utf-8') as f:
        f.write(req_hash)
    print("[ENV] Зависимости установлены.")


def bootstrap():
    if not is_inside_project_venv():
        ensure_venv()
        print(f"[ENV] Перезапуск внутри виртуального окружения...")
        cmd, env = venv_command([os.path.abspath(__file__)] + sys.argv[1:])
        result = subprocess.run(cmd, env=env)
        sys.exit(result.returncode)

    if sys.version_info[:2] != REQUIRED_PY:
        fail(f"Окружение venv работает на Python {sys.version_info[0]}.{sys.version_info[1]}, требуется {REQ_VER_STR}. Удалите папку venv и запустите run.py снова.")

    ensure_requirements()


def run_unit_tests(src_path):
    print(f"\n==========================================")
    print(f"   RUNNING AUTO-TESTS (unittest)          ")
    print(f"==========================================")

    import unittest
    sys.path.insert(0, src_path)

    test_dir = os.path.join(src_path, 'tests')
    suite = unittest.defaultTestLoader.discover(start_dir=test_dir)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    if not result.wasSuccessful():
        print(f"\n[CRITICAL ERROR] Auto-tests failed!")
        print(f"Application start aborted to prevent data loss.")
        print(f"==========================================\n")
        return False

    print(f"==========================================")
    print(f"   AUTO-TESTS PASSED SUCCESSFULLY (OK)    ")
    print(f"==========================================\n")
    return True


def main():
    src_path = os.path.join(ROOT_DIR, SOURCE_DIR_NAME)

    print(f"==========================================")
    print(f"   MEDIA KEEPER BUILDER (Recursive)      ")
    print(f"==========================================")

    if not os.path.exists(src_path):
        fail(f"Папка '{SOURCE_DIR_NAME}' не найдена!")

    stats = {'init_created': 0}

    for current_root, dirs, files in os.walk(src_path):
        dirs[:] = [d for d in dirs if d not in IGNORE_DIRS]

        if current_root != src_path:
            init_path = os.path.join(current_root, '__init__.py')
            if not os.path.exists(init_path):
                try:
                    with open(init_path, 'w') as f: pass
                    stats['init_created'] += 1
                except: pass

    print(f"\n==========================================")
    print(f"   INITs created: {stats['init_created']}")
    print(f"==========================================")

    if not run_unit_tests(src_path):
        fail("Автотесты не пройдены, запуск приложения отменен.")

    main_script_path = os.path.join(src_path, 'main.py')
    if os.path.exists(main_script_path):
        print(f"\n🚀 Автозапуск: {main_script_path} ...\n")
        try:
            cmd, env = venv_command(['-u', main_script_path])
            env["PYTHONUNBUFFERED"] = "1"
            subprocess.run(cmd, env=env, cwd=ROOT_DIR)
        except Exception as e:
            print(f"[CRASH] Не удалось запустить приложение: {e}")
    else:
        print(f"[WARN] Файл {main_script_path} не найден, запуск невозможен.")


if __name__ == "__main__":
    bootstrap()
    main()
