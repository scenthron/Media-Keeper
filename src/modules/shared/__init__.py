# Shared package for cross-module UI tokens and components
from .ui_theme import *
from .ui_components import (
    StyledCheckBox, StyledComboBox, StyledSpinBox, StyledDoubleSpinBox, PathPickerWidget
)


def __getattr__(name: str):
    if name == "GlobalSettingsDialog":
        from .ui_global_settings import GlobalSettingsDialog
        return GlobalSettingsDialog
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
