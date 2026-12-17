"""
editor_mixins_controls.py: Вспомогательные методы управления (иконки шевронов, звук, скорость,
центрирование видео, маркеры, трансформации и блокировка UI) для VideoEditorWidget.
Выделено из ui_editor.py для соблюдения порога размера модулей.
"""

import os
import tempfile
import logging
from PyQt6.QtWidgets import QSpinBox, QListWidgetItem, QMessageBox
from PyQt6.QtCore import Qt, QPoint, QSize, QSizeF, QRectF
from PyQt6.QtGui import QIcon, QColor, QTransform

from config import AppContext, APP_DESIGN


class EditorControlsMixin:
    def _setup_chevron_icons(self):
        chevron_up_tpl = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="m18 15-6-6-6 6"/></svg>'
        )
        chevron_down_tpl = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="{color}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="m6 9 6 6 6-6"/></svg>'
        )

        import tempfile
        temp_dir = tempfile.gettempdir()

        colors = {
            "active": "#4ade80",
            "locked": "#ef4444",
            "disabled": "#4a5a4a"
        }

        self.chevron_paths = {}
        for state, color in colors.items():
            path_up = os.path.join(temp_dir, f"chevron-up-{state}.svg").replace('\\', '/')
            path_down = os.path.join(temp_dir, f"chevron-down-{state}.svg").replace('\\', '/')
            
            try:
                with open(path_up, "w", encoding="utf-8") as f:
                    f.write(chevron_up_tpl.format(color=color))
                with open(path_down, "w", encoding="utf-8") as f:
                    f.write(chevron_down_tpl.format(color=color))
            except Exception as e:
                logging.error(f"Failed to write temporary chevron SVG: {e}")
                
            self.chevron_paths[f"up_{state}"] = path_up
            self.chevron_paths[f"down_{state}"] = path_down

        # Генерируем speaker_off_white и speaker_off_black
        speaker_off_path = os.path.join(self.icons_dir, "speaker_off.svg")
        try:
            with open(speaker_off_path, "r", encoding="utf-8") as f:
                svg_content = f.read()
            
            white_svg = svg_content.replace('stroke="#ef4444"', 'stroke="#ffffff"')
            black_svg = svg_content.replace('stroke="#ef4444"', 'stroke="#000000"')
            
            self.path_speaker_off_white = os.path.join(temp_dir, "speaker_off_white.svg").replace('\\', '/')
            self.path_speaker_off_black = os.path.join(temp_dir, "speaker_off_black.svg").replace('\\', '/')
            
            with open(self.path_speaker_off_white, "w", encoding="utf-8") as f:
                f.write(white_svg)
            with open(self.path_speaker_off_black, "w", encoding="utf-8") as f:
                f.write(black_svg)
                
            self.icon_speaker_off_white = QIcon(self.path_speaker_off_white)
            self.icon_speaker_off_black = QIcon(self.path_speaker_off_black)
        except Exception as e:
            logging.error(f"Failed to generate custom speaker_off icons: {e}")
            self.icon_speaker_off_white = QIcon(speaker_off_path)
            self.icon_speaker_off_black = QIcon(speaker_off_path)

    def _btn_style(self):
        return """QPushButton { background: #333; border: 1px solid #555; color: #ccc; border-radius: 4px; font-weight: bold; } QPushButton:hover { background: #444; color: white; border-color: #666; } QPushButton:pressed { background: #222; } QPushButton:checked { background: #3b82f6; color: white; border-color: #3b82f6; } QPushButton:disabled { color: #555; border-color: #444; }"""

    def _create_coord_spin(self, prefix):
        s = QSpinBox()
        s.setRange(0, 9999)
        s.setPrefix(f"{prefix}: ")
        s.setAlignment(Qt.AlignmentFlag.AlignLeft)
        # Ширина подбирается динамически по сетке, фиксированная только высота
        s.setMinimumWidth(80)
        return s

    def _on_volume_changed(self, val):
        if val > 0:
            self.is_muted = False
            self.saved_volume = val
        else:
            self.is_muted = True
            
        self._update_mute_icon(val)
        if not self.is_muted:
            self.audio_output.setVolume(val / 100.0)
        else:
            self.audio_output.setVolume(0.0)

    def _on_cc_changed(self):
        self.cc_brightness = self.slider_bright.value() / 100.0
        self.cc_contrast = self.slider_contrast.value() / 100.0
        self.cc_saturation = self.slider_sat.value() / 100.0
        self._check_start_readiness()

    def _on_mute_clicked(self):
        if self.is_muted:
            self.is_muted = False
            self.slider_vol.setValue(self.saved_volume)
        else:
            current_val = self.slider_vol.value()
            if current_val > 0:
                self.saved_volume = current_val
            self.is_muted = True
            self.slider_vol.setValue(0)

    def _update_mute_icon(self, val):
        if val == 0 or self.is_muted:
            self.btn_mute.setIcon(self.icon_speaker_off)
        else:
            self.btn_mute.setIcon(self.icon_speaker)

    def _on_speed_toggled(self):
        """Включение/выключение ускоренного воспроизведения по ЛКМ (точь-в-точь как в быстром просмотре)."""
        self.fast_speed_active = not getattr(self, 'fast_speed_active', False)
        target_rate = self.fast_speed_val if self.fast_speed_active else 1.0
        self._set_playback_rate(target_rate)

    def _toggle_speed_popup(self):
        """Отображение всплывающего окна настройки скорости со слайдером по ПКМ."""
        if not hasattr(self, 'speed_popup') or not self.speed_popup:
            return
        if self.speed_popup.isVisible():
            self.speed_popup.hide()
        else:
            btn_pos = self.btn_speed.mapToGlobal(QPoint(0, 0))
            x = btn_pos.x() - (self.speed_popup.width() // 2) + (self.btn_speed.width() // 2)
            y = btn_pos.y() - self.speed_popup.height() - 6
            self.speed_popup.move(x, y)
            self.speed_popup.show()

    def _on_popup_speed_changed(self, speed_val):
        """Обработка изменения слайдера в попапе настройки скорости."""
        self.fast_speed_val = float(speed_val)
        self.fast_speed_active = True
        self._set_playback_rate(self.fast_speed_val)

    def _set_playback_rate(self, rate: float):
        self.playback_rate = float(rate)
        self.player.setPlaybackRate(self.playback_rate)
        self.update_speed_button(self.playback_rate)

    def update_speed_button(self, rate: float):
        self.btn_speed.blockSignals(True)
        is_active = (abs(rate - 1.0) > 0.05)
        self.fast_speed_active = is_active
        self.btn_speed.setChecked(is_active)
        if is_active:
            self.fast_speed_val = rate
            if rate.is_integer():
                self.btn_speed.setText(f"x{int(rate)}")
            else:
                self.btn_speed.setText(f"x{rate:.1f}")
        else:
            self.btn_speed.setText("x1")
        self.btn_speed.blockSignals(False)
        if hasattr(self, 'speed_popup') and self.speed_popup:
            self.speed_popup.set_value(self.fast_speed_val)

    def _on_loop_clicked(self):
        self.is_looping = self.btn_loop.isChecked()

    def center_video(self, size=None):
        if not self.video_item or not self.is_video_loaded: return
        if not isinstance(size, QSizeF): size = self.video_item.nativeSize()
        if not size.isValid(): return
        self.video_item.setSize(size)
        self.video_item.setPos(0, 0)
        self.video_item.setTransform(QTransform()) 
        rect = self.video_item.boundingRect()
        if not rect.isEmpty():
            self.scene.setSceneRect(rect)
            self.view.resetTransform()
            self.view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
            self.view.centerOn(rect.center())
            if self.overlay_item.get_rect().width() == 200: 
                w, h = rect.width(), rect.height()
                ow, oh = w * (2.0 / 3.0), h * (2.0 / 3.0)
                self.overlay_item.set_rect(QRectF(0, 0, ow, oh))
                self.overlay_item.setPos(w/2 - ow/2, h/2 - oh/2)
        self._apply_view_transform()

    def _add_marker_at_pos(self):
        txt = self.edit_marker_time.text()
        ms = self._parse_hms(txt)
        dur = self.player.duration()
        if dur > 0:
            norm = max(0.001, min(0.999, ms / dur))
            self.waveform_progress.add_marker(norm)

    def _on_markers_changed(self, markers, is_inverted):
        # Auto-expand markers section when a marker is added if it was collapsed
        if hasattr(self, 'sec_markers') and not self.sec_markers.is_expanded:
            if len(markers) > getattr(self, '_last_markers_count', 0):
                self.sec_markers.set_expanded(True)
        self._last_markers_count = len(markers)

        count = len(markers) + 1
        selected_count = 0
        total_duration_ms = 0
        dur = self.player.duration()
        if dur <= 0:
            self.lbl_frag_info.setText(AppContext.tr("fragment_info_format").format(0, 0, "0.000"))
            self.lbl_frag_info.show()
            self._check_start_readiness()
            return
        segments = [0.0] + markers + [1.0]
        for i in range(len(segments) - 1):
            from .helpers import is_segment_taken
            take = is_segment_taken(len(markers), i, is_inverted)
            if take:
                selected_count += 1
                s_start = segments[i]
                s_end = segments[i+1]
                total_duration_ms += (s_end - s_start) * dur
        dur_str = self._to_hms(int(total_duration_ms))
        self.lbl_frag_info.setText(AppContext.tr("fragment_info_format").format(count, selected_count, f"<span style='color: #4ade80;'>{dur_str}</span>"))
        self.lbl_frag_info.show()
        self._check_start_readiness()

        # Обновление списка маркеров в интерфейсе
        if hasattr(self, 'list_markers'):
            self.list_markers.blockSignals(True)
            self.list_markers.clear()
            for idx, m in enumerate(markers):
                ms = int(m * dur)
                hms = self._to_hms_full(ms)
                item = QListWidgetItem(AppContext.tr("marker_item_text").format(idx+1, hms))
                item.setData(Qt.ItemDataRole.UserRole, m)
                self.list_markers.addItem(item)
            self.list_markers.blockSignals(False)

    def _on_list_marker_clicked(self, item):
        pos = item.data(Qt.ItemDataRole.UserRole)
        dur = self.player.duration()
        if pos is not None and dur > 0:
            ms = int(pos * dur)
            self.player.setPosition(ms)
            # Находим этот маркер на таймлайне и выделяем его
            for idx, m in enumerate(self.waveform_progress.markers):
                if abs(m - pos) < 0.0001:
                    self.waveform_progress.selected_idx = idx
                    self.waveform_progress.update_states()
                    self.edit_marker_time.setText(self._to_hms_full(ms))
                    break
            self._schedule_cc_preview()

    def _on_marker_selected(self, idx):
        if idx >= 0 and idx < len(self.waveform_progress.markers):
            norm = self.waveform_progress.markers[idx]
            ms = int(norm * self.player.duration())
            self.edit_marker_time.setText(self._to_hms_full(ms))
            self.player.setPosition(ms)
            # Выделяем соответствующий пункт в списке маркеров
            if hasattr(self, 'list_markers'):
                self.list_markers.blockSignals(True)
                self.list_markers.setCurrentRow(idx)
                self.list_markers.blockSignals(False)
            if hasattr(self, 'btn_delete_marker'):
                self.btn_delete_marker.setEnabled(True)
            self._schedule_cc_preview()
        else:
            self.edit_marker_time.setText("00:00:00.000")
            if hasattr(self, 'list_markers'):
                self.list_markers.blockSignals(True)
                self.list_markers.setCurrentRow(-1)
                self.list_markers.blockSignals(False)
            if hasattr(self, 'btn_delete_marker'):
                self.btn_delete_marker.setEnabled(False)

    def _on_marker_edit_finished(self):
        txt = self.edit_marker_time.text()
        ms = self._parse_hms(txt)
        dur = self.player.duration()
        if dur > 0 and self.waveform_progress.selected_idx != -1:
            norm = max(0.001, min(0.999, ms / dur))
            idx = self.waveform_progress.selected_idx
            lower = self.waveform_progress.markers[idx-1] if idx > 0 else 0.0
            upper = self.waveform_progress.markers[idx+1] if idx < len(self.waveform_progress.markers)-1 else 1.0
            norm = max(lower + 0.001, min(upper - 0.001, norm))
            self.waveform_progress.markers[idx] = norm
            self.waveform_progress.markers.sort()
            self.waveform_progress.update_states()

    def _parse_hms(self, txt):
        try:
            parts = txt.replace(",", ".").split(":")
            if len(parts) == 3:
                h = int(parts[0])
                m = int(parts[1])
                s_parts = parts[2].split(".")
                s = int(s_parts[0])
                ms = int(s_parts[1]) if len(s_parts) > 1 else 0
                return (h * 3600 + m * 60 + s) * 1000 + ms
            elif len(parts) == 1: 
                p = parts[0].split(".")
                s = int(p[0])
                ms = int(p[1]) if len(p) > 1 else 0
                return s * 1000 + ms
        except Exception: pass
        return 0

    def _update_naming_preview(self):
        if not self.current_file or not self.is_video_loaded: return
        base = os.path.basename(self.current_file)
        name, ext = os.path.splitext(base)
        if self.chk_rename.isChecked():
            val = self.inp_naming.text()
            if self.combo_naming.currentIndex() == 0: name = val + name
            else: name = name + val
        self.lbl_naming_preview.setText(AppContext.tr("lbl_naming_preview").replace(" -", f" {name}{ext}"))

    def _set_ui_locked(self, locked):
        self.btn_add_marker.setEnabled(not locked)
        self.btn_invert.setEnabled(not locked)
        self.btn_clear_markers.setEnabled(not locked)
        self.edit_marker_time.setEnabled(not locked)
        self.waveform_progress.setEnabled(not locked)
        if hasattr(self, 'btn_delete_marker'):
            self.btn_delete_marker.setEnabled(not locked and self.waveform_progress.selected_idx != -1)
        
        # Respect audio mode when unlocking
        is_audio = getattr(self, 'is_audio_only', False)
        self.btn_crop.setEnabled(not locked and not is_audio)
        
        for s in [self.spin_crop_x, self.spin_crop_y, self.spin_crop_w, self.spin_crop_h]:
            s.setEnabled(not locked and self.is_cropping)

    def play_preview(self):
        dur = self.player.duration()
        if dur <= 0: return
        markers = self.waveform_progress.markers
        inverted = self.waveform_progress.is_inverted
        segments = [0.0] + markers + [1.0]
        first_green_start = -1.0
        for i in range(len(segments) - 1):
            from .helpers import is_segment_taken
            take = is_segment_taken(len(markers), i, inverted)
            if take:
                first_green_start = segments[i]
                break
        if first_green_start != -1.0:
            self._is_preview_mode = True
            self.preview_item.hide()
            self._set_ui_locked(True)
            self.player.setPosition(int(first_green_start * dur))
            self.player.play()

    def _to_hms_full(self, ms):
        h = ms // 3600000
        m = (ms % 3600000) // 60000
        s = (ms % 60000) // 1000
        sss = ms % 1000
        return f"{h:02}:{m:02}:{s:02}.{sss:03}"

    def _rotate(self, angle):
        self.current_rotation = (self.current_rotation + angle) % 360
        self._apply_view_transform()
        self._check_start_readiness()

    def _flip(self, axis):
        if axis == 'h': self.is_flip_h = not self.is_flip_h
        else: self.is_flip_v = not self.is_flip_v
        self._apply_view_transform()
        self._check_start_readiness()

    def _apply_view_transform(self):
        rect = self.video_item.boundingRect()
        self.video_item.setTransformOriginPoint(rect.center())
        self.video_item.setRotation(self.current_rotation)
        scale_x = -1 if self.is_flip_h else 1
        scale_y = -1 if self.is_flip_v else 1
        t = QTransform()
        if scale_x == -1 or scale_y == -1:
            t.translate(rect.center().x(), rect.center().y())
            t.scale(scale_x, scale_y)
            t.translate(-rect.center().x(), -rect.center().y())
        self.video_item.setTransform(t)
        
        # Сброс позиции перед вычислением, чтобы не накапливать сдвиги
        self.video_item.setPos(0, 0)
        scene_rect = self.video_item.sceneBoundingRect()
        
        # Сдвигаем элемент так, чтобы его сцена начиналась строго с (0,0)
        # Это предотвращает баги QGraphicsView::fitInView с отрицательными координатами
        self.video_item.setPos(-scene_rect.topLeft())
        
        scene_rect = self.video_item.sceneBoundingRect()
        
        if not scene_rect.isEmpty():
            self.scene.setSceneRect(scene_rect)
            self.view.resetTransform()
            self.view.fitInView(scene_rect, Qt.AspectRatioMode.KeepAspectRatio)
        self.view.centerOn(scene_rect.center())

    def _delete_selected_marker(self):
        row = self.list_markers.currentRow()
        if row >= 0 and row < len(self.waveform_progress.markers):
            self.waveform_progress.markers.pop(row)
            self.waveform_progress.selected_idx = -1
            self.waveform_progress.update_states()

