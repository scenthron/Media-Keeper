"""Схема SQLite `.mkdb`, версионирование, авто-миграции и транзакционный репозиторий."""

import json
import os
import shutil
import socket
import sqlite3
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from config import APP_VERSION
from utils_io import ensure_long_path, safe_path_exists

CURRENT_SCHEMA_VERSION = 1
MAX_PC_ROOTS_HISTORY = 5

DEFAULT_TAG_GROUPS = [
    ("g_season", "Настроение / Сезон", "#f59e0b", 1, 1, "🌞"),
    ("g_people", "Люди", "#ec4899", 2, 1, "👪"),
    ("g_places", "Места", "#10b981", 3, 1, "🏖"),
    ("g_events", "События и темы", "#3b82f6", 4, 0, "🎉"),
]

DEFAULT_TAGS = [
    ("t_summer", "g_season", None, "Лето", "🌞", "background:#d97706"),
    ("t_winter", "g_season", None, "Зима", "⛄", "background:#0284c7"),
    ("t_autumn", "g_season", None, "Осень", "🍁", "background:#b45309"),
    ("t_spring", "g_season", None, "Весна", "🌸", "background:#16a34a"),
]


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def get_system_pc_name() -> str:
    """Возвращает системное имя текущего ПК."""
    return socket.gethostname() or os.environ.get("COMPUTERNAME") or "UNKNOWN-PC"


class SchemaVersionError(RuntimeError):
    """Исключение при несовместимой версии `.mkdb` (файл новее программы)."""


class KnowledgeBaseDB:
    """Транзакционный репозиторий для работы с одним файлом `.mkdb`."""

    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        self._ensure_initialized()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(ensure_long_path(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _ensure_initialized(self) -> None:
        is_new = not safe_path_exists(self.db_path)
        if is_new:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with self._connect() as conn:
            if is_new:
                self._create_v1_schema(conn)
                self._seed_defaults(conn)
            else:
                self._check_and_migrate(conn)

    def _create_v1_schema(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pc_roots (
                pc_id TEXT PRIMARY KEY,
                pc_system_name TEXT NOT NULL,
                pc_alias TEXT NOT NULL,
                roots_json TEXT NOT NULL DEFAULT '[]',
                last_used_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS directories (
                dir_id INTEGER PRIMARY KEY AUTOINCREMENT,
                pc_id TEXT NOT NULL,
                dir_path TEXT NOT NULL,
                UNIQUE(pc_id, dir_path)
            );

            CREATE TABLE IF NOT EXISTS files (
                uuid TEXT PRIMARY KEY,
                md5 TEXT,
                fast_hash TEXT,
                size INTEGER NOT NULL DEFAULT 0,
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                duration_sec REAL NOT NULL DEFAULT 0,
                mime_type TEXT NOT NULL DEFAULT 'other',
                ext TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL,
                last_seen_pc TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                rating INTEGER NOT NULL DEFAULT 0 CHECK (rating BETWEEN 0 AND 5),
                event_year TEXT NOT NULL DEFAULT '',
                event_month TEXT NOT NULL DEFAULT '',
                event_day TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                file_modified_at TEXT NOT NULL DEFAULT '',
                media_taken_at TEXT NOT NULL DEFAULT '',
                thumbnail_blob BLOB,
                added_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS file_locations (
                file_uuid TEXT NOT NULL,
                pc_id TEXT NOT NULL,
                dir_id INTEGER NOT NULL,
                filename TEXT NOT NULL,
                PRIMARY KEY (file_uuid, pc_id),
                FOREIGN KEY (file_uuid) REFERENCES files(uuid) ON DELETE CASCADE,
                FOREIGN KEY (dir_id) REFERENCES directories(dir_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tag_groups (
                uuid TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL DEFAULT '#3b82f6',
                sort_order INTEGER NOT NULL DEFAULT 0,
                is_system INTEGER NOT NULL DEFAULT 0,
                collapsed INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS tag_subgroups (
                uuid TEXT PRIMARY KEY,
                group_uuid TEXT NOT NULL,
                name TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '',
                color TEXT NOT NULL DEFAULT '#9ca3af',
                sort_order INTEGER NOT NULL DEFAULT 0,
                collapsed INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (group_uuid) REFERENCES tag_groups(uuid) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tags (
                uuid TEXT PRIMARY KEY,
                group_uuid TEXT NOT NULL,
                subgroup_uuid TEXT,
                name TEXT NOT NULL,
                icon TEXT NOT NULL DEFAULT '',
                style TEXT NOT NULL DEFAULT 'background:#2563eb',
                FOREIGN KEY (group_uuid) REFERENCES tag_groups(uuid) ON DELETE CASCADE,
                FOREIGN KEY (subgroup_uuid) REFERENCES tag_subgroups(uuid) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS file_tags (
                file_uuid TEXT NOT NULL,
                tag_uuid TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (file_uuid, tag_uuid),
                FOREIGN KEY (file_uuid) REFERENCES files(uuid) ON DELETE CASCADE,
                FOREIGN KEY (tag_uuid) REFERENCES tags(uuid) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS saved_filters (
                uuid TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                query_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS action_log (
                uuid TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                action_type TEXT NOT NULL,
                summary TEXT NOT NULL,
                payload_json TEXT NOT NULL DEFAULT '{}',
                undone INTEGER NOT NULL DEFAULT 0
            );

            CREATE INDEX IF NOT EXISTS idx_files_md5 ON files(md5);
            CREATE INDEX IF NOT EXISTS idx_files_size ON files(size);
            CREATE INDEX IF NOT EXISTS idx_files_added ON files(added_at);
            """
        )
        conn.execute("PRAGMA user_version = 1;")
        meta_rows = [
            ("schema_version", str(CURRENT_SCHEMA_VERSION)),
            ("app_version", APP_VERSION),
            ("db_name", os.path.splitext(os.path.basename(self.db_path))[0]),
            ("description", ""),
            ("created_at", _now_iso()),
        ]
        conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?);", meta_rows)

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        for gid, name, color, order, is_sys, icon in DEFAULT_TAG_GROUPS:
            conn.execute(
                "INSERT OR IGNORE INTO tag_groups(uuid, name, icon, color, sort_order, is_system, collapsed) VALUES (?, ?, ?, ?, ?, ?, 0);",
                (gid, name, icon, color, order, is_sys),
            )
        for tid, gid, sgid, name, icon, style in DEFAULT_TAGS:
            conn.execute(
                "INSERT OR IGNORE INTO tags(uuid, group_uuid, subgroup_uuid, name, icon, style) VALUES (?, ?, ?, ?, ?, ?);",
                (tid, gid, sgid, name, icon, style),
            )
        pc_sys = get_system_pc_name()
        self._upsert_pc_root_conn(conn, pc_sys, pc_sys, [])

    def _check_and_migrate(self, conn: sqlite3.Connection) -> None:
        ver_row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version';").fetchone()
        if ver_row is None:
            # Инициализация новой пустой таблицы, если файл был пуст
            self._create_v1_schema(conn)
            self._seed_defaults(conn)
            return
        file_ver = int(ver_row["value"])
        if file_ver > CURRENT_SCHEMA_VERSION:
            raise SchemaVersionError(
                f"База данных создана в более новой версии схемы (v{file_ver} > v{CURRENT_SCHEMA_VERSION}). Обновите программу."
            )
        if file_ver < CURRENT_SCHEMA_VERSION:
            bak_path = f"{self.db_path}.v{file_ver}.bak"
            shutil.copy2(ensure_long_path(self.db_path), ensure_long_path(bak_path))
            # Будущие шаги миграции v1 -> v2 -> ...
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?);",
                (str(CURRENT_SCHEMA_VERSION),),
            )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('app_version', ?);",
            (APP_VERSION,),
        )

    # ── Meta & PC Roots (лимит 5 ПК) ─────────────────────────────────────────
    def get_meta(self) -> Dict[str, str]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM meta;").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def set_meta_value(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?);", (key, value))

    def _upsert_pc_root_conn(
        self, conn: sqlite3.Connection, pc_id: str, pc_alias: str, roots: List[str]
    ) -> None:
        clean_roots = []
        seen = set()
        for r in roots:
            norm = os.path.normpath(r.strip())
            if norm and norm not in seen:
                seen.add(norm)
                clean_roots.append(norm)
        conn.execute(
            """
            INSERT INTO pc_roots(pc_id, pc_system_name, pc_alias, roots_json, last_used_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(pc_id) DO UPDATE SET
                pc_alias = excluded.pc_alias,
                roots_json = excluded.roots_json,
                last_used_at = excluded.last_used_at;
            """,
            (pc_id, pc_id, pc_alias.strip() or pc_id, json.dumps(clean_roots, ensure_ascii=False), _now_iso()),
        )
        # Сохраняем историю только для последних MAX_PC_ROOTS_HISTORY компьютеров, не удаляя текущий pc_id
        conn.execute(
            f"""
            DELETE FROM pc_roots WHERE pc_id != ? AND pc_id NOT IN (
                SELECT pc_id FROM pc_roots WHERE pc_id != ? ORDER BY last_used_at DESC LIMIT {max(0, MAX_PC_ROOTS_HISTORY - 1)}
            );
            """,
            (pc_id, pc_id),
        )

    def get_pc_info(self, pc_id: Optional[str] = None) -> Dict[str, Any]:
        target = pc_id or get_system_pc_name()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM pc_roots WHERE pc_id = ?;", (target,)).fetchone()
            if row is None:
                self._upsert_pc_root_conn(conn, target, target, [])
                row = conn.execute("SELECT * FROM pc_roots WHERE pc_id = ?;", (target,)).fetchone()
            if row is None:
                return {
                    "pc_id": target,
                    "pc_system_name": target,
                    "pc_alias": target,
                    "roots": [],
                    "last_used_at": _now_iso(),
                }
            return {
                "pc_id": row["pc_id"],
                "pc_system_name": row["pc_system_name"],
                "pc_alias": row["pc_alias"],
                "roots": json.loads(row["roots_json"] or "[]"),
                "last_used_at": row["last_used_at"],
            }

    def get_all_pc_roots(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM pc_roots ORDER BY last_used_at DESC;").fetchall()
            return [
                {
                    "pc_id": r["pc_id"],
                    "pc_alias": r["pc_alias"],
                    "roots": json.loads(r["roots_json"] or "[]"),
                    "last_used_at": r["last_used_at"],
                }
                for r in rows
            ]

    def set_pc_alias(self, alias: str, pc_id: Optional[str] = None) -> None:
        info = self.get_pc_info(pc_id)
        with self._connect() as conn:
            self._upsert_pc_root_conn(conn, info["pc_id"], alias.strip() or info["pc_id"], info["roots"])

    def add_pc_root(self, folder_path: str, pc_id: Optional[str] = None) -> List[str]:
        info = self.get_pc_info(pc_id)
        roots = list(info["roots"])
        norm = os.path.normpath(folder_path)
        if norm not in roots:
            roots.append(norm)
        with self._connect() as conn:
            self._upsert_pc_root_conn(conn, info["pc_id"], info["pc_alias"], roots)
        return roots

    def remove_pc_root(self, folder_path: str, pc_id: Optional[str] = None) -> List[str]:
        info = self.get_pc_info(pc_id)
        norm = os.path.normpath(folder_path)
        roots = [r for r in info["roots"] if os.path.normpath(r) != norm]
        with self._connect() as conn:
            self._upsert_pc_root_conn(conn, info["pc_id"], info["pc_alias"], roots)
        return roots

    # ── Files & Locations (нормализованные пути) ─────────────────────────────
    def _ensure_dir_id(self, conn: sqlite3.Connection, pc_id: str, dir_path: str) -> int:
        norm = os.path.normpath(dir_path)
        conn.execute("INSERT OR IGNORE INTO directories(pc_id, dir_path) VALUES (?, ?);", (pc_id, norm))
        row = conn.execute(
            "SELECT dir_id FROM directories WHERE pc_id = ? AND dir_path = ?;", (pc_id, norm)
        ).fetchone()
        return int(row["dir_id"])

    def upsert_file(self, record: Dict[str, Any], pc_id: Optional[str] = None) -> str:
        """Валидирует и записывает/обновляет паспорт файла + его точный путь."""
        target_pc = pc_id or get_system_pc_name()
        rating = int(record.get("rating", 0) or 0)
        if not (0 <= rating <= 5):
            raise ValueError(f"Некорректная оценка файла: {rating}")
        full_path = record.get("full_path", "")
        file_name = record.get("file_name") or (os.path.basename(full_path) if full_path else "unknown")
        file_uuid = record.get("uuid") or str(uuid.uuid4())
        now = _now_iso()

        with self._connect() as conn:
            existing = None
            if record.get("uuid"):
                existing = conn.execute("SELECT uuid FROM files WHERE uuid = ?;", (record["uuid"],)).fetchone()
            elif record.get("md5"):
                existing = conn.execute("SELECT uuid FROM files WHERE md5 = ?;", (record["md5"],)).fetchone()
            if existing:
                file_uuid = existing["uuid"]
                conn.execute(
                    """
                    UPDATE files SET
                        file_name = ?, size = ?, width = ?, height = ?, duration_sec = ?,
                        mime_type = ?, ext = ?, last_seen_pc = ?, status = ?,
                        file_modified_at = ?, media_taken_at = ?,
                        thumbnail_blob = COALESCE(?, thumbnail_blob),
                        updated_at = ?
                    WHERE uuid = ?;
                    """,
                    (
                        file_name,
                        int(record.get("size", 0)),
                        int(record.get("width", 0)),
                        int(record.get("height", 0)),
                        float(record.get("duration_sec", 0.0)),
                        record.get("mime_type", "other"),
                        record.get("ext", "").lower(),
                        target_pc,
                        record.get("status", "active"),
                        record.get("file_modified_at", ""),
                        record.get("media_taken_at", ""),
                        record.get("thumbnail_blob"),
                        now,
                        file_uuid,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO files(
                        uuid, md5, fast_hash, size, width, height, duration_sec, mime_type, ext,
                        file_name, last_seen_pc, status, rating, event_year, event_month, event_day,
                        description, file_modified_at, media_taken_at, thumbnail_blob, added_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        file_uuid,
                        record.get("md5"),
                        record.get("fast_hash"),
                        int(record.get("size", 0)),
                        int(record.get("width", 0)),
                        int(record.get("height", 0)),
                        float(record.get("duration_sec", 0.0)),
                        record.get("mime_type", "other"),
                        record.get("ext", "").lower(),
                        file_name,
                        target_pc,
                        record.get("status", "active"),
                        rating,
                        str(record.get("event_year", "")),
                        str(record.get("event_month", "")),
                        str(record.get("event_day", "")),
                        str(record.get("description", "")),
                        str(record.get("file_modified_at", "")),
                        str(record.get("media_taken_at", "")),
                        record.get("thumbnail_blob"),
                        now,
                        now,
                    ),
                )
            if full_path:
                dir_id = self._ensure_dir_id(conn, target_pc, os.path.dirname(full_path))
                conn.execute(
                    """
                    INSERT INTO file_locations(file_uuid, pc_id, dir_id, filename)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(file_uuid, pc_id) DO UPDATE SET
                        dir_id = excluded.dir_id,
                        filename = excluded.filename;
                    """,
                    (file_uuid, target_pc, dir_id, os.path.basename(full_path)),
                )
        return file_uuid

    def get_all_files(self, pc_id: Optional[str] = None) -> List[Dict[str, Any]]:
        target_pc = pc_id or get_system_pc_name()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT f.*, d.dir_path, fl.filename AS loc_filename
                FROM files f
                LEFT JOIN file_locations fl ON fl.file_uuid = f.uuid AND fl.pc_id = ?
                LEFT JOIN directories d ON d.dir_id = fl.dir_id
                ORDER BY f.added_at DESC;
                """,
                (target_pc,),
            ).fetchall()
            tag_rows = conn.execute("SELECT file_uuid, tag_uuid FROM file_tags;").fetchall()
            tags_map: Dict[str, List[str]] = {}
            for tr in tag_rows:
                tags_map.setdefault(tr["file_uuid"], []).append(tr["tag_uuid"])

            out = []
            for r in rows:
                full_path = os.path.join(r["dir_path"], r["loc_filename"]) if r["dir_path"] and r["loc_filename"] else ""
                out.append(
                    {
                        "uuid": r["uuid"],
                        "md5": r["md5"],
                        "size": r["size"],
                        "width": r["width"],
                        "height": r["height"],
                        "duration_sec": r["duration_sec"],
                        "mime_type": r["mime_type"],
                        "ext": r["ext"],
                        "file_name": r["file_name"],
                        "full_path": full_path,
                        "last_seen_pc": r["last_seen_pc"],
                        "status": r["status"],
                        "rating": r["rating"],
                        "event_year": r["event_year"],
                        "event_month": r["event_month"],
                        "event_day": r["event_day"],
                        "description": r["description"],
                        "file_modified_at": r["file_modified_at"],
                        "media_taken_at": r["media_taken_at"],
                        "thumbnail_blob": r["thumbnail_blob"],
                        "added_at": r["added_at"],
                        "updated_at": r["updated_at"],
                        "tags": tags_map.get(r["uuid"], []),
                    }
                )
            return out

    def update_file_fields(self, file_uuid: str, **fields: Any) -> None:
        allowed = {"rating", "event_year", "event_month", "event_day", "description", "status", "last_seen_pc"}
        clean = {k: v for k, v in fields.items() if k in allowed}
        if not clean:
            return
        if "rating" in clean and not (0 <= int(clean["rating"]) <= 5):
            raise ValueError("Рейтинг должен быть от 0 до 5")
        clean["updated_at"] = _now_iso()
        cols = ", ".join(f"{k} = ?" for k in clean.keys())
        vals = list(clean.values()) + [file_uuid]
        with self._connect() as conn:
            conn.execute(f"UPDATE files SET {cols} WHERE uuid = ?;", vals)

    def update_file_location(self, file_uuid: str, new_full_path: str, pc_id: Optional[str] = None) -> None:
        target_pc = pc_id or get_system_pc_name()
        with self._connect() as conn:
            dir_id = self._ensure_dir_id(conn, target_pc, os.path.dirname(new_full_path))
            fname = os.path.basename(new_full_path)
            conn.execute(
                """
                INSERT INTO file_locations(file_uuid, pc_id, dir_id, filename)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(file_uuid, pc_id) DO UPDATE SET
                    dir_id = excluded.dir_id,
                    filename = excluded.filename;
                """,
                (file_uuid, target_pc, dir_id, fname),
            )
            conn.execute(
                "UPDATE files SET file_name = ?, status = 'active', last_seen_pc = ?, updated_at = ? WHERE uuid = ?;",
                (fname, target_pc, _now_iso(), file_uuid),
            )

    def delete_file(self, file_uuid: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM files WHERE uuid = ?;", (file_uuid,))

    # ── Tags / Groups / Subgroups ─────────────────────────────────────────────
    def get_tag_tree(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        with self._connect() as conn:
            groups = [dict(r) for r in conn.execute("SELECT * FROM tag_groups ORDER BY sort_order, name;").fetchall()]
            subgroups = [dict(r) for r in conn.execute("SELECT * FROM tag_subgroups ORDER BY sort_order, name;").fetchall()]
            tags = [dict(r) for r in conn.execute("SELECT * FROM tags ORDER BY name;").fetchall()]
            return groups, subgroups, tags

    def create_group(self, name: str, icon: str = "", color: str = "#3b82f6") -> str:
        gid = "g_" + uuid.uuid4().hex[:10]
        with self._connect() as conn:
            max_ord = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM tag_groups;").fetchone()[0]
            conn.execute(
                "INSERT INTO tag_groups(uuid, name, icon, color, sort_order, is_system, collapsed) VALUES (?, ?, ?, ?, ?, 0, 0);",
                (gid, name.strip(), icon, color, int(max_ord) + 1),
            )
        return gid

    def update_group(self, gid: str, name: str, icon: str, color: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tag_groups SET name = ?, icon = ?, color = ? WHERE uuid = ?;", (name.strip(), icon, color, gid))

    def set_group_collapsed(self, gid: str, collapsed: bool) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tag_groups SET collapsed = ? WHERE uuid = ?;", (1 if collapsed else 0, gid))

    def reorder_groups(self, ordered_uuids: List[str]) -> None:
        with self._connect() as conn:
            for idx, gid in enumerate(ordered_uuids):
                conn.execute("UPDATE tag_groups SET sort_order = ? WHERE uuid = ?;", (idx, gid))

    def delete_group(self, gid: str) -> int:
        with self._connect() as conn:
            affected = conn.execute(
                "SELECT COUNT(DISTINCT file_uuid) FROM file_tags WHERE tag_uuid IN (SELECT uuid FROM tags WHERE group_uuid = ?);",
                (gid,),
            ).fetchone()[0]
            conn.execute("DELETE FROM tag_groups WHERE uuid = ?;", (gid,))
            return int(affected)

    def create_subgroup(self, group_uuid: str, name: str, icon: str = "", color: str = "#9ca3af") -> str:
        sgid = "sg_" + uuid.uuid4().hex[:10]
        with self._connect() as conn:
            max_ord = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) FROM tag_subgroups WHERE group_uuid = ?;", (group_uuid,)
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO tag_subgroups(uuid, group_uuid, name, icon, color, sort_order, collapsed) VALUES (?, ?, ?, ?, ?, ?, 0);",
                (sgid, group_uuid, name.strip(), icon, color, int(max_ord) + 1),
            )
        return sgid

    def update_subgroup(self, sgid: str, name: str, icon: str, color: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE tag_subgroups SET name = ?, icon = ?, color = ? WHERE uuid = ?;",
                (name.strip(), icon, color, sgid),
            )

    def set_subgroup_collapsed(self, sgid: str, collapsed: bool) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tag_subgroups SET collapsed = ? WHERE uuid = ?;", (1 if collapsed else 0, sgid))

    def delete_subgroup(self, sgid: str) -> int:
        with self._connect() as conn:
            tag_ids = [r[0] for r in conn.execute("SELECT uuid FROM tags WHERE subgroup_uuid = ?;", (sgid,)).fetchall()]
            affected = 0
            if tag_ids:
                ph = ",".join("?" for _ in tag_ids)
                affected = conn.execute(
                    f"SELECT COUNT(DISTINCT file_uuid) FROM file_tags WHERE tag_uuid IN ({ph});", tag_ids
                ).fetchone()[0]
            conn.execute("DELETE FROM tags WHERE subgroup_uuid = ?;", (sgid,))
            conn.execute("DELETE FROM tag_subgroups WHERE uuid = ?;", (sgid,))
            return int(affected)

    def create_tag(
        self, group_uuid: str, name: str, icon: str = "", style: str = "background:#2563eb", subgroup_uuid: Optional[str] = None
    ) -> str:
        tid = "t_" + uuid.uuid4().hex[:10]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO tags(uuid, group_uuid, subgroup_uuid, name, icon, style) VALUES (?, ?, ?, ?, ?, ?);",
                (tid, group_uuid, subgroup_uuid, name.strip(), icon, style),
            )
        return tid

    def update_tag(self, tid: str, name: str, icon: str, style: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE tags SET name = ?, icon = ?, style = ? WHERE uuid = ?;", (name.strip(), icon, style, tid))

    def delete_tag(self, tid: str) -> int:
        with self._connect() as conn:
            affected = conn.execute("SELECT COUNT(DISTINCT file_uuid) FROM file_tags WHERE tag_uuid = ?;", (tid,)).fetchone()[0]
            conn.execute("DELETE FROM tags WHERE uuid = ?;", (tid,))
            # Автоматически исключаем удалённый тег из сохранённых фильтров
            for sf in conn.execute("SELECT uuid, query_json FROM saved_filters;").fetchall():
                try:
                    q = json.loads(sf["query_json"])
                    changed = False
                    for key in ("tags", "neg_tags"):
                        if key in q and tid in q[key]:
                            q[key] = [x for x in q[key] if x != tid]
                            changed = True
                    if changed:
                        conn.execute(
                            "UPDATE saved_filters SET query_json = ? WHERE uuid = ?;",
                            (json.dumps(q, ensure_ascii=False), sf["uuid"]),
                        )
                except Exception:
                    pass
            return int(affected)

    def assign_tag(self, file_uuids: List[str], tag_uuid: str) -> None:
        now = _now_iso()
        with self._connect() as conn:
            for fuid in file_uuids:
                conn.execute(
                    "INSERT OR IGNORE INTO file_tags(file_uuid, tag_uuid, created_at) VALUES (?, ?, ?);",
                    (fuid, tag_uuid, now),
                )

    def unassign_tag(self, file_uuids: List[str], tag_uuid: str) -> None:
        with self._connect() as conn:
            for fuid in file_uuids:
                conn.execute("DELETE FROM file_tags WHERE file_uuid = ? AND tag_uuid = ?;", (fuid, tag_uuid))

    # ── Saved Filters & Action Log ────────────────────────────────────────────
    def get_saved_filters(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM saved_filters ORDER BY created_at DESC;").fetchall()
            out = []
            for r in rows:
                try:
                    q = json.loads(r["query_json"])
                except Exception:
                    q = {}
                out.append({"uuid": r["uuid"], "name": r["name"], "query": q, "created_at": r["created_at"]})
            return out

    def save_filter(self, name: str, query: Dict[str, Any]) -> str:
        sfid = "sf_" + uuid.uuid4().hex[:10]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO saved_filters(uuid, name, query_json, created_at) VALUES (?, ?, ?, ?);",
                (sfid, name.strip(), json.dumps(query, ensure_ascii=False), _now_iso()),
            )
        return sfid

    def delete_saved_filter(self, sfid: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM saved_filters WHERE uuid = ?;", (sfid,))

    def log_action(self, action_type: str, summary: str, payload: Optional[Dict[str, Any]] = None) -> str:
        aid = "act_" + uuid.uuid4().hex[:10]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO action_log(uuid, timestamp, action_type, summary, payload_json, undone) VALUES (?, ?, ?, ?, ?, 0);",
                (aid, _now_iso(), action_type, summary, json.dumps(payload or {}, ensure_ascii=False)),
            )
        return aid

    def get_action_log(self, limit: int = 100) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM action_log ORDER BY timestamp DESC LIMIT ?;", (limit,)).fetchall()
            return [dict(r) for r in rows]
