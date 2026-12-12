"""
Общий разбор типовых ошибок FFmpeg (stderr и коды возврата Windows/POSIX).
"""

from typing import Optional


def parse_ffmpeg_error_detail(
    stderr_lines: list[str],
    returncode: Optional[int] = None,
    is_ru: bool = True,
) -> str:
    """Выделяет понятную причину сбоя из вывода stderr или кода возврата FFmpeg."""
    for line in reversed(stderr_lines):
        if "permission denied" in line.lower():
            if is_ru:
                return (
                    f"Нет прав на запись файла (Permission denied).\n"
                    f"Детали: {line}\n"
                    f"Проверьте права доступа и уровень целостности папки приложения (icacls: при «Низком обязательном уровне»/Low Mandatory Level выполните сброс прав), "
                    f"не открыт ли файл в другой программе и не блокирует ли запись антивирус."
                )
            return (
                f"Permission denied while writing the file.\n"
                f"Details: {line}\n"
                f"Check write permissions and folder integrity level (icacls: reset permissions if Low Mandatory Level is set), "
                f"make sure the file is not in use, and verify antivirus exclusions."
            )

    if returncode in (-1073741502, 3221225794):
        if is_ru:
            return (
                "FFmpeg не смог инициализировать системные библиотеки (код 0xC0000142 / STATUS_DLL_INIT_FAILED).\n"
                "Проверьте, не стоит ли на папке приложения метка «Низкий обязательный уровень» (Low Mandatory Level) "
                "и не блокирует ли запуск антивирус/песочница."
            )
        return (
            "FFmpeg failed to initialize system libraries (code 0xC0000142 / STATUS_DLL_INIT_FAILED).\n"
            "Check if the application folder has a Low Mandatory Level integrity label "
            "or if an antivirus/sandbox is blocking execution."
        )

    if returncode in (-13, 4294967283):
        if is_ru:
            return (
                "Нет прав на запись файла (код -13 / EACCES / Permission denied).\n"
                "Проверьте права доступа и уровень целостности папки приложения (icacls), "
                "не занят ли файл другой программой и не блокирует ли запись антивирус."
            )
        return (
            "Permission denied while writing the file (code -13 / EACCES).\n"
            "Check write permissions and folder integrity level (icacls), "
            "make sure the file is not in use, and verify antivirus exclusions."
        )

    return ""
