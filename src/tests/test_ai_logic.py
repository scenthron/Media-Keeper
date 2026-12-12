import os
import tempfile
import json
import numpy as np
import pytest
from unittest.mock import MagicMock, patch
import sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from modules.cleaner.logic_ai_cache import AiCacheManager
from modules.cleaner.logic_ai_classifier import (
    AiClassifier, load_ai_settings, save_ai_settings
)


def _close_cache(cache: AiCacheManager) -> None:
    if getattr(cache, "_local_conn", None) is not None:
        cache._local_conn.close()
        cache._local_conn = None


@pytest.fixture
def temp_app_dir():
    """Создает временную директорию для тестирования настроек и баз данных."""
    with tempfile.TemporaryDirectory() as tmpdir:
        with patch('modules.cleaner.logic_ai_cache.get_app_data_dir', return_value=tmpdir), \
             patch('modules.cleaner.logic_ai_classifier.get_app_data_dir', return_value=tmpdir):
            yield tmpdir


def test_ai_cache_manager(temp_app_dir):
    """Тестирует сохранение и извлечение данных из SQLite-кэша ИИ."""
    cache = AiCacheManager()
    try:
        filepath = os.path.join(temp_app_dir, "test_image.png")
        mtime = 1234567.89
        size = 1024
        embedding = np.random.rand(960).astype(np.float32)

        assert cache.get_image_embedding(filepath, mtime, size) is None

        cache.save_image_embedding(filepath, mtime, size, embedding)
        cached_emb = cache.get_image_embedding(filepath, mtime, size)

        assert cached_emb is not None
        assert np.allclose(cached_emb, embedding)

        assert cache.get_image_embedding(filepath, mtime + 1.0, size) is None
        assert cache.get_image_embedding(filepath, mtime, size + 5) is None

        face_filepath = os.path.join(temp_app_dir, "test_face.png")
        face_mtime = 9876543.21
        face_size = 2048

        faces = [
            {"bbox": [10, 20, 50, 60], "descriptor": np.random.rand(128).astype(np.float32)},
            {"bbox": [100, 110, 40, 40], "descriptor": np.random.rand(128).astype(np.float32)}
        ]

        assert cache.get_file_faces(face_filepath, face_mtime, face_size) is None

        cache.save_file_faces(face_filepath, face_mtime, face_size, faces)
        cached_faces = cache.get_file_faces(face_filepath, face_mtime, face_size)

        assert cached_faces is not None
        assert len(cached_faces) == 2
        assert tuple(cached_faces[0]["bbox"]) == (10.0, 20.0, 50.0, 60.0)
        assert np.allclose(cached_faces[0]["descriptor"], faces[0]["descriptor"])

        assert cache.get_file_faces(face_filepath, face_mtime + 5, face_size) is None
    finally:
        _close_cache(cache)


def test_ai_settings():
    """Тестирует сохранение и чтение ai_settings.json."""
    with tempfile.TemporaryDirectory() as tmpdir:
        with patch('modules.cleaner.logic_ai_classifier.get_ai_assets_dir', return_value=tmpdir):
            settings = load_ai_settings()
            assert settings["groups"] == {}
            assert "clip_match_threshold" in settings
            assert "face_match_threshold" in settings

            settings["groups"]["Test Group"] = {"type": "face", "enabled": True}
            save_ai_settings(settings)

            loaded = load_ai_settings()
            assert loaded["groups"]["Test Group"]["type"] == "face"
            assert loaded["groups"]["Test Group"]["enabled"] is True


def test_classifier_status_with_and_without_dump(temp_app_dir):
    """Тестирует проверку статусов групп эталонов через актуальный механизм дампов."""
    group_name = "Discord Screenshots"
    dump_path = os.path.join(temp_app_dir, "discord.mkdump")

    cache = AiCacheManager()
    try:
        classifier = AiClassifier(cache, MagicMock())

        # Без дампа -> gray, 0
        with patch('modules.cleaner.logic_ai_classifier.load_ai_settings', return_value={"groups": {group_name: {}}}):
            status, count = classifier.get_group_status(group_name)
            assert (status, count) == ("gray", 0)

        # Создаем фиктивный файл дампа и мокаем его метаданные
        with open(dump_path, "wb") as f:
            f.write(b"dump")

        with patch('modules.cleaner.logic_ai_classifier.load_ai_settings', return_value={"groups": {group_name: {"path": dump_path}}}), \
             patch('modules.cleaner.logic_ai_dump.load_dump_info', return_value={"pos_faces_count": 1, "pos_features_count": 2}):
            status, count = classifier.get_group_status(group_name)
            assert (status, count) == ("green", 3)
    finally:
        _close_cache(cache)


def test_classifier_classify_file(temp_app_dir):
    """Тестирует классификацию файла (classify_file) по SigLIP-эмбеддингам."""
    cache = AiCacheManager()
    try:
        classifier = AiClassifier(cache, MagicMock())
        group_name = "Memes"

        ref_emb = np.zeros(768, dtype=np.float32)
        ref_emb[0] = 1.0
        classifier.group_types[group_name] = "general"
        classifier.general_embeddings[group_name] = [ref_emb]

        scan_filepath = os.path.join(temp_app_dir, "scanned.jpg")
        with open(scan_filepath, "wb") as f:
            f.write(b"data")

        mtime = os.path.getmtime(scan_filepath)
        size = os.path.getsize(scan_filepath)

        # 1. Полное совпадение (max_sim = 1.0 -> mapped_score = 1.0)
        exact_emb = np.zeros(768, dtype=np.float32)
        exact_emb[0] = 1.0
        cache.save_image_embedding(scan_filepath, mtime, size, exact_emb)

        result = classifier.classify_file(scan_filepath)
        assert group_name in result
        assert abs(result[group_name] - 1.0) < 1e-4

        # 2. Частичное совпадение (max_sim = 0.625 -> (0.625 - 0.40) / 0.45 = 0.5)
        part_emb = np.zeros(768, dtype=np.float32)
        part_emb[0] = 0.625
        part_emb[1] = np.sqrt(1.0 - 0.625 ** 2)
        cache.save_image_embedding(scan_filepath, mtime, size, part_emb)

        result = classifier.classify_file(scan_filepath)
        assert group_name in result
        assert abs(result[group_name] - 0.5) < 1e-3
    finally:
        _close_cache(cache)
