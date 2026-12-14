#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import socket
import subprocess
import sys
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, Optional, BinaryIO
from types import SimpleNamespace
from warmlink_raw_capture import (
    DEFAULT_CAPTURE_SETTINGS,
    WarmlinkRawCapture,
    format_ota_frame_for_visible_log,
    format_special_frame_for_main_log,
    ota_table_display_parts,
    ota_table_display_value,
)

from ui.paths import app_program_dir as _app_program_dir, app_resource_dir as _app_resource_dir, resource_path as _resource_path
from ui.context_menu_helpers import RegisterContextAction, exec_register_context_menu
from ui.table_helpers import MAIN_TABLE_COLUMN_WIDTHS, PersistentTableColumnWidths
from ui.status_button import CloudStatusButton
from ui.theme import (
    APP_ICON_FILE,
    PUBLIC_WARNING_TEXT,
    get_app_stylesheet,
    get_splash_close_button_stylesheet,
    get_splash_label_stylesheet,
    get_splash_stylesheet,
)
from dialogs.cloud_dialog import WarmLinkCloudDialog
from dialogs.backup_restore_dialog import BackupRestoreDialog
from dialogs.parameter_settings_dialog import ParameterSettingsDialog
from core.modbus_tcp import MODBUS_TCP, ModbusTcpSession, encode_adu, framing_hint
from core.register_value_sources import register_value_sources
from core.control_transport import (
    ControlContext, ControlCapability, LOCAL_TRANSPORTS, TRANSPORT_NAMES,
    register_control_capability, select_control_transport,
)
from core.csv_logger_controller import CsvLoggerController
from cloud.han_control import HAN_CONTROL_CODE, SILENT_BIT, silent_word
from cloud.snapshot_request import CloudSnapshotRequest
from dialogs.csv_logger_dialog import CsvLoggerDialog
from dialogs.decoder_dialogs import ContactDecoderDialog, FaultDecoderDialog, LoadOutputDecoderDialog, SystemIOStatusDecoderDialog
from dialogs.bus_address_dialog import BusAddressDialog
from dialogs.manual_register_dialog import ManualRegisterDialog
from dialogs.sg_ready_editor_dialog import SGReadyEditorDialog
from dialogs.knowledge_editor_dialog import KnowledgeEditorDialog
from dialogs.offline_register_browser_dialog import OfflineRegisterBrowserDialog
from dialogs.timer_editor_dialog import TimerEditorDialog, SilentTimerDialog, encode_hhmm, decode_hhmm
from dialogs.targeted_cloud import TargetedCloudDialogMixin
from dialogs.device_info_dialog import DeviceInfoDialog
from core.device_info import DeviceInfoTracker, decode_wifi_id
from core.display_protocol import (
    REQUIRED_PARAMETER_PACKETS, OPTIONAL_PARAMETER_PACKETS, is_virtual_register,
    validate_parameter_packet,
)
from core.device_identity_io import DeviceIdentityIOMixin
from core.sg_ready import SG_LOCAL_WRITE_INTERVAL_MS
from core.at_compensation import (
    AT_LIVE_REGISTERS,
    AT_CLOUD_READ_CODES,
    AT_ZONE2_CLOUD_CODES, AT_ZONE2_CLOUD_POINTS, AT_ZONE2_LIVE_REGISTERS,
    AT_ZONE2_MAX, AT_ZONE2_MIN, AT_ZONE2_MODE, AT_ZONE2_OFFSET, AT_ZONE2_OUTDOOR,
    AT_ZONE2_READ_BLOCKS, AT_ZONE2_SEVEN_POINT_REGISTERS, AT_ZONE2_SLOPE, AT_ZONE2_TARGET,
    AT_ZONE2_WRITE_BACKENDS,
    AT_MODE_VALUES,
    AT_READ_BLOCKS,
    AT_SEVEN_POINT_REGISTERS,
    FALLBACK_TARGET_LIMITS,
    calculate_seven_point_target,
    encode_temp1,
    linear_write_plan,
    seven_point_write_plan,
    target_limits,
)
from cloud.warmlink_api import (
    ENDPOINT_AUTO_WRITE,
    translate_cloud_error_message,
)
from cloud.token_store import AsyncKeyringStore, get_password, get_token, set_token
from core.warmlink_request_scheduler import (
    WarmlinkRequestScheduler, ReaderSessionGuard, WARMLINK_READ_TIMEOUT_S,
    WARMLINK_READBACK_DELAY_MS, WARMLINK_RECONNECT_DELAYS_MS,
)
from cloud.register_resolver import resolve_cloud_register
from cloud.polling import CloudSession, CloudTimingState
from cloud.cloud_write_helpers import (
    KG_TIMER_CODES, KG_TIME_CODES, KG_MASK_CODES, SILENT_TIMER_CODES, SILENT_TIMER_LIMITS, kg_word,
    cloud_code_for_register,
    cloud_write_choice_options,
    cloud_write_value_from_label,
    cloud_write_values_for_code,
    cloud_write_value_from_register_value,
)
from workers.warmlink_cloud_worker import WarmLinkCloudCommandWorker, WarmLinkCloudReadWorker

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot, QTimer, QSize, QSignalBlocker
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QPixmap, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QScrollArea,
    QScroller,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from workers.display_worker import DISPLAY_KNOWN_PACKET_READS, DisplayKnownReadController
from workers.warmlink_worker import WARMLINK_INIT_BLOCKS, WarmlinkInitReadController
from workers.standard_modbus_worker import STANDARD_MODBUS_INIT_BLOCKS, StandardModbusInitReadController
from workers.dual_logger_worker import DualLoggerWorkerController

from cloud.warmlink_codes import (
    DEFAULT_WARMLINK_CLOUD_CODES,
    cloud_hint,
    cloud_modbus_register,
    code_confidence,
    code_unit,
    WARMLINK_CLOUD_CREDIT,
    code_display_name,
)
from cloud.register_resolver import resolve_cloud_projection_register
from cloud.warmlink_value_translator import translate_cloud_value, cloud_values_equal
from core.settings_manager import ensure_defaults, load_settings, save_settings
from core.udp_diagnostics import UdpDiagnosticSender, udp_diagnostic_defaults
from core.update_checker import (
    UPDATE_RELEASES_URL,
    UPDATE_REPO,
    UpdateCheckWorker,
    open_update_url,
    parse_version_tuple,
)
from core.foxair_phnix_core import (
    DEFAULT_BUS_ADDR,
    USER_DIAG_END,
    USER_DIAG_START,
    DecodedRegister,
    RegisterMap,
    WarmlinkSocketClient,
    ModbusSerialClient,
    build_read_frame,
    build_write_frame,
    build_write_registers_frame,
    build_write_single_frame,
    decode_contact_bits,
    decode_frame,
    decode_read_response_registers,
    find_frames,
    get_write_value,
    guess_device_name,
    hexdump,
    hex_ascii_line,
    numeric_value_by_type,
    format_value_by_type,
    format_bitfield_details,
    format_register_value,
    replace_word_byte,
    s16,
    update_register_byte,
    validate_byte_field,
    validate_register_write_value,
)


APP_VERSION = "0.5.1"
BUILD_DATE = "2026-12-13"
APP_EDITION = "PUBLIC"
APP_TITLE = f"FoxAir / Phnix Control V{APP_VERSION}{' PRIVATE' if APP_EDITION.upper() == 'PRIVATE' else ''} - by DosOrDie"

FLASH_CHANGED_ROW_MS = 2000
FLASH_CHANGED_ROW_COLOR = QColor(255, 255, 130)
FLASH_CHANGED_ROW_FADE_STEPS = [
    (0, QColor(255, 255, 130)),
    (850, QColor(255, 255, 185)),
]

# V0.2.46 PUBLIC: Cloud-only-Schalter nur noch im Cloud-Fenster; Log-Drosselung bleibt aktiv.
# 1 = sehr ruhig, 7 = Debug/alles. Die eigentliche Einordnung erfolgt
# absichtlich per Textklassifikation in MainWindow._infer_log_level(), damit
# bestehende Worker-/Dialog-Signale kompatibel bleiben.
LOG_LEVEL_LABELS = [
    (1, "1 Ruhig: Werte/Fehler"),
    (2, "2 Normal: + Bedienung/Verbindung"),
    (3, "3 Schreiben: + Writes/ACK/Timer"),
    (4, "4 Chat-Diagnose: Writes + Bestätigung"),
    (5, "5 Bus: + Reads/Fremdframes"),
    (6, "6 Trace: + RAW/TX/lange Blöcke"),
    (7, "7 Debug: alles"),
]
DEFAULT_HOST = "192.168.10.43"
DEFAULT_PORT = 2001
def app_program_dir() -> str:
    """Ordner der EXE bzw. des Scripts."""
    return _app_program_dir(__file__)


def app_user_data_dir() -> str:
    """Ordner fuer benutzerspezifische Daten.

    Public/Installer-Versionen speichern Settings, Cache, Knowledge, Backups und
    Logs unter AppData, weil Program Files ohne Adminrechte nicht beschreibbar ist.
    Private/portable Versionen halten weiterhin alles neben EXE/Script.
    """
    if APP_EDITION.upper() == "PRIVATE":
        return app_program_dir()
    if os.name == "nt":
        root = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(root, "FoxAir Phnix Control")
    root = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(root, "FoxAir Phnix Control")

def app_resource_dir() -> str:
    """Ordner der mitgelieferten Programmdaten."""
    return _app_resource_dir(__file__)

DEVICE_MODELS = [
    ("foxair_green_gl9_1", "FoxAir Green Line GL9-1"),
    ("foxair_green_gl15_3", "FoxAir Green Line GL15-3"),
    ("foxair_green_gl22_3", "FoxAir Green Line GL22-3"),
    ("foxair_blue_bl8_1", "FoxAir Blue Line BL8-1"),
    ("foxair_blue_bl12_3", "FoxAir Blue Line BL12-3"),
    ("foxair_blue_bl23_3", "FoxAir Blue Line BL23-3"),
]
DEVICE_MODEL_LABELS = dict(DEVICE_MODELS)
DEFAULT_DEVICE_MODEL = "foxair_green_gl9_1"
DEVICE_MODEL_HINT = "GL = R290, BL = R32. Auswahl nur für Defaultwerte relevant."


def resource_path(relative_path: str) -> str:
    """Pfad fuer normale Ausfuehrung und PyInstaller-Bundle."""
    return _resource_path(relative_path, __file__)


def app_icon() -> QIcon:
    icon_path = resource_path(APP_ICON_FILE)
    icon = QIcon(icon_path)
    return icon


def asset_icon(relative_path: str) -> QIcon:
    """Load an optional asset icon without breaking text-only controls."""
    path = resource_path(relative_path)
    if not os.path.exists(path):
        return QIcon()
    icon = QIcon(path)
    if icon.isNull():
        return QIcon()
    return icon


def apply_button_icon(
    button: QPushButton,
    relative_path: str,
    tooltip: str,
    accessible_name: str,
    accessible_description: str = "",
    show_text: bool = False,
):
    """Apply a bundled SVG icon and accessibility metadata, keeping the button usable without the asset."""
    icon = asset_icon(relative_path)
    if not icon.isNull():
        button.setIcon(icon)
        button.setIconSize(QSize(22, 22))
        if not show_text:
            button.setText("")
    button.setToolTip(tooltip)
    button.setAccessibleName(accessible_name)
    button.setAccessibleDescription(accessible_description or tooltip)


def ask_yes_no(parent, title: str, text: str, default_yes: bool = False) -> bool:
    """Deutsche Ja/Nein-Bestätigung statt Qt-Standard Yes/No."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(str(title))
    box.setText(str(text))
    yes_btn = box.addButton("Ja", QMessageBox.ButtonRole.YesRole)
    no_btn = box.addButton("Nein", QMessageBox.ButtonRole.NoRole)
    box.setDefaultButton(yes_btn if default_yes else no_btn)
    box.exec()
    return box.clickedButton() is yes_btn


def app_icon_pixmap(size: int = 96) -> QPixmap:
    pix = QPixmap(resource_path(APP_ICON_FILE))
    if pix.isNull():
        return QPixmap()
    return pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def windows_apps_use_light_theme() -> Optional[bool]:
    """Windows-Appmodus erkennen. True=hell, False=dunkel, None=unbekannt/nicht Windows."""
    if sys.platform != "win32":
        return None
    try:
        import winreg  # type: ignore
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return bool(int(value))
    except Exception:
        return None


def resolve_app_theme(theme: str = "light") -> str:
    selected = (theme or "light").lower().strip()
    if selected == "system":
        detected = windows_apps_use_light_theme()
        return "light" if detected is not False else "dark"
    if selected not in ("light", "dark"):
        return "light"
    return selected


def apply_app_theme(target: Any, theme: str = "light") -> str:
    """Eigenes App-Theme setzen, damit Windows-Darkmode keine unleserlichen Mischfarben erzeugt."""
    app = QApplication.instance()
    requested = (theme or "light").lower().strip()
    selected = resolve_app_theme(requested)
    if app is not None:
        try:
            app.setStyle("Fusion")
        except Exception:
            pass
        app.setProperty("foxair_theme_request", requested)
        app.setProperty("foxair_theme", selected)
        app.setStyleSheet(get_app_stylesheet(selected))
    elif hasattr(target, "setStyleSheet"):
        target.setStyleSheet(get_app_stylesheet(selected))
    return selected


def app_theme_is_dark() -> bool:
    app = QApplication.instance()
    return bool(app is not None and str(app.property("foxair_theme") or "light") == "dark")

KNOWLEDGE_FIELDS = ("description", "knowledge", "notes", "hint", "explanation", "default", "default_by_device", "source", "source_app_video")


def register_default_value(data: dict[str, Any], reg_no: Optional[int] = None, device_model: Optional[str] = None) -> str:
    """Defaultwert mit Geräte-Override. Ab 2011 keine Default-Anzeige, weil Live-/Statuswerte."""
    if not isinstance(data, dict):
        return ""
    try:
        if reg_no is not None and int(reg_no) >= 2011:
            return ""
    except Exception:
        pass
    device_key = str(device_model or DEFAULT_DEVICE_MODEL)
    per_device = data.get("default_by_device", {})
    if isinstance(per_device, dict):
        val = per_device.get(device_key, "")
        if str(val).strip():
            return str(val).strip()
    return str(data.get("default", "")).strip()


def register_extra_info_text(data: dict[str, Any], include_source: bool = True, reg_no: Optional[int] = None, device_model: Optional[str] = None, include_default: bool = True) -> str:
    """Kompakter Wissenstext ohne Code/Name-Vorspann."""
    if not isinstance(data, dict):
        return ""
    parts: list[str] = []
    description = str(data.get("description", "")).strip()
    knowledge = str(data.get("knowledge", data.get("explanation", ""))).strip()
    notes = str(data.get("notes", data.get("hint", ""))).strip()
    default = register_default_value(data, reg_no=reg_no, device_model=device_model) if include_default else ""
    source = str(data.get("source", "")).strip()
    source_app = str(data.get("source_app_video", "")).strip()
    if description:
        parts.append(f"Beschreibung: {description}")
    if knowledge:
        parts.append(f"Hinweis: {knowledge}")
    if notes:
        parts.append(f"Notiz: {notes}")
    if default:
        device_label = DEVICE_MODEL_LABELS.get(str(device_model or DEFAULT_DEVICE_MODEL), str(device_model or DEFAULT_DEVICE_MODEL))
        # Allgemeiner Default gilt fuer alle Geräte, wenn kein Geräte-Override vorhanden ist.
        per_device = data.get("default_by_device", {})
        label = f"Default ({device_label})" if isinstance(per_device, dict) and str(per_device.get(str(device_model or DEFAULT_DEVICE_MODEL), "")).strip() else "Default"
        parts.append(f"{label}: {default}")
    if include_source and source:
        parts.append(f"Quelle: {source}")
    if include_source and source_app:
        parts.append("Quelle: App-Video")
    return "\n".join(parts)


def register_has_extra_info(data: dict[str, Any], reg_no: Optional[int] = None, device_model: Optional[str] = None) -> bool:
    if not isinstance(data, dict):
        return False
    for k in KNOWLEDGE_FIELDS:
        if k == "default":
            if register_default_value(data, reg_no=reg_no, device_model=device_model):
                return True
        elif k == "default_by_device":
            if register_default_value(data, reg_no=reg_no, device_model=device_model):
                return True
        elif str(data.get(k, "")).strip():
            return True
    return False


class StartupSplash(QDialog):
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(app_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.SplashScreen)
        self.setModal(False)
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self.setObjectName("StartupSplash")
        self.setStyleSheet(get_splash_stylesheet())

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 18)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addStretch(1)
        close_btn = QPushButton("×")
        close_btn.setFixedSize(28, 24)
        close_btn.setToolTip("Splash schließen")
        close_btn.setStyleSheet(get_splash_close_button_stylesheet())
        close_btn.clicked.connect(self._skip)
        top.addWidget(close_btn, 0, Qt.AlignRight | Qt.AlignTop)
        root.addLayout(top)

        logo_label = QLabel()
        logo_label.setAlignment(Qt.AlignCenter)
        logo_label.setStyleSheet(get_splash_label_stylesheet("logo"))
        pix = QPixmap(resource_path(APP_ICON_FILE))
        if not pix.isNull():
            logo_label.setPixmap(pix.scaled(260, 260, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        root.addWidget(logo_label, 0, Qt.AlignCenter)

        title = QLabel("FoxAir / Phnix Control")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(get_splash_label_stylesheet("title"))
        root.addWidget(title)

        version = QLabel(f"Version V{APP_VERSION}  •  {BUILD_DATE}")
        version.setObjectName("version")
        version.setAlignment(Qt.AlignCenter)
        version.setStyleSheet(get_splash_label_stylesheet("version"))
        root.addWidget(version)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        brand = QLabel("FoxAir Control\nby DosOrDie")
        brand.setObjectName("brand")
        brand.setAlignment(Qt.AlignRight | Qt.AlignBottom)
        brand.setStyleSheet(get_splash_label_stylesheet("brand"))
        bottom.addWidget(brand, 0, Qt.AlignRight | Qt.AlignBottom)
        root.addLayout(bottom)

        self.resize(520, 470)

    def _skip(self):
        self.clicked.emit()
        self.close()



def register_block_and_clean_name(name: str) -> tuple[str, str, str]:
    """Extrahiert Block/Code aus Mapping-Namen wie 'H31 / Pump Type'.

    Rueckgabe: (block, code, clean_name). Falls kein Block erkannt wird,
    bleibt der Name unveraendert.
    """
    text = str(name or "").strip()
    m = re.match(r"^\s*([A-Z]{1,3})(\d{1,3}(?:-\d+)?)\s*/\s*(.*)$", text)
    if not m:
        m = re.match(r"^\s*([A-Z]{1,3})(\d{1,3}(?:-\d+)?)\b\s*(?:/|-|:)?\s*(.*)$", text)
    if not m:
        return "", "", text
    block = m.group(1).upper()
    code = f"{block}{m.group(2)}"
    clean = m.group(3).strip() or text
    return block, code, clean


def register_meta_parts(data_or_name: Any) -> tuple[str, str, str]:
    """Liefert (block, code, clean_name).

    Neue Mapping-Struktur:
      name = reiner Klartext
      code = z. B. D04 / A40 / SG01
      display_code = optionale lokale Anzeige (kein Cloud-Abfragecode)
      block = z. B. D / A / SG

    Alte Struktur mit "D04 / Name" bleibt kompatibel.
    """
    if isinstance(data_or_name, dict):
        name = str(data_or_name.get("name", "")).strip()
        code = str(data_or_name.get("display_code") or data_or_name.get("code") or "").strip()
        code_for_block = code.upper()
        block = str(data_or_name.get("block", "")).strip().upper()
        old_block, old_code, clean = register_block_and_clean_name(name)
        if not code and old_code:
            code = old_code
            code_for_block = code.upper()
        if not block:
            if code_for_block:
                m = re.match(r"^([A-Z]{1,3})", code_for_block)
                block = m.group(1) if m else ""
            else:
                block = old_block
        if old_code and name != clean:
            name = clean
        return block, code, name
    return register_block_and_clean_name(str(data_or_name or ""))


def clean_register_name(name: str) -> str:
    return register_block_and_clean_name(name)[2]


def code_sort_key(code: str) -> str:
    """Sortierschluessel fuer Codes wie H01, A40, SG08."""
    text = str(code or "")
    m = re.match(r"^([A-Z]{1,3})(\d+)(.*)$", text)
    if not m:
        return text
    block, num, rest = m.groups()
    return f"{block}{int(num):04d}{rest}"


def apply_block_header_item_style(table: QTableWidget, item: QTableWidgetItem, is_block: bool) -> None:
    """Blockkopf-/Paketkopf-Zeilen optisch kleiner und kursiv darstellen."""
    font = table.font()
    dark = app_theme_is_dark()
    if is_block:
        font.setItalic(True)
        point_size = font.pointSize()
        if point_size and point_size > 7:
            font.setPointSize(point_size - 1)
        item.setForeground(QColor(170, 170, 170) if dark else QColor(95, 95, 95))
    else:
        font.setItalic(False)
        item.setForeground(QColor(235, 235, 235) if dark else QColor(0, 0, 0))
    item.setFont(font)

def is_block_dtype(dtype: Any) -> bool:
    return str(dtype or "").upper() == "BLOCK"


class SortableTableWidgetItem(QTableWidgetItem):
    """QTableWidgetItem mit optionalem Sortierschluessel in Qt.UserRole+1."""
    def __lt__(self, other):
        a = self.data(Qt.UserRole + 1)
        b = other.data(Qt.UserRole + 1) if isinstance(other, QTableWidgetItem) else None
        if a is not None and b is not None:
            return str(a) < str(b)
        return super().__lt__(other)

def set_windows_app_id() -> None:
    """Sorgt unter Windows dafuer, dass das Taskleistenicon sauber gruppiert wird."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FoxAir.PhnixControl.0.2.30")
    except Exception:
        pass



class ReaderWorker(DeviceIdentityIOMixin, QObject):
    connected = Signal()
    disconnected = Signal()
    error = Signal(str)
    log = Signal(str)
    frame_decoded = Signal(object)
    raw_chunk = Signal(bytes)
    tx_chunk = Signal(bytes)
    read_sent = Signal(int, int, int)
    read_failed = Signal(int, int, int, str)
    modbus_tcp_failed = Signal(object, str)
    tx_blocked_attempt = Signal(str, int, int, int)
    identity_event = Signal(str, str, object)

    def __init__(self, host: str, port: int, regmap: RegisterMap, backend_label: str = "Warmlink RAW TCP", write_single: bool = False, transport: str = "tcp", serial_port: str = "COM3", baudrate: int = 9600, parity: str = "N", bytesize: int = 8, stopbits: float = 1.0):
        super().__init__()
        self.host = host
        self.port = port
        self.regmap = regmap
        self.backend_label = backend_label
        self.write_single = bool(write_single)
        self.transport = str(transport or "tcp")
        self.modbus_tcp = ModbusTcpSession() if self.transport == MODBUS_TCP else None
        self._framing_hint = ""
        self.serial_port = str(serial_port or "COM3")
        self.baudrate = int(baudrate)
        self.parity = str(parity or "N")
        self.bytesize = int(bytesize)
        self.stopbits = float(stopbits)
        self.running = False
        self._stop_requested = False
        self.client = None
        self.buf = bytearray()
        self.write_queue: queue.Queue[tuple[str, int, int, int, int, bool]] = queue.Queue()
        self.tx_blocked = False
        self.next_write_monotonic = 0.0
        self.last_send_monotonic = 0.0
        self.last_send_desc = ""
        self.rx_after_last_send = True
        self.rx_timeout_logged = False
        self.total_rx_bytes = 0
        self.rx_restbuffer_since_monotonic = 0.0
        self.init_identity_io()

    def set_tx_blocked(self, blocked: bool) -> int:
        """Set the final, low-level TX barrier and atomically discard queued work."""
        self.tx_blocked = bool(blocked)
        dropped = 0
        if blocked:
            while True:
                try: self.write_queue.get_nowait(); dropped += 1
                except queue.Empty: break
        return dropped
    @Slot()
    def run(self):
        self.running = True
        try:
            if self._stop_requested:
                return
            if self.transport == "serial":
                self.log.emit(f"Verbinde zu {self.serial_port} {self.baudrate},{self.bytesize}{self.parity}{self.stopbits:g} ({self.backend_label}) ...")
                self.client = ModbusSerialClient(self.serial_port, baudrate=self.baudrate, parity=self.parity, bytesize=self.bytesize, stopbits=self.stopbits, timeout=0.5)
            else:
                self.log.emit(f"Verbinde zu {self.host}:{self.port} ({self.backend_label}) ...")
                self.client = WarmlinkSocketClient(self.host, self.port, timeout=0.5)
            self.client.connect()
            if self._stop_requested:
                return
            self.connected.emit()
            self.log.emit("Verbunden. Lese Stream ...")
            if self.transport == "serial" and "Warmlink" in self.backend_label:
                self.log.emit("Hinweis: Warmlink RAW ueber COM nutzt Bus 0x63. Am normalen User-Modbus-Anschluss meist Standard Modbus / Unit 1 waehlen.")

            while self.running:
                self._flush_write_queue()
                try:
                    chunk = self.client.recv(4096)
                    if self._stop_requested:
                        break
                    if not chunk:
                        self.log.emit("Verbindung geschlossen (EOF).")
                        break

                    identity_rx = self.identity_service_active
                    if not identity_rx:
                        self.raw_chunk.emit(chunk)
                    self.total_rx_bytes += len(chunk)
                    if self.transport == "serial" and not self.identity_service_active:
                        self.log.emit(f"SERIAL RX Rohdaten: {len(chunk)} Byte, HEX={hexdump(chunk, -1)}")
                    self.rx_after_last_send = True
                    self.rx_timeout_logged = False
                    if self.modbus_tcp is not None:
                        for request, frame, error in self.modbus_tcp.receive(chunk):
                            if error:
                                self._modbus_tcp_failed(request, error)
                            else:
                                self.frame_decoded.emit(frame)
                        continue
                    parsed_frames = self._parse_rx_chunk(chunk)

                    self._discard_stale_rx_restbuffer()

                    for parsed in parsed_frames:
                        if identity_rx:
                            self._identity_route_frame(parsed[6])
                            continue
                        frame = decode_frame(parsed, self.regmap)
                        self.frame_decoded.emit(frame)

                except socket.timeout:
                    self._discard_stale_rx_restbuffer()
                    self._check_rx_timeout()
                    self._flush_write_queue()
                    continue

        except Exception as exc:
            if self.running:
                self.error.emit("Identity-Service: Transportfehler (Details geschützt)." if self.identity_service_active else str(exc))
        finally:
            if self.client:
                self.client.close()
            self.running = False
            self.disconnected.emit()

    def _parse_rx_chunk(self, chunk: bytes) -> list:
        """Append one transport chunk, parse all frames and report the real tail."""
        self.buf.extend(chunk)
        before_parse_len = len(self.buf)
        if self.transport == "tcp" and self.write_single and not self.identity_service_active:
            hint = framing_hint(self.buf, native_tcp=False)
            if hint and hint != self._framing_hint and not hint.startswith("Hinweis: FC03-Daten"):
                self._framing_hint = hint
                self.log.emit(hint)
        parsed_frames = find_frames(self.buf, max_len=512)
        after_parse_len = len(self.buf)
        if self.identity_service_active:
            self.rx_restbuffer_since_monotonic = time.monotonic() if self.buf else 0.0
            return parsed_frames
        if parsed_frames:
            self.log.emit(
                f"DEBUG RX-Parser: {len(parsed_frames)} Frame(s) direkt nach Eingang verarbeitet, "
                f"Buffer {before_parse_len}->{after_parse_len} Byte"
            )
            if after_parse_len:
                self.rx_restbuffer_since_monotonic = time.monotonic()
                self.log.emit(
                    f"RX-Restbuffer nach Frame-Verarbeitung behalten: {after_parse_len} Byte, "
                    f"HEX={hexdump(bytes(self.buf), -1)}"
                )
            else:
                self.rx_restbuffer_since_monotonic = 0.0
        elif before_parse_len:
            if after_parse_len:
                if self.rx_restbuffer_since_monotonic <= 0.0:
                    self.rx_restbuffer_since_monotonic = time.monotonic()
                self.log.emit(
                    "DEBUG RX-Parser: nach Eingang noch kein vollstaendiges Frame, "
                    f"Restbuffer behalten: {after_parse_len} Byte, HEX={hexdump(bytes(self.buf), -1)}"
                )
            else:
                self.rx_restbuffer_since_monotonic = 0.0
                self.log.emit(
                    "DEBUG RX-Parser: nach Eingang kein gueltiges Frame; "
                    f"Restdaten verworfen: {before_parse_len} Byte"
                )
        # find_frames returns only complete, CRC-valid frames.  Surface the
        # useful OTA meaning here as well as the parser diagnostics, even when
        # raw capture is disabled.  This does not touch normal Modbus decoding.
        for parsed in parsed_frames:
            ota_text = format_ota_frame_for_visible_log(parsed[6])
            if ota_text:
                self.log.emit(ota_text)
        return parsed_frames

    def _discard_stale_rx_restbuffer(self) -> None:
        if not self.buf:
            self.rx_restbuffer_since_monotonic = 0.0
            return
        if self.rx_restbuffer_since_monotonic <= 0.0:
            self.rx_restbuffer_since_monotonic = time.monotonic()
            return
        if time.monotonic() - self.rx_restbuffer_since_monotonic < 3.0:
            return
        rest = bytes(self.buf)
        if self.transport == "tcp" and self.write_single and not self.identity_service_active:
            hint = framing_hint(rest, native_tcp=False)
            if hint and hint != self._framing_hint:
                self._framing_hint = hint
                self.log.emit(hint)
        self.buf.clear()
        self.rx_restbuffer_since_monotonic = 0.0
        if self.identity_service_active:
            return
        self.log.emit(
            f"RX-Restbuffer verworfen: {len(rest)} Byte, kein gültiges Frame; "
            f"HEX={hexdump(rest, -1)}"
        )

    @Slot()
    def stop(self):
        self._stop_requested = True
        self.running = False
        if self.client:
            self.client.close()

    def enqueue_write(self, addr: int, value: int, slave_addr: int = DEFAULT_BUS_ADDR, post_delay_ms: int = 0, write_single: Optional[bool] = None, *, request_context=None):
        use_single = self.write_single if write_single is None else bool(write_single)
        entry = ("write", slave_addr, addr, value, post_delay_ms, use_single)
        if request_context is not None:
            entry += (None, request_context)
        if not self._enqueue_io(entry):
            return False
        delay_text = f", danach Pause {post_delay_ms} ms" if post_delay_ms > 0 else ""
        self.log.emit(
            f"WRITE in Sendewarteschlange: bus=0x{slave_addr:02X}, "
            f"addr={addr} / 0x{addr:04X}, value={value} / 0x{value:04X}{delay_text}"
        )

    def enqueue_write_block(self, addr: int, values: list[int] | tuple[int, ...], slave_addr: int = DEFAULT_BUS_ADDR, post_delay_ms: int = 0, *, identity_token=None):
        vals = [int(v) & 0xFFFF for v in values]
        if not self._enqueue_io(("write_block", slave_addr, addr, vals, post_delay_ms, False), identity_token):
            return False
        if identity_token is not None:
            self.log.emit("Identity-Service: FC10 0x63 / 7001 / 10 vorgemerkt; Payload geschützt.")
            return True
        delay_text = f", danach Pause {post_delay_ms} ms" if post_delay_ms > 0 else ""
        preview_vals = ", ".join(f"{addr + i}={v}/0x{v:04X}" for i, v in enumerate(vals[:8]))
        more = "" if len(vals) <= 8 else f" ... (+{len(vals) - 8})"
        self.log.emit(
            f"WRITE-Block in Sendewarteschlange: bus=0x{slave_addr:02X}, "
            f"start={addr} / 0x{addr:04X}, qty={len(vals)}{delay_text}; "
            f"{preview_vals}{more}"
        )

    def enqueue_read(self, addr: int, quantity: int = 1, slave_addr: int = DEFAULT_BUS_ADDR, post_delay_ms: int = 0, *, identity_token=None, request_context=None):
        entry = ("read", slave_addr, addr, quantity, post_delay_ms, False)
        if request_context is not None:
            entry += (None, request_context)
        if not self._enqueue_io(entry, identity_token):
            return False
        if identity_token is not None:
            return True
        delay_text = f", danach Pause {post_delay_ms} ms" if post_delay_ms > 0 else ""
        self.log.emit(
            f"READ in Sendewarteschlange: bus=0x{slave_addr:02X}, "
            f"addr={addr} / 0x{addr:04X}, anzahl={quantity}{delay_text}"
        )

    def begin_identity_service(self, guard):
        if self.modbus_tcp is not None:
            return None
        return super().begin_identity_service(guard)

    def _modbus_tcp_failed(self, request, error):
        self.log.emit(f"Modbus TCP Unit {request.unit}, Register {request.address}: {error}")
        if request.context is not None:
            self.modbus_tcp_failed.emit(request.context, error)

    def _flush_write_queue(self):
        while self.running:
            now = time.monotonic()
            if self.modbus_tcp is not None:
                if timed_out := self.modbus_tcp.expire(now):
                    self._modbus_tcp_failed(timed_out, "Antwort-Timeout.")
                    if self.modbus_tcp.buffer:
                        raise ValueError("Modbus TCP: Timeout mit unvollständigem Telegramm.")
                if self.modbus_tcp.pending is not None:
                    return
            if self.next_write_monotonic > now:
                return

            try:
                with self._identity_lock:
                    entry = self.write_queue.get_nowait()
                    kind, slave_addr, addr, value_or_quantity, post_delay_ms, use_single_write = entry[:6]
                    identity_token = entry[6] if len(entry) == 7 else None
                    self._normal_tx_busy = identity_token is None
            except queue.Empty:
                return

            if self.tx_blocked:
                size = len(value_or_quantity) if kind == "write_block" else 1
                self.log.emit("Firmware-Capture aktiv – Senden gesperrt.")
                self.tx_blocked_attempt.emit(kind, int(slave_addr), int(addr), int(size))
                self._normal_tx_busy = False
                continue

            try:
                if self.buf and not self.identity_service_active:
                    self.log.emit(
                        f"DEBUG RX-Buffer erst beim naechsten Send-Zyklus gesehen: "
                        f"{len(self.buf)} Byte stehen vor {kind.upper()} noch im Parser-Buffer"
                    )
                if kind == "read":
                    frame = build_read_frame(addr, value_or_quantity, slave_addr=slave_addr)
                    action = (
                        f"READ gesendet: bus=0x{slave_addr:02X}, "
                        f"addr={addr} / 0x{addr:04X}, anzahl={value_or_quantity}, "
                        f"TX={hexdump(frame, -1)}"
                    )
                elif kind == "write_block":
                    vals = [int(v) & 0xFFFF for v in value_or_quantity]
                    frame = build_write_registers_frame(addr, vals, slave_addr=slave_addr)
                    preview_vals = ", ".join(f"{addr + i}={v}/0x{v:04X}" for i, v in enumerate(vals[:8]))
                    more = "" if len(vals) <= 8 else f" ... (+{len(vals) - 8})"
                    action = (
                        f"WRITE Block gesendet (FC16): bus=0x{slave_addr:02X}, "
                        f"start={addr} / 0x{addr:04X}, qty={len(vals)}, "
                        f"TX={hexdump(frame, -1)}; {preview_vals}{more}"
                    )
                else:
                    if use_single_write:
                        frame = build_write_single_frame(addr, value_or_quantity, slave_addr=slave_addr)
                        fc_text = "FC06"
                    else:
                        frame = build_write_frame(addr, value_or_quantity, slave_addr=slave_addr)
                        fc_text = "FC16"
                    action = (
                        f"WRITE gesendet ({fc_text}): bus=0x{slave_addr:02X}, "
                        f"addr={addr} / 0x{addr:04X}, value={value_or_quantity} / 0x{value_or_quantity:04X}, "
                        f"TX={hexdump(frame, -1)}"
                    )

                if not self.client or not self.client.is_connected():
                    self.error.emit("Nicht verbunden, kann nicht senden.")
                    if kind == "read":
                        self.read_failed.emit(int(addr), int(value_or_quantity), int(slave_addr), "Nicht verbunden")
                    continue
                # Last safety barrier immediately before both TX accounting and send.
                if self.tx_blocked:
                    self.log.emit("Firmware-Capture aktiv – Senden gesperrt.")
                    self.tx_blocked_attempt.emit(kind, int(slave_addr), int(addr), len(frame))
                    continue
                if self.modbus_tcp is not None:
                    if identity_token is not None:
                        raise ValueError("Der Identity-Service benötigt einen RTU-Bus.")
                    context = entry[7] if len(entry) == 8 else None
                    frame = self.modbus_tcp.send(frame, now, context)
                    action = f"Modbus TCP {kind.upper()}: Unit {slave_addr}, Register {addr}, TX={hexdump(frame, -1)}"
                if identity_token is not None:
                    if not self._identity_before_send(identity_token, kind):
                        continue
                else:
                    self.tx_chunk.emit(frame)
                self.client.send(frame)
                if self.modbus_tcp is not None and context is not None:
                    context["time"] = time.time()
                    context["tcp_queued"] = False
                if identity_token is not None:
                    self.identity_event.emit(identity_token, "sent", kind)
                    action = f"Identity-Service: {kind} gesendet (Rohdaten geschützt)."
                if kind == "read":
                    self.read_sent.emit(int(addr), int(value_or_quantity), int(slave_addr))
                self.last_send_monotonic = time.monotonic()
                self.last_send_desc = action
                self.rx_after_last_send = False
                self.rx_timeout_logged = False
                self.log.emit(action)
                if post_delay_ms > 0:
                    self.next_write_monotonic = time.monotonic() + (post_delay_ms / 1000.0)
                    return
            except Exception as exc:
                if identity_token is not None:
                    self.identity_event.emit(identity_token, "error", None)
                    continue
                if self.modbus_tcp is not None:
                    request = self.modbus_tcp.pending
                    self.modbus_tcp.pending = None
                    if request is not None:
                        self._modbus_tcp_failed(request, str(exc))
                    elif len(entry) == 8:
                        self.modbus_tcp_failed.emit(entry[7], str(exc))
                    raise
                self.error.emit(str(exc))
                if kind == "read":
                    self.read_failed.emit(int(addr), int(value_or_quantity), int(slave_addr), str(exc))
            finally:
                self._normal_tx_busy = False

    def _check_rx_timeout(self):
        if self.transport != "serial":
            return
        if self.rx_after_last_send or self.rx_timeout_logged or self.last_send_monotonic <= 0:
            return
        if (time.monotonic() - self.last_send_monotonic) >= 1.2:
            self.rx_timeout_logged = True
            self.log.emit("SERIAL RX-Timeout: nach Sendung kam keine Antwort. Bitte pruefen: richtige Kommunikationsart/Unit, A/B vertauscht, Baudrate/Parity, Abschlusswiderstand, Adapter im RS485-Mode.")








class OnOffTimerEditorDialog(TargetedCloudDialogMixin, QDialog):
    CLOUD_REGISTERS = {**SILENT_TIMER_CODES, **KG_TIMER_CODES}
    CLOUD_PURPOSE = "onoff_timer"
    """Editor fuer WP Ein/Aus Timer 1..6.

    Registerschema:
      1256..1267 = Timer 1..6 Start/Stop Zeit, je zwei Register
      1268 = Timer 1+2 Aktiv/Tage, 1269 = Timer 3+4, 1270 = Timer 5+6
      pro Byte: Bit7 aktiv, Bit0..6 Mo..So
      Low-Byte = erster Timer im Paar, High-Byte = zweiter Timer im Paar
    """
    CIRCULATION_REGS = frozenset(range(1326, 1334))
    CIRCULATION_MASKS = (1332, 1333)
    CIRCULATION_BACKENDS = ("standard_modbus", "warmlink_raw")
    TIMER_REGS = set(range(1256, 1271)) | set(range(1244, 1250)) | CIRCULATION_REGS
    DAY_BITS = TimerEditorDialog.DAY_BITS
    ACTIVE_BIT = TimerEditorDialog.ACTIVE_BIT
    LOCAL_WRITE_DELAY_MS = 1200

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self._programmatic = False
        self.fields: dict[int, dict[str, Any]] = {}
        self._timer_read_sequence_active = False
        self._timer_read_sequence_step = ""
        self._local_baseline = {}
        self._circulation_read_at = None
        self._local_dirty = set()
        self._local_dirty_days = set()
        self._cloud_baseline = {}
        self._cloud_dirty = set()
        self._cloud_pending = {}
        self.setWindowTitle("WP Ein/Aus / Silentmodus / Zirkulation")
        self.setMinimumWidth(650)
        self.setMinimumHeight(540)
        self._build_ui()
        self._connect_edit_signals()
        self._init_cloud_snapshot()
        self.load_from_live_values()
        self._update_cloud_actions()

    def _time_reg(self, timer_no: int, stop: bool = False) -> int:
        if timer_no >= 7:
            return 1326 + (timer_no - 7) * 2 + int(stop)
        return 1256 + (timer_no - 1) * 2 + (1 if stop else 0)

    def _mask_reg(self, timer_no: int) -> int:
        if timer_no >= 7:
            return 1332 + (timer_no - 7) // 2
        return 1268 + ((timer_no - 1) // 2)

    def _uses_high_byte(self, timer_no: int) -> bool:
        return (timer_no % 2) == 0

    def _build_ui(self):
        layout = QVBoxLayout(self)
        hint = QLabel("WP Ein/Aus: 6 Timer mit Start/Stop, Aktiv und Tagen Mo-So. Dazu Silentmodus und 3 lokale Zirkulationszeitfenster.")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        top = QHBoxLayout()
        self.status_label = QLabel("Bereit.")
        self.status_label.setMinimumWidth(220)
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #666;")
        top.addStretch(1)
        top.addWidget(self.status_label)
        layout.addLayout(top)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        for timer_no in range(1, 7):
            self._add_timer_tab(timer_no)
        self._add_silent_tab()
        for timer_no in range(7, 10):
            self._add_timer_tab(timer_no)

        buttons = QHBoxLayout()
        self.load_btn = QPushButton("Aus Live-Werten laden")
        self.read_btn = QPushButton("Timer von WP lesen")
        self.send_btn = QPushButton("Aktiven Tab schreiben")
        self.send_all_btn = QPushButton("Alle WP-Timer schreiben")
        self.close_btn = QPushButton("Schließen")
        self.load_btn.clicked.connect(self.load_from_live_values)
        self.read_btn.clicked.connect(self.read_from_wp)
        self.send_btn.clicked.connect(self.send_values)
        self.send_all_btn.clicked.connect(self.send_all_values)
        self.close_btn.clicked.connect(self.close)
        for w in (self.load_btn, self.read_btn, self.send_btn, self.send_all_btn):
            buttons.addWidget(w)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)

    def set_write_status(self, text: str) -> None:
        self.status_label.setText(str(text))
        self._update_cloud_actions()

    def _add_timer_tab(self, timer_no: int):
        widget = QWidget()
        form = QFormLayout(widget)
        start_reg = self._time_reg(timer_no, False)
        stop_reg = self._time_reg(timer_no, True)
        mask_reg = self._mask_reg(timer_no)

        start_hour = QSpinBox(); start_hour.setRange(0, 23)
        start_min = QSpinBox(); start_min.setRange(0, 59)
        start_layout = QHBoxLayout(); start_layout.addWidget(start_hour); start_layout.addWidget(QLabel(":")); start_layout.addWidget(start_min); start_layout.addStretch(1)

        stop_hour = QSpinBox(); stop_hour.setRange(0, 24 if timer_no >= 7 else 23)
        stop_min = QSpinBox(); stop_min.setRange(0, 59)
        stop_layout = QHBoxLayout(); stop_layout.addWidget(stop_hour); stop_layout.addWidget(QLabel(":")); stop_layout.addWidget(stop_min); stop_layout.addStretch(1)

        active_cb = QCheckBox("Timer aktiv")
        day_layout = QVBoxLayout()
        day_top = QHBoxLayout()
        day_top.addWidget(active_cb)
        day_top.addStretch(1)
        day_layout.addLayout(day_top)
        checks = []
        day_bits_layout = QHBoxLayout()
        days = self.DAY_BITS if timer_no < 7 else tuple(
            (f"Tag {(index + 1) % 7}", 1 << index) for index in range(7)
        )
        for label, bit in days:
            cb = QCheckBox(label)
            cb.setProperty("day_bit", bit)
            checks.append(cb)
            day_bits_layout.addWidget(cb)
        day_bits_layout.addStretch(1)
        day_layout.addLayout(day_bits_layout)

        form.addRow(f"Ein / Start ({start_reg}):", start_layout)
        form.addRow(f"Aus / Stop ({stop_reg}):", stop_layout)
        form.addRow(f"Tage/Aktiv ({mask_reg}):", day_layout)

        fld = {
            "start_reg": start_reg, "stop_reg": stop_reg, "mask_reg": mask_reg,
            "start_hour": start_hour, "start_min": start_min,
            "stop_hour": stop_hour, "stop_min": stop_min,
            "active_cb": active_cb, "day_checks": checks,
        }
        self.fields[timer_no] = fld
        if timer_no >= 7:
            hint = QLabel("WW-Zirkulation bei H40=1. Tagesnummern entsprechen der Geräteuhr.")
            hint.setWordWrap(True)
            form.addRow(hint)
        self.tabs.addTab(widget, f"Timer {timer_no}" if timer_no < 7 else f"Zirkulation {timer_no - 6}")

    def _add_silent_tab(self):
        widget = QWidget()
        form = QFormLayout(widget)
        self.silent_start_enable_cb = QCheckBox("Start aktiv")
        self.silent_stop_enable_cb = QCheckBox("Stop aktiv")
        self.silent_start_hour = QSpinBox(); self.silent_start_hour.setRange(0, 23)
        self.silent_start_min = QSpinBox(); self.silent_start_min.setRange(0, 59)
        self.silent_stop_hour = QSpinBox(); self.silent_stop_hour.setRange(0, 23)
        self.silent_stop_min = QSpinBox(); self.silent_stop_min.setRange(0, 59)
        start_time = QHBoxLayout(); start_time.addWidget(self.silent_start_hour); start_time.addWidget(QLabel(":")); start_time.addWidget(self.silent_start_min); start_time.addStretch(1)
        stop_time = QHBoxLayout(); stop_time.addWidget(self.silent_stop_hour); stop_time.addWidget(QLabel(":")); stop_time.addWidget(self.silent_stop_min); stop_time.addStretch(1)
        form.addRow("Start aktiv (1244):", self.silent_start_enable_cb)
        form.addRow("Startzeit (1245/1246):", start_time)
        form.addRow("Stop aktiv (1247):", self.silent_stop_enable_cb)
        form.addRow("Stopzeit (1248/1249):", stop_time)
        hint = QLabel("Silentmodus Timer: Start und Stop können getrennt aktiviert werden.")
        hint.setWordWrap(True)
        form.addRow("Info:", hint)
        self.tabs.addTab(widget, "Silentmodus")

    def _is_silent_tab(self) -> bool:
        return self.tabs.currentIndex() == 6

    def _current_timer_no(self) -> int:
        index = self.tabs.currentIndex()
        return index if index > 6 else max(1, min(6, index + 1))

    def _is_circulation_tab(self):
        return self.tabs.currentIndex() > 6

    def _has_focus(self, *widgets: QWidget) -> bool:
        focus = QApplication.focusWidget()
        if focus is None:
            return False
        return any(focus is w or w.isAncestorOf(focus) for w in widgets)

    def _set_time_widgets(self, hour_widget: QSpinBox, min_widget: QSpinBox, raw: int, force: bool = False):
        if not force and self._has_focus(hour_widget, min_widget):
            return
        hour, minute = decode_hhmm(raw)
        hour_widget.setValue(max(0, min(hour_widget.maximum(), hour)))
        min_widget.setValue(max(0, min(59, minute)))

    def _timer_day_byte_from_controls(self, timer_no: int) -> int:
        fld = self.fields[timer_no]
        value = self.ACTIVE_BIT if fld["active_cb"].isChecked() else 0
        for cb in fld["day_checks"]:
            if cb.isChecked():
                value |= int(cb.property("day_bit"))
        return value & 0xFF

    def _byte_from_pair_raw(self, timer_no: int, raw: int) -> int:
        return ((raw >> 8) & 0xFF) if self._uses_high_byte(timer_no) else (raw & 0xFF)

    def _set_day_controls_from_byte(self, timer_no: int, byte: int):
        fld = self.fields[timer_no]
        fld["active_cb"].setChecked(bool(byte & self.ACTIVE_BIT))
        for cb in fld["day_checks"]:
            cb.setChecked(bool(byte & int(cb.property("day_bit"))))

    def _local_mask_for_timer(self, timer_no):
        """Change this timer's byte only; its partner comes from the last read."""
        reg = self._mask_reg(timer_no)
        if reg not in self._local_baseline:
            raise ValueError(f"Partner-Byte von Register {reg} unbekannt; zuerst Timer lesen.")
        raw = self._local_baseline[reg]
        byte = self._timer_day_byte_from_controls(timer_no)
        return replace_word_byte(raw, "high" if self._uses_high_byte(timer_no) else "low", byte)

    def _autoload_cloud(self):
        # Use the existing initial-read timer for either supported transport.
        if not self.isVisible():
            return
        if self.main_window.control_transport() == "cloud":
            super()._autoload_cloud()
        elif self.main_window.control_transport() in LOCAL_TRANSPORTS and self.main_window.control_can_read():
            self.read_from_wp()

    def load_from_live_values(self, *, preserve_edits=False):
        if self.main_window.control_transport() == "cloud":
            self.read_cloud_snapshot()
            return
        for reg_no in sorted(self.TIMER_REGS):
            reg = self.main_window.latest_regs.get(reg_no)
            if reg is not None and getattr(reg, "value_source", "local") != "cloud":
                self.update_from_live_register(reg, force=not preserve_edits)

    def update_from_live_register(self, reg, force: bool = False):
        if self.main_window.control_transport() == "cloud" and not force:
            return
        reg_no = int(reg.reg)
        if reg_no not in self.TIMER_REGS:
            return
        raw = int(reg.raw_value) & 0xFFFF
        local = self.main_window.control_transport() != "cloud"
        if local:
            self._local_baseline[reg_no] = raw
            if reg_no not in (1268, 1269, 1270, *self.CIRCULATION_MASKS):
                if force or self._cloud_value(reg_no) == raw:
                    self._local_dirty.discard(reg_no)
                if reg_no in self._local_dirty:
                    return
        previous = self._programmatic
        self._programmatic = True
        try:
            if 1244 <= reg_no <= 1249:
                if reg_no == 1244:
                    self.silent_start_enable_cb.setChecked(bool(raw))
                elif reg_no == 1245:
                    self.silent_start_hour.setValue(max(0, min(23, raw)))
                elif reg_no == 1246:
                    self.silent_start_min.setValue(max(0, min(59, raw)))
                elif reg_no == 1247:
                    self.silent_stop_enable_cb.setChecked(bool(raw))
                elif reg_no == 1248:
                    self.silent_stop_hour.setValue(max(0, min(23, raw)))
                elif reg_no == 1249:
                    self.silent_stop_min.setValue(max(0, min(59, raw)))
            elif 1256 <= reg_no <= 1267 or 1326 <= reg_no <= 1331:
                start, first = (1326, 7) if reg_no in self.CIRCULATION_REGS else (1256, 1)
                timer_no = (reg_no - start) // 2 + first
                fld = self.fields.get(timer_no)
                if not fld:
                    return
                if (reg_no - start) % 2 == 0:
                    self._set_time_widgets(fld["start_hour"], fld["start_min"], raw, force=force)
                else:
                    self._set_time_widgets(fld["stop_hour"], fld["stop_min"], raw, force=force)
            elif 1268 <= reg_no <= 1270 or reg_no in self.CIRCULATION_MASKS:
                first_timer = 7 + (reg_no - 1332) * 2 if reg_no in self.CIRCULATION_MASKS else 1 + (reg_no - 1268) * 2
                for timer_no in (first_timer, first_timer + 1):
                    fld = self.fields.get(timer_no)
                    if not fld:
                        continue
                    byte = self._byte_from_pair_raw(timer_no, raw)
                    if local:
                        if force or self._timer_day_byte_from_controls(timer_no) == byte:
                            self._local_dirty_days.discard(timer_no)
                        if timer_no in self._local_dirty_days:
                            continue
                    self._set_day_controls_from_byte(timer_no, byte)
        finally:
            self._programmatic = previous

    def _pair_raw_from_controls(self, first_timer_no: int) -> int:
        low = self._timer_day_byte_from_controls(first_timer_no)
        high = self._timer_day_byte_from_controls(first_timer_no + 1)
        return ((high & 0xFF) << 8) | (low & 0xFF)

    def timer_values(self, timer_no: Optional[int] = None) -> list[tuple[int, int, str]]:
        if timer_no is None:
            timer_no = self._current_timer_no()
        fld = self.fields[timer_no]
        if timer_no >= 7:
            title = f"Zirkulation Timer {timer_no - 6}"
            return [(fld["start_reg"], self._cloud_value(fld["start_reg"]), f"{title} Start"),
                    (fld["stop_reg"], self._cloud_value(fld["stop_reg"]), f"{title} Ende"),
                    (fld["mask_reg"], self._local_mask_for_timer(timer_no), f"{title} Aktiv/Tage")]
        return [
            (fld["start_reg"], encode_hhmm(int(fld["start_hour"].value()), int(fld["start_min"].value())), f"WP Ein/Aus Timer {timer_no} Start"),
            (fld["stop_reg"], encode_hhmm(int(fld["stop_hour"].value()), int(fld["stop_min"].value())), f"WP Ein/Aus Timer {timer_no} Stop"),
            (fld["mask_reg"], self._cloud_value(fld["mask_reg"]) if self.main_window.control_transport() == "cloud" else self._local_mask_for_timer(timer_no), f"WP Ein/Aus Timer {timer_no} Aktiv/Tage + Partner-Byte erhalten"),
        ]

    def all_timer_values(self) -> list[tuple[int, int, str]]:
        out: list[tuple[int, int, str]] = []
        for timer_no in range(1, 7):
            fld = self.fields[timer_no]
            out.append((fld["start_reg"], encode_hhmm(int(fld["start_hour"].value()), int(fld["start_min"].value())), f"WP Ein/Aus Timer {timer_no} Start"))
            out.append((fld["stop_reg"], encode_hhmm(int(fld["stop_hour"].value()), int(fld["stop_min"].value())), f"WP Ein/Aus Timer {timer_no} Stop"))
        for first_timer, reg_no in ((1, 1268), (3, 1269), (5, 1270)):
            out.append((reg_no, self._pair_raw_from_controls(first_timer), f"WP Ein/Aus Timer {first_timer}+{first_timer+1} Aktiv/Tage"))
        return out

    def silent_timer_values(self) -> list[tuple[int, int, str]]:
        return [
            (1244, 1 if self.silent_start_enable_cb.isChecked() else 0, "Silentmodus Timer Start aktivieren"),
            (1245, int(self.silent_start_hour.value()) & 0xFFFF, "Silentmodus Timer Start Stunde"),
            (1246, int(self.silent_start_min.value()) & 0xFFFF, "Silentmodus Timer Start Minute"),
            (1247, 1 if self.silent_stop_enable_cb.isChecked() else 0, "Silentmodus Timer Stop aktivieren"),
            (1248, int(self.silent_stop_hour.value()) & 0xFFFF, "Silentmodus Timer Stop Stunde"),
            (1249, int(self.silent_stop_min.value()) & 0xFFFF, "Silentmodus Timer Stop Minute"),
        ]

    def _dry_run_lines(self, values: list[tuple[int, int, str]], slave_addr: int) -> list[str]:
        # PRIVATE fix53: Im Display-Bus nutzen Timer-/SG-/Popup-Mehrfachwrites
        # denselben Bedienwertpfad wie normale Display-Parameterwrites. Der Dry-Run
        # soll deshalb nicht mehr faelschlich direkte 12xx/13xx-FC06-Frames anzeigen.
        helper = getattr(self.main_window, "_timer_write_preview_lines", None)
        if callable(helper):
            return helper(values, slave_addr)
        lines = []
        for addr, value, label in values:
            frame, wire_addr, wire_slave, note, fc_text = self.main_window._build_write_frame_for_backend(addr, value, slave_addr)
            note_text = f" ({note})" if note else ""
            lines.append(f"{label}: Reg {addr}/0x{addr:04X} -> wire {wire_addr}/0x{wire_addr:04X} = {value}/0x{value:04X} {fc_text} TX={hexdump(frame, -1)}{note_text}")
        return lines

    def show_dry_run(self):
        try:
            self.main_window._log("WP EIN/AUS TIMER Dry-Run aktiver Tab:\n" + "\n".join(self._dry_run_lines(self.timer_values(), DEFAULT_BUS_ADDR)))
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Timer-Werte", str(exc))

    def show_dry_run_all(self):
        try:
            self.main_window._log("WP EIN/AUS TIMER Dry-Run alle 6:\n" + "\n".join(self._dry_run_lines(self.all_timer_values(), DEFAULT_BUS_ADDR)))
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Timer-Werte", str(exc))

    def _connect_edit_signals(self):
        """Track edits by register, never by an individual byte of a pair."""
        for timer_no, fld in self.fields.items():
            for reg, widgets in (
                (fld["start_reg"], (fld["start_hour"], fld["start_min"])),
                (fld["stop_reg"], (fld["stop_hour"], fld["stop_min"])),
                (fld["mask_reg"], (fld["active_cb"], *fld["day_checks"])),
            ):
                for widget in widgets:
                    signal = widget.toggled if isinstance(widget, QCheckBox) else widget.valueChanged
                    signal.connect(lambda _value, r=reg, t=timer_no: self._edited(r, t))
        for reg, widget in (
            (1244, self.silent_start_enable_cb), (1245, self.silent_start_hour),
            (1246, self.silent_start_min), (1247, self.silent_stop_enable_cb),
            (1248, self.silent_stop_hour), (1249, self.silent_stop_min),
        ):
            signal = widget.toggled if isinstance(widget, QCheckBox) else widget.valueChanged
            signal.connect(lambda _value, r=reg: self._edited(r))
        self.tabs.currentChanged.connect(lambda _index: self._update_cloud_actions())

    def _edited(self, register, timer_no=None):
        if self._programmatic:
            return
        if self.main_window.control_transport() == "cloud":
            if register in self.CIRCULATION_REGS:
                return
            self._cloud_edited(register)
            return
        if register in (1268, 1269, 1270, *self.CIRCULATION_MASKS):
            baseline = self._local_baseline.get(register)
            if baseline is not None and self._timer_day_byte_from_controls(timer_no) == self._byte_from_pair_raw(timer_no, baseline):
                self._local_dirty_days.discard(timer_no)
            else:
                self._local_dirty_days.add(timer_no)
        elif self._cloud_value(register) == self._local_baseline.get(register):
            self._local_dirty.discard(register)
        else:
            self._local_dirty.add(register)

    def _cloud_value(self, register):
        if register in SILENT_TIMER_CODES:
            return next(value for reg, value, _ in self.silent_timer_values() if reg == register)
        if register in (1268, 1269, 1270):
            first = (register - 1268) * 2 + 1
            return self._pair_raw_from_controls(first)
        timer_no = (register - 1326) // 2 + 7 if register in self.CIRCULATION_REGS else (register - 1256) // 2 + 1
        fld = self.fields[timer_no]
        pair = ("start_hour", "start_min") if register % 2 == 0 else ("stop_hour", "stop_min")
        hour, minute = fld[pair[0]].value(), fld[pair[1]].value()
        if timer_no >= 7 and register % 2 and hour == 24:
            return 0x1800 if minute == 0 else None
        return encode_hhmm(hour, minute)

    def _cloud_edited(self, register):
        if self._programmatic or self.main_window.control_transport() != "cloud":
            return
        if self._cloud_value(register) == self._cloud_baseline.get(register):
            self._cloud_dirty.discard(register)
        else:
            self._cloud_dirty.add(register)
        self._update_cloud_actions()

    def _validated_cloud_values(self, values):
        valid = {}
        for reg, raw in values.items():
            try:
                if reg in KG_TIMER_CODES:
                    valid[reg] = kg_word(KG_TIMER_CODES[reg], raw)
                elif reg in SILENT_TIMER_CODES and isinstance(raw, int) and (
                    0 <= raw <= SILENT_TIMER_LIMITS[SILENT_TIMER_CODES[reg]]
                ):
                    valid[reg] = raw
            except (TypeError, ValueError):
                continue
        return valid

    def _apply_cloud_snapshot(self, values):
        # An incomplete read invalidates missing baselines but never sends 0.
        self._cloud_baseline = dict(values)
        self._programmatic = True
        try:
            for reg, raw in values.items():
                if reg not in self._cloud_dirty:
                    self.update_from_live_register(SimpleNamespace(reg=reg, raw_value=raw), force=True)
        finally:
            self._programmatic = False
        for reg in tuple(self._cloud_dirty):
            self._cloud_edited(reg)
        self._update_cloud_actions()

    def _reset_cloud_source(self):
        self._local_baseline.clear()
        self._circulation_read_at = None
        self._local_dirty.clear()
        self._local_dirty_days.clear()
        self._cloud_baseline.clear()
        self._cloud_dirty.clear()
        self._cloud_pending.clear()
        self._programmatic = True
        try:
            for reg in sorted(self.CLOUD_REGISTERS):
                self.update_from_live_register(SimpleNamespace(reg=reg, raw_value=0), force=True)
        finally:
            self._programmatic = False
        self._update_cloud_actions()

    def connection_changed(self):
        old = self._control_identity
        super().connection_changed()
        if old != self._control_identity and self._control_identity.transport != "cloud":
            self.load_from_live_values()
        self._update_cloud_actions()

    def _active_cloud_registers(self):
        if self._is_circulation_tab():
            return frozenset()
        if self._is_silent_tab():
            return frozenset(SILENT_TIMER_CODES)
        fld = self.fields[self._current_timer_no()]
        return frozenset((fld["start_reg"], fld["stop_reg"], fld["mask_reg"]))

    def _update_cloud_actions(self):
        if not hasattr(self, "tabs"):
            return
        cloud = self.main_window.control_transport() == "cloud"
        self.load_btn.setText("Cloud neu laden" if cloud else "Aus Live-Werten laden")
        self.read_btn.setText("Cloud lesen" if cloud else "Timer von WP lesen")
        if self._is_circulation_tab():
            available = self.main_window.control_transport() in self.CIRCULATION_BACKENDS
            self.load_btn.setEnabled(available)
            self.read_btn.setEnabled(available)
            self.send_btn.setEnabled(available)
            self.send_all_btn.setEnabled(False)
            return
        self.load_btn.setEnabled(True)
        self.read_btn.setEnabled(True)
        if not cloud:
            self.send_btn.setEnabled(True)
            self.send_all_btn.setEnabled(True)
            return
        current = self._active_cloud_registers()
        all_wp = frozenset(KG_TIMER_CODES)
        valid = self.cloud_request is None and self.main_window.control_can_write()
        self.send_btn.setEnabled(bool(valid and current <= self._cloud_baseline.keys()
                                      and current & self._cloud_dirty))
        self.send_all_btn.setEnabled(bool(valid and all_wp <= self._cloud_baseline.keys()
                                          and all_wp & self._cloud_dirty))
        self.send_btn.setToolTip("Nur geänderte Werte; alle Register des Tabs müssen vorher frisch gelesen sein.")
        self.send_all_btn.setToolTip("Alle sechs Timer, nur geänderte Werte und ganze 16-Bit-Tagesmasken.")

    def _send_cloud_values(self, *, all_timers=False):
        if self.cloud_request is not None:
            self.status_label.setText("Cloud-Lesen läuft; bitte anschließend schreiben.")
            return
        needed = frozenset(KG_TIMER_CODES) if all_timers else self._active_cloud_registers()
        missing = needed - self._cloud_baseline.keys()
        if missing:
            self.status_label.setText("Cloud: Daten unvollständig für " +
                                      ", ".join(str(r) for r in sorted(missing)) + "; zuerst lesen.")
            return
        items = (self.all_timer_values() if all_timers else
                 self.silent_timer_values() if self._is_silent_tab() else self.timer_values())
        # For a shared register always compose BOTH timer bytes from their UI
        # controls; the UI contains no manually editable raw byte.
        writes = [(reg, self._cloud_value(reg), self._cloud_value(reg))
                  for reg, _raw, _label in items if reg in self._cloud_dirty]
        if not writes:
            self.status_label.setText("Keine geänderten Timerwerte.")
            return
        self._cloud_pending = {reg: value for reg, _raw, value in writes}
        error = self.main_window.control_write_registers(
            writes, "WP Ein/Aus Timer Cloud", expected_context=self._control_identity)
        if error:
            self._cloud_pending.clear()
        self.status_label.setText(error or "Cloud-Batch gesendet; frischen Readback abwarten …")
        self._update_cloud_actions()

    def write_readback_confirmed(self, register):
        # A newer edit remains dirty when an older submitted word is confirmed.
        value = self._cloud_pending.pop(register, None)
        if value is None:
            return
        self._cloud_baseline[register] = value
        self._cloud_edited(register)


    TIMER_READ_LABEL_SILENT = "Silentmodus Timer 1244-1249"
    TIMER_READ_LABEL_ONOFF = "WP Ein/Aus Timer 1256-1270"
    TIMER_READ_LABEL_CIRCULATION = "Zirkulation Timer 1326-1333"
    TIMER_READ_STEP_DELAY_MS = 600

    def read_from_wp(self):
        if self._is_circulation_tab():
            if self.main_window.control_transport() in self.CIRCULATION_BACKENDS:
                self.status_label.setText("Lese Zirkulationszeiten …")
                self.main_window.send_read_request(1326, 8, slave_addr=DEFAULT_BUS_ADDR,
                                                   label=self.TIMER_READ_LABEL_CIRCULATION)
            return
        if self.main_window.control_transport() == "cloud":
            self.read_cloud_snapshot()
            return
        self._timer_read_sequence_active = True
        self._timer_read_sequence_step = "silent"
        self.main_window.remove_pending_read_requests_by_label(
            {self.TIMER_READ_LABEL_SILENT, self.TIMER_READ_LABEL_ONOFF},
            log_prefix="TIMER READ",
        )
        self.status_label.setText("Lese Silentmodus Timer 1244-1249 ...")
        self.main_window.send_read_request(1244, 6, slave_addr=DEFAULT_BUS_ADDR, label=self.TIMER_READ_LABEL_SILENT)
        self.main_window._log("WP Ein/Aus/Silent Timer Lesen angefordert: Sequenz startet mit Silentmodus Timer 1244-1249.")

    def _start_onoff_timer_read(self, status_text: str):
        if self.main_window.control_transport() == "cloud":
            self._timer_read_sequence_active = False
            return
        if not self.isVisible():
            self._timer_read_sequence_active = False
            self._timer_read_sequence_step = ""
            return
        self._timer_read_sequence_active = True
        self._timer_read_sequence_step = "onoff"
        self.status_label.setText(status_text)
        self.main_window.send_read_request(1256, 15, slave_addr=DEFAULT_BUS_ADDR, label=self.TIMER_READ_LABEL_ONOFF)

    def on_timer_read_response(self, label: str, start_addr: int, quantity: int):
        if label == self.TIMER_READ_LABEL_CIRCULATION and (start_addr, quantity) == (1326, 8):
            self._circulation_read_at = time.monotonic()
            self.status_label.setText("Zirkulationszeiten gelesen.")
            return
        if label == self.TIMER_READ_LABEL_SILENT and int(start_addr) == 1244 and int(quantity) == 6:
            if self._timer_read_sequence_active:
                self.status_label.setText("Silentmodus Timer gelesen. Lese WP Ein/Aus Timer 1256-1270 ...")
                QTimer.singleShot(self.TIMER_READ_STEP_DELAY_MS, lambda: self._start_onoff_timer_read("Silentmodus Timer gelesen. Lese WP Ein/Aus Timer 1256-1270 ..."))
            else:
                self.status_label.setText("Silentmodus Timer gelesen.")
            return
        if label == self.TIMER_READ_LABEL_ONOFF and int(start_addr) == 1256 and int(quantity) == 15:
            self._timer_read_sequence_active = False
            self._timer_read_sequence_step = ""
            self.status_label.setText("Timerwerte erfolgreich gelesen.")

    def show_timer_read_timeout(self, label: str, start_addr: int, quantity: int):
        if label == self.TIMER_READ_LABEL_CIRCULATION:
            self._circulation_read_at = None
            self.status_label.setText("Zirkulationszeiten konnten nicht gelesen werden.")
            return
        if label == self.TIMER_READ_LABEL_SILENT and int(start_addr) == 1244 and int(quantity) == 6:
            if self._timer_read_sequence_active:
                self.status_label.setText("Silentmodus Timer Timeout. Lese WP Ein/Aus Timer 1256-1270 ...")
                QTimer.singleShot(self.TIMER_READ_STEP_DELAY_MS, lambda: self._start_onoff_timer_read("Silentmodus Timer Timeout. Lese WP Ein/Aus Timer 1256-1270 ..."))
            else:
                self.status_label.setText("Silentmodus Timer Timeout. Timeout; vorhandene Werte bleiben erhalten.")
            return
        if label == self.TIMER_READ_LABEL_ONOFF and int(start_addr) == 1256 and int(quantity) == 15:
            self._timer_read_sequence_active = False
            self._timer_read_sequence_step = ""
            self.status_label.setText("WP Ein/Aus Timer Timeout. Vorhandene Live-Werte bleiben erhalten.")

    def send_values(self):
        if self._is_circulation_tab():
            if self.main_window.control_transport() not in self.CIRCULATION_BACKENDS:
                return
            if self._circulation_read_at is None or time.monotonic() - self._circulation_read_at > 60:
                self.status_label.setText("Zirkulationszeiten vor dem Schreiben frisch lesen.")
                return
            try:
                values = self.timer_values()
                if any(value is None for _, value, _ in values):
                    raise ValueError("Bei Stunde 24 muss die Minute 00 sein.")
                accepted = self.main_window.send_timer_values(DEFAULT_BUS_ADDR, values, self.LOCAL_WRITE_DELAY_MS,
                                                               title="Zirkulation Timer")
                if accepted:
                    self._circulation_read_at = None
            except ValueError as exc:
                QMessageBox.warning(self, "Ungültige Timer-Werte", str(exc))
            return
        if self.main_window.control_transport() == "cloud":
            self._send_cloud_values(all_timers=False)
            return
        try:
            if self._is_silent_tab():
                self.main_window.send_timer_values(DEFAULT_BUS_ADDR, self.silent_timer_values(), self.LOCAL_WRITE_DELAY_MS, title="Silentmodus Timer")
            else:
                timer_no = self._current_timer_no()
                self.main_window.send_timer_values(DEFAULT_BUS_ADDR, self.timer_values(timer_no), self.LOCAL_WRITE_DELAY_MS, title=f"WP Ein/Aus Timer {timer_no}")
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Timer-Werte", str(exc))

    def send_all_values(self):
        if self.main_window.control_transport() == "cloud":
            self._send_cloud_values(all_timers=True)
            return
        try:
            for timer_no in (1, 3, 5):
                self._local_mask_for_timer(timer_no)
            self.main_window.send_timer_values(DEFAULT_BUS_ADDR, self.all_timer_values(), self.LOCAL_WRITE_DELAY_MS, title="WP Ein/Aus Timer 1-6")
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Timer-Werte", str(exc))




class RegisterQuickWriteDialog(QDialog):
    GENERIC_VALUE_MAPS: dict[str, dict[int, str]] = {
        "TIMER_MODE": {
            0: "Warmwasser",
            1: "Heizen",
            2: "Kühlen",
            3: "Warmwasser + Heizen",
            4: "Warmwasser + Kühlen",
            9: "keinen Modus ändern / Code 9",
        },
        "MODE_0_4": {
            0: "WW",
            1: "HZ",
            2: "Kühlen",
            3: "WW + HZ",
            4: "WW + Kühlen",
        },
        "RUN_MODE": {
            0: "WW",
            1: "HZ",
            2: "Kühlen",
            3: "WW + HZ",
            4: "WW + Kühlen",
        },
        "SG_MODE": {
            0: "Aus",
            1: "Einfach / 1 Kontakt",
            2: "Erweitert / 2 Kontakte",
        },
        "ON_OFF": {
            0: "Aus",
            1: "Ein",
        },
    }

    def __init__(self, main_window: "MainWindow", reg_no: int, slave_addr: int = DEFAULT_BUS_ADDR):
        super().__init__(main_window)
        self.main_window = main_window
        self.reg_no = int(reg_no)
        self.slave_addr = int(slave_addr)
        info = self.main_window.regmap.get(self.reg_no)
        self.byte_fields = (getattr(info, "metadata", None) or {}).get("byte_fields", {})
        self.value_map = self._value_map_for_register()
        self._programmatic = False
        self._last_raw: Optional[int] = None
        self._flash_token = 0
        self.setWindowTitle(f"Register {self.reg_no} schnell schreiben")
        self.setMinimumWidth(560)
        self._build_ui()
        self.refresh_from_live()

    def _dict_to_int_map(self, raw_map) -> dict[int, str]:
        out: dict[int, str] = {}
        if not isinstance(raw_map, dict):
            return out
        for key, label in raw_map.items():
            try:
                raw = int(key, 0) if isinstance(key, str) else int(key)
            except Exception:
                continue
            out[raw] = str(label)
        return dict(sorted(out.items()))

    def _value_map_for_register(self) -> dict[int, str]:
        info = self.main_window.regmap.get(self.reg_no)
        merged: dict[int, str] = {}

        # 1) Technische/deutsche Mapping-Werte aus der normalen value_map bevorzugen.
        if info and info.value_map:
            merged.update({int(k): str(v) for k, v in info.value_map.items()})

        # 2) JSON-Felder direkt lesen, damit app_values auch dann funktionieren,
        # wenn RegisterMap sie bewusst nicht in die technische value_map übernimmt.
        reg_def = getattr(self.main_window, "register_defs", {}).get(str(self.reg_no), {})
        if isinstance(reg_def, dict):
            json_map = self._dict_to_int_map(reg_def.get("value_map") or reg_def.get("values"))
            for raw, label in json_map.items():
                merged.setdefault(raw, label)
            app_map = self._dict_to_int_map(reg_def.get("app_values"))
            for raw, label in app_map.items():
                merged.setdefault(raw, label)

        if merged:
            return dict(sorted(merged.items()))

        dtype = (info.dtype if info and info.dtype else "RAW").upper()
        if dtype in self.GENERIC_VALUE_MAPS:
            return dict(self.GENERIC_VALUE_MAPS[dtype])
        if dtype == "DIGI1":
            name = (info.name if info and info.name else "").lower()
            if any(token in name for token in ("an/aus", "ein/aus", "aktiv", "enable", "silent", "kühlfunktion", "ww-funktion")):
                return dict(self.GENERIC_VALUE_MAPS["ON_OFF"])
        return {}

    def _build_ui(self):
        layout = QVBoxLayout(self)
        info = self.main_window.regmap.get(self.reg_no)
        name = info.name if info and info.name else "unbekannt"
        dtype = info.dtype if info and info.dtype else "RAW"
        self.title_label = QLabel(f"Register {self.reg_no} / 0x{self.reg_no:04X}  |  {name}  [{dtype}]")
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        reg_def = getattr(self.main_window, "register_defs", {}).get(str(self.reg_no), {})
        info_text = register_extra_info_text(reg_def, include_source=False, reg_no=self.reg_no, device_model=self.main_window.current_device_model()) if isinstance(reg_def, dict) else ""
        if info_text:
            self.description_label = QLabel(info_text.replace("\n", "   |   "))
            self.description_label.setWordWrap(True)
            self.description_label.setStyleSheet("QLabel { background: #fffbe8; border: 1px solid #d8d0a0; padding: 6px; color: #333; }")
            layout.addWidget(self.description_label)

        form = QFormLayout()
        layout.addLayout(form)
        self.current_raw_label = QLabel("--")
        self.current_decoded_label = QLabel("--")
        self.cloud_value_label = QLabel("--")
        self.write_value_edit = QLineEdit()
        scale_hint = self.main_window._write_scale_hint(self.reg_no)
        self.write_value_edit.setPlaceholderText("z.B. 1,5" if scale_hint else "z.B. 55")
        self.write_value_edit.textEdited.connect(self._write_value_text_edited)
        form.addRow("aktueller Rohwert:", self.current_raw_label)
        form.addRow("aktueller Wert:", self.current_decoded_label)
        form.addRow("Cloud-Wert:", self.cloud_value_label)

        if self.byte_fields:
            self.byte_field_combo = QComboBox()
            for position, field in self.byte_fields.items():
                self.byte_field_combo.addItem(f"{field['code']} – {field['name']}", position)
            self.byte_field_combo.currentIndexChanged.connect(self.write_value_edit.clear)
            form.addRow("Bytefeld:", self.byte_field_combo)
            self.write_value_edit.setPlaceholderText("Wert für das gewählte Feld")

        if self.value_map:
            self.value_combo = QComboBox()
            self.value_combo.addItem("Klartext auswählen ...", None)
            for raw, label in sorted(self.value_map.items()):
                self.value_combo.addItem(f"{label}  ({raw} / 0x{raw & 0xFFFF:04X})", int(raw) & 0xFFFF)
            self.value_combo.currentIndexChanged.connect(self._value_combo_changed)
            form.addRow("Klartext:", self.value_combo)
        else:
            self.value_combo = None

        label = "zu schreibender Benutzerwert:" if scale_hint else "zu schreibender Wert:"
        if scale_hint:
            label += f" ({scale_hint})"
        form.addRow(label, self.write_value_edit)
        self.status_label = QLabel("Bereit.")
        self.status_label.setWordWrap(True)
        form.addRow("Status:", self.status_label)

        buttons = QHBoxLayout()
        self.read_btn = QPushButton("Lesen")
        self.write_btn = QPushButton("Schreiben")
        self.close_btn = QPushButton("Schließen")
        self.read_btn.clicked.connect(self.read_register)
        self.write_btn.clicked.connect(self.write_register)
        self.close_btn.clicked.connect(self.close)
        buttons.addWidget(self.read_btn)
        buttons.addWidget(self.write_btn)
        self.cloud_read_btn = QPushButton("Cloud lesen")
        self.cloud_write_btn = QPushButton("Cloud schreiben")
        self.cloud_read_btn.clicked.connect(self.read_cloud_register)
        self.cloud_write_btn.clicked.connect(self.write_cloud_register)
        buttons.addWidget(self.cloud_read_btn)
        buttons.addWidget(self.cloud_write_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)
        if self.main_window._is_cloud_only_register(self.reg_no):
            self.read_btn.setEnabled(False)
            self.write_btn.setEnabled(False)
        self.update_cloud_actions()

    def update_cloud_actions(self):
        connected = self.main_window.is_cloud_connected()
        cloud_only = self.main_window._is_cloud_only_register(self.reg_no)
        self.read_btn.setEnabled(not cloud_only)
        info = getattr(self.main_window.regmap.get(self.reg_no), "metadata", None) or {}
        backends = info.get("write_backends")
        self.write_btn.setEnabled(not cloud_only and info.get("write_allowed") is not False
                                  and (not backends or self.main_window.current_backend_key() in backends))
        self.cloud_read_btn.setVisible(bool(connected and self.main_window.cloud_code_for_register(self.reg_no)))
        self.cloud_read_btn.setEnabled(getattr(self.main_window, "cloud_read_thread", None) is None)
        self.cloud_write_btn.setVisible(bool(
            connected and self.main_window.cloud_code_for_register(self.reg_no, require_write_allowed=True)
        ))

    def read_cloud_register(self):
        self._cloud_read_pending = True
        self.status_label.setText("Lese Cloud-Wert ...")
        error = self.main_window.read_cloud_register(self.reg_no)
        if error:
            self.cloud_read_completed(error=error)

    def cloud_read_completed(self, error: str = ""):
        self._cloud_read_pending = False
        self.refresh_from_live()
        self.status_label.setText("Cloud-Lesen fehlgeschlagen: " + error if error else
                                  "Cloud-Wert gelesen: " + self.cloud_value_label.text())

    def update_from_cloud_value(self):
        self.refresh_from_live()

    def write_cloud_register(self):
        self.main_window.open_cloud_write_for_register(self.reg_no, self.write_value_edit.text())

    def _parse_bus(self) -> int:
        return int(self.slave_addr)

    def _select_combo_value(self, raw: int):
        if self.value_combo is None:
            return
        raw &= 0xFFFF
        self._programmatic = True
        try:
            for idx in range(self.value_combo.count()):
                data = self.value_combo.itemData(idx)
                if data is not None and int(data) == raw:
                    self.value_combo.setCurrentIndex(idx)
                    return
            self.value_combo.setCurrentIndex(0)
        finally:
            self._programmatic = False

    def _value_combo_changed(self):
        if self._programmatic or self.value_combo is None:
            return
        data = self.value_combo.currentData()
        if data is None:
            return
        value = int(data) & 0xFFFF
        self._programmatic = True
        try:
            self.write_value_edit.setText(self.main_window._display_write_input_for_register(self.reg_no, value))
        finally:
            self._programmatic = False

    def _write_value_text_edited(self):
        if self._programmatic:
            return
        try:
            raw = self.main_window.parse_register_write_value(self.reg_no, self.write_value_edit.text()) & 0xFFFF
        except Exception:
            if self.value_combo is not None:
                self._programmatic = True
                try:
                    self.value_combo.setCurrentIndex(0)
                finally:
                    self._programmatic = False
            return
        self._select_combo_value(raw)

    def _flash_value_labels(self) -> None:
        self._flash_token += 1
        token = self._flash_token
        style = "QLabel { background: #ffff82; padding: 2px; }"
        self.current_raw_label.setStyleSheet(style)
        self.current_decoded_label.setStyleSheet(style)
        def clear_flash() -> None:
            if self._flash_token != token:
                return
            self.current_raw_label.setStyleSheet("")
            self.current_decoded_label.setStyleSheet("")
        QTimer.singleShot(FLASH_CHANGED_ROW_MS, self, clear_flash)

    def refresh_from_live(self):
        self.update_cloud_actions()
        overlay = getattr(self.main_window, "cloud_overlay_by_reg", {}).get(self.reg_no, {})
        self.cloud_value_label.setText(str(overlay.get("value", "--")))
        if self.main_window._is_cloud_only_register(self.reg_no):
            # Cloud numbers are engineering values; they have no Modbus raw word.
            self.current_raw_label.setText("--")
            self.current_decoded_label.setText("--")
            value = overlay.get("engineering_value")
            reg = self.main_window.latest_regs.get(self.reg_no)
            if value is None and reg is not None:
                value = getattr(reg, "cloud_value", None)
            if value is not None and not self.write_value_edit.isModified() and not self.write_value_edit.hasFocus():
                self.write_value_edit.setText(str(value))
            return
        old_raw = self._last_raw
        reg = self.main_window.latest_regs.get(self.reg_no)
        if reg is None:
            value = self.main_window.last_values.get(self.reg_no)
            if value is None:
                self.current_raw_label.setText("--")
                self.current_decoded_label.setText("--")
                return
            raw = int(value) & 0xFFFF
            info = self.main_window.regmap.get(self.reg_no)
            decoded = format_register_value(raw, info)
        else:
            raw = int(reg.raw_value) & 0xFFFF
            decoded = self.main_window._display_value_for_main_table(reg)
        self.current_raw_label.setText(f"{raw} / 0x{raw:04X} / signed={s16(raw)}")
        self.current_decoded_label.setText(decoded)
        if old_raw is not None and old_raw != raw:
            self._flash_value_labels()
        self._last_raw = raw
        self._select_combo_value(raw)
        if not self.byte_fields and not self.write_value_edit.text().strip() and not self.write_value_edit.hasFocus():
            self.write_value_edit.setText(self.main_window._display_write_input_for_register(self.reg_no, raw))

    def update_from_live_register(self, reg):
        if int(reg.reg) == self.reg_no:
            self.refresh_from_live()
            self.status_label.setText("Gelesener Rohwert aktualisiert.")

    def read_register(self, *, readback=False):
        if self.main_window._is_cloud_only_register(self.reg_no):
            return
        try:
            self.status_label.setText("Lese Register ...")
            self.main_window.send_read_request(self.reg_no, 1, slave_addr=self._parse_bus(), label=f"Popup Register {self.reg_no}", priority="readback" if readback else "manual",
                start_delay_ms=WARMLINK_READBACK_DELAY_MS if readback and self.main_window.current_backend_key() == "warmlink_raw" else 0)
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Leseanforderung", str(exc))

    def write_register(self):
        if self.main_window._is_cloud_only_register(self.reg_no):
            return
        try:
            if self.byte_fields:
                position = self.byte_field_combo.currentData()
                field = self.byte_fields[position]
                text = self.write_value_edit.text()
                if field["type"] == "DIGI5":
                    scaled = self.main_window._parse_decimal_text(text) * 10
                    if not scaled.is_finite() or not 0 <= scaled <= field["write_max"]:
                        raise ValueError("Der Faktor liegt außerhalb von 0 bis 10.")
                    if scaled != scaled.to_integral_value():
                        raise ValueError("Der Faktor muss in Schritten von 0,1 angegeben werden.")
                    byte = int(scaled)
                else:
                    byte = self.main_window._parse_int_text(text)
                self.main_window.write_packed_register_field(
                    self.reg_no, position, byte, self._parse_bus(), self._report_packed_write)
                return
            value = self.main_window.parse_register_write_value(self.reg_no, self.write_value_edit.text()) & 0xFFFF
            self.status_label.setText("Schreibe Register ...")
            self.main_window.send_register_write(self.reg_no, value, slave_addr=self._parse_bus(), label=f"Popup Register {self.reg_no}")
        except ValueError as exc:
            QMessageBox.warning(self, "Ungültiger Schreibwert", str(exc))
        except Exception as exc:
            QMessageBox.warning(self, "Ungültiger Schreibwert", str(exc))

    def _report_packed_write(self, message):
        if self.isVisible():
            self.status_label.setText(message)

    def show_write_ack(self, wire_addr: int, value: int):
        self.status_label.setText(
            f"Schreiben bestätigt: Register {self.reg_no} / 0x{self.reg_no:04X} "
            f"(wire 0x{int(wire_addr):04X}) = {int(value) & 0xFFFF} / 0x{int(value) & 0xFFFF:04X}. Lese Wert erneut ..."
        )
        try:
            self.read_register(readback=True)
        except Exception:
            # ACK ist bereits der Schreiberfolg; ein ausbleibender Readback darf das nicht als Fehler darstellen.
            self.status_label.setText("Schreiben bestätigt. Automatisches Nachlesen konnte nicht gestartet werden.")

    def show_write_readback_timeout(self):
        text = "Schreiben bestätigt. Automatisches Nachlesen ohne Antwort."
        if self.main_window.current_backend_key() == "warmlink_raw":
            if self.main_window._backend_settings("warmlink_raw").get("transport", "tcp") == "tcp":
                text += " LTE/TCP wird bei dauerhaft fehlender Antwort kontrolliert neu verbunden."
            else:
                text += " Späte Antwort abwarten oder Verbindung neu aufbauen."
        self.status_label.setText(text)
















class DualBusLoggerDialog(QDialog):
    """Dual-Bus Diagnose-Logger für Display- und Warmlink-Bus.

    Absichtlich als eigener Dialog gekapselt, damit die Funktion später leicht
    wieder entfernt werden kann. Die beiden Streams füllen keine Hauptliste und
    verändern keine Registerwerte; sie loggen nur Zeit, Bus, Rohframes und
    Änderungen. Auf dem Warmlink-Bus kann aktiv gepollt werden, weil dort passiv
    oft wenig Verkehr anliegt.
    """

    WARMLINK_POLL_BLOCKS = [
        (1011, 6, "Soll/Flags 1011-1016"),
        (1157, 3, "Solltemperaturen 1157-1159"),
        (2011, 4, "Status 2011-2014"),
        (2019, 1, "Lastausgang 2019"),
        (2045, 4, "Temperaturen 2045-2048"),
        (2077, 1, "Durchfluss 2077"),
        (2081, 10, "Fehler 2081-2090"),
    ]

    # Diagnose: bewusst begrenzter Display/DWIN-Scan fuer Reverse Engineering.
    # Kein Vollscan ueber den gesamten DWIN-Speicher, damit der Display-Bus nicht zugemüllt wird.
    DISPLAY_DWIN_SCAN_BLOCKS = [
        (3001, 21, "DWIN 3001ff zyklischer Anzeige-/Iconblock"),
        (4544, 4, "DWIN 11C0 Defrost/Icon-Kandidaten"),
        (4720, 16, "DWIN 1270 Wertebereich"),
        (4736, 16, "DWIN 1280 Wertebereich"),
        (4752, 16, "DWIN 1290 Wertebereich"),
        (4768, 16, "DWIN 12A0 Wertebereich"),
        (4784, 16, "DWIN 12B0 Wertebereich"),
        (4800, 16, "DWIN 12C0 Wertebereich"),
        (4816, 16, "DWIN 12D0 Wertebereich"),
        (4832, 16, "DWIN 12E0 Wertebereich"),
        (4848, 16, "DWIN 12F0 Wertebereich"),
        (5920, 8, "DWIN 1720 Present-Mode Text/Pointer"),
        (5936, 8, "DWIN 1730 Operating-Status Text/Pointer"),
    ]

    # Diagnose: Display-Bus Teilnehmer 0x01 aktiv pollen.
    # Ziel: prüfen, ob die Istwerte auf dem Display-Bus von Unit 0x01 kommen
    # und mit den bekannten Warmlink-Registern korrelieren.
    DISPLAY_UNIT1_SCAN_BLOCKS = [
        (2011, 4, "Display Unit 0x01 Status 2011-2014"),
        (2019, 1, "Display Unit 0x01 Lastausgang 2019"),
        (2045, 4, "Display Unit 0x01 Temperaturen 2045-2048"),
        (2077, 1, "Display Unit 0x01 Durchfluss 2077"),
        (2099, 51, "Display Unit 0x01 Rohstatus 2099ff"),
    ]

    # Fix19/Fix21: Aktiver Paketblock-Test auf dem Display-Bus.
    # Historisch kamen die WP/Display-Daten paketweise in 90-Register-Bloecken.
    # Fix21 sendet diese Tests sequenziell (1 Read -> Antwort/Timeout -> naechster Read),
    # damit langsame Antworten nicht mehr dem falschen Startblock zugeordnet werden.
    DISPLAY_PACKET_SCAN_STARTS = [1001, 1091, 1181, 1271, 1361, 1451, 1541, 2001, 2091]
    # Unit 0x03 zuerst: im Test bestaetigt fuer 1001/1091. Danach Vergleichseinheiten.
    # Fix21: 0x02 und 0x05 ebenfalls testweise aufnehmen, weil sie auf dem
    # Display-Bus als echte Teilnehmer erscheinen. 0x00 wird NICHT aktiv
    # gelesen: das ist Modbus-Broadcast/System-Adresse; bei Reads ist keine
    # Antwort zu erwarten.
    DISPLAY_PACKET_SCAN_UNITS = [0x03, 0x01, 0x04, 0x02, 0x05]

    # Fix21: gleicher Paketblock-Test auf dem Warmlink-/WP-Bus. Damit pruefen wir,
    # ob die 10xx-/Parameterpakete auch direkt von einer WP-Adresse lieferbar sind
    # und nicht nur von der Display-Unit 0x03. Getestet wird die eingestellte
    # Warmlink Unit plus Unit 0x01 als Vergleich, falls abweichend.
    WARMLINK_PACKET_SCAN_STARTS = DISPLAY_PACKET_SCAN_STARTS

    # Alias fuer alte interne Referenzen; absichtlich nicht extern genutzt.
    DISPLAY_SCAN_BLOCKS = DISPLAY_DWIN_SCAN_BLOCKS

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self.setWindowTitle("Dual-Bus Logger (Diagnose)")
        self.setWindowIcon(app_icon())
        self.resize(980, 680)

        self.display_thread: Optional[QThread] = None
        self.display_worker: Optional[ReaderWorker] = None
        self.warmlink_thread: Optional[QThread] = None
        self.warmlink_worker: Optional[ReaderWorker] = None
        self.display_last: Dict[tuple[int, int], int] = {}
        self.warmlink_last: Dict[tuple[int, int], int] = {}
        self.warmlink_pending_reads: list[dict[str, Any]] = []
        self.display_pending_reads: list[dict[str, Any]] = []
        self.display_passive_pending_reads: list[dict[str, Any]] = []
        self.display_passive_seen: Dict[tuple[Any, ...], float] = {}
        self.known_warmlink_values: Dict[int, dict[str, Any]] = {}
        self.display_correlation_seen: set[tuple[int, int, int, int]] = set()
        self._stopping = False
        self.display_frames = 0
        self.warmlink_frames = 0
        self.display_last_frame_monotonic = 0.0
        self.display_raw_bin: Optional[BinaryIO] = None
        self.display_raw_hex: Optional[BinaryIO] = None
        self.display_raw_start_monotonic = 0.0
        self.display_raw_file_path = ""
        self.display_raw_hex_path = ""
        self.display_raw_bytes = 0
        self.display_raw_chunks = 0
        self.display_packet_scan_index = 0
        self.warmlink_packet_scan_index = 0
        self.dual_worker_controller = DualLoggerWorkerController(self, ReaderWorker)

        layout = QVBoxLayout(self)
        info = QLabel(
            "Dual-Bus Diagnose-Logger: Display-Bus passiv/aktiv mithören und Warmlink-Bus aktiv pollen. "
            "Verifizierte Broadcast-Paketblöcke Unit 0x00 werden ins Hauptfenster übernommen; aktive Display-Reads bleiben Diagnose; "
            "unsichere DWIN-/Fremdblöcke bleiben Diagnose. V0.2.38: DualLogger ist getrennt; aktive Display-Pakettests bleiben Diagnose, Broadcast 0x00 hat Priorität fürs Hauptfenster."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        grid = QGridLayout()
        layout.addLayout(grid)

        host_default = str(getattr(main_window, "host_edit", QLineEdit(DEFAULT_HOST)).text() or DEFAULT_HOST)
        self.display_host_edit = QLineEdit(host_default)
        self.display_port_spin = QSpinBox(); self.display_port_spin.setRange(1, 65535); self.display_port_spin.setValue(2002)
        self.display_unit_spin = QSpinBox(); self.display_unit_spin.setRange(1, 247); self.display_unit_spin.setValue(3)

        self.warmlink_host_edit = QLineEdit(host_default)
        self.warmlink_port_spin = QSpinBox(); self.warmlink_port_spin.setRange(1, 65535); self.warmlink_port_spin.setValue(2001)
        self.warmlink_unit_spin = QSpinBox(); self.warmlink_unit_spin.setRange(1, 247); self.warmlink_unit_spin.setValue(DEFAULT_BUS_ADDR)
        self.warmlink_poll_cb = QCheckBox("Warmlink aktiv pollen")
        self.warmlink_poll_cb.setChecked(True)
        self.warmlink_poll_interval_spin = QSpinBox(); self.warmlink_poll_interval_spin.setRange(2, 3600); self.warmlink_poll_interval_spin.setValue(10); self.warmlink_poll_interval_spin.setSuffix(" s")
        self.display_passive_analyzer_cb = QCheckBox("Display Passiv-Analyzer / Rohframes + Korrelation")
        self.display_passive_analyzer_cb.setChecked(True)
        self.display_raw_file_cb = QCheckBox("Display RAW-Datenstrom in .bin + .hex.txt mitschreiben")
        self.display_raw_file_cb.setChecked(False)
        self.display_scan_cb = QCheckBox("Display/DWIN Unit 0x03 Kandidaten aktiv scannen")
        self.display_scan_cb.setChecked(False)
        self.display_unit1_scan_cb = QCheckBox("Display Unit 0x01 Livewerte aktiv pollen")
        self.display_unit1_scan_cb.setChecked(False)
        self.display_packet_scan_cb = QCheckBox("Display Paketblock-Test aktiv (sequenziell, Unit 3/1/4/2/5, 1001ff..2091ff, Qty 90)")
        self.display_packet_scan_cb.setChecked(False)
        self.display_packet_scan_cb.setToolTip("Nur Diagnose: liest ganze 90er-Paketbloecke sequenziell auf Unit 0x03/0x01/0x04/0x02/0x05. Antworten werden nur diagnostisch geloggt; Hauptfenster nutzt Broadcast Unit 0x00. Unit 0x00 ist Broadcast/System und wird nicht aktiv gelesen.")
        self.warmlink_packet_scan_cb = QCheckBox("Warmlink/WP Paketblock-Test aktiv (sequenziell, Warmlink Unit + 0x01, Qty 90)")
        self.warmlink_packet_scan_cb.setChecked(False)
        self.warmlink_packet_scan_cb.setToolTip("Nur Diagnose: prueft, ob 1001ff..2091ff auch direkt ueber den Warmlink-/WP-Bus kommen. Getestet wird die eingestellte Warmlink Unit und zusaetzlich Unit 0x01.")
        self.display_scan_interval_spin = QSpinBox(); self.display_scan_interval_spin.setRange(5, 3600); self.display_scan_interval_spin.setValue(20); self.display_scan_interval_spin.setSuffix(" s")

        grid.addWidget(QLabel("Display Host:"), 0, 0); grid.addWidget(self.display_host_edit, 0, 1)
        grid.addWidget(QLabel("Display Port:"), 0, 2); grid.addWidget(self.display_port_spin, 0, 3)
        grid.addWidget(QLabel("Display Unit:"), 0, 4); grid.addWidget(self.display_unit_spin, 0, 5)
        grid.addWidget(QLabel("Warmlink Host:"), 1, 0); grid.addWidget(self.warmlink_host_edit, 1, 1)
        grid.addWidget(QLabel("Warmlink Port:"), 1, 2); grid.addWidget(self.warmlink_port_spin, 1, 3)
        grid.addWidget(QLabel("Warmlink Unit:"), 1, 4); grid.addWidget(self.warmlink_unit_spin, 1, 5)
        grid.addWidget(self.warmlink_poll_cb, 2, 0, 1, 2)
        grid.addWidget(QLabel("Warmlink Poll-Intervall:"), 2, 2); grid.addWidget(self.warmlink_poll_interval_spin, 2, 3)
        grid.addWidget(self.display_passive_analyzer_cb, 3, 0, 1, 3)
        grid.addWidget(self.display_raw_file_cb, 3, 3, 1, 3)
        grid.addWidget(self.display_scan_cb, 4, 0, 1, 2)
        grid.addWidget(self.display_unit1_scan_cb, 4, 2, 1, 2)
        grid.addWidget(self.display_packet_scan_cb, 5, 0, 1, 6)
        grid.addWidget(self.warmlink_packet_scan_cb, 6, 0, 1, 6)
        grid.addWidget(QLabel("Aktiv-Scan-Intervall:"), 7, 0); grid.addWidget(self.display_scan_interval_spin, 7, 1)

        buttons = QHBoxLayout()
        self.start_btn = QPushButton("Start Dual-Log")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.poll_now_btn = QPushButton("Warmlink jetzt pollen")
        self.display_scan_now_btn = QPushButton("Display jetzt scannen")
        self.clear_btn = QPushButton("Log leeren")
        apply_button_icon(
            self.clear_btn,
            "assets/icons/clear_log.svg",
            "Plattforms-Log leeren",
            "Log leeren",
            "Plattforms-Log leeren",
            show_text=True,
        )
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addWidget(self.poll_now_btn)
        buttons.addWidget(self.display_scan_now_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.clear_btn)
        layout.addLayout(buttons)

        self.status_label = QLabel("bereit")
        layout.addWidget(self.status_label)
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        layout.addWidget(self.log_text, 1)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll_warmlink_once)
        self.display_scan_timer = QTimer(self)
        self.display_scan_timer.timeout.connect(self.poll_display_once)
        self.display_packet_step_timer = QTimer(self)
        self.display_packet_step_timer.setInterval(800)
        self.display_packet_step_timer.timeout.connect(self._display_packet_scan_step)
        self.warmlink_packet_step_timer = QTimer(self)
        self.warmlink_packet_step_timer.setInterval(900)
        self.warmlink_packet_step_timer.timeout.connect(self._warmlink_packet_scan_step)
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.poll_now_btn.clicked.connect(self.poll_warmlink_once)
        self.display_scan_now_btn.clicked.connect(self.poll_display_once)
        self.clear_btn.clicked.connect(self.log_text.clear)

    def _log(self, text: str):
        # Beim Stoppen laufen aus den Worker-Threads manchmal noch queued Log-Signale ein.
        # Diese Queue-Meldungen sind dann nicht mehr hilfreich und haben das Log geflutet.
        if self._stopping and ("READ in Sendewarteschlange" in text or "WRITE in Sendewarteschlange" in text):
            return

        # V0.2.41 fix6: Dual-/DisplayWorker-Dialog folgt dem Haupt-Log-Level.
        # Dadurch bleibt auch der automatisch gestartete DisplayWorker ruhig, wenn
        # im Hauptfenster Level 1/2 gewaehlt ist. RAW-Datei-Mitschrift bleibt davon
        # unberuehrt.
        try:
            if not self.main_window._should_log_message(str(text)):
                return
        except Exception:
            pass

        stamp = time.strftime("%H:%M:%S")
        self.log_text.append(f"[{stamp}] {text}")
        # Zusaetzlich im Hauptlog markieren, damit der normale Log-Export reicht.
        # Wenn dieser Dialog nur als ausgelagerter DisplayWorker fuer das Hauptfenster
        # verwendet wird, nicht mehr mit DUAL verwirren. DUAL bleibt nur fuer das
        # wirklich geoeffnete Dual-Logger-Fenster.
        prefix = "DUAL"
        try:
            if bool(getattr(self.main_window, "display_aux_takeover_active", False)) and not self.isVisible():
                if str(text).startswith("Warmlink") or str(text).startswith("WARMLINK"):
                    prefix = "WARMLINK"
                else:
                    prefix = "DISPLAY"
        except Exception:
            prefix = "DUAL"
        self.main_window._log(f"{prefix}: {text}")

    def start(self, display_only: bool = False):
        """Startet den Logger.

        display_only=True wird vom ausgelagerten DisplayWorker fuer
        "Alle bekannten Register lesen" genutzt. In diesem Modus darf NUR
        der Display-Bus geoeffnet werden; der Warmlink-Bus bleibt unberuehrt.
        Das vollstaendige Dual-Logger-Fenster startet weiterhin beide Busse.
        """
        if not display_only and self.main_window._is_firmware_capture_mode():
            QMessageBox.warning(self, "Firmware-Capture", "Firmware-Capture aktiv – aktive Warmlink-Diagnose gesperrt.")
            self._log("Firmware-Capture aktiv – aktive Warmlink-Diagnose gesperrt.")
            return
        if display_only:
            if self.display_thread:
                return
        elif self.display_thread or self.warmlink_thread:
            return
        self.display_only_mode = bool(display_only)
        self.display_last.clear(); self.warmlink_last.clear(); self.warmlink_pending_reads.clear(); self.display_pending_reads.clear()
        self.display_passive_pending_reads.clear(); self.display_passive_seen.clear()
        self.known_warmlink_values.clear(); self.display_correlation_seen.clear(); self._stopping = False
        self.display_frames = 0; self.warmlink_frames = 0
        self.display_raw_bytes = 0; self.display_raw_chunks = 0
        self.display_packet_scan_index = 0; self.warmlink_packet_scan_index = 0
        self._open_display_raw_files()
        self._start_display_worker()
        if not display_only:
            self._start_warmlink_worker()
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        if (not display_only) and self.warmlink_poll_cb.isChecked():
            self.poll_timer.start(int(self.warmlink_poll_interval_spin.value()) * 1000)
            QTimer.singleShot(1200, self.poll_warmlink_once)
        if (not display_only) and self.warmlink_packet_scan_cb.isChecked():
            self.warmlink_packet_step_timer.start()
            QTimer.singleShot(2200, self._warmlink_packet_scan_step)
        if (not display_only) and (self.display_scan_cb.isChecked() or self.display_unit1_scan_cb.isChecked()):
            self.display_scan_timer.start(int(self.display_scan_interval_spin.value()) * 1000)
            QTimer.singleShot(3500, self.poll_display_once)
        if (not display_only) and self.display_packet_scan_cb.isChecked():
            self.display_packet_step_timer.start()
            QTimer.singleShot(3500, self._display_packet_scan_step)
        if display_only:
            self._log("DisplayWorker gestartet: nur Display-Bus aktiv, kein Warmlink-Bus, kein Dual-Logger-Polling.")
        else:
            self._log("Dual-Bus Logger gestartet. Display passiv analysieren aktiv, aktive Display-Scans standardmäßig AUS, Warmlink Polling optional aktiv, Display RAW-Datei optional aktiv.")

    def stop(self):
        self._stopping = True
        self.poll_timer.stop()
        self.display_scan_timer.stop()
        self.display_packet_step_timer.stop()
        self.warmlink_packet_step_timer.stop()
        self.warmlink_pending_reads.clear()
        self.display_pending_reads.clear()
        self.display_passive_pending_reads.clear()
        try:
            if self.warmlink_worker:
                while True:
                    self.warmlink_worker.write_queue.get_nowait()
        except Exception:
            pass
        try:
            if self.display_worker:
                while True:
                    self.display_worker.write_queue.get_nowait()
        except Exception:
            pass
        if getattr(self, "dual_worker_controller", None) is not None:
            self.dual_worker_controller.stop()
        else:
            if self.display_worker:
                self.display_worker.stop()
            if self.warmlink_worker:
                self.warmlink_worker.stop()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._close_display_raw_files()
        if bool(getattr(self, "display_only_mode", False)):
            self._log("DisplayWorker Stop angefordert; Display-Pending/Queue geleert.")
        else:
            self._log("Dual-Bus Logger Stop angefordert; Pending/Queues geleert.")
        self.display_only_mode = False

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)

    def _raw_log_dir(self) -> str:
        base = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
        path = os.path.join(base, "logs")
        os.makedirs(path, exist_ok=True)
        return path

    def _open_display_raw_files(self):
        self._close_display_raw_files(log_close=False)
        self.display_raw_file_path = ""
        self.display_raw_hex_path = ""
        self.display_raw_start_monotonic = time.monotonic()
        self.display_raw_bytes = 0
        self.display_raw_chunks = 0
        if not getattr(self, "display_raw_file_cb", None) or not self.display_raw_file_cb.isChecked():
            return
        stamp = time.strftime("%Y%m%d_%H%M%S")
        base = os.path.join(self._raw_log_dir(), f"display_raw_{stamp}")
        self.display_raw_file_path = base + ".bin"
        self.display_raw_hex_path = base + ".hex.txt"
        try:
            self.display_raw_bin = open(self.display_raw_file_path, "wb")
            self.display_raw_hex = open(self.display_raw_hex_path, "w", encoding="utf-8", buffering=1)
            self.display_raw_hex.write("# FoxAir/Phnix Display-Bus RAW Mitschnitt\n")
            self.display_raw_hex.write(f"# Start: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
            self.display_raw_hex.write(f"# Host: {self.display_host_edit.text().strip()} Port: {int(self.display_port_spin.value())}\n")
            self.display_raw_hex.write("# Format: +Sekunden.millis  Richtung  Byteanzahl  HEX\n")
            self._log(f"Display RAW-Dateien geöffnet: {self.display_raw_file_path} und {self.display_raw_hex_path}")
        except Exception as exc:
            self.display_raw_bin = None
            self.display_raw_hex = None
            self._log(f"Display RAW-Dateien konnten nicht geöffnet werden: {exc}")

    def _close_display_raw_files(self, log_close: bool = True):
        path = self.display_raw_file_path
        hex_path = self.display_raw_hex_path
        try:
            if self.display_raw_hex:
                self.display_raw_hex.write(f"# Ende: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
                self.display_raw_hex.write(f"# Chunks: {self.display_raw_chunks}, Bytes: {self.display_raw_bytes}\n")
        except Exception:
            pass
        try:
            if self.display_raw_bin:
                self.display_raw_bin.close()
        except Exception:
            pass
        try:
            if self.display_raw_hex:
                self.display_raw_hex.close()
        except Exception:
            pass
        self.display_raw_bin = None
        self.display_raw_hex = None
        if log_close and path:
            self._log(f"Display RAW-Dateien geschlossen: {path} und {hex_path} ({self.display_raw_bytes} Byte in {self.display_raw_chunks} Chunks)")

    @Slot(bytes)
    def on_display_raw_chunk(self, chunk: bytes):
        if self._stopping or not chunk:
            return
        self.display_raw_chunks += 1
        self.display_raw_bytes += len(chunk)
        if not self.display_raw_bin and not self.display_raw_hex:
            return
        rel = time.monotonic() - (self.display_raw_start_monotonic or time.monotonic())
        try:
            if self.display_raw_bin:
                self.display_raw_bin.write(chunk)
                self.display_raw_bin.flush()
        except Exception as exc:
            self._log(f"Display RAW-BIN Schreibfehler: {exc}")
            try:
                if self.display_raw_bin:
                    self.display_raw_bin.close()
            except Exception:
                pass
            self.display_raw_bin = None
        try:
            if self.display_raw_hex:
                self.display_raw_hex.write(f"+{rel:010.3f}s RX {len(chunk):04d} {hexdump(chunk, -1)}\n")
        except Exception as exc:
            self._log(f"Display RAW-HEX Schreibfehler: {exc}")
            try:
                if self.display_raw_hex:
                    self.display_raw_hex.close()
            except Exception:
                pass
            self.display_raw_hex = None

    def _start_display_worker(self):
        label = "Display-Modbus" if bool(getattr(self, "display_only_mode", False)) else "DUAL Display-Modbus"
        self.dual_worker_controller.start_display_worker(label)

    def _start_warmlink_worker(self):
        if self.main_window._is_firmware_capture_mode():
            self._log("Firmware-Capture aktiv – aktive Warmlink-Diagnose gesperrt.")
            return
        self.dual_worker_controller.start_warmlink_worker("DUAL Warmlink-Modbus")

    def _clear_display_refs(self):
        self.display_thread = None
        self.display_worker = None

    def _clear_warmlink_refs(self):
        self.warmlink_thread = None
        self.warmlink_worker = None

    def _find_pending_read(self, pending: list[dict[str, Any]], kind: str) -> tuple[Optional[int], Optional[dict[str, Any]]]:
        for idx, item in enumerate(pending):
            if str(item.get("active_scan_kind", "")) == kind:
                return idx, item
        return None, None

    def _display_packet_scan_sequence(self) -> list[tuple[int, int]]:
        return [(int(unit), int(start)) for unit in self.DISPLAY_PACKET_SCAN_UNITS for start in self.DISPLAY_PACKET_SCAN_STARTS]

    def _warmlink_packet_scan_sequence(self) -> list[tuple[int, int]]:
        primary = int(self.warmlink_unit_spin.value())
        units: list[int] = []
        for unit in (primary, 0x01):
            if 1 <= int(unit) <= 247 and int(unit) not in units:
                units.append(int(unit))
        return [(unit, int(start)) for unit in units for start in self.WARMLINK_PACKET_SCAN_STARTS]

    def _display_packet_scan_step(self):
        if self._stopping or not self.display_packet_scan_cb.isChecked():
            self.display_packet_step_timer.stop()
            return
        if not self.display_worker:
            return
        now = time.monotonic()
        idx, item = self._find_pending_read(self.display_pending_reads, "display_packet")
        if item is not None:
            age = now - float(item.get("queued_at", now))
            if age < 2.8:
                return
            try:
                self.display_pending_reads.pop(idx)  # type: ignore[arg-type]
            except Exception:
                pass
            self._log(
                f"DISPLAY AKTIV Pakettest TIMEOUT: Unit 0x{int(item.get('slave', 0)):02X}, "
                f"start={int(item.get('addr', 0))}/0x{int(item.get('addr', 0)):04X}, qty={int(item.get('qty', 0))}; naechster Block."
            )
        seq = self._display_packet_scan_sequence()
        if not seq:
            return
        slave, addr = seq[self.display_packet_scan_index % len(seq)]
        self.display_packet_scan_index += 1
        label = f"Display Pakettest SEQ Unit 0x{slave:02X} {addr}/0x{addr:04X} qty90"
        self.display_pending_reads.append({
            "slave": slave,
            "addr": addr,
            "qty": 90,
            "label": label,
            "map": "warmlink",
            "packet_test": True,
            "active_scan_kind": "display_packet",
            "queued_at": now,
        })
        self.display_worker.enqueue_read(addr, 90, slave_addr=slave, post_delay_ms=0)
        self._log(f"DISPLAY AKTIV Pakettest gesendet (sequenziell): Unit 0x{slave:02X}, start={addr}/0x{addr:04X}, qty=90")

    def _warmlink_packet_scan_step(self):
        if self._stopping or not self.warmlink_packet_scan_cb.isChecked():
            self.warmlink_packet_step_timer.stop()
            return
        if not self.warmlink_worker:
            return
        now = time.monotonic()
        idx, item = self._find_pending_read(self.warmlink_pending_reads, "warmlink_packet")
        if item is not None:
            age = now - float(item.get("queued_at", now))
            if age < 3.2:
                return
            try:
                self.warmlink_pending_reads.pop(idx)  # type: ignore[arg-type]
            except Exception:
                pass
            self._log(
                f"WARMLINK/WP Pakettest TIMEOUT: Unit 0x{int(item.get('slave', 0)):02X}, "
                f"start={int(item.get('addr', 0))}/0x{int(item.get('addr', 0)):04X}, qty={int(item.get('qty', 0))}; naechster Block."
            )
        seq = self._warmlink_packet_scan_sequence()
        if not seq:
            return
        slave, addr = seq[self.warmlink_packet_scan_index % len(seq)]
        self.warmlink_packet_scan_index += 1
        label = f"Warmlink/WP Pakettest SEQ Unit 0x{slave:02X} {addr}/0x{addr:04X} qty90"
        self.warmlink_pending_reads.append({
            "slave": slave,
            "addr": addr,
            "qty": 90,
            "label": label,
            "packet_test": True,
            "active_scan_kind": "warmlink_packet",
            "queued_at": now,
        })
        self.warmlink_worker.enqueue_read(addr, 90, slave_addr=slave, post_delay_ms=0)
        self._log(f"WARMLINK/WP Pakettest gesendet (sequenziell): Unit 0x{slave:02X}, start={addr}/0x{addr:04X}, qty=90")


    def run_known_display_packet_reads_once(self, pause_ms: int = 900) -> None:
        """Vom Hauptfenster-Button "Alle bekannten Register lesen" nutzbar.

        Fix29: Die Ablaufsteuerung fuer Display-INIT liegt nicht mehr direkt im
        Hauptfenster, sondern im ausgelagerten DisplayKnownReadController. Der
        Controller nutzt weiterhin den bewaehrten Display-Worker-Pfad aus dem
        Dual-Bus-Logger, damit Fix29 eine Strukturänderung ohne neues
        Kommunikationsverhalten bleibt.
        """
        try:
            controller = getattr(self, "_display_known_read_controller", None)
            if controller is None:
                controller = DisplayKnownReadController(self)
                self._display_known_read_controller = controller
            self._log(
                "DISPLAY-INIT: 'Alle bekannten Register lesen' läuft über "
                "den ausgelagerten DisplayWorker-Controller; Warmlink/Standard bleiben unverändert."
            )
            main_window = getattr(self, "main_window", None)
            if main_window is not None and hasattr(main_window, "display_init_progress_busy"):
                main_window.display_init_progress_busy("Display-Modbus: Spezialabfrage startet ...")
            controller.start(pause_ms=pause_ms)
        except Exception as e:
            self._log(f"DISPLAY-INIT Fehler im DisplayWorker-Controller: {e}")

    # V0.2.38: alter Display-INIT-Fallback im Dialog entfernt; Ablauf liegt vollständig in workers/display_worker.py.

    def poll_display_once(self):
        if self._stopping:
            return
        if not self.display_worker:
            self._log("Display Scan nicht gesendet: Display-Worker nicht verbunden/gestartet.")
            return
        delay = 450
        now = time.monotonic()
        queued = 0

        # 1) Display-Bus Unit 0x01 aktiv pollen. Diese Werte werden mit dem
        # normalen Warmlink-Mapping decodiert, aber NICHT in den Registerbrowser geschrieben.
        # So pruefen wir, ob die echten Istwerte auf dem Display-Bus von Unit 0x01 kommen.
        if self.display_unit1_scan_cb.isChecked():
            for addr, qty, label in self.DISPLAY_UNIT1_SCAN_BLOCKS:
                if self._stopping:
                    return
                self.display_pending_reads.append({
                    "slave": 0x01,
                    "addr": int(addr),
                    "qty": int(qty),
                    "label": str(label),
                    "map": "warmlink",
                    "queued_at": now,
                })
                self.display_worker.enqueue_read(addr, qty, slave_addr=0x01, post_delay_ms=delay)
                queued += 1

        # 2) Fix21: Paketblock-Test laeuft NICHT mehr als Massenscan hier,
        # sondern sequenziell ueber _display_packet_scan_step(). Damit werden
        # langsame Antworten nicht dem falschen Startblock zugeordnet.
        if self.display_packet_scan_cb.isChecked() and not self.display_packet_step_timer.isActive():
            self.display_packet_step_timer.start()

        # 3) DWIN/Display-Speicher Unit 0x03 scannen. Diese Werte haben eine eigene
        # Display-Mapping-Tabelle und bleiben Diagnosewerte.
        if self.display_scan_cb.isChecked():
            slave = int(self.display_unit_spin.value())
            for addr, qty, label in self.DISPLAY_DWIN_SCAN_BLOCKS:
                if self._stopping:
                    return
                self.display_pending_reads.append({
                    "slave": slave,
                    "addr": int(addr),
                    "qty": int(qty),
                    "label": str(label),
                    "map": "display",
                    "queued_at": now,
                })
                self.display_worker.enqueue_read(addr, qty, slave_addr=slave, post_delay_ms=delay)
                queued += 1

        if len(self.display_pending_reads) > 220:
            dropped = len(self.display_pending_reads) - 220
            del self.display_pending_reads[:dropped]
            self._log(f"DISPLAY WARN: {dropped} alte Pending-Reads verworfen (keine/zu spaete Antwort).")
        self._log(
            f"Display Scan gesendet: {queued} Blöcke "
            f"(Unit 0x01={'ein' if self.display_unit1_scan_cb.isChecked() else 'aus'}, "
            f"Pakettest={'sequenziell' if self.display_packet_scan_cb.isChecked() else 'aus'}, "
            f"DWIN Unit 0x{int(self.display_unit_spin.value()):02X}={'ein' if self.display_scan_cb.isChecked() else 'aus'})."
        )

    def _associate_display_read_response(self, frame) -> bool:
        if getattr(frame, "mode", "") != "read-response":
            return False
        byte_count = int(getattr(frame, "length_field", 0) or 0)
        if byte_count <= 0 or byte_count % 2 != 0:
            return False
        qty = byte_count // 2
        slave = int(getattr(frame, "slave_addr", 0) or 0)
        match_idx = None
        for idx, item in enumerate(self.display_pending_reads):
            if int(item.get("slave", -1)) == slave and int(item.get("qty", -1)) == qty:
                match_idx = idx
                break
        if match_idx is None:
            return False
        item = self.display_pending_reads.pop(match_idx)
        start = int(item.get("addr", 0))
        label = str(item.get("label", ""))
        map_key = str(item.get("map", "display"))
        decode_map = self.main_window.regmap if map_key == "warmlink" else self.main_window.display_regmap
        regs = decode_read_response_registers(frame, start, decode_map)
        try:
            frame.typ = start
            frame.length_field = qty
            frame.registers = regs
        except Exception:
            pass
        vals = "; ".join(f"{r.reg}={r.raw_value}({r.display_value})" for r in regs[:8])
        self._log(f"DISPLAY RX zugeordnet: {label}: bus=0x{slave:02X}, start={start}/0x{start:04X}, words={qty}: {vals}{' ...' if len(regs) > 8 else ''}")

        # Fix19: Aktive Read-Responses von Paketblock-Tests ebenfalls nur dann
        # vertrauenswuerdig ins Hauptfenster uebernehmen, wenn der interne
        # WP-Paketkopf passt. Damit koennen 10xx/Timer-Bloecke testweise aktiv
        # von Unit 0x01/0x03/0x04 gelesen werden, ohne Roh-/Fremdwerte zu mischen.
        packet_info = self._validated_packet_info_from_regs(start, regs)
        if bool(item.get("packet_test", False)) or packet_info:
            if packet_info:
                end = int(packet_info.get("end", start + len(regs) - 1))
                marker = int(packet_info.get("marker", 0))
                active_kind = str(item.get("active_scan_kind", ""))
                self._log(
                    f"DISPLAY AKTIV VALIDIERTER WP-PAKETBLOCK Unit 0x{slave:02X}: "
                    f"start={start}/0x{start:04X}, ende={end}/0x{end:04X}, "
                    f"words={len(regs)}, marker=0x{marker:04X}, CRC OK, interner Start passt; "
                    "wird fuer Display-Init wieder ins Hauptfenster übernommen."
                )
                # V0.2.38 fix5: Auf Wunsch bleiben aktive Display-Init-Paketreads
                # vorerst sichtbar/nutzbar im Hauptfenster. Die Broadcasts 0x00/2001
                # und 0x00/2091 aktualisieren weiterhin zyklisch und koennen diese
                # Werte spaeter wieder ueberschreiben, sind aber nicht mehr die einzige
                # Quelle fuer das Hauptfenster.
                self._apply_regs_to_main_window(
                    regs,
                    f"aktiv gelesener Display-Init-Paketblock Unit 0x{slave:02X} {start}-{end}",
                )
                if active_kind == "display_init_button":
                    try:
                        ok_items = list(getattr(self, "display_known_init_ok_items", []) or [])
                        if not any(int(x[1]) == int(start) for x in ok_items):
                            ok_items.append((int(slave), int(start), int(qty), str(label)))
                        self.display_known_init_ok_items = ok_items
                        total = 5
                        done = len({int(x[1]) for x in ok_items})
                        self._log(
                            f"DISPLAY-INIT STATUS: OK {done}/{total} - "
                            f"Block {start}/0x{start:04X} erfolgreich gelesen; "
                            "Werte wurden ins Hauptfenster uebernommen."
                        )
                        main_window = getattr(self, "main_window", None)
                        progress_total = int(getattr(self, "display_known_init_progress_total", total * 3 + 2) or (total * 3 + 2))
                        progress_done = min(progress_total, int(getattr(self, "display_known_init_progress_done", 0) or 0) + 2)
                        self.display_known_init_progress_done = progress_done
                        if main_window is not None:
                            try:
                                main_window.init_read_btn.setText(f"Display-Init: {done}/{total} OK")
                                if hasattr(main_window, "display_init_progress_changed"):
                                    main_window.display_init_progress_changed(
                                        progress_done,
                                        progress_total,
                                        f"Display-Modbus: Display-Antwort empfangen, Paket {done}/{total} wird verarbeitet ...",
                                    )
                            except Exception:
                                pass
                    except Exception:
                        pass
            else:
                internal_hint = ""
                try:
                    raw_words = [int(getattr(r, "raw_value", 0) or 0) & 0xFFFF for r in regs]
                    if len(raw_words) >= 10 and self._display_packet_signature_valid(raw_words):
                        internal_hint = f"; Signatur OK, Marker=0x{raw_words[8]&0xFFFF:04X}, interner Start={raw_words[9]&0xFFFF}"
                except Exception:
                    internal_hint = ""
                self._log(
                    f"DISPLAY AKTIV Pakettest ohne gueltigen WP-Paketkopf: "
                    f"Unit 0x{slave:02X}, start={start}/0x{start:04X}, words={qty}; nicht uebernommen{internal_hint}."
                )
                if str(item.get("active_scan_kind", "")) == "display_init_button":
                    try:
                        fail_items = list(getattr(self, "display_known_init_fail_items", []) or [])
                        fail_items.append((int(slave), int(start), int(qty), str(label)))
                        self.display_known_init_fail_items = fail_items
                        self._log(f"DISPLAY-INIT STATUS: ungueltige Antwort fuer Block {start}/0x{start:04X}; wird nur diagnostisch gezaehlt.")
                        main_window = getattr(self, "main_window", None)
                        if main_window is not None and hasattr(main_window, "display_init_progress_failed"):
                            main_window.display_init_progress_failed(f"Display-Modbus: Display-Abfrage Fehler: ungültige Antwort für Paket {start}/0x{start:04X}.")
                    except Exception:
                        pass
            active_kind = str(item.get("active_scan_kind", ""))
            if active_kind == "display_packet" and self.display_packet_step_timer.isActive():
                QTimer.singleShot(250, self._display_packet_scan_step)
            elif active_kind == "display_init_button":
                controller = getattr(self, "_display_known_read_controller", None)
                if controller is not None and hasattr(controller, "step"):
                    QTimer.singleShot(max(500, int(getattr(self, "display_known_init_pause_ms", 900))), controller.step)
        return True

    def poll_warmlink_once(self):
        if self._stopping:
            return
        if not self.warmlink_worker:
            self._log("Warmlink Poll nicht gesendet: Warmlink-Worker nicht verbunden/gestartet.")
            return
        if getattr(self, "display_known_init_active", False):
            self._log("Warmlink Poll pausiert: Display-INIT/Alle bekannten Display-Paketreads läuft gerade.")
            return
        slave = int(self.warmlink_unit_spin.value())
        # Etwas langsamer als vorher: ser2net/Warmlink antwortet zuverlaessiger,
        # und die Antworten bleiben leichter der Pending-Liste zuordenbar.
        delay = 700
        now = time.monotonic()
        for addr, qty, label in self.WARMLINK_POLL_BLOCKS:
            if self._stopping:
                return
            self.warmlink_pending_reads.append({
                "slave": slave,
                "addr": int(addr),
                "qty": int(qty),
                "label": str(label),
                "queued_at": now,
            })
            self.warmlink_worker.enqueue_read(addr, qty, slave_addr=slave, post_delay_ms=delay)
        # Alte offene Zuordnungen begrenzen, falls mal keine Antwort kam.
        if len(self.warmlink_pending_reads) > 80:
            dropped = len(self.warmlink_pending_reads) - 80
            del self.warmlink_pending_reads[:dropped]
            self._log(f"WARMLINK WARN: {dropped} alte Pending-Reads verworfen (keine/zu spaete Antwort).")
        self._log(f"Warmlink Poll gesendet: {len(self.WARMLINK_POLL_BLOCKS)} Blöcke auf Unit 0x{slave:02X}.")

    def _associate_warmlink_read_response(self, frame) -> bool:
        """FC03-Responses im Dual-Logger lokal einer gesendeten Warmlink-Anfrage zuordnen.

        Der normale Programmteil macht diese Zuordnung bereits ueber seine eigene
        Pending-Read-Liste. Im Dual-Logger laufen aber eigene Worker, deshalb
        brauchen wir hier eine kleine, leicht entfern­bare lokale Zuordnung.
        Ohne diese Zuordnung haben FC03-Responses keine Startadresse und blieben
        im Log scheinbar leer.
        """
        if getattr(frame, "mode", "") != "read-response":
            return False
        byte_count = int(getattr(frame, "length_field", 0) or 0)
        if byte_count <= 0 or byte_count % 2 != 0:
            self._log(f"WARMLINK RX read-response ohne gueltige Wortanzahl: byte_count={byte_count}, RAW={hexdump(getattr(frame, 'raw', b''), -1)}")
            return False
        qty = byte_count // 2
        slave = int(getattr(frame, "slave_addr", 0) or 0)

        match_idx = None
        for idx, item in enumerate(self.warmlink_pending_reads):
            if int(item.get("slave", -1)) == slave and int(item.get("qty", -1)) == qty:
                match_idx = idx
                break
        if match_idx is None and self.warmlink_pending_reads:
            # Fallback: in Reihenfolge zuordnen. Das ist bei sauberem Request/Response-Ablauf
            # oft besser als gar keine Werte zu sehen; wird im Log als Fallback markiert.
            match_idx = 0
            fallback = True
        else:
            fallback = False

        if match_idx is None:
            self._log(f"WARMLINK RX read-response nicht zuordenbar: bus=0x{slave:02X}, words={qty}, RAW={hexdump(getattr(frame, 'raw', b''), -1)}")
            return False

        item = self.warmlink_pending_reads.pop(match_idx)
        start = int(item.get("addr", 0))
        label = str(item.get("label", ""))
        regs = decode_read_response_registers(frame, start, self.main_window.regmap)
        try:
            frame.typ = start
            frame.length_field = qty
            frame.registers = regs
        except Exception:
            pass
        mark = " Fallback-Zuordnung" if fallback else ""
        vals = "; ".join(f"{r.reg}={r.raw_value}({r.display_value})" for r in regs[:8])
        self._log(f"WARMLINK RX zugeordnet:{mark} {label}: start={start}/0x{start:04X}, words={qty}: {vals}{' ...' if len(regs) > 8 else ''}")

        packet_info = self._validated_packet_info_from_regs(start, regs)
        if bool(item.get("packet_test", False)) or packet_info:
            if packet_info:
                end = int(packet_info.get("end", start + len(regs) - 1))
                marker = int(packet_info.get("marker", 0))
                self._log(
                    f"WARMLINK/WP VALIDIERTER WP-PAKETBLOCK Unit 0x{slave:02X}: "
                    f"start={start}/0x{start:04X}, ende={end}/0x{end:04X}, "
                    f"words={len(regs)}, marker=0x{marker:04X}, CRC OK, interner Start passt"
                )
                self._apply_regs_to_main_window(regs, f"direkt vom Warmlink/WP-Bus validierter Paketblock Unit 0x{slave:02X} {start}-{end}")
            else:
                internal_hint = ""
                try:
                    raw_words = [int(getattr(r, "raw_value", 0) or 0) & 0xFFFF for r in regs]
                    if len(raw_words) >= 10 and self._display_packet_signature_valid(raw_words):
                        internal_hint = f"; Signatur OK, Marker=0x{raw_words[8]&0xFFFF:04X}, interner Start={raw_words[9]&0xFFFF}"
                except Exception:
                    internal_hint = ""
                self._log(
                    f"WARMLINK/WP Pakettest ohne gueltigen WP-Paketkopf: "
                    f"Unit 0x{slave:02X}, start={start}/0x{start:04X}, words={qty}; nicht uebernommen{internal_hint}."
                )
            if str(item.get("active_scan_kind", "")) == "warmlink_packet" and self.warmlink_packet_step_timer.isActive():
                QTimer.singleShot(300, self._warmlink_packet_scan_step)
        return True

    def _remember_warmlink_values(self, frame):
        if not getattr(frame, "crc_ok", False):
            return
        if getattr(frame, "mode", "") == "read-request":
            return
        for reg in list(getattr(frame, "registers", []) or []):
            raw = int(getattr(reg, "raw_value", 0) or 0) & 0xFFFF
            # 0/1 erzeugt zu viele falsche Treffer; fuer Korrelation vorerst ignorieren.
            if raw in (0, 1):
                continue
            self.known_warmlink_values[raw] = {
                "reg": int(getattr(reg, "reg", 0) or 0),
                "name": str(getattr(reg, "name", "") or ""),
                "display": str(getattr(reg, "display_value", raw)),
                "seen_at": time.monotonic(),
            }

    def _display_warmlink_correlations(self, frame, regs):
        if not self.known_warmlink_values:
            return
        hits = []
        now = time.monotonic()
        for reg in regs:
            raw = int(getattr(reg, "raw_value", 0) or 0) & 0xFFFF
            if raw in (0, 1):
                continue
            info = self.known_warmlink_values.get(raw)
            if not info:
                continue
            # Nur die ersten Wiederholungen loggen, damit zyklische Frames nicht nerven.
            key = (int(getattr(frame, "slave_addr", 0) or 0), int(getattr(reg, "reg", 0) or 0), raw, int(info.get("reg", 0)))
            if key in self.display_correlation_seen:
                continue
            self.display_correlation_seen.add(key)
            age = now - float(info.get("seen_at", now) or now)
            hits.append(
                f"DREG {int(getattr(reg, 'reg', 0) or 0)}={raw} ({getattr(reg, 'display_value', raw)}) "
                f"== WREG {info.get('reg')} {info.get('name','')} ({info.get('display')}, vor {age:.1f}s)"
            )
        if hits:
            self._log("DISPLAY/WARMLINK KORRELATION: " + "; ".join(hits[:10]) + (f" ... (+{len(hits)-10})" if len(hits) > 10 else ""))

    def _frame_summary(self, prefix: str, frame, last: Dict[tuple[int, int], int], max_changes: int = 18):
        if not getattr(frame, "crc_ok", False):
            return
        if frame.mode == "read-request":
            return
        regs = list(getattr(frame, "registers", []) or [])
        changes = []
        for reg in regs:
            key = (int(frame.slave_addr), int(reg.reg))
            raw = int(reg.raw_value) & 0xFFFF
            old = last.get(key)
            if old != raw:
                last[key] = raw
                name = f" {getattr(reg, 'name', '')}" if getattr(reg, "name", "") else ""
                changes.append(f"{reg.reg}{name}: {'--' if old is None else old} -> {raw} ({getattr(reg, 'display_value', raw)})")
        if changes:
            self._log(
                f"{prefix} DIFF bus=0x{int(frame.slave_addr):02X} start={int(frame.typ)}/0x{int(frame.typ):04X} "
                f"mode={frame.mode}: " + "; ".join(changes[:max_changes]) +
                (f" ... (+{len(changes)-max_changes})" if len(changes) > max_changes else "")
            )
        elif frame.mode in {"read-response", "word-frame", "write-request"} and regs:
            # Nur sehr knapp, damit das Log nicht explodiert.
            vals = "; ".join(f"{r.reg}={r.raw_value}" for r in regs[:8])
            self._log(f"{prefix} FRAME bus=0x{int(frame.slave_addr):02X} start={int(frame.typ)} mode={frame.mode}: {vals}{' ...' if len(regs)>8 else ''}")


    def _should_log_passive_frame(self, key: tuple[Any, ...], min_interval_s: float = 8.0) -> bool:
        now = time.monotonic()
        last = self.display_passive_seen.get(key)
        if last is not None and (now - last) < min_interval_s:
            return False
        self.display_passive_seen[key] = now
        if len(self.display_passive_seen) > 1000:
            # Einfaches Begrenzen; der Analyzer ist nur TEMP/Diagnose.
            for old_key in list(self.display_passive_seen.keys())[:250]:
                self.display_passive_seen.pop(old_key, None)
        return True

    def _display_map_for_passive(self, slave: int, start: int):
        # Unit 0x00 Broadcast sowie Unit 0x01 auf dem Display-Bus nutzen bei
        # bekannten WP-Bereichen meist das normale WP/Warmlink-Mapping.
        # DWIN/Anzeige-Speicher bleibt getrennt.
        if slave == 0x00 and start in {2001, 2091}:
            return self.main_window.regmap
        if slave == 0x01 and 2099 <= start <= 2149:
            return self.main_window.unit1_regmap
        if slave == 0x01 and (1000 <= start <= 2300 or start in {1999, 2001}):
            return self.main_window.regmap
        return self.main_window.display_regmap

    @staticmethod
    def _display_packet_signature_valid(words: list[int]) -> bool:
        """Recognise the observed format without embedding an installation identity."""
        value = decode_wifi_id(words[:6])
        return bool(value and re.fullmatch(r"WF\d{10}", value))

    def _validated_packet_info_from_words(self, start: int, words: list[int]) -> Optional[dict[str, int]]:
        """Prueft die WP-Paketkopf-Regel aus den Display-Bus-RAW-Analysen.

        Gültige WP-Kopie auf dem Display-Bus:
        - Register start..start+5 enthalten zwölf ASCII-Zeichen im Format WF + zehn Ziffern
        - Register start+8 enthält den Paketmarker 0x0210 / 528
        - Register start+9 enthält nochmal die interne Startadresse
        - interne Startadresse muss zur Modbus-Startadresse passen

        Nur solche Pakete werden automatisch in die Hauptliste übernommen.
        """
        return validate_parameter_packet(start, words, complete=False)

    def _validated_packet_info_from_regs(self, start: int, regs) -> Optional[dict[str, int]]:
        words = [int(getattr(r, "raw_value", 0) or 0) & 0xFFFF for r in list(regs or [])]
        return self._validated_packet_info_from_words(start, words)

    def _passive_decode_read_response(self, frame) -> bool:
        byte_count = int(getattr(frame, "length_field", 0) or 0)
        if byte_count <= 0 or byte_count % 2 != 0:
            return False
        qty = byte_count // 2
        slave = int(getattr(frame, "slave_addr", 0) or 0)
        match_idx = None
        for idx, item in enumerate(self.display_passive_pending_reads):
            if int(item.get("slave", -1)) == slave and int(item.get("qty", -1)) == qty:
                match_idx = idx
                break
        if match_idx is None:
            if self._should_log_passive_frame(("rsp-unknown", slave, qty, hexdump(getattr(frame, "raw", b""), 32)), 12.0):
                self._log(
                    f"DISPLAY PASSIV READ-RSP ohne bekannte Startadresse: "
                    f"unit=0x{slave:02X}, words={qty}, raw={hexdump(getattr(frame, 'raw', b''), -1)}"
                )
            return False
        item = self.display_passive_pending_reads.pop(match_idx)
        start = int(item.get("addr", 0))
        regmap = self._display_map_for_passive(slave, start)
        regs = decode_read_response_registers(frame, start, regmap)
        try:
            frame.typ = start
            frame.length_field = qty
            frame.registers = regs
        except Exception:
            pass
        vals = "; ".join(f"{r.reg}={r.raw_value}({r.display_value})" for r in regs[:10])
        age = time.monotonic() - float(item.get("seen_at", time.monotonic()) or time.monotonic())
        self._log(
            f"DISPLAY PASSIV READ-RSP unit=0x{slave:02X} -> Master, "
            f"zu READ start={start}/0x{start:04X}, words={qty}, nach {age:.1f}s: "
            f"{vals}{' ...' if len(regs) > 10 else ''}, raw={hexdump(getattr(frame, 'raw', b''), -1)}"
        )
        return True


    def _decode_display_frame_with_regmap(self, frame, regmap: RegisterMap):
        """Bestehende Frame-Worte mit einem anderen Mapping neu beschriften.

        Der Display-Worker dekodiert zuerst mit dem Display/DWIN-Mapping.
        Broadcast-Bloecke 0x00/2001ff und 0x00/2091ff enthalten aber echte
        WP-/Warmlink-Register und sollen deshalb im Hauptfenster mit dem
        normalen WP-Mapping erscheinen.
        """
        start = int(getattr(frame, "typ", 0) or 0)
        regs = []
        for idx, old_reg in enumerate(list(getattr(frame, "registers", []) or [])):
            raw = int(getattr(old_reg, "raw_value", 0) or 0) & 0xFFFF
            reg_no = start + idx
            info = regmap.get(reg_no)
            regs.append(DecodedRegister(
                slave_addr=int(getattr(frame, "slave_addr", 0) or 0),
                reg=reg_no,
                index=idx,
                frame_type=start,
                raw_value=raw,
                signed_value=s16(raw),
                display_value=format_value_by_type(raw, info.dtype, info.value_map, info.bit_map),
                name=info.name,
                dtype=info.dtype,
                timestamp=time.time(),
            ))
        return regs

    def _apply_regs_to_main_window(self, regs, source_label: str, max_log: int = 18) -> None:
        """Uebernimmt sichere Display-Passivwerte in die Haupt-Registerliste.

        Das ist bewusst nur fuer verifizierte Quellen gedacht:
        - Unit 0x00 FC16 Broadcast 2001/2091 (echte WP-Live-/Statusbloecke)
        - ggf. spaeter sauber zugeordnete 10xx-Parameterbloecke
        """
        mw = self.main_window
        changed = []
        old_updates = mw.register_table.updatesEnabled()
        bulk = len(regs) > 20
        if bulk:
            mw._suppress_name_resize = True
            mw.register_table.setUpdatesEnabled(False)
        try:
            for reg in regs:
                reg_no = int(reg.reg)
                raw = int(reg.raw_value) & 0xFFFF
                old_known = reg_no in mw.last_values
                old = mw.last_values.get(reg_no)
                value_diff = old != raw
                real_changed = bool(old_known and value_diff)
                if value_diff:
                    if old is None:
                        mw.previous_value_texts.setdefault(reg_no, "--")
                    else:
                        mw.previous_value_texts[reg_no] = f"{old} / 0x{old:04X}"
                if real_changed:
                    mw._send_udp_register_change(reg, old)
                    changed.append(f"{reg_no}: {old} -> {raw} ({reg.display_value})")
                mw.last_values[reg_no] = raw
                if value_diff or reg_no not in mw.table_rows:
                    mw._upsert_register_row(reg, real_changed)
                if reg_no == 2034:
                    mw._update_contact_table(raw)
                if reg_no == 2019:
                    mw._update_load_output_decoder(raw)
                    mw._update_fault_decoder()
                if reg_no in (2081, 2082, 2083, 2085, 2086, 2087, 2088, 2089, 2090):
                    mw._update_fault_decoder()
                if reg_no in (2146, 2147) and mw.system_io_dialog is not None and mw.system_io_dialog.isVisible():
                    mw.system_io_dialog.update_from_live_register(reg)
                # offene Dialoge ebenfalls mitziehen, wie beim normalen Live-Update
                for dlg in (mw.timer_dialog, mw.onoff_timer_dialog, mw.silent_timer_dialog, mw.sg_dialog, mw.parameter_dialog):
                    if dlg is not None and dlg.isVisible():
                        try:
                            dlg.update_from_live_register(reg)
                        except Exception:
                            pass
                for dlg in list(mw.register_write_dialogs.values()):
                    if dlg.isVisible():
                        try:
                            dlg.update_from_live_register(reg)
                        except Exception:
                            pass
        finally:
            if bulk:
                mw._suppress_name_resize = False
                mw.register_table.setUpdatesEnabled(old_updates)
                mw._resize_name_column()
            if changed:
                regs_to_repaint = []
                for entry in changed:
                    try:
                        regs_to_repaint.append(int(str(entry).split(":", 1)[0]))
                    except Exception:
                        pass
                mw._apply_persistent_change_backgrounds(regs_to_repaint)
            mw.reg_count_label.setText(str(len(mw.last_values)))

        if changed:
            self._log(
                f"HAUPTFENSTER Update aus {source_label}: {len(changed)} Wert(e) geändert: "
                + "; ".join(changed[:max_log])
                + (f" ... (+{len(changed) - max_log})" if len(changed) > max_log else "")
            )

    def _handle_display_broadcast_or_safe_main_values(self, frame) -> None:
        if not getattr(frame, "crc_ok", False) or not getattr(frame, "registers", None):
            return
        slave = int(getattr(frame, "slave_addr", 0) or 0)
        start = int(getattr(frame, "typ", 0) or 0)
        mode = str(getattr(frame, "mode", ""))
        func = int(getattr(frame, "func", 0) or 0)

        # Fix18: generische Vertrauensregel fuer Display-Bus-Paketbloecke.
        # Wenn der FC16-Write einen gueltigen internen WP-Paketkopf traegt
        # (Signatur WF2403150123, Marker 0x0210, interner Start == Modbus-Start),
        # wird der komplette Block als echte WP-Datenkopie ins Hauptfenster uebernommen.
        if func == 0x10 and mode in {"word-frame", "write-request"}:
            packet_info = self._validated_packet_info_from_regs(start, getattr(frame, "registers", []) or [])
            if packet_info:
                regs = self._decode_display_frame_with_regmap(frame, self.main_window.regmap)
                frame.registers = regs
                end = int(packet_info.get("end", start + len(regs) - 1))
                marker = int(packet_info.get("marker", 0))
                source_kind = "Broadcast" if slave == 0x00 else f"Write an Unit 0x{slave:02X}"
                label = f"validierter Display-Paketblock {source_kind} {start}-{end}"
                vals = "; ".join(f"{r.reg}={r.raw_value}({r.display_value})" for r in regs[:12])
                key = ("valid-packet-main", slave, start, tuple(int(r.raw_value) & 0xFFFF for r in regs[:12]))
                if self._should_log_passive_frame(key, 4.0):
                    self._log(
                        f"DISPLAY VALIDIERTER WP-PAKETBLOCK {source_kind}: "
                        f"start={start}/0x{start:04X}, ende={end}/0x{end:04X}, "
                        f"words={len(regs)}, marker=0x{marker:04X}, CRC OK, interner Start passt; "
                        f"{vals}{' ...' if len(regs) > 12 else ''}"
                    )
                self._apply_regs_to_main_window(regs, label)
                return

    def _display_passive_analyzer(self, frame, active_response: bool = False):
        if not self.display_passive_analyzer_cb.isChecked() or not getattr(frame, "crc_ok", False):
            return
        slave = int(getattr(frame, "slave_addr", 0) or 0)
        mode = str(getattr(frame, "mode", ""))
        func = int(getattr(frame, "func", 0) or 0)
        start = int(getattr(frame, "typ", 0) or 0)
        length = int(getattr(frame, "length_field", 0) or 0)
        raw_hex = hexdump(getattr(frame, "raw", b""), -1)

        if mode == "read-request":
            # Modbus-Adresse ist hier das Ziel. Der Master ist der andere Teilnehmer.
            self.display_passive_pending_reads.append({
                "slave": slave,
                "addr": start,
                "qty": length,
                "seen_at": time.monotonic(),
            })
            if len(self.display_passive_pending_reads) > 80:
                del self.display_passive_pending_reads[:len(self.display_passive_pending_reads)-80]
            key = ("read-req", slave, start, length)
            if self._should_log_passive_frame(key, 4.0):
                self._log(
                    f"DISPLAY PASSIV READ-REQ Master -> Unit 0x{slave:02X}: "
                    f"start={start}/0x{start:04X}, qty={length}, raw={raw_hex}"
                )
            return

        if mode == "read-response":
            if active_response:
                return
            self._passive_decode_read_response(frame)
            return

        if mode in {"write-request", "word-frame", "short-write", "write-single"}:
            regs = list(getattr(frame, "registers", []) or [])
            vals = "; ".join(f"{r.reg}={r.raw_value}" for r in regs[:14])
            packet_info = None
            if func == 0x10:
                packet_info = self._validated_packet_info_from_regs(start, regs)
            if packet_info:
                end = int(packet_info.get("end", start + len(regs) - 1))
                source_kind = "Broadcast Unit 0x00" if slave == 0x00 else f"Master -> Unit 0x{slave:02X}"
                key = ("valid-packet-write", slave, start, tuple(int(getattr(r, "raw_value", 0) or 0) for r in regs[:12]))
                if self._should_log_passive_frame(key, 4.0):
                    self._log(
                        f"DISPLAY PASSIV VALIDIERTER WP-PAKETBLOCK {source_kind}: "
                        f"start={start}/0x{start:04X}, ende={end}/0x{end:04X}, qty={length}, "
                        f"Signatur OK, interner Start passt, werte={vals}{' ...' if len(regs) > 14 else ''}, raw={raw_hex}"
                    )
                return
            key = ("write", slave, start, length, tuple(int(getattr(r, "raw_value", 0) or 0) for r in regs[:8]))
            if self._should_log_passive_frame(key, 4.0):
                self._log(
                    f"DISPLAY PASSIV WRITE Master -> Unit 0x{slave:02X}: "
                    f"fc=0x{func:02X}, start={start}/0x{start:04X}, qty={length}, "
                    f"werte={vals}{' ...' if len(regs) > 14 else ''}, raw={raw_hex}"
                )
            return

        if mode == "write-response":
            key = ("write-ack", slave, start, length)
            if self._should_log_passive_frame(key, 8.0):
                self._log(
                    f"DISPLAY PASSIV WRITE-ACK Unit 0x{slave:02X} -> Master: "
                    f"start={start}/0x{start:04X}, qty={length}, raw={raw_hex}"
                )
            return

        key = ("other", slave, func, mode, start, length)
        if self._should_log_passive_frame(key, 8.0):
            self._log(
                f"DISPLAY PASSIV FRAME unit=0x{slave:02X}, fc=0x{func:02X}, mode={mode}, "
                f"start={start}/0x{start:04X}, len={length}, raw={raw_hex}"
            )

    @Slot(object)
    def on_display_frame(self, frame):
        self.display_frames += 1
        self.display_last_frame_monotonic = time.monotonic()
        active_response = False
        if getattr(frame, "mode", "") == "read-response":
            active_response = self._associate_display_read_response(frame)
        self._handle_display_broadcast_or_safe_main_values(frame)
        self._display_passive_analyzer(frame, active_response=active_response)
        self._frame_summary("DISPLAY", frame, self.display_last)
        self._display_warmlink_correlations(frame, list(getattr(frame, "registers", []) or []))
        self._update_status()

    @Slot(object)
    def on_warmlink_frame(self, frame):
        self.warmlink_frames += 1
        if getattr(frame, "mode", "") == "read-response":
            self._associate_warmlink_read_response(frame)
        if getattr(frame, "crc_ok", False) and int(getattr(frame, "slave_addr", -1)) == DEFAULT_BUS_ADDR:
            service_regs = [
                reg for reg in list(getattr(frame, "registers", []) or [])
                if 8000 <= int(getattr(reg, "reg", -1)) <= 8999
            ]
            if service_regs:
                self._apply_regs_to_main_window(
                    service_regs,
                    f"Warmlink-Serviceframe Unit 0x{DEFAULT_BUS_ADDR:02X}",
                )
        self._remember_warmlink_values(frame)
        self._frame_summary("WARMLINK", frame, self.warmlink_last)
        self._update_status()

    def _update_status(self):
        self.status_label.setText(f"Frames Display: {self.display_frames} | Warmlink: {self.warmlink_frames}")


BACKEND_CHOICES = [
    ("warmlink_raw", "Modbus Warmlink LTE"),
    ("standard_modbus", "Modbus Standart"),
    ("display_modbus", "Modbus Display"),
]
BACKEND_LABELS = dict(BACKEND_CHOICES)
TRANSPORT_CHOICES = [
    ("tcp", "TCP / IP / ser2net"),
    ("serial", "Serial / COM-Port"),
]
BACKEND_DEFAULTS = {
    "warmlink_raw": {
        "transport": "tcp", "host": DEFAULT_HOST, "port": DEFAULT_PORT,
        "serial_port": "COM3", "baudrate": 9600, "parity": "N", "bytesize": 8, "stopbits": 1.0,
        "unit_id": DEFAULT_BUS_ADDR, "display_translate_0x2000": False,
    },
    "standard_modbus": {
        "transport": "tcp", "host": DEFAULT_HOST, "port": 10001,
        "serial_port": "COM3", "baudrate": 9600, "parity": "N", "bytesize": 8, "stopbits": 1.0,
        "unit_id": 1, "display_translate_0x2000": False,
    },
    "display_modbus": {
        "transport": "tcp", "host": DEFAULT_HOST, "port": 10001,
        "serial_port": "COM3", "baudrate": 4800, "parity": "N", "bytesize": 8, "stopbits": 1.0,
        "unit_id": 3, "display_translate_0x2000": False,
    },
}


class WarmlinkCaptureDialog(QDialog):
    """Non-modal controller and local-only status view for raw capture."""

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self.setWindowTitle("Warmlink Langzeit-Capture")
        self.setWindowIcon(app_icon())
        self.resize(920, 760)
        self.setMinimumSize(820, 650)

        outer = QVBoxLayout(self)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        page = QWidget(); layout = QVBoxLayout(page)
        scroll.setWidget(page); outer.addWidget(scroll)

        status_box = QGroupBox("Live-Status (nur lokale Werte)")
        status = QGridLayout(status_box)
        self.status_labels = {}
        names = (("connection", "Warmlink-Verbindung:"), ("capture", "Capture:"),
                 ("mode", "Modus:"), ("tx_guard", "TX-Sperre:"),
                 ("power", "Energiespar-Sperre:"), ("segment", "Aktuelles Segment:"),
                 ("rx", "RX-Bytes:"), ("tx", "TX durch FoxAir Control:"),
                 ("last_rx", "Letzter RX:"), ("last_tx", "Letzter TX:"),
                 ("drops", "Drops:"), ("anomalies", "Anomalien:"), ("error", "Fehler:"))
        for row, (key, title) in enumerate(names):
            label = QLabel("--"); label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.status_labels[key] = label
            status.addWidget(QLabel(title), row // 2, (row % 2) * 2)
            status.addWidget(label, row // 2, (row % 2) * 2 + 1)
        layout.addWidget(status_box)
        self.backend_warning_label = QLabel(
            "Dieser Capture ist nur mit der Kommunikationsart „Modbus Warmlink LTE“ verfügbar. "
            "Bitte das Backend in den Programm-Einstellungen wechseln."
        )
        self.backend_warning_label.setWordWrap(True)
        self.backend_warning_label.setStyleSheet(
            "QLabel { color: #d46a1f; border: 1px solid #d46a1f; padding: 7px; font-weight: bold; }"
        )
        layout.addWidget(self.backend_warning_label)

        cfg = main_window._capture_settings()
        mode_box = QGroupBox("Capture-Modus"); mode_form = QFormLayout(mode_box)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Normaler Langzeit-Capture", "normal")
        self.mode_combo.addItem("Firmware-Langzeit-Capture (streng passiv)", "firmware")
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(str(cfg.get("mode", "normal")))))
        self.mode_description = QLabel(); self.mode_description.setWordWrap(True)
        mode_form.addRow("Modus:", self.mode_combo); mode_form.addRow(self.mode_description)
        layout.addWidget(mode_box)

        record_box = QGroupBox("Aufzeichnung"); record_form = QFormLayout(record_box)
        self.dir_edit = QLineEdit(str(cfg.get("directory", DEFAULT_CAPTURE_SETTINGS["directory"])))
        self.dir_select_btn = QPushButton("Auswählen ..."); self.open_btn = QPushButton("Öffnen")
        dir_row = QWidget(); dir_layout = QHBoxLayout(dir_row); dir_layout.setContentsMargins(0, 0, 0, 0)
        dir_layout.addWidget(self.dir_edit, 1); dir_layout.addWidget(self.dir_select_btn); dir_layout.addWidget(self.open_btn)
        self.effective_dir_label = QLabel(); self.effective_dir_label.setWordWrap(True)
        self.rx_cb = QCheckBox("RX aufzeichnen"); self.rx_cb.setChecked(bool(cfg.get("capture_rx", True)))
        self.tx_cb = QCheckBox("TX aufzeichnen"); self.tx_cb.setChecked(bool(cfg.get("capture_tx", True)))
        self.events_cb = QCheckBox("Events/Index schreiben"); self.events_cb.setChecked(bool(cfg.get("write_events", True)))
        self.prevent_standby_cb = QCheckBox("Standby während Capture verhindern"); self.prevent_standby_cb.setChecked(bool(cfg.get("prevent_standby", True)))
        checks = QWidget(); checks_layout = QGridLayout(checks); checks_layout.setContentsMargins(0, 0, 0, 0)
        for i, widget in enumerate((self.rx_cb, self.tx_cb, self.events_cb, self.prevent_standby_cb)): checks_layout.addWidget(widget, i // 2, i % 2)
        record_form.addRow("Capture-Verzeichnis:", dir_row); record_form.addRow("Effektiver Ordner:", self.effective_dir_label); record_form.addRow(checks)
        layout.addWidget(record_box)

        rotation_box = QGroupBox("Rotation / Speicher"); rotation = QGridLayout(rotation_box)
        self.idle_spin = QSpinBox(); self.idle_spin.setRange(1, 1440); self.idle_spin.setValue(int(cfg.get("idle_rotation_minutes", 5))); self.idle_spin.setSuffix(" min")
        self.file_spin = QSpinBox(); self.file_spin.setRange(1, 1048576); self.file_spin.setValue(int(cfg.get("max_file_size_mb", 1024))); self.file_spin.setSuffix(" MB")
        self.total_spin = QSpinBox(); self.total_spin.setRange(1, 10485760); self.total_spin.setValue(int(cfg.get("max_total_size_mb", 10240))); self.total_spin.setSuffix(" MB")
        self.retention_spin = QSpinBox(); self.retention_spin.setRange(1, 3650); self.retention_spin.setValue(int(cfg.get("retention_days", 14))); self.retention_spin.setSuffix(" Tage")
        self.anomaly_cb = QCheckBox("Anomalie-Erkennung aktivieren"); self.anomaly_cb.setChecked(bool(cfg.get("anomaly_detection", True)))
        rotation.addWidget(QLabel("Inaktivitätsrotation:"), 0, 0); rotation.addWidget(self.idle_spin, 0, 1)
        rotation.addWidget(QLabel("Max. Einzeldateigröße:"), 0, 2); rotation.addWidget(self.file_spin, 0, 3)
        rotation.addWidget(QLabel("Max. Gesamtspeicher:"), 1, 0); rotation.addWidget(self.total_spin, 1, 1)
        rotation.addWidget(QLabel("Aufbewahrung:"), 1, 2); rotation.addWidget(self.retention_spin, 1, 3); rotation.addWidget(self.anomaly_cb, 2, 0, 1, 4)
        layout.addWidget(rotation_box)

        controls = QGroupBox("Bedienung"); controls_layout = QHBoxLayout(controls)
        self.start_btn = QPushButton(); self.start_btn.setMinimumHeight(42)
        self.save_btn = QPushButton("Einstellungen speichern")
        self.stop_btn = QPushButton("Capture stoppen"); self.rotate_btn = QPushButton("Neues Segment starten")
        controls_layout.addWidget(self.start_btn, 1); controls_layout.addWidget(self.save_btn); controls_layout.addWidget(self.stop_btn); controls_layout.addWidget(self.rotate_btn)
        layout.addWidget(controls)
        help_box = QGroupBox("Anleitungen"); help_layout = QHBoxLayout(help_box)
        help_label = QLabel('<a href="https://github.com/dosordie/FoxAir_Control/blob/main/docs/HowToWarmlink_Modbus.md">RS485-Adapter anschließen</a> &nbsp; | &nbsp; <a href="https://github.com/dosordie/FoxAir_Control/blob/main/docs/warmlink_raw_capture.md">Langzeit-Capture verwenden</a>')
        help_label.setOpenExternalLinks(True); help_layout.addWidget(help_label); help_layout.addStretch(1); layout.addWidget(help_box)

        self.setting_widgets = (self.mode_combo, self.dir_edit, self.dir_select_btn, self.rx_cb, self.tx_cb,
                                self.events_cb, self.prevent_standby_cb, self.idle_spin, self.file_spin,
                                self.total_spin, self.retention_spin, self.anomaly_cb)
        self.mode_combo.currentIndexChanged.connect(self._apply_mode_ui)
        self.dir_edit.textChanged.connect(self._update_effective_dir)
        self.dir_select_btn.clicked.connect(self._choose_dir); self.open_btn.clicked.connect(self._open_dir)
        self.save_btn.clicked.connect(lambda _checked=False: self.save_settings()); self.start_btn.clicked.connect(self.start_capture)
        self.stop_btn.clicked.connect(self.stop_capture); self.rotate_btn.clicked.connect(self.rotate_segment)
        self.timer = QTimer(self); self.timer.setInterval(500); self.timer.timeout.connect(self.refresh_status); self.timer.start()
        self._apply_mode_ui(); self._update_effective_dir(); self.refresh_status()

    @staticmethod
    def format_bytes(value: int) -> str:
        size = float(max(0, value)); units = ("B", "KiB", "MiB", "GiB")
        for unit in units:
            if size < 1024 or unit == units[-1]: return f"{int(size)} B" if unit == "B" else f"{size:.1f} {unit}"
            size /= 1024

    def _capture_base_dir(self): return os.path.abspath(str(getattr(self.main_window, "user_data_dir", self.main_window.base_dir)))
    def _dir_value(self): return self.dir_edit.text().strip() or str(DEFAULT_CAPTURE_SETTINGS["directory"])
    def _effective_dir(self):
        value = self._dir_value()
        return os.path.normpath(value) if (os.path.isabs(value) or re.match(r"^[A-Za-z]:[\\/]", value) or value.startswith("\\\\")) else os.path.abspath(os.path.join(self._capture_base_dir(), value))
    def _update_effective_dir(self): self.effective_dir_label.setText(self._effective_dir())
    def _choose_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, "Capture-Verzeichnis auswählen", self._effective_dir() if os.path.isdir(self._effective_dir()) else self._capture_base_dir())
        if chosen:
            try: value = os.path.relpath(chosen, self._capture_base_dir()) if os.path.commonpath([self._capture_base_dir(), os.path.abspath(chosen)]) == self._capture_base_dir() else chosen
            except ValueError: value = chosen
            self.dir_edit.setText(value)
    def _open_dir(self):
        path = self._effective_dir(); os.makedirs(path, exist_ok=True)
        if sys.platform.startswith("win"): os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin": subprocess.Popen(["open", path])
        else: subprocess.Popen(["xdg-open", path])

    def _apply_mode_ui(self):
        firmware = self.mode_combo.currentData() == "firmware"
        self.mode_description.setText("Streng passiver Firmware-Mitschnitt: FoxAir Control sendet keinerlei eigene Telegramme." if firmware else "Langzeitaufzeichnung; normale Lese- und Schreibfunktionen bleiben erlaubt.")
        self.start_btn.setText("PASSIV verbinden & Firmware-Capture starten" if firmware else "Verbinden & Capture starten")
        self.prevent_standby_cb.setEnabled(not firmware and not self._active())

    def _active(self):
        cap = getattr(self.main_window, "warmlink_capture", None)
        return bool(cap and cap.get_status().active)

    def _warmlink_backend_selected(self):
        return self.main_window._is_warmlink_backend_key(self.main_window.current_backend_key())

    def save_settings(self, enabled=None):
        old = dict(self.main_window.settings.get("warmlink_raw_capture", {}))
        old.update({"mode": str(self.mode_combo.currentData() or "normal"), "prevent_standby": bool(self.prevent_standby_cb.isChecked()),
                    "directory": self._dir_value(), "capture_rx": self.rx_cb.isChecked(), "capture_tx": self.tx_cb.isChecked(),
                    "write_events": self.events_cb.isChecked(), "idle_rotation_minutes": self.idle_spin.value(),
                    "max_file_size_mb": self.file_spin.value(), "max_total_size_mb": self.total_spin.value(),
                    "retention_days": self.retention_spin.value(), "anomaly_detection": self.anomaly_cb.isChecked()})
        if enabled is not None: old["enabled"] = bool(enabled)
        self.main_window.settings["warmlink_raw_capture"] = old
        self.main_window._set_firmware_capture_guard(self.main_window._is_firmware_capture_mode())
        self.main_window._save_settings(sync_main_fields=False)

    def start_capture(self):
        if not self._warmlink_backend_selected():
            # Defensive check in addition to the disabled button: never turn on
            # the auto-start setting for a backend that cannot run this capture.
            self.refresh_status()
            return
        self.save_settings(enabled=True)
        if self.main_window.connected: self.main_window._start_warmlink_capture_if_enabled()
        else: self.main_window.connect_to_device()
        self.refresh_status()

    def stop_capture(self):
        self.main_window.settings.setdefault("warmlink_raw_capture", {})["enabled"] = False
        self.main_window._stop_warmlink_capture("vom Capture-Fenster gestoppt")
        self.main_window._set_firmware_capture_guard(False); self.main_window._save_settings(sync_main_fields=False); self.refresh_status()

    def rotate_segment(self):
        cap = getattr(self.main_window, "warmlink_capture", None)
        if cap and cap.get_status().active: cap.force_new_segment()

    def refresh_status(self):
        cap = getattr(self.main_window, "warmlink_capture", None); st = cap.get_status() if cap else None
        active = bool(st and st.active); firmware = active and str(self.main_window._capture_settings().get("mode", "normal")) == "firmware"
        connected = bool(self.main_window.connected)
        backend_ok = self._warmlink_backend_selected()
        values = {"connection": "● VERBUNDEN" if connected else ("● VERBINDUNG VERLOREN" if active else "● GETRENNT"),
                  "capture": "● FIRMWARE-CAPTURE AKTIV – STRENG PASSIV" if firmware else ("● AKTIV" if active else "● INAKTIV"),
                  "mode": "Firmware-Capture" if firmware else ("Normaler Langzeit-Capture" if active else "--"),
                  "tx_guard": "● TX-SPERRE AKTIV – streng passiv" if firmware else "● inaktiv",
                  "power": "AKTIV" if bool(getattr(self.main_window, "capture_power_inhibit_active", False)) else "inaktiv",
                  "segment": st.segment if st else "--", "rx": self.format_bytes(st.rx_size if st else 0),
                  "tx": self.format_bytes(st.tx_size if st else 0) + (" ✓" if firmware and st and st.tx_size == 0 else ""),
                  "last_rx": st.last_rx if st else "--", "last_tx": st.last_tx if st else "--",
                  "drops": str(st.drops if st else 0), "anomalies": str(st.anomalies if st else 0), "error": (st.error if st and st.error else "--")}
        for key, value in values.items(): self.status_labels[key].setText(value)
        good = "color: #2e9d55; font-weight: bold;"; bad = "color: #d46a1f; font-weight: bold;"; idle = "color: palette(mid);"
        self.status_labels["connection"].setStyleSheet(good if connected else (bad if active else idle))
        self.status_labels["capture"].setStyleSheet(good if active else idle); self.status_labels["tx_guard"].setStyleSheet(good if firmware else idle)
        for key in ("drops", "anomalies", "error"):
            problem = (key == "error" and values[key] != "--") or (key != "error" and values[key] != "0")
            self.status_labels[key].setStyleSheet(bad if problem else "")
        for widget in self.setting_widgets: widget.setEnabled(not active)
        self.prevent_standby_cb.setEnabled(not active and self.mode_combo.currentData() != "firmware")
        self.backend_warning_label.setVisible(not backend_ok)
        self.start_btn.setEnabled(not active and backend_ok)
        self.start_btn.setToolTip("" if backend_ok else "Bitte zuerst in den Programm-Einstellungen „Modbus Warmlink LTE“ auswählen.")
        self.save_btn.setEnabled(not active); self.stop_btn.setEnabled(active); self.rotate_btn.setEnabled(active)


class CommunicationSettingsDialog(QDialog):
    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self.setWindowTitle("Programm-Einstellungen")
        self.setWindowIcon(app_icon())
        self.resize(720, 560)

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        def add_tab(title: str) -> tuple[QWidget, QFormLayout]:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            page = QWidget()
            page_layout = QFormLayout(page)
            page_layout.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            scroll.setWidget(page)
            tabs.addTab(scroll, title)
            return page, page_layout

        general_page, general_form = add_tab("Allgemein")
        connection_page, connection_form = add_tab("Verbindung")
        cloud_page, cloud_form = add_tab("Warmlink Cloud")
        udp_page, udp_form_tab = add_tab("UDP-Diagnose")
        logging_page, logging_form = add_tab("Logging")
        form = connection_form

        self.backend_combo = QComboBox()
        for key, label in BACKEND_CHOICES:
            self.backend_combo.addItem(label, key)
        idx = self.backend_combo.findData(main_window.current_backend_key())
        self.backend_combo.setCurrentIndex(idx if idx >= 0 else (self.backend_combo.findData("standard_modbus") if APP_EDITION.upper() == "PUBLIC" else 0))

        self.transport_combo = QComboBox()
        for key, label in TRANSPORT_CHOICES:
            self.transport_combo.addItem(label, key)

        self.modbus_tcp_cb = QCheckBox("Modbus TCP")
        self.modbus_tcp_cb.setToolTip("MBAP für Modbus-TCP-Gateways. Ohne Haken verwendet Modbus Standart RTU.")
        self._standard_profiles = {}
        self.host_edit = QLineEdit()
        self.port_spin = QSpinBox(); self.port_spin.setRange(1, 65535)
        self.serial_port_edit = QLineEdit()
        self.serial_port_edit.setPlaceholderText("z. B. COM3")
        self.baud_spin = QSpinBox(); self.baud_spin.setRange(300, 921600); self.baud_spin.setSingleStep(100)
        self.parity_combo = QComboBox()
        self.parity_combo.addItem("None / N", "N")
        self.parity_combo.addItem("Even / E", "E")
        self.parity_combo.addItem("Odd / O", "O")
        self.bytesize_combo = QComboBox()
        for n in (8, 7):
            self.bytesize_combo.addItem(str(n), n)
        self.stopbits_combo = QComboBox()
        self.stopbits_combo.addItem("1", 1.0)
        self.stopbits_combo.addItem("2", 2.0)
        self.unit_spin = QSpinBox(); self.unit_spin.setRange(1, 247)
        self.translate_cb = QCheckBox("Parameterregister +0x2000 übersetzen")
        self.translate_cb.setToolTip("Entfernt: Display-Modbus schreibt/liest Register jetzt ohne automatische +0x2000-Übersetzung.")
        self.translate_cb.setVisible(False)

        self.display_write_mode_combo = QComboBox()
        self.display_write_mode_combo.addItem("FC16 Single Register (intern/fix)", "fc16")
        self.display_write_mode_combo.addItem("FC06 Single Register (nur Alt-Test)", "fc06")
        # V0.2.41 fix7: Für normale Bedienung nicht mehr auswählbar.
        # Display-Modbus nutzt intern FC16-Single-Register; Spezialpfade entscheiden selbst.
        self.display_write_mode_combo.setCurrentIndex(0)
        self.display_write_mode_combo.setToolTip(
            "Interne Alt-/Debug-Einstellung. Für normale Bedienung wird im Display-Modus FC16 verwendet; "
            "Warmlink/Standard-Modbus bleiben davon unabhängig."
        )
        self.display_write_mode_label = QLabel("Display schreiben (intern):")

        self.device_combo = QComboBox()
        for dev_key, dev_label in DEVICE_MODELS:
            self.device_combo.addItem(dev_label, dev_key)
        didx = self.device_combo.findData(main_window.current_device_model())
        self.device_combo.setCurrentIndex(didx if didx >= 0 else 0)
        self.device_hint_label = QLabel(DEVICE_MODEL_HINT)
        self.device_hint_label.setWordWrap(True)

        self.host_label = QLabel("Host:")
        self.port_label = QLabel("Port:")
        self.serial_port_label = QLabel("COM-Port:")
        self.baud_label = QLabel("Baudrate:")
        self.parity_label = QLabel("Parität:")
        self.bytesize_label = QLabel("Datenbits:")
        self.stopbits_label = QLabel("Stopbits:")
        self.unit_label = QLabel("Unit:")
        self.unit_spin.setToolTip(
            "Modbus-Slave-Adresse für aktive manuelle Lese-/Schreibbefehle. "
            "Standard-Modbus meist Unit 1; Display/HMI meist Unit 3. "
            "Passive Displaybus-Rollen wie 0x00 Broadcast oder 0x01 Rohstatus werden automatisch erkannt."
        )

        form.addRow("Kommunikationsart:", self.backend_combo)
        form.addRow("Transport:", self.transport_combo)
        form.addRow("", self.modbus_tcp_cb)
        form.addRow(self.host_label, self.host_edit)
        form.addRow(self.port_label, self.port_spin)
        form.addRow(self.serial_port_label, self.serial_port_edit)
        form.addRow(self.baud_label, self.baud_spin)
        form.addRow(self.parity_label, self.parity_combo)
        form.addRow(self.bytesize_label, self.bytesize_combo)
        form.addRow(self.stopbits_label, self.stopbits_combo)
        form.addRow(self.unit_label, self.unit_spin)
        form.addRow(self.display_write_mode_label, self.display_write_mode_combo)
        cloud_form.addRow("Gerät:", self.device_combo)
        cloud_form.addRow("Hinweis:", self.device_hint_label)

        self.display_dual_logger_cb = QCheckBox("Dual-Bus Logger Button im Hauptfenster anzeigen")
        self.display_dual_logger_cb.setChecked(bool(main_window.settings.get("show_dual_logger_button_display", False)))
        self.display_dual_logger_cb.setToolTip(
            "Nur für Modbus Display/HMI: zeigt den Diagnosebutton 'Dual-Bus Logger' im Hauptfenster. "
            "Standardmäßig ausgeblendet, weil der Logger ein reines Diagnosewerkzeug ist."
        )
        self.display_dual_logger_label = QLabel("Display-Diagnose:")
        form.addRow(self.display_dual_logger_label, self.display_dual_logger_cb)

        udp_cfg = udp_diagnostic_defaults(main_window.settings.get("udp_diagnostic", {}))
        self.udp_group = QGroupBox("UDP-Diagnose")
        udp_form = QFormLayout(self.udp_group)
        self.udp_enabled_cb = QCheckBox("UDP-Diagnoseausgabe aktivieren")
        self.udp_enabled_cb.setChecked(bool(udp_cfg.get("enabled", False)))
        self.udp_enabled_cb.setToolTip("Reine ausgehende Best-Effort-Diagnose per UDP; standardmäßig deaktiviert.")
        self.udp_host_edit = QLineEdit(str(udp_cfg.get("host", "127.0.0.1")))
        self.udp_host_edit.setToolTip("Standard ist 127.0.0.1 für lokale Diagnoseempfänger.")
        self.udp_port_spin = QSpinBox(); self.udp_port_spin.setRange(1, 65535); self.udp_port_spin.setValue(int(udp_cfg.get("port", 8766)))
        self.udp_reg_cb = QCheckBox("Registeränderungen senden")
        self.udp_reg_cb.setChecked(bool(udp_cfg.get("send_register_changes", True)))
        self.udp_raw_cb = QCheckBox("Raw-Busdaten senden")
        self.udp_raw_cb.setChecked(bool(udp_cfg.get("send_raw_bus", False)))
        udp_form.addRow(self.udp_enabled_cb)
        udp_form.addRow("Zieladresse:", self.udp_host_edit)
        udp_form.addRow("Port:", self.udp_port_spin)
        udp_form.addRow(self.udp_reg_cb)
        udp_form.addRow(self.udp_raw_cb)
        udp_form_tab.addRow(self.udp_group)

        self._comm_locked_tooltip = "Bei aktiver Verbindung gesperrt. Bitte erst trennen, um diesen Wert zu ändern."
        self._comm_widget_tooltips = {
            widget: widget.toolTip() for widget in self._communication_lock_widgets(include_labels=True)
        }
        self._set_comm_widgets_locked(bool(getattr(self.main_window, "connected", False)))

        self.show_warning_cb = QCheckBox("Hinweis-Banner im Hauptfenster anzeigen")
        self.show_warning_cb.setChecked(bool(main_window.settings.get("show_public_warning", True)))
        self.show_warning_cb.setToolTip("Blendet den gelben Hinweis 'inoffizielles Tool' im Hauptfenster ein/aus.")
        general_form.addRow("Anzeige:", self.show_warning_cb)

        self.theme_combo = QComboBox()
        self.theme_combo.addItem("System (Windows übernehmen)", "system")
        self.theme_combo.addItem("Hell", "light")
        self.theme_combo.addItem("Dunkel", "dark")
        tidx = self.theme_combo.findData(str(main_window.settings.get("theme", "system")))
        self.theme_combo.setCurrentIndex(tidx if tidx >= 0 else 0)
        general_form.addRow("Darstellung:", self.theme_combo)

        self.update_asset_combo = QComboBox()
        self.update_asset_combo.addItem("Automatisch erkennen", "auto")
        self.update_asset_combo.addItem("Portable-Version bevorzugen", "portable")
        self.update_asset_combo.addItem("Setup/Installer bevorzugen", "setup")
        uidx = self.update_asset_combo.findData(str(main_window.settings.get("update_asset_mode", "auto")))
        self.update_asset_combo.setCurrentIndex(uidx if uidx >= 0 else 0)
        general_form.addRow("Update-Download:", self.update_asset_combo)

        self.engineering_cb = QCheckBox("Engineering-Parameter anzeigen")
        self.engineering_cb.setChecked(bool(main_window.settings.get("show_engineering_parameters", False)))
        self.engineering_cb.setToolTip(
            "Zeigt zusätzlich Reverse-Engineering-/Experimentalparameter im Parameterfenster an.\n\n"
            "Diese Werte sind teilweise nicht vom Hersteller dokumentiert. Änderungen können das Regelverhalten beeinflussen."
        )
        engineering_row = QWidget()
        engineering_layout = QHBoxLayout(engineering_row)
        engineering_layout.setContentsMargins(0, 0, 0, 0)
        engineering_layout.addWidget(self.engineering_cb)
        general_form.addRow("Engineering:", engineering_row)

        self.connection_actions_row = QWidget()
        connection_actions_layout = QHBoxLayout(self.connection_actions_row)
        connection_actions_layout.setContentsMargins(0, 0, 0, 0)
        self.connect_btn = QPushButton("Connect")
        self.disconnect_btn = QPushButton("Disconnect")
        apply_button_icon(self.connect_btn, "assets/icons/connect.svg", "Mit der Wärmepumpe verbinden", "Verbinden", "Mit der Wärmepumpe verbinden")
        apply_button_icon(self.disconnect_btn, "assets/icons/disconnect.svg", "Verbindung trennen", "Verbindung trennen", "Bestehende Verbindung zur Wärmepumpe trennen")
        connection_actions_layout.addWidget(self.connect_btn)
        connection_actions_layout.addWidget(self.disconnect_btn)
        connection_actions_layout.addStretch(1)
        connection_form.addRow("Verbindung:", self.connection_actions_row)

        self.autoconnect_cb = QCheckBox("Autoconnect")
        self.autoconnect_cb.setChecked(bool(getattr(main_window, "autoconnect_cb", None) and main_window.autoconnect_cb.isChecked()))
        self.autoconnect_cb.setToolTip("Beim Programmstart automatisch mit letzter IP/Port verbinden.")
        connection_form.addRow("Startup:", self.autoconnect_cb)

        self.auto_read_init_cb = QCheckBox("Basisregister nach Autoconnect/Connect lesen")
        self.auto_read_init_cb.setChecked(bool(main_window.settings.get("auto_read_init_on_startup", False)))
        self.auto_read_init_cb.setToolTip("Nach erfolgreicher Verbindung automatisch die Init-/Basisblöcke lesen.")
        general_form.addRow("Startup:", self.auto_read_init_cb)

        self.init_pause_spin = QSpinBox()
        self.init_pause_spin.setRange(100, 5000)
        self.init_pause_spin.setValue(int(main_window.settings.get("init_read_pause_ms", 500)))
        self.init_pause_spin.setSingleStep(100)
        self.init_pause_spin.setSuffix(" ms")
        self.init_pause_spin.setToolTip("Pause zwischen den Blöcken für 'Alle bekannten Register lesen'.")
        general_form.addRow("Alle Register lesen - Pause:", self.init_pause_spin)

        self.live_poll_cb = QCheckBox("Statusregister zyklisch lesen")
        self.live_poll_cb.setChecked(bool(main_window.settings.get("auto_poll_live_values", False)))
        self.live_poll_cb.setToolTip("Der aktive Bus liest pro Intervall je 90 Register ab 2001 und 2091 nacheinander.")
        self.live_poll_interval_spin = QSpinBox()
        self.live_poll_interval_spin.setRange(5, 3600)
        self.live_poll_interval_spin.setValue(int(main_window.settings.get("live_poll_interval_s", 30)))
        self.live_poll_interval_spin.setSuffix(" s")
        self.live_poll_interval_spin.setEnabled(self.live_poll_cb.isChecked())
        self.live_poll_cb.toggled.connect(self.live_poll_interval_spin.setEnabled)
        live_poll_row = QWidget()
        live_poll_layout = QHBoxLayout(live_poll_row)
        live_poll_layout.setContentsMargins(0, 0, 0, 0)
        live_poll_layout.addWidget(self.live_poll_cb)
        live_poll_layout.addWidget(self.live_poll_interval_spin)
        live_poll_layout.addStretch(1)
        general_form.addRow("Auto-Poll:", live_poll_row)

        self.tab_auto_poll_cb = QCheckBox("Parameterblock im Einstellfenster zyklisch lesen")
        self.tab_auto_poll_cb.setChecked(bool(main_window.settings.get("tab_auto_poll", False)))
        self.tab_poll_interval_spin = QSpinBox()
        self.tab_poll_interval_spin.setRange(2, 3600)
        self.tab_poll_interval_spin.setValue(int(main_window.settings.get("tab_poll_interval_s", 30)))
        self.tab_poll_interval_spin.setSuffix(" s")
        tab_poll_row = QWidget()
        tab_poll_layout = QHBoxLayout(tab_poll_row)
        tab_poll_layout.setContentsMargins(0, 0, 0, 0)
        tab_poll_layout.addWidget(self.tab_auto_poll_cb)
        tab_poll_layout.addWidget(self.tab_poll_interval_spin)
        tab_poll_layout.addStretch(1)
        general_form.addRow("Parameter:", tab_poll_row)

        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        connection_form.addRow("Hinweis:", self.info_label)

        self.raw_log_cb = QCheckBox("RAW anzeigen (HEX+ASCII)")
        self.raw_log_cb.setChecked(bool(getattr(main_window, "raw_log_cb", None) and main_window.raw_log_cb.isChecked()))
        self.raw_log_cb.setToolTip("Zeigt Rohbytes im sichtbaren Log als HEX+ASCII. Nur für Debug nötig; RAW-Datei-Mitschrift bleibt separat.")
        self.known_only_cb = QCheckBox("nur bekannte Register anzeigen")
        self.known_only_cb.setChecked(bool(getattr(main_window, "known_only_cb", None) and main_window.known_only_cb.isChecked()))
        self.log_changes_only_cb = QCheckBox("nur Änderungen loggen")
        self.log_changes_only_cb.setChecked(bool(getattr(main_window, "log_changes_only_cb", None) and main_window.log_changes_only_cb.isChecked()))
        logging_form.addRow("RAW-Anzeige:", self.raw_log_cb)
        logging_form.addRow("Registertabelle:", self.known_only_cb)
        logging_form.addRow("Logfilter:", self.log_changes_only_cb)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self.connect_btn.clicked.connect(self._connect_from_settings)
        self.disconnect_btn.clicked.connect(self._disconnect_from_settings)
        self.connection_state_timer = QTimer(self)
        self.connection_state_timer.setInterval(500)
        self.connection_state_timer.timeout.connect(self._apply_communication_lock_state)
        self.connection_state_timer.start()

        self.backend_combo.currentIndexChanged.connect(lambda _=None: self._backend_changed(load_values=True))
        self.transport_combo.currentIndexChanged.connect(lambda _=None: self._transport_changed())
        self.modbus_tcp_cb.toggled.connect(self._toggle_modbus_tcp)
        self._backend_changed(load_values=True)
        self._update_connection_actions()

        # Keep only the small set of values needed to avoid expensive work on an
        # unchanged OK.  In particular, do not copy the complete settings tree.
        self._initial_theme = str(main_window.settings.get("theme", "system"))
        self._initial_device_model = str(main_window.current_device_model())
        self._initial_show_engineering_parameters = bool(main_window.settings.get("show_engineering_parameters", False))
        self._initial_show_public_warning = bool(main_window.settings.get("show_public_warning", True))
        self._initial_known_only = bool(self.known_only_cb.isChecked())
        self._initial_backend = str(self.backend_combo.currentData() or "warmlink_raw")
        self._initial_communication = self._communication_fields_snapshot()
        self._initial_live_poll = (
            bool(self.live_poll_cb.isChecked()), int(self.live_poll_interval_spin.value())
        )
        self._initial_udp_diagnostic = dict(udp_diagnostic_defaults(main_window.settings.get("udp_diagnostic", {})))
        self._initial_show_dual_logger = bool(self.display_dual_logger_cb.isChecked())

    def _is_warmlink_backend_key(self, key: str) -> bool:
        return str(key or "") == "warmlink_raw"

    def _communication_lock_widgets(self, include_labels: bool = False) -> tuple[QWidget, ...]:
        widgets = (
            self.backend_combo, self.transport_combo, self.modbus_tcp_cb, self.host_edit, self.port_spin,
            self.serial_port_edit, self.baud_spin, self.parity_combo, self.bytesize_combo,
            self.stopbits_combo, self.unit_spin,
        )
        if not include_labels:
            return widgets
        return widgets + (
            self.host_label, self.port_label, self.serial_port_label, self.baud_label,
            self.parity_label, self.bytesize_label, self.stopbits_label, self.unit_label,
        )

    def _set_comm_widgets_locked(self, locked: bool):
        locked_tooltip = self._comm_locked_tooltip
        for widget in self._communication_lock_widgets(include_labels=True):
            widget.setEnabled(not locked)
            if locked:
                widget.setToolTip(locked_tooltip)
            else:
                widget.setToolTip(self._comm_widget_tooltips.get(widget, ""))

    def _apply_communication_lock_state(self):
        self._set_comm_widgets_locked(bool(self.main_window.connected or self.main_window.thread))
        self._update_connection_actions()

    def _update_connection_actions(self):
        connected = bool(getattr(self.main_window, "connected", False))
        has_thread = bool(getattr(self.main_window, "thread", None))
        if hasattr(self, "connect_btn"):
            self.connect_btn.setEnabled(not connected and not has_thread)
            apply_button_icon(
                self.connect_btn,
                "assets/icons/connect.svg",
                "Bereits verbunden" if connected else "Mit der Wärmepumpe verbinden",
                "Verbinden",
                "Verbindung ist bereits aktiv" if connected else "Aktuelle Verbindungseinstellungen übernehmen und verbinden",
            )
        if hasattr(self, "disconnect_btn"):
            self.disconnect_btn.setEnabled(connected or has_thread)
            apply_button_icon(
                self.disconnect_btn,
                "assets/icons/disconnect.svg",
                "Verbindung trennen" if (connected or has_thread) else "Nicht verbunden",
                "Verbindung trennen",
                "Bestehende Verbindung zur Wärmepumpe trennen" if (connected or has_thread) else "Keine aktive Verbindung",
            )

    def _connect_from_settings(self):
        if bool(getattr(self.main_window, "connected", False)) or bool(getattr(self.main_window, "thread", None)):
            self._update_connection_actions()
            return
        self._save_current_fields_to_selected_backend()
        backend = str(self.backend_combo.currentData() or "warmlink_raw")
        self.main_window.apply_communication_settings(backend, save=False)
        self.main_window._save_settings(sync_main_fields=False)
        self.main_window.connect_to_device()
        self._apply_communication_lock_state()

    def _disconnect_from_settings(self):
        self.main_window.disconnect_from_device()
        self._apply_communication_lock_state()

    def _backend_settings(self, backend: str) -> dict:
        return self.main_window._backend_settings(backend)

    def _load_cfg_to_fields(self, cfg: dict, backend: str):
        transport = str(cfg.get("transport", "tcp"))
        with QSignalBlocker(self.modbus_tcp_cb):
            self.modbus_tcp_cb.setChecked(backend == "standard_modbus" and transport == MODBUS_TCP)
        tidx = self.transport_combo.findData(transport)
        self.transport_combo.setCurrentIndex(tidx if tidx >= 0 else 0)
        self.host_edit.setText(str(cfg.get("host", DEFAULT_HOST)))
        self.port_spin.setValue(int(cfg.get("port", DEFAULT_PORT)))
        self.serial_port_edit.setText(str(cfg.get("serial_port", "COM3")))
        self.baud_spin.setValue(int(cfg.get("baudrate", 9600)))
        pidx = self.parity_combo.findData(str(cfg.get("parity", "N")).upper()[0])
        self.parity_combo.setCurrentIndex(pidx if pidx >= 0 else 0)
        bidx = self.bytesize_combo.findData(int(cfg.get("bytesize", 8)))
        self.bytesize_combo.setCurrentIndex(bidx if bidx >= 0 else 0)
        sidx = self.stopbits_combo.findData(float(cfg.get("stopbits", 1.0)))
        self.stopbits_combo.setCurrentIndex(sidx if sidx >= 0 else 0)
        self.unit_spin.setValue(int(cfg.get("unit_id", BACKEND_DEFAULTS.get(backend, {}).get("unit_id", 1))))
        self.translate_cb.setChecked(False)

    def _save_current_fields_to_selected_backend(self):
        backend = str(self.backend_combo.currentData() or "warmlink_raw")
        self.main_window._set_backend_settings(
            backend=backend,
            transport=self._selected_transport(),
            host=self.host_edit.text().strip(),
            port=int(self.port_spin.value()),
            unit_id=int(self.unit_spin.value()),
            display_translate=False,
            serial_port=self.serial_port_edit.text().strip(),
            baudrate=int(self.baud_spin.value()),
            parity=str(self.parity_combo.currentData() or "N"),
            bytesize=int(self.bytesize_combo.currentData() or 8),
            stopbits=float(self.stopbits_combo.currentData() or 1.0),
        )

    def _communication_fields_snapshot(self) -> tuple:
        """Return the selected backend's editable connection values."""
        return (
            str(self.backend_combo.currentData() or "warmlink_raw"),
            self._selected_transport(),
            self.host_edit.text().strip(),
            int(self.port_spin.value()),
            self.serial_port_edit.text().strip(),
            int(self.baud_spin.value()),
            str(self.parity_combo.currentData() or "N"),
            int(self.bytesize_combo.currentData() or 8),
            float(self.stopbits_combo.currentData() or 1.0),
            int(self.unit_spin.value()),
        )

    def _backend_changed(self, load_values: bool = True):
        backend = str(self.backend_combo.currentData() or "warmlink_raw")
        cfg = self._backend_settings(backend)
        if load_values:
            if backend == "standard_modbus":
                native = cfg.get("transport") == MODBUS_TCP
                alternate = cfg.get("alternate_transport_profile", {})
                self._standard_profiles = {native: cfg, not native: alternate}
            self._load_cfg_to_fields(cfg, backend)
        self.modbus_tcp_cb.setVisible(backend == "standard_modbus")
        self.translate_cb.setVisible(False)
        self.unit_label.setVisible(backend in ("display_modbus", "standard_modbus"))
        self.unit_spin.setVisible(backend in ("display_modbus", "standard_modbus"))
        # V0.2.41 fix7: FC06/FC16 ist keine normale Benutzereinstellung mehr.
        # Display-Modbus verwendet intern FC16; Spezial-/Fallbackpfade entscheiden selbst.
        self.display_write_mode_label.setVisible(False)
        self.display_write_mode_combo.setVisible(False)
        if hasattr(self, "display_dual_logger_cb"):
            self.display_dual_logger_cb.setVisible(backend == "display_modbus")
        if hasattr(self, "display_dual_logger_label"):
            self.display_dual_logger_label.setVisible(backend == "display_modbus")
        self._transport_changed()
        self._apply_communication_lock_state()
        if backend == "warmlink_raw":
            self.info_label.setText("Modbus Warmlink LTE: Bus/Modem im Außengerät am Mainboard. WP-Busadresse bleibt intern 0x63.")
        elif backend == "standard_modbus":
            self.info_label.setText(
                "Modbus Standard: offizielle Modbus-Klemmen am Gerät, typ. Unit 1. "
                "Unit ist die Slave-Adresse; gelesen wird per FC03, einfache Schreibwerte per FC06."
            )
        else:
            self.info_label.setText(
                "Modbus Display/HMI: 4800 8N1 laut Display-CONFIG. "
                "Unit ist nur die aktive Zieladresse, normalerweise 3. "
                "Gesehen: 0x03 = Display/DWIN, 3001-3021 lesbar und Bedienwerte über 23xx; "
                "0x00 = Broadcast echter WP-Livewerte 2001/2091; "
                "0x01 = Inverter-/Driver-Telemetrie INV1:2099/51, virtuelle Diagnose-IDs 91099–91149; keine direkt adressierbaren Register. "
                "0x04 fragt 1011-1024; 0x05 liest 2000/90 und schreibt 1001/90 Nullblock. "
                "0x04/0x05 bleiben Diagnose, wenn sie bekannte WP-Bereiche berühren."
            )

    def _selected_transport(self):
        if self.backend_combo.currentData() == "standard_modbus" and self.modbus_tcp_cb.isChecked():
            return MODBUS_TCP
        return str(self.transport_combo.currentData() or "tcp")

    def _toggle_modbus_tcp(self, enabled):
        old_transport = str(self.transport_combo.currentData() or "tcp") if enabled else MODBUS_TCP
        self._standard_profiles[not enabled] = {
            **self._standard_profiles.get(not enabled, {}), "transport": old_transport,
            "host": self.host_edit.text(), "port": self.port_spin.value(), "unit_id": self.unit_spin.value(),
            "serial_port": self.serial_port_edit.text(), "baudrate": self.baud_spin.value(),
            "parity": self.parity_combo.currentData(), "bytesize": self.bytesize_combo.currentData(),
            "stopbits": self.stopbits_combo.currentData(),
        }
        profile = self._standard_profiles.get(enabled) or {
            **self._standard_profiles[not enabled], "transport": MODBUS_TCP if enabled else "tcp",
            "port": 502 if enabled else BACKEND_DEFAULTS["standard_modbus"]["port"],
        }
        self._load_cfg_to_fields(profile, "standard_modbus")
        self._transport_changed()

    def _transport_changed(self):
        selected = self._selected_transport()
        self.transport_combo.setVisible(selected != MODBUS_TCP)
        is_serial = selected == "serial"
        for w in (self.host_label, self.host_edit, self.port_label, self.port_spin):
            w.setVisible(not is_serial)
        for w in (self.serial_port_label, self.serial_port_edit, self.baud_label, self.baud_spin,
                  self.parity_label, self.parity_combo, self.bytesize_label, self.bytesize_combo,
                  self.stopbits_label, self.stopbits_combo):
            w.setVisible(is_serial)

    def accept(self):
        self._apply_changes()
        super().accept()

    def _apply_changes(self):
        comm_locked = bool(self.main_window.connected or getattr(self.main_window, "thread", None))
        communication_changed = (
            not comm_locked
            and self._communication_fields_snapshot() != self._initial_communication
        )
        if communication_changed:
            self._save_current_fields_to_selected_backend()
        if hasattr(self.main_window, "autoconnect_cb"):
            self.main_window.autoconnect_cb.setChecked(bool(self.autoconnect_cb.isChecked()))
        if hasattr(self.main_window, "raw_log_cb"):
            self.main_window.raw_log_cb.setChecked(bool(self.raw_log_cb.isChecked()))
        new_known_only = bool(self.known_only_cb.isChecked())
        if hasattr(self.main_window, "known_only_cb") and new_known_only != self._initial_known_only:
            self.main_window.known_only_cb.setChecked(new_known_only)
            self.main_window.rebuild_table_filter()
        if hasattr(self.main_window, "log_changes_only_cb"):
            self.main_window.log_changes_only_cb.setChecked(bool(self.log_changes_only_cb.isChecked()))

        new_warning = bool(self.show_warning_cb.isChecked())
        new_theme = str(self.theme_combo.currentData() or "system")
        new_engineering = bool(self.engineering_cb.isChecked())
        new_device = str(self.device_combo.currentData() or DEFAULT_DEVICE_MODEL)
        theme_changed = new_theme != self._initial_theme
        device_changed = new_device != self._initial_device_model
        engineering_changed = new_engineering != self._initial_show_engineering_parameters
        warning_changed = new_warning != self._initial_show_public_warning

        self.main_window.settings["show_public_warning"] = new_warning
        self.main_window.settings["theme"] = new_theme
        self.main_window.settings["update_asset_mode"] = str(self.update_asset_combo.currentData() or "auto")
        self.main_window.settings["show_engineering_parameters"] = new_engineering
        self.main_window.settings["auto_read_init_on_startup"] = bool(self.auto_read_init_cb.isChecked())
        self.main_window.settings["auto_poll_live_values"] = bool(self.live_poll_cb.isChecked())
        self.main_window.settings["live_poll_interval_s"] = int(self.live_poll_interval_spin.value())
        self.main_window.settings["init_read_pause_ms"] = int(self.init_pause_spin.value())
        if hasattr(self.main_window, "init_pause_spin"):
            self.main_window.init_pause_spin.setValue(int(self.init_pause_spin.value()))
        self.main_window.settings["tab_auto_poll"] = bool(self.tab_auto_poll_cb.isChecked())
        self.main_window.settings["tab_poll_interval_s"] = int(self.tab_poll_interval_spin.value())
        udp_diagnostic = udp_diagnostic_defaults({
            "enabled": bool(self.udp_enabled_cb.isChecked()),
            "host": self.udp_host_edit.text().strip(),
            "port": int(self.udp_port_spin.value()),
            "send_register_changes": bool(self.udp_reg_cb.isChecked()),
            "send_raw_bus": bool(self.udp_raw_cb.isChecked()),
        })
        self.main_window.settings["udp_diagnostic"] = udp_diagnostic
        if hasattr(self.main_window, "udp_diagnostic") and udp_diagnostic != self._initial_udp_diagnostic:
            self.main_window.udp_diagnostic.configure(udp_diagnostic)
        # V0.2.41 fix7: nicht mehr als normale Option anzeigen; intern FC16 beibehalten.
        self.main_window.settings["display_write_mode"] = "fc16"
        show_dual_logger = bool(self.display_dual_logger_cb.isChecked())
        self.main_window.settings["show_dual_logger_button_display"] = show_dual_logger
        if theme_changed:
            apply_app_theme(QApplication.instance(), new_theme)
        if warning_changed and hasattr(self.main_window, "public_warning_label"):
            self.main_window.public_warning_label.setVisible(new_warning)
        if (engineering_changed or device_changed) and getattr(self.main_window, "parameter_dialog", None) is not None:
            self.main_window.parameter_dialog.close()
            self.main_window.parameter_dialog = None
        if device_changed:
            self.main_window.set_current_device_model(new_device, save=False)
        if communication_changed:
            backend = str(self.backend_combo.currentData() or "warmlink_raw")
            self.main_window.apply_communication_settings(backend, save=False)
        live_poll = (bool(self.live_poll_cb.isChecked()), int(self.live_poll_interval_spin.value()))
        if live_poll != self._initial_live_poll:
            self.main_window._apply_live_poll_timer_state()
        if show_dual_logger != self._initial_show_dual_logger:
            self.main_window._update_dual_logger_button_visibility()
        if theme_changed:
            self.main_window._refresh_search_highlights()
        self.main_window._save_settings(sync_main_fields=False)




class AboutDialog(QDialog):
    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self.setWindowTitle("Hilfe / About")
        self.setWindowIcon(app_icon())
        self.resize(560, 420)
        layout = QVBoxLayout(self)

        head = QHBoxLayout()
        icon_label = QLabel()
        pm = app_icon_pixmap(96)
        if not pm.isNull():
            icon_label.setPixmap(pm)
        head.addWidget(icon_label)

        text = QLabel(
            f"<b>FoxAir / Phnix Control</b><br>"
            f"Version V{APP_VERSION}{' PRIVATE' if APP_EDITION.upper() == 'PRIVATE' else ''}<br>"
            f"Build: {BUILD_DATE}<br>"
            f"by DosOrDie"
        )
        text.setTextFormat(Qt.RichText)
        text.setOpenExternalLinks(True)
        head.addWidget(text, 1)
        layout.addLayout(head)

        warn = QLabel(PUBLIC_WARNING_TEXT)
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #8a4b00; background: #fff3cd; border: 1px solid #ffd27a; padding: 6px; font-weight: bold;")
        layout.addWidget(warn)

        info = QLabel(
            "Inoffizielles Diagnose- und Parametrierwerkzeug für FoxAir/Phnix-basierte Wärmepumpen. "
            "Register-Schreibzugriffe können Anlagenparameter verändern. Vor Änderungen immer ein Backup erstellen."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        cloud_credit = QLabel(WARMLINK_CLOUD_CREDIT)
        cloud_credit.setWordWrap(True)
        cloud_credit.setStyleSheet("color: #666666;")
        layout.addWidget(cloud_credit)

        repo = QLabel(f'GitHub: <a href="https://github.com/{UPDATE_REPO}">https://github.com/{UPDATE_REPO}</a>')
        repo.setTextFormat(Qt.RichText)
        repo.setOpenExternalLinks(True)
        layout.addWidget(repo)

        btn_row = QHBoxLayout()
        self.update_btn = QPushButton("Update prüfen ...")
        repo_btn = QPushButton("GitHub öffnen")
        close_btn = QPushButton("Schließen")
        btn_row.addWidget(self.update_btn)
        btn_row.addWidget(repo_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.update_btn.clicked.connect(main_window.check_for_updates)
        repo_btn.clicked.connect(lambda: open_update_url(f"https://github.com/{UPDATE_REPO}"))
        close_btn.clicked.connect(self.accept)

class WPControlDialog(QDialog):
    """Einfache WP-Steuerung ähnlich Warmlink-App. Schreiben nur mit Bestätigung."""
    SET_MODE_MAP = {
        0: "Warmwasser",
        1: "Heizen",
        2: "Kühlen",
        3: "Warmwasser + Heizen",
        4: "Warmwasser + Kühlen",
    }
    RUN_MODE_MAP = {
        0: "Kühlen",
        1: "Heizen",
        2: "Abtauen",
        3: "Sterilisieren",
        4: "Warmwasser",
    }
    TARGET_REG_BY_SET_MODE = {
        0: (1157, "Warmwasser-Solltemperatur"),
        1: (1158, "Heizungssolltemperatur"),
        2: (1159, "Kühlsolltemperatur"),
        3: (1158, "Heizungssolltemperatur"),
        4: (1159, "Kühlsolltemperatur"),
    }
    TEMP_REGS = [
        (2048, "Außentemperatur"),
        (2045, "Einlass / Rücklauf"),
        (2046, "Auslass / Vorlauf"),
        (2047, "WW-Tank"),
        (2077, "Durchfluss"),
        (2013, "Wirksamer Regelsollwert"),
        (2014, "Betriebsabhängig gewählter Sollwert"),
    ]

    CLOUD_READ_REGISTERS = (1011, 1012, 1016, 2012, 1157, 1158, 1159, 1236, 2014, 2045, 2046, 2047, 2048, 2077)
    READ_BLOCKS = ((1011, 6), (1157, 3), (1236, 1), (2011, 4), (2045, 4), (2077, 1), (2107, 2))

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self._control_identity = main_window.control_context()
        self.setWindowTitle("WP-Steuerung")
        self.setMinimumWidth(760)
        self.setWindowIcon(main_window.windowIcon())
        self.cloud_request = None
        self.finished.connect(lambda *_args: self._cancel_cloud_read())
        self.cloud_read_timer = QTimer(self)
        self.cloud_read_timer.setSingleShot(True)
        self.cloud_read_timer.timeout.connect(self._cloud_read_timeout)
        self.auto_refresh_timer = QTimer(self)
        self.auto_refresh_timer.timeout.connect(self.read_from_wp)
        self._build_ui()
        self.refresh_from_live()
        self.initial_read_timer = QTimer(self)
        self.initial_read_timer.setSingleShot(True)
        self.initial_read_timer.timeout.connect(self.read_from_wp)
        self.initial_read_timer.start(250)

    def _value(self, reg_no):
        sources = self.main_window.register_value_sources(reg_no)
        if self.main_window.control_transport() in LOCAL_TRANSPORTS and sources.local_raw is not None:
            return numeric_value_by_type(sources.local_raw, self.main_window.regmap.get(reg_no).dtype)
        return sources.cloud_engineering if self.main_window.is_cloud_connected() else None

    def _raw(self, reg_no, default=None):
        value = self._value(reg_no)
        return int(value) if value is not None else default

    def _fmt(self, reg_no, _raw=None):
        sources = self.main_window.register_value_sources(reg_no)
        if self.main_window.control_transport() in LOCAL_TRANSPORTS and sources.local_raw is not None:
            return format_value_by_type(sources.local_raw, self.main_window.regmap.get(reg_no).dtype)
        return sources.cloud_display if self.main_window.is_cloud_connected() and sources.cloud_display is not None else "--"

    def _build_ui(self):
        layout = QVBoxLayout(self)
        hint = QLabel("Einfache Steuerung wie in der App. Schreibbefehle werden erst nach Bestätigung gesendet.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.transport_label = QLabel()
        layout.addWidget(self.transport_label)
        self.status_label = QLabel("Bereit.")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #555; padding: 2px;")
        layout.addWidget(self.status_label)

        status_box = QGroupBox("Status")
        layout.addWidget(status_box)
        status = QGridLayout(status_box)
        self.power_state_label = QLabel("--")
        self.set_mode_label = QLabel("--")
        self.run_mode_label = QLabel("--")
        self.silent_state_label = QLabel("--")
        self.fan_mute_status = QLabel("--")
        self.power_state_caption = QLabel("Ein/Aus Status (2011):")
        status.addWidget(self.power_state_caption, 0, 0)
        status.addWidget(self.power_state_label, 0, 1)
        status.addWidget(QLabel("Eingestellter Modus (1012):"), 1, 0)
        status.addWidget(self.set_mode_label, 1, 1)
        status.addWidget(QLabel("Aktueller Betrieb (2012):"), 2, 0)
        status.addWidget(self.run_mode_label, 2, 1)
        status.addWidget(QLabel("Manuelle Silent-Anforderung (1016 Bit 1):"), 3, 0)
        status.addWidget(self.silent_state_label, 3, 1)
        status.addWidget(QLabel("Lüfter-Stummschaltstatus (2108, lokal):"), 4, 0)
        status.addWidget(self.fan_mute_status, 4, 1)

        live_box = QGroupBox("Wichtige Livewerte")
        layout.addWidget(live_box)
        live = QGridLayout(live_box)
        self.temp_labels: dict[int, QLabel] = {}
        for idx, (reg_no, label) in enumerate(self.TEMP_REGS):
            r = idx // 2
            c = (idx % 2) * 2
            live.addWidget(QLabel(f"{label} ({reg_no}):"), r, c)
            val = QLabel("--")
            self.temp_labels[reg_no] = val
            live.addWidget(val, r, c + 1)

        control_box = QGroupBox("Wärmepumpe Ein / Aus und Sollwerte")
        layout.addWidget(control_box)
        controls = QGridLayout(control_box)

        self.power_combo = QComboBox()
        self.power_combo.addItem("Aus", 0)
        self.power_combo.addItem("Ein", 1)
        self.power_write_btn = QPushButton("Wärmepumpe Ein/Aus schreiben (1011)")
        controls.addWidget(QLabel("Wärmepumpe Ein / Aus:"), 0, 0)
        controls.addWidget(self.power_combo, 0, 1)
        controls.addWidget(self.power_write_btn, 0, 2)

        self.mode_combo = QComboBox()
        for raw, text in self.SET_MODE_MAP.items():
            self.mode_combo.addItem(text, raw)
        self.mode_write_btn = QPushButton("Modus schreiben (1012)")
        controls.addWidget(QLabel("Modus setzen:"), 1, 0)
        controls.addWidget(self.mode_combo, 1, 1)
        controls.addWidget(self.mode_write_btn, 1, 2)

        self.target_label = QLabel("--")
        self.target_spin = QDoubleSpinBox()
        self.target_spin.setRange(0.0, 90.0)
        self.target_spin.setDecimals(1)
        self.target_spin.setSingleStep(0.5)
        self.target_write_btn = QPushButton("passende Solltemp. schreiben")
        controls.addWidget(QLabel("Aktuell angezeigter Sollwert:"), 2, 0)
        controls.addWidget(self.target_label, 2, 1)
        controls.addWidget(QLabel("neue Solltemp.:"), 3, 0)
        controls.addWidget(self.target_spin, 3, 1)
        controls.addWidget(self.target_write_btn, 3, 2)

        self.ww_target_label_caption = QLabel("WW-Sollwert (1157):")
        self.ww_target_label = QLabel("--")
        self.ww_target_spin = QDoubleSpinBox()
        self.ww_target_spin.setRange(0.0, 90.0)
        self.ww_target_spin.setDecimals(1)
        self.ww_target_spin.setSingleStep(0.5)
        self.ww_target_write_btn = QPushButton("WW-Solltemp. schreiben (1157)")
        controls.addWidget(self.ww_target_label_caption, 4, 0)
        controls.addWidget(self.ww_target_label, 4, 1)
        controls.addWidget(self.ww_target_spin, 5, 1)
        controls.addWidget(self.ww_target_write_btn, 5, 2)

        self.silent_combo = QComboBox()
        self.silent_combo.addItem("Silent aus", 0)
        self.silent_combo.addItem("Silent ein", 1)
        self.silent_write_btn = QPushButton("Silent schreiben (1016 Bit 1)")
        controls.addWidget(QLabel("Silent:"), 6, 0)
        controls.addWidget(self.silent_combo, 6, 1)
        controls.addWidget(self.silent_write_btn, 6, 2)

        buttons = QHBoxLayout()
        self.read_btn = QPushButton("Status/Livewerte lesen")
        self.refresh_btn = QPushButton("aus Live-Werten aktualisieren")
        self.auto_refresh_cb = QCheckBox("Autorefresh")
        self.auto_refresh_interval = QSpinBox()
        self.auto_refresh_interval.setRange(2, 3600)
        self.auto_refresh_interval.setValue(10)
        self.auto_refresh_interval.setSuffix(" s")
        self.close_btn = QPushButton("Schließen")
        buttons.addWidget(self.read_btn)
        buttons.addWidget(self.refresh_btn)
        buttons.addSpacing(12)
        buttons.addWidget(self.auto_refresh_cb)
        buttons.addWidget(self.auto_refresh_interval)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        layout.addLayout(buttons)

        self.power_write_btn.clicked.connect(self.write_power)
        self.mode_write_btn.clicked.connect(self.write_mode)
        self.mode_combo.currentIndexChanged.connect(lambda _=None: (self._update_ww_target_visibility(), self._update_control_actions()))
        self.target_write_btn.clicked.connect(self.write_target)
        self.ww_target_write_btn.clicked.connect(self.write_ww_target)
        self.silent_write_btn.clicked.connect(self.write_silent)
        self.read_btn.clicked.connect(self.read_from_wp)
        self.refresh_btn.clicked.connect(self.refresh_from_live)
        self.auto_refresh_cb.toggled.connect(self._toggle_auto_refresh)
        self.auto_refresh_interval.valueChanged.connect(lambda _=None: self._toggle_auto_refresh(self.auto_refresh_cb.isChecked()))
        self.close_btn.clicked.connect(self.close)

    def set_write_status(self, text: str) -> None:
        self.status_label.setText(str(text))

    def show_read_success(self) -> None:
        self.refresh_from_live()
        self.status_label.setText("WP-Steuerung gelesen.")

    def show_read_timeout(self) -> None:
        self.status_label.setText("Timeout / keine Antwort.")

    def update_from_live_register(self, reg):
        if int(getattr(reg, "reg", -1)) in {*self.CLOUD_READ_REGISTERS, 2011, 2013, 2108}:
            self.refresh_from_live()

    def update_from_cloud_register(self, reg_no):
        if int(reg_no) in self.CLOUD_READ_REGISTERS:
            self.refresh_from_live()

    def refresh_from_live(self):
        power = self._raw(2011)
        cloud_power = self.main_window.control_transport() == "cloud" and power is None
        if cloud_power:
            power = self._raw(1011)
        self.power_state_caption.setText("Ein/Aus / Cloud Power (1011):" if cloud_power else "Ein/Aus Status (2011):")
        self.power_state_label.setText("Ein" if power == 1 else "Aus" if power == 0 else "--")
        pset = self._raw(1011, power)
        if pset is not None:
            self.power_combo.setCurrentIndex(1 if pset == 1 else 0)

        set_mode = self._raw(1012)
        self.set_mode_label.setText(f"{set_mode} = {self.SET_MODE_MAP.get(set_mode, '--')}" if set_mode is not None else "--")
        if set_mode in self.SET_MODE_MAP:
            idx = self.mode_combo.findData(set_mode)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

        run_mode = self._raw(2012)
        self.run_mode_label.setText(f"{run_mode} = {self.RUN_MODE_MAP.get(run_mode, '--')}" if run_mode is not None else "--")

        transport = self.main_window.control_transport()
        local = transport in LOCAL_TRANSPORTS
        silent_raw = None
        if local:
            silent_raw = self.main_window.register_value_sources(1016).local_raw
        elif transport == "cloud":
            overlay = self.main_window.cloud_overlay_by_reg.get(1016, {})
            silent_raw = overlay.get("engineering_value") if not overlay.get("stale") else None
        silent_on = bool(silent_raw & SILENT_BIT) if silent_raw is not None else None
        fan_mute = self.main_window.register_value_sources(2108).local_raw if local else None
        self.fan_mute_status.setText({0: "Aus", 1: "Ein"}.get(fan_mute, "--"))
        self.silent_state_label.setText("Ein" if silent_on else "Aus" if silent_on is not None else "--")
        if silent_on is not None:
            self.silent_combo.setCurrentIndex(1 if silent_on else 0)

        vals = []
        for reg_no, label in self.TEMP_REGS:
            value = self._value(reg_no)
            text = self._fmt(reg_no)
            self.temp_labels[reg_no].setText(text)
            if reg_no in (2013, 2014) and value is not None:
                vals.append(text)
        self.target_label.setText(" / ".join(vals) if vals else "--")
        active_target = self._value(2014) if self._raw(1236, 0) == 1 else self._value(2013)
        if active_target is None:
            active_target = self._value(2014)
        if active_target is None:
            target_register, _label = self.TARGET_REG_BY_SET_MODE.get(set_mode, (1158, ""))
            active_target = self._value(target_register)
        if self.main_window.control_transport() == "cloud":
            # R01/R02/R03 remain separate from the compensated target 2014.
            target_register, _label = self._target_register()
            active_target = self._value(target_register)
        self.target_spin.setValue(active_target if active_target is not None else 0)
        ww_value = self._value(1157)
        self.ww_target_label.setText("--" if ww_value is None else f"{ww_value:.1f} °C")
        self.ww_target_spin.setValue(ww_value if ww_value is not None else 0)
        self._update_ww_target_visibility()
        self._update_control_actions()

    def _update_ww_target_visibility(self):
        mode = self._raw(1012)
        if mode is None:
            mode = int(self.mode_combo.currentData()) if self.mode_combo.currentData() is not None else None
        show_ww_extra = mode in (3, 4)
        for widget in (self.ww_target_label_caption, self.ww_target_label, self.ww_target_spin, self.ww_target_write_btn):
            widget.setVisible(show_ww_extra)

    def _toggle_auto_refresh(self, enabled: bool):
        if enabled:
            self.auto_refresh_timer.start(int(self.auto_refresh_interval.value()) * 1000)
            self.read_from_wp()
        else:
            self.auto_refresh_timer.stop()

    def _target_register(self):
        mode = self._raw(1012)
        return self.TARGET_REG_BY_SET_MODE.get(mode if mode is not None else int(self.mode_combo.currentData()), (1158, "Heizungssolltemperatur"))

    def _update_control_actions(self):
        owner = self.main_window
        self.transport_label.setText(f"Steuerung über: {TRANSPORT_NAMES[owner.control_transport()]}")
        register, _label = self._target_register()
        for button, registers in ((self.power_write_btn, (1011,)), (self.mode_write_btn, (1012,)),
                                  (self.target_write_btn, (register,)), (self.ww_target_write_btn, (1157,))):
            capability = owner.control_can_write(*registers)
            button.setEnabled(bool(capability))
            button.setToolTip(capability.reason)
        if owner.control_transport() == "cloud":
            silent = owner.control_can_read(1016)
            self.silent_write_btn.setEnabled(bool(silent) and not owner._control_cloud_busy(write=True))
            self.silent_write_btn.setToolTip(silent.reason or "Liest hanControl frisch und ändert ausschließlich das Silent-Bit.")
        else:
            silent = owner.control_can_write(1016)
            self.silent_write_btn.setEnabled(bool(silent))
            self.silent_write_btn.setToolTip(silent.reason)
        read = owner.control_can_read(*self.CLOUD_READ_REGISTERS)
        self.read_btn.setEnabled(bool(read))
        self.read_btn.setToolTip(read.reason)

    def _cloud_identity_matches(self):
        context = self.main_window.control_context()
        request = self.cloud_request
        return request is not None and context.transport == "cloud" and (request.username, request.device_code) == (context.username, context.device_code)

    def connection_changed(self):
        context = self.main_window.control_context()
        if (context.username, context.device_code) != (self._control_identity.username, self._control_identity.device_code):
            self.power_combo.setCurrentIndex(0)
            self.mode_combo.setCurrentIndex(0)
            self.silent_combo.setCurrentIndex(0)
        self._control_identity = context
        if self.cloud_request is not None and not self._cloud_identity_matches():
            self._cancel_cloud_read()
            self.status_label.setText("Steuerverbindung oder Geräteauswahl geändert; bitte erneut lesen.")
        self.refresh_from_live()

    def _confirm_write(self, title, text):
        return not self.main_window.control_requires_write_confirmation() or ask_yes_no(self, title, text, default_yes=False)

    def _write(self, register, raw, value, label, title, text):
        owner = self.main_window
        context = owner.control_context()
        capability = owner.control_can_write(register)
        if not capability:
            self.status_label.setText(capability.reason)
            self._update_control_actions()
            return
        if self._confirm_write(title, f"{text}\nTransport: {TRANSPORT_NAMES[context.transport]}"):
            error = owner.control_write_register(register, raw, value, label=f"WP-Steuerung {label}", expected_context=context)
            self.status_label.setText(error or "WP-Steuerung Schreiben gesendet.")
            self._update_control_actions()

    def write_power(self):
        value = int(self.power_combo.currentData())
        self._write(1011, value, value, "Ein/Aus", "Ein/Aus schreiben",
                    f"Wärmepumpe wirklich {'ein' if value else 'aus'}schalten?")

    def write_mode(self):
        value = int(self.mode_combo.currentData())
        self._write(1012, value, value, "Modus", "Modus schreiben",
                    f"Modus wirklich auf {self.SET_MODE_MAP.get(value)} setzen?")

    def write_target(self):
        register, label = self._target_register()
        value = float(self.target_spin.value())
        self._write(register, encode_temp1(value), value, label, "Solltemperatur schreiben",
                    f"{label} wirklich auf {value:.1f} °C schreiben?")

    def write_ww_target(self):
        value = float(self.ww_target_spin.value())
        self._write(1157, encode_temp1(value), value, "Warmwasser-Solltemperatur", "WW-Solltemperatur schreiben",
                    f"Warmwasser-Solltemperatur wirklich auf {value:.1f} °C schreiben?")

    def write_silent(self):
        owner = self.main_window
        context = owner.control_context()
        enabled = bool(self.silent_combo.currentData())
        if context.transport == "cloud":
            error = owner.send_cloud_write(HAN_CONTROL_CODE, "Ein" if enabled else "Aus",
                                           label="WP-Steuerung Silent Bit 1", control_context=context,
                                           silent_enabled=enabled)
            self.status_label.setText(error or "Lese hanControl vor dem Silent-Schalten ...")
            self._update_control_actions()
            return
        current = owner.register_value_sources(1016).local_raw
        if current is None:
            self.status_label.setText("Bitte zuerst Register 1016 lesen.")
            return
        try:
            value = silent_word(current, enabled)
        except ValueError as exc:
            self.status_label.setText(str(exc))
            return
        if value == current:
            self.status_label.setText("Silent-Anforderung ist bereits wie gewählt.")
            return
        self._write(1016, value, value, "Silent Bit 1", "Silent schreiben",
                    f"Silent wirklich {'ein' if enabled else 'aus'}schalten?")

    def read_from_wp(self):
        if not self.isVisible():
            return
        owner = self.main_window
        context = owner.control_context()
        capability = owner.control_can_read(*self.CLOUD_READ_REGISTERS)
        if not capability:
            self.status_label.setText(capability.reason)
            self._update_control_actions()
            return
        if context.transport == "cloud":
            if self.cloud_request is not None:
                return
            owner._wp_cloud_generation = getattr(owner, "_wp_cloud_generation", 0) + 1
            codes = tuple(cloud_code_for_register(register) for register in self.CLOUD_READ_REGISTERS)
            self.cloud_request = CloudSnapshotRequest(owner._wp_cloud_generation, codes, time.monotonic() + 60,
                context.username, context.device_code, purpose="wp_control")
            self.cloud_read_timer.start(60000)
            self.status_label.setText("Lese WP-Steuerung über Cloud ...")
            error = owner.control_request_snapshot(self.cloud_request)
            if error:
                self.cloud_read_finished(self.cloud_request.cycle_id, [], error)
            return
        error = owner.control_read_blocks(self.READ_BLOCKS, "WP-Steuerung", expected_context=context)
        self.status_label.setText(error or "Lese WP-Steuerung ...")
        self.refresh_from_live()

    def _cancel_cloud_read(self):
        self.cloud_read_timer.stop()
        if self.cloud_request is not None:
            self.cloud_request.cancelled.set()
        self.cloud_request = None

    def _cloud_read_timeout(self):
        self._cancel_cloud_read()
        self.status_label.setText("WP-Steuerung Cloud-Timeout / keine frische Antwort.")

    def cloud_read_finished(self, cycle_id, rows, error):
        request = self.cloud_request
        if request is None or request.cycle_id != cycle_id:
            return
        if not self.isVisible():
            self._cancel_cloud_read()
            return
        if not self._cloud_identity_matches():
            self.connection_changed()
            return
        if request.expired():
            self._cloud_read_timeout()
            return
        fresh = [row for row in rows if row.get("code") in request.codes and row.get("supported")
                 and not any(row.get(flag) for flag in ("cached", "stale", "currentEmpty")) and row.get("value") is not None]
        self._cancel_cloud_read()
        if not error:
            self.main_window.apply_cloud_rows_to_main(fresh)
        self.refresh_from_live()
        self.status_label.setText(f"WP-Steuerung Cloud: {len(fresh)}/{len(request.codes)} Werte" + (f" · {error}" if error else ""))

    def closeEvent(self, event):
        self.initial_read_timer.stop()
        self.auto_refresh_timer.stop()
        self._cancel_cloud_read()
        super().closeEvent(event)


class CurveCanvas(QWidget):
    """Kleine Canvas-Grafik fuer die AT-Kompensationskurve ohne externe Abhaengigkeiten."""

    pointDragged = Signal(int, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.points: list[tuple[float, float, bool]] = []
        self.runtime_point: Optional[tuple[float, float]] = None
        self.value_limits = FALLBACK_TARGET_LIMITS
        self.editable = False
        self._dragged_point: Optional[int] = None
        self.setMinimumHeight(260)

    def set_editable(self, editable: bool):
        self.editable = bool(editable)
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.editable else Qt.CursorShape.ArrowCursor)
        self.setToolTip("Kurvenpunkte mit der Maus nach oben oder unten ziehen." if self.editable else "")

    def set_value_limits(self, minimum: float, maximum: float):
        self.value_limits = (float(minimum), float(maximum))
        self.update()

    def _plot_data(self):
        rect = self.rect().adjusted(45, 15, -20, -35)
        if not self.points or rect.width() <= 10 or rect.height() <= 10:
            return None
        xs = [point[0] for point in self.points]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = self.value_limits
        if max_x == min_x or max_y <= min_y:
            return None
        return rect, min_x, max_x, min_y, max_y

    def _screen_points(self):
        data = self._plot_data()
        if data is None:
            return []
        rect, min_x, max_x, min_y, max_y = data
        return [
            (
                rect.left() + (x - min_x) / (max_x - min_x) * rect.width(),
                rect.bottom() - (y - min_y) / (max_y - min_y) * rect.height(),
            )
            for x, y, _clipped in self.points
        ]

    def mousePressEvent(self, event):
        if self.editable and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            candidates = [
                ((pos.x() - x) ** 2 + (pos.y() - y) ** 2, index)
                for index, (x, y) in enumerate(self._screen_points())
            ]
            if candidates:
                distance, index = min(candidates)
                if distance <= 14 ** 2:
                    self._dragged_point = index
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        data = self._plot_data()
        if self._dragged_point is not None and data is not None:
            rect, _min_x, _max_x, min_y, max_y = data
            ratio = (rect.bottom() - event.position().y()) / rect.height()
            value = min_y + max(0.0, min(1.0, ratio)) * (max_y - min_y)
            self.pointDragged.emit(self._dragged_point, value)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._dragged_point is not None:
            self._dragged_point = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def set_points(self, points: list[tuple[float, float, bool]]):
        self.points = points
        self.update()

    def set_runtime_point(self, point: Optional[tuple[float, float]]):
        self.runtime_point = point
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(45, 15, -20, -35)
        if rect.width() <= 10 or rect.height() <= 10:
            return

        bg = self.palette().color(self.backgroundRole())
        fg = self.palette().color(self.foregroundRole())
        grid = QColor(160, 160, 160, 95)
        line = QColor(0, 160, 180)
        clip = QColor(220, 140, 0)

        painter.fillRect(self.rect(), bg)
        painter.setPen(QPen(grid, 1))
        for i in range(5):
            y = rect.top() + int(rect.height() * i / 4)
            painter.drawLine(rect.left(), y, rect.right(), y)
        for i in range(6):
            x = rect.left() + int(rect.width() * i / 5)
            painter.drawLine(x, rect.top(), x, rect.bottom())

        painter.setPen(QPen(fg, 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        painter.drawLine(rect.left(), rect.top(), rect.left(), rect.bottom())
        painter.drawText(rect.left(), self.rect().top() + 12, "Zieltemp. °C")
        painter.drawText(rect.right() - 80, self.rect().bottom() - 5, "AT °C")

        if not self.points:
            painter.drawText(rect.center(), "Keine Kurvendaten")
            return

        data = self._plot_data()
        if data is None:
            return
        rect, min_x, max_x, min_y, max_y = data

        def sx(x):
            return rect.left() + (float(x) - min_x) / (max_x - min_x) * rect.width()
        def sy(y):
            return rect.bottom() - (float(y) - min_y) / (max_y - min_y) * rect.height()

        qpoints = [(sx(x), sy(y), clipped) for x, y, clipped in self.points]
        painter.setPen(QPen(line, 3))
        for (x1, y1, _), (x2, y2, _) in zip(qpoints, qpoints[1:]):
            painter.drawLine(int(x1), int(y1), int(x2), int(y2))

        for (x, y, clipped), (at, target, _) in zip(qpoints, self.points):
            painter.setPen(QPen(clip if clipped else line, 2))
            painter.setBrush(clip if clipped else line)
            painter.drawEllipse(int(x) - 5, int(y) - 5, 10, 10)
            painter.setPen(QPen(fg, 1))
            painter.drawText(int(x) - 14, int(y) - 10, f"{target:.0f}")
            painter.drawText(int(x) - 18, rect.bottom() + 20, f"{at:.0f}")

        if self.runtime_point is not None:
            at, target = self.runtime_point
            if min_x <= at <= max_x and min_y <= target <= max_y:
                x, y = sx(at), sy(target)
                painter.setPen(QPen(QColor(210, 40, 80), 2))
                painter.setBrush(QColor(210, 40, 80))
                painter.drawEllipse(int(x) - 6, int(y) - 6, 12, 12)
                painter.drawText(int(x) + 8, int(y) - 8, "aktuell")



class ATCompensationDialog(QDialog):
    """Editor for the GL9 H36 outdoor-temperature compensation modes."""
    LINEAR_PREVIEW_AT_POINTS = [-20, -10, -5, 0, 5, 10, 20]
    LIVE_REGISTERS = AT_LIVE_REGISTERS

    def __init__(self, main_window: "MainWindow"):
        super().__init__(main_window)
        self.main_window = main_window
        self._control_identity = main_window.control_context()
        self.setWindowTitle("AT-Kompensation")
        self._dirty_registers = set()
        self._edit_versions = {}
        self._pending_write_versions = {}
        self._pending_write_raw = {}
        self._programmatic = False
        self.setMinimumWidth(680)
        self.setWindowIcon(main_window.windowIcon())
        self.cloud_request = None
        self._zone2_cloud_values = {}
        self._zone2_values = {}
        self._zone2_loaded = set()
        self.finished.connect(lambda *_args: self._cancel_cloud_read())
        self.cloud_read_timer = QTimer(self)
        self.cloud_read_timer.setSingleShot(True)
        self.cloud_read_timer.timeout.connect(self._cloud_read_timeout)
        self.auto_refresh_timer = QTimer(self)
        self.auto_refresh_timer.timeout.connect(self.read_from_wp)
        self._build_ui()
        self.refresh_from_live()
        self.initial_read_timer = QTimer(self)
        self.initial_read_timer.setSingleShot(True)
        self.initial_read_timer.timeout.connect(self._initial_read)
        self.initial_read_timer.start(250)

    def _initial_read(self):
        if not self.isVisible():
            return
        if self.main_window.control_transport() == "cloud" and self.main_window._control_cloud_busy():
            self.initial_read_timer.start(250)
            return
        self.read_from_wp()

    def _value(self, reg_no: int, dtype: str):
        sources = self.main_window.register_value_sources(reg_no)
        if self.main_window.control_transport() in LOCAL_TRANSPORTS and sources.local_raw is not None:
            return numeric_value_by_type(sources.local_raw, dtype)
        # Cloud numbers already use engineering units; never encode/redecode
        # them as local words or parse a rendered value with units.
        return sources.cloud_engineering if self.main_window.is_cloud_connected() else None

    def _temp(self, reg_no: int) -> Optional[float]:
        return self._value(reg_no, "TEMP1")

    @staticmethod
    def _temp_raw(value: float) -> int:
        return encode_temp1(value)

    def _build_ui(self):
        outer = QVBoxLayout(self)
        self.transport_label = QLabel()
        outer.addWidget(self.transport_label)
        self.status_label = QLabel("Bereit.")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("color: #555; padding: 2px;")
        outer.addWidget(self.status_label)
        self.at_tabs = QTabWidget()
        outer.addWidget(self.at_tabs)
        self._build_curve_page(1, self)
        self.zone2 = SimpleNamespace()
        self._build_curve_page(2, self.zone2)
        self.zone2.mode_combo.currentIndexChanged.connect(self._zone2_mode_changed)
        self.zone2.slope_spin.valueChanged.connect(lambda value: self._zone2_edited(AT_ZONE2_SLOPE, value))
        self.zone2.offset_spin.valueChanged.connect(lambda value: self._zone2_edited(AT_ZONE2_OFFSET, value))
        buttons = QHBoxLayout()
        self.read_btn = QPushButton("Werte lesen")
        self.apply_live_btn = QPushButton("Live-Werte übernehmen")
        self.write_mode_btn = QPushButton("Modus schreiben")
        self.write_curve_btn = QPushButton("Lineare Kurve schreiben")
        self.auto_refresh_cb = QCheckBox("Autorefresh")
        self.auto_refresh_interval = QSpinBox(); self.auto_refresh_interval.setRange(2, 3600); self.auto_refresh_interval.setValue(10); self.auto_refresh_interval.setSuffix(" s")
        self.close_btn = QPushButton("Schließen")
        for widget in (self.read_btn, self.apply_live_btn, self.write_mode_btn, self.write_curve_btn):
            buttons.addWidget(widget)
        outer.addLayout(buttons)
        refresh_row = QHBoxLayout()
        refresh_row.addWidget(self.auto_refresh_cb); refresh_row.addWidget(self.auto_refresh_interval)
        refresh_row.addStretch(1); refresh_row.addWidget(self.close_btn)
        outer.addLayout(refresh_row)

        self.at_tabs.currentChanged.connect(self._curve_tab_changed)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.slope_spin.valueChanged.connect(lambda _: self._mark_dirty(1234))
        self.offset_spin.valueChanged.connect(lambda value: self._mark_dirty(1235, value))
        self.read_btn.clicked.connect(self.read_from_wp)
        self.apply_live_btn.clicked.connect(lambda: self.refresh_from_live(force=True))
        self.write_mode_btn.clicked.connect(self._write_active_mode)
        self.write_curve_btn.clicked.connect(self._write_active_curve)
        self.auto_refresh_cb.toggled.connect(self._toggle_auto_refresh)
        self.auto_refresh_interval.valueChanged.connect(lambda _=None: self._toggle_auto_refresh(self.auto_refresh_cb.isChecked()))
        self.close_btn.clicked.connect(self.close)
        self._mode_changed()

    def _seven_spins(self):
        return self.seven_spins

    def _seven_targets(self) -> dict[int, float]:
        return {register: float(spin.value()) for (_at, register), spin in zip(AT_SEVEN_POINT_REGISTERS, self._seven_spins())}

    def _limits(self) -> tuple[float, float]:
        minimum = self._temp(1164)
        maximum = self._temp(1165)
        return target_limits(minimum, maximum)

    def _update_target_editor_limits(self) -> None:
        minimum, maximum = self._limits()
        for (_at, register), spin in zip(AT_SEVEN_POINT_REGISTERS, self._seven_spins()):
            # Keep an edited draft visible when live limits narrow. Preflight
            # rejects it until the user brings it within the new R10/R11 range.
            value = spin.value()
            low, high = (min(minimum, value), max(maximum, value)) if register in self._dirty_registers else (minimum, maximum)
            spin.setRange(low, high)

    def _mark_dirty(self, register, value=None):
        if not self._programmatic:
            if register == 1235 and value is not None:
                # Linear offset and the 0 °C point are the same parameter.
                for spin in (self.offset_spin, self._seven_spins()[3]):
                    previous = spin.blockSignals(True)
                    spin.setRange(min(spin.minimum(), value), max(spin.maximum(), value))
                    spin.setValue(value)
                    spin.blockSignals(previous)
            self._dirty_registers.add(register)
            self._edit_versions[register] = self._edit_versions.get(register, 0) + 1
        self.update_curve_table()

    def _mode_changed(self, _index=None):
        if _index is not None and not self._programmatic:
            self._dirty_registers.add(1236)
            self._edit_versions[1236] = self._edit_versions.get(1236, 0) + 1
        mode = int(self.mode_combo.currentData())
        self.linear_box.setVisible(mode == 1)
        self.seven_box.setVisible(mode == 2)
        self._update_write_actions()
        self.curve_canvas.set_editable(mode == 2)
        self.update_curve_table()

    def _build_curve_page(self, zone, page):
        zone2 = zone == 2
        points = AT_ZONE2_SEVEN_POINT_REGISTERS if zone2 else AT_SEVEN_POINT_REGISTERS
        mode_register, slope_register, offset_register = (
            (AT_ZONE2_MODE, AT_ZONE2_SLOPE, AT_ZONE2_OFFSET) if zone2 else (1236, 1234, 1235)
        )
        widget = QWidget()
        self.at_tabs.addTab(widget, f"Zone {zone}")
        layout = QVBoxLayout(widget)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel(f"Modus ({'Z17' if zone2 else 'H36'} / Register {mode_register}):"))
        page.mode_combo = QComboBox()
        page.mode_combo.addItem("Aus", 0)
        page.mode_combo.addItem("Linear", 1)
        page.mode_combo.addItem("7-Punkt", 2)
        mode_row.addWidget(page.mode_combo)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        status_box = QGroupBox("Aktueller Status")
        layout.addWidget(status_box)
        status = QGridLayout(status_box)
        page.current_at_label = QLabel("--")
        page.current_target_label = QLabel("--")
        page.limit_label = QLabel("--")
        status.addWidget(QLabel("Außen:"), 0, 0)
        status.addWidget(page.current_at_label, 0, 1)
        status.addWidget(QLabel("Aktuelles Ziel:"), 0, 2)
        status.addWidget(page.current_target_label, 0, 3)
        status.addWidget(page.limit_label, 1, 0, 1, 4)

        page.linear_box = QGroupBox("Lineare Kennlinie")
        layout.addWidget(page.linear_box)
        linear = QGridLayout(page.linear_box)
        page.slope_spin = QDoubleSpinBox(); page.slope_spin.setRange(-20.0, 20.0); page.slope_spin.setDecimals(1); page.slope_spin.setSingleStep(0.1)
        page.offset_spin = QDoubleSpinBox(); page.offset_spin.setRange(-100.0, 100.0); page.offset_spin.setDecimals(1); page.offset_spin.setSingleStep(0.5)
        linear.addWidget(QLabel(f"Steigung ({slope_register}):"), 0, 0); linear.addWidget(page.slope_spin, 0, 1)
        linear.addWidget(QLabel(f"Offset / Mittelpunkt ({offset_register}):"), 0, 2); linear.addWidget(page.offset_spin, 0, 3)

        page.seven_box = QGroupBox("7-Punkt-Kennlinie")
        layout.addWidget(page.seven_box)
        seven_layout = QGridLayout(page.seven_box)
        page.seven_spins = []
        for index, (outdoor, register) in enumerate(points):
            row, col = divmod(index, 4)
            field = QVBoxLayout()
            field.addWidget(QLabel(f"{outdoor:+g} °C" if outdoor else "0 °C"))
            spin = QDoubleSpinBox()
            spin.setRange(*FALLBACK_TARGET_LIMITS)
            spin.setDecimals(1); spin.setSingleStep(0.5); spin.setSuffix(" °C")
            spin.setToolTip(f"MAIN {register}")
            if zone2:
                spin.valueChanged.connect(lambda value, r=register: self._zone2_edited(r, value))
            else:
                spin.valueChanged.connect(lambda value, r=register: self._mark_dirty(r, value))
            page.seven_spins.append(spin)
            field.addWidget(spin)
            seven_layout.addLayout(field, row, col)
        drag_hint = QLabel("Tipp: Die sieben Punkte können auch direkt in der Kurve mit der Maus verschoben werden.")
        drag_hint.setWordWrap(True)
        seven_layout.addWidget(drag_hint, 2, 0, 1, 4)

        page.curve_canvas = CurveCanvas(self)
        page.curve_canvas.setMinimumHeight(220)
        page.curve_canvas.pointDragged.connect(
            self._zone2_point_dragged if zone2 else self._curve_point_dragged)
        layout.addWidget(page.curve_canvas)
        preview = QGridLayout()
        page.preview_labels = []
        for index, (outdoor, _register) in enumerate(points):
            field = QVBoxLayout()
            field.addWidget(QLabel(f"{outdoor:+g} °C" if outdoor else "0 °C"))
            value = QLabel("—")
            value.setStyleSheet("font-weight: 600; padding: 3px;")
            page.preview_labels.append(value)
            field.addWidget(value)
            preview.addLayout(field, 0, index)
        layout.addLayout(preview)
    def _curve_tab_changed(self, _index):
        self._cancel_cloud_read()
        self.refresh_from_live()
        if self.isVisible():
            self.read_from_wp()

    def _zone2_limits(self):
        return target_limits(self._zone2_values.get(AT_ZONE2_MIN), self._zone2_values.get(AT_ZONE2_MAX))

    def _zone2_edited(self, register, value):
        if self._programmatic:
            return
        if register == AT_ZONE2_OFFSET:
            for spin in (self.zone2.offset_spin, self.zone2.seven_spins[3]):
                with QSignalBlocker(spin):
                    spin.setValue(value)
        self._zone2_values[register] = value
        self._dirty_registers.add(register)
        self._edit_versions[register] = self._edit_versions.get(register, 0) + 1
        self._update_zone2_chart()
        self._update_write_actions()

    def _zone2_mode_changed(self, _index):
        self._zone2_edited(AT_ZONE2_MODE, self.zone2.mode_combo.currentData())

    def _zone2_point_dragged(self, index, value):
        if self.zone2.mode_combo.currentData() == 2 and 0 <= index < len(self.zone2.seven_spins):
            self.zone2.seven_spins[index].setValue(value)

    def _refresh_zone2(self, force=False):
        page = self.zone2
        owner = self.main_window
        transport = owner.control_transport()
        if force:
            self._dirty_registers.difference_update(AT_ZONE2_LIVE_REGISTERS)
        if transport == "cloud":
            codes = dict(zip((r for _at, r in AT_ZONE2_SEVEN_POINT_REGISTERS), AT_ZONE2_CLOUD_POINTS))
            codes.update({AT_ZONE2_MODE: "Z17", AT_ZONE2_SLOPE: "Zone 2 Cure Slope",
                          AT_ZONE2_MIN: "R10", AT_ZONE2_MAX: "Z15", AT_ZONE2_OUTDOOR: "T04",
                          AT_ZONE2_TARGET: "Zone 2 Water Target"})
            live = {r: self._zone2_cloud_values.get(code) for r, code in codes.items()}
        elif transport in AT_ZONE2_WRITE_BACKENDS:
            live = {}
            for register in AT_ZONE2_LIVE_REGISTERS:
                raw = owner.register_value_sources(register).local_raw
                live[register] = (None if raw is None else
                                  numeric_value_by_type(raw, owner.regmap.get(register).dtype))
        else:
            live = {}
        for register in AT_ZONE2_LIVE_REGISTERS - self._dirty_registers:
            if live.get(register) is None:
                self._zone2_values.pop(register, None)
            else:
                self._zone2_values[register] = live[register]

        self._programmatic = True
        mode = self._zone2_values.get(AT_ZONE2_MODE)
        page.mode_combo.setCurrentIndex(page.mode_combo.findData(mode) if mode in AT_MODE_VALUES else 0)
        minimum, maximum = self._zone2_limits()
        for (_at, register), spin in zip(AT_ZONE2_SEVEN_POINT_REGISTERS, page.seven_spins):
            value = self._zone2_values.get(register)
            # Keep live or edited values visible if the controller's limits change.
            low = minimum if value is None else min(minimum, value)
            high = maximum if value is None else max(maximum, value)
            spin.setRange(low, high)
            spin.setSpecialValueText("—" if value is None else "")
            spin.setValue(low if value is None else value)
        for register, spin in ((AT_ZONE2_SLOPE, page.slope_spin), (AT_ZONE2_OFFSET, page.offset_spin)):
            value = self._zone2_values.get(register)
            spin.setSpecialValueText("—" if value is None else "")
            spin.setValue(spin.minimum() if value is None else value)
        self._programmatic = False
        at, target = self._zone2_values.get(AT_ZONE2_OUTDOOR), self._zone2_values.get(AT_ZONE2_TARGET)
        page.current_at_label.setText("—" if at is None else f"{at:.1f} °C")
        page.current_target_label.setText("—" if target is None else f"{target:.1f} °C")
        have_limits = AT_ZONE2_MIN in self._zone2_values and AT_ZONE2_MAX in self._zone2_values
        page.limit_label.setText(f"R10/Z15: {minimum:g} … {maximum:g} °C" if have_limits else "R10/Z15: —")
        page.curve_canvas.set_runtime_point(None if at is None or target is None else (at, target))
        self._update_zone2_chart()

    def _update_zone2_chart(self):
        page = self.zone2
        mode = page.mode_combo.currentData()
        page.linear_box.setVisible(mode == 1)
        page.seven_box.setVisible(mode == 2)
        minimum, maximum = self._zone2_limits()
        page.curve_canvas.set_value_limits(minimum, maximum)
        values = self._zone2_values
        points = []
        for (at, register), preview in zip(AT_ZONE2_SEVEN_POINT_REGISTERS, page.preview_labels):
            if mode == 2:
                value = values.get(register)
            elif mode == 1 and AT_ZONE2_SLOPE in values and AT_ZONE2_OFFSET in values:
                value = values[AT_ZONE2_OFFSET] - values[AT_ZONE2_SLOPE] * at
            else:
                value = None
            preview.setText("—")
            if value is not None:
                clipped = max(minimum, min(maximum, value))
                points.append((at, clipped, clipped != value))
                preview.setText(f"{clipped:.1f} °C" + (" *" if clipped != value else ""))
        page.curve_canvas.set_points(points)
        page.curve_canvas.set_editable(mode == 2 and len(points) == len(AT_ZONE2_SEVEN_POINT_REGISTERS))

    def _zone2_curve_registers(self):
        if self.zone2.mode_combo.currentData() == 2:
            return tuple(r for _at, r in AT_ZONE2_SEVEN_POINT_REGISTERS)
        return (AT_ZONE2_SLOPE, AT_ZONE2_OFFSET)

    def _write_active_mode(self):
        if self.at_tabs.currentIndex() == 0:
            self.write_mode()
            return
        if not self.write_mode_btn.isEnabled():
            return
        value = self.zone2.mode_combo.currentData()
        self._write(((AT_ZONE2_MODE, value, value),), "AT-Kompensation Zone 2",
                    f"Z17 auf „{self.zone2.mode_combo.currentText()}“ setzen?", "AT-Kompensation Zone 2 Z17")

    def _write_active_curve(self):
        if self.at_tabs.currentIndex() == 0:
            if self.mode_combo.currentData() == 2:
                self.write_seven_points()
            else:
                self.write_linear_params()
            return
        registers = self._zone2_curve_registers()
        if not self.write_curve_btn.isEnabled() or any(r not in self._zone2_values for r in registers):
            return
        points = {register: at for at, register in AT_ZONE2_SEVEN_POINT_REGISTERS}
        minimum, maximum = self._zone2_limits()
        lines = []
        for register in registers:
            value = self._zone2_values[register]
            if register != AT_ZONE2_SLOPE and not minimum <= value <= maximum:
                self.set_write_status(f"Register {register}: {minimum:g} … {maximum:g} °C zulässig.")
                return
            label = "Steigung" if register == AT_ZONE2_SLOPE else f"{points[register]:+g} °C"
            lines.append(f"{label} (Register {register}): {value:.1f}")
        if self.zone2.mode_combo.currentData() == 2:
            plan = seven_point_write_plan(self._zone2_values, AT_ZONE2_SEVEN_POINT_REGISTERS)
        else:
            plan = tuple((r, encode_temp1(self._zone2_values[r])) for r in registers)
        writes = tuple((r, raw, self._zone2_values[r]) for r, raw in plan)
        self._write(writes, "AT-Kurve Zone 2 schreiben", "\n".join(lines),
                    "AT-Kompensation Zone 2")

    def _update_write_actions(self):
        owner = self.main_window
        transport = owner.control_transport()
        self.transport_label.setText(f"Steuerung über: {TRANSPORT_NAMES[transport]}")
        if self.at_tabs.currentIndex() == 1:
            mode = self.zone2.mode_combo.currentData()
            registers = self._zone2_curve_registers()
            can_read = owner.control_can_read()
            local = transport in AT_ZONE2_WRITE_BACKENDS
            self.read_btn.setEnabled(bool(can_read))
            self.read_btn.setToolTip(can_read.reason)
            self.write_mode_btn.setEnabled(local and AT_ZONE2_MODE in self._zone2_loaded
                                           and bool(owner.control_can_write(AT_ZONE2_MODE)))
            self.write_curve_btn.setText("7-Punkt-Kurve schreiben" if mode == 2 else "Lineare Kurve schreiben")
            self.write_curve_btn.setEnabled(local and mode in (1, 2)
                                            and set(registers) <= self._zone2_loaded
                                            and bool(owner.control_can_write(*registers)))
            tooltip = "" if local else "Zone 2 kann über direkten Standard- oder LTE-Modbus geschrieben werden."
            self.write_mode_btn.setToolTip(tooltip)
            self.write_curve_btn.setToolTip(tooltip)
            return
        mode = int(self.mode_combo.currentData())
        registers = tuple(r for _at, r in AT_SEVEN_POINT_REGISTERS) if mode == 2 else (1234, 1235)
        self.write_curve_btn.setText("7-Punkt-Kurve schreiben" if mode == 2 else "Lineare Kurve schreiben")
        for button, applicable, regs in (
            (self.write_mode_btn, True, (1236,)),
            (self.write_curve_btn, mode in (1, 2), registers),
        ):
            capability = owner.control_can_write(*regs)
            button.setEnabled(bool(capability) and applicable)
            button.setToolTip(capability.reason)
        capability = owner.control_can_read(*(cloud_modbus_register(code) for code in AT_CLOUD_READ_CODES))
        self.read_btn.setEnabled(bool(capability))
        self.read_btn.setToolTip(capability.reason)

    def _cloud_identity_matches(self):
        request = self.cloud_request
        return request is not None and self.main_window.control_transport() == "cloud" and (
            request.username == str(self.main_window.settings.get("warmlink_cloud", {}).get("username") or "").strip()
            and request.device_code == self.main_window.cloud_session_device_code)

    def connection_changed(self):
        context = self.main_window.control_context()
        if context != self._control_identity:
            self._zone2_cloud_values.clear()
            self._zone2_values.clear()
            self._zone2_loaded.clear()
            self._dirty_registers.difference_update(AT_ZONE2_LIVE_REGISTERS)
            for register in AT_ZONE2_LIVE_REGISTERS:
                self._pending_write_versions.pop(register, None)
                self._pending_write_raw.pop(register, None)
        if (context.username, context.device_code) != (self._control_identity.username, self._control_identity.device_code):
            self._dirty_registers.clear()
            self._pending_write_versions.clear()
            self._pending_write_raw.clear()
            self._programmatic = True
            self.mode_combo.setCurrentIndex(0)
            self.slope_spin.setValue(0)
            self.offset_spin.setValue(0)
            for spin in self._seven_spins():
                spin.setValue(spin.minimum())
        self._programmatic = False
        self._control_identity = context
        self.refresh_from_live()
        if self.cloud_request is not None and not self._cloud_identity_matches():
            self._cancel_cloud_read()
            self.status_label.setText("Cloud-Verbindung oder Geräteauswahl geändert; bitte erneut lesen.")

    def update_from_cloud_register(self, reg_no):
        if int(reg_no) in self.LIVE_REGISTERS:
            self.refresh_from_live()

    def _curve_point_dragged(self, index: int, value: float) -> None:
        spins = self._seven_spins()
        if int(self.mode_combo.currentData()) == 2 and 0 <= index < len(spins):
            spins[index].setValue(value)

    def set_write_status(self, text: str) -> None:
        self.status_label.setText(str(text))

    def show_read_success(self) -> None:
        self.refresh_from_live(); self.status_label.setText("AT-Kompensation gelesen.")

    def show_read_timeout(self) -> None:
        self.status_label.setText("AT-Kompensation Timeout / keine Antwort.")

    def write_readback_confirmed(self, register):
        version = self._pending_write_versions.pop(register, None)
        self._pending_write_raw.pop(register, None)
        if version is not None and version == self._edit_versions.get(register, 0):
            self._dirty_registers.discard(register)
            self.refresh_from_live()

    def update_from_live_register(self, reg):
        register = int(getattr(reg, "reg", -1))
        if register in self.LIVE_REGISTERS or register in AT_ZONE2_LIVE_REGISTERS:
            if register in AT_ZONE2_LIVE_REGISTERS:
                self._zone2_loaded.add(register)
            if self._pending_write_raw.get(register) == int(reg.raw_value):
                self.write_readback_confirmed(register)
            self.refresh_from_live()

    def refresh_from_live(self, force=False):
        if self.at_tabs.currentIndex() == 1:
            self._refresh_zone2(force=force)
            self._update_write_actions()
            return
        if force:
            self._dirty_registers.difference_update(self.LIVE_REGISTERS)
        self._programmatic = True
        mode = self._value(1236, "DIGI1")
        if mode in AT_MODE_VALUES and 1236 not in self._dirty_registers:
            index = self.mode_combo.findData(mode)
            self.mode_combo.setCurrentIndex(index)
        slope = self._value(1234, "DIGI5")
        if slope is not None and 1234 not in self._dirty_registers:
            self.slope_spin.setValue(slope)
        offset = self._temp(1235)
        if offset is not None and 1235 not in self._dirty_registers:
            self.offset_spin.setValue(offset)
        self._update_target_editor_limits()
        for (_at, register), spin in zip(AT_SEVEN_POINT_REGISTERS, self._seven_spins()):
            value = self._temp(register)
            if value is not None and register not in self._dirty_registers:
                spin.setValue(value)
        current_at, target = self._temp(2048), self._temp(2014)
        self.current_at_label.setText("--" if current_at is None else f"{current_at:.1f} °C")
        self.current_target_label.setText("--" if target is None else f"{target:.1f} °C")
        minimum, maximum = self._temp(1164), self._temp(1165)
        self.limit_label.setText("R10/R11: --" if minimum is None or maximum is None else f"R10/R11: {minimum:.1f} … {maximum:.1f} °C")
        self.curve_canvas.set_runtime_point(None if current_at is None or target is None else (current_at, target))
        self._programmatic = False
        self._update_write_actions()
        self.update_curve_table()

    def update_curve_table(self):
        mode = int(self.mode_combo.currentData())
        minimum, maximum = self._limits()
        self.curve_canvas.set_value_limits(minimum, maximum)
        ats = [at for at, _register in AT_SEVEN_POINT_REGISTERS]
        targets = self._seven_targets()
        curve_points = []
        for label in self.preview_labels:
            label.setText("—")
        for row, at in enumerate(ats if mode else []):
            if mode == 2:
                raw_target = targets[AT_SEVEN_POINT_REGISTERS[row][1]]
                target = calculate_seven_point_target(at, targets, minimum, maximum)
            else:
                raw_target = float(self.offset_spin.value()) - float(self.slope_spin.value()) * at
                target = max(minimum, min(maximum, raw_target))
            clipped = target != raw_target
            curve_points.append((at, target, clipped))
            self.preview_labels[row].setText(f"{target:.1f} °C" + (" *" if clipped else ""))
            self.preview_labels[row].setToolTip("Durch R10/R11 begrenzt" if clipped else "Berechnete Zieltemperatur")
        self.curve_canvas.set_points(curve_points)

    def _toggle_auto_refresh(self, enabled: bool):
        if enabled:
            self.auto_refresh_timer.start(int(self.auto_refresh_interval.value()) * 1000); self.read_from_wp()
        else:
            self.auto_refresh_timer.stop()

    def _confirm_write(self, title, text):
        return not self.main_window.control_requires_write_confirmation() or ask_yes_no(self, title, text, default_yes=False)

    def _write(self, writes, title, text, label):
        owner = self.main_window
        context = owner.control_context()
        if context.transport == "cloud" and label != "AT-Kompensation H36-Modus":
            writes = tuple((register, raw, value) for register, raw, value in writes
                           if register in self._dirty_registers and
                           (self._value(register, owner.regmap.get(register).dtype) is None or
                            abs(float(self._value(register, owner.regmap.get(register).dtype)) - float(value)) > 1e-8))
            if not writes:
                self.status_label.setText("Keine geänderten AT-Parameter.")
                return
        capability = owner.control_can_write(*(register for register, _raw, _value in writes))
        if not capability:
            self._update_write_actions()
            self.status_label.setText(capability.reason)
            return
        if self._confirm_write(title, f"{text}\nTransport: {TRANSPORT_NAMES[context.transport]}"):
            self._pending_write_versions = {r: self._edit_versions.get(r, 0) for r, _, _ in writes}
            self._pending_write_raw = {r: raw for r, raw, _ in writes}
            error = owner.control_write_registers(writes, label, expected_context=context)
            self.status_label.setText(error or "AT-Kompensation Schreiben gesendet.")
            self._update_write_actions()

    def write_mode(self):
        value = int(self.mode_combo.currentData())
        self._write(((1236, value, value),), "AT-Kompensation schreiben",
                    f"H36-Modus wirklich auf {self.mode_combo.currentText()} setzen?", "AT-Kompensation H36-Modus")

    def write_linear_params(self):
        plan = linear_write_plan(self.slope_spin.value(), self.offset_spin.value())
        values = (self.slope_spin.value(), self.offset_spin.value())
        writes = tuple((register, raw, value) for (register, raw), value in zip(plan, values))
        text = f"Steigung 1234 = {values[0]:.1f}\nOffset 1235 = {values[1]:.1f} °C\n\nWirklich schreiben?"
        self._write(writes, "Lineare AT-Kurve schreiben", text, "AT-Kompensation linear")

    def write_seven_points(self):
        values = self._seven_targets()
        minimum, maximum = self._limits()
        invalid = [str(r) for r, value in values.items() if not minimum <= value <= maximum]
        if invalid:
            self.status_label.setText(f"Kurvenwerte außerhalb R10/R11 ({minimum:g} … {maximum:g} °C): " + ", ".join(invalid))
            return
        lines = [f"{at:+g} °C → {values[register]:.1f} °C (Register {register})" for at, register in AT_SEVEN_POINT_REGISTERS]
        writes = tuple((register, raw, values[register]) for register, raw in seven_point_write_plan(values))
        self._write(writes, "7-Punkt-AT-Kurve schreiben", "Folgende sieben Werte schreiben?\n\n" + "\n".join(lines), "AT-Kompensation 7-Punkt")

    def read_from_wp(self):
        if not self.isVisible():
            return
        self.initial_read_timer.stop()
        owner = self.main_window
        context = owner.control_context()
        zone2 = self.at_tabs.currentIndex() == 1
        capability = owner.control_can_read() if zone2 else owner.control_can_read(
            *(cloud_modbus_register(code) for code in AT_CLOUD_READ_CODES)
        )
        if not capability:
            self.status_label.setText(capability.reason)
            self._update_write_actions()
            return
        if context.transport == "cloud":
            if self.cloud_request is not None:
                return  # Manual reads/autorefresh never build a request backlog.
            owner = self.main_window
            owner._at_cloud_generation = getattr(owner, "_at_cloud_generation", 0) + 1
            self.cloud_request = CloudSnapshotRequest(owner._at_cloud_generation, AT_ZONE2_CLOUD_CODES if zone2 else AT_CLOUD_READ_CODES,
                time.monotonic() + 60, context.username,
                context.device_code, purpose="at_compensation")
            self.cloud_read_timer.start(60000)
            self.status_label.setText("Lese AT-Kompensation über Cloud ...")
            error = owner.control_request_snapshot(self.cloud_request)
            if error:
                self.cloud_read_finished(self.cloud_request.cycle_id, [], error)
            return
        self.status_label.setText("Lese AT-Kompensation ...")
        error = owner.control_read_blocks(AT_ZONE2_READ_BLOCKS if zone2 else AT_READ_BLOCKS, "AT-Kompensation", expected_context=context)
        if error:
            self.status_label.setText(error)
        self.refresh_from_live()
        QTimer.singleShot(1500, self.refresh_from_live)

    def _cancel_cloud_read(self):
        self.cloud_read_timer.stop()
        if self.cloud_request is not None:
            self.cloud_request.cancelled.set()
        self.cloud_request = None

    def _cloud_read_timeout(self):
        self._cancel_cloud_read()
        self.status_label.setText("AT-Kompensation Cloud-Timeout / keine frische Antwort.")

    def cloud_read_finished(self, cycle_id, rows, error):
        request = self.cloud_request
        if request is None or request.cycle_id != cycle_id:
            return
        if not self.isVisible():
            self._cancel_cloud_read()
            return
        if not self._cloud_identity_matches():
            self.connection_changed()
            return
        if request.expired():
            self._cloud_read_timeout()
            return
        fresh = [row for row in rows if row.get("code") in request.codes and row.get("supported")
                 and not any(row.get(flag) for flag in ("cached", "stale", "currentEmpty")) and row.get("value") is not None]
        self._cancel_cloud_read()
        if request.codes == AT_ZONE2_CLOUD_CODES:
            self._zone2_cloud_values.clear()
            if not error:
                for row in fresh:
                    value = translate_cloud_value(row["code"], row["value"], live_metadata=row).raw
                    if isinstance(value, (int, float)):
                        self._zone2_cloud_values[row["code"]] = value
            self.refresh_from_live()
        elif not error:
            self.main_window.apply_cloud_rows_to_main(fresh)
            self.refresh_from_live()
        self.status_label.setText(f"AT-Kompensation Cloud: {len(fresh)}/{len(request.codes)} Werte" + (f" · {error}" if error else ""))

    def closeEvent(self, event):
        self.initial_read_timer.stop()
        self.auto_refresh_timer.stop()
        self._cancel_cloud_read()
        super().closeEvent(event)

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(app_icon())
        self.resize(1400, 900)

        resource_dir = app_resource_dir()
        program_dir = app_program_dir()
        self.base_dir = resource_dir
        self.program_dir = program_dir
        self.regmap_path = os.path.join(resource_dir, "data/foxair_phnix_registers.json")
        self.display_regmap_path = os.path.join(resource_dir, "data/foxair_phnix_display_registers.json")
        # Rueckwaertskompatibel: alte Warmlink-Dateinamen werden beim ersten Start noch gelesen.
        old_regmap_path = os.path.join(resource_dir, "warmlink_registers.json")
        if not os.path.exists(self.regmap_path) and os.path.exists(old_regmap_path):
            self.regmap_path = old_regmap_path

        # User-/Arbeitsdateien:
        # PUBLIC/Installer: AppData (Program Files ist ohne Adminrechte nicht beschreibbar).
        # PRIVATE/Portable: Programmordner.
        self.user_data_dir = app_user_data_dir()
        self.settings_path = os.path.join(self.user_data_dir, "foxair_phnix_settings.json")
        self.old_settings_path = os.path.join(self.user_data_dir, "warmlink_gui_settings.json")
        self.knowledge_path = os.path.join(self.user_data_dir, "data/foxair_phnix_knowledge.json")
        self.bundled_knowledge_path = os.path.join(resource_dir, "data/foxair_phnix_knowledge.json")
        self.settings = self._load_settings()
        self.udp_diagnostic = UdpDiagnosticSender(self.settings.get("udp_diagnostic", {}), logger=lambda msg: self._log(msg, level=7))
        self._restore_main_window_size()
        apply_app_theme(QApplication.instance(), str(self.settings.get("theme", "system")))
        self.knowledge_defs = self._load_knowledge_defs()
        self.regmap = RegisterMap(self.regmap_path)
        # Display-/DWIN-Adressen bekommen bewusst ein eigenes Diagnose-Mapping.
        # Sie duerfen die normale Warmlink/WP-Registertabelle nicht ueberschreiben.
        self.display_regmap = RegisterMap(self.display_regmap_path) if os.path.exists(self.display_regmap_path) else RegisterMap("")
        self.unit1_regmap = RegisterMap("")
        self.unit1_regmap.items = {source: self.display_regmap.get(source + 89000) for source in range(2099, 2150)}
        self.register_defs = self._load_register_defs()

        self.thread: Optional[QThread] = None
        self.worker: Optional[ReaderWorker] = None

        self.table_rows: Dict[int, int] = {}
        self.latest_regs: Dict[int, object] = {}
        self.last_values: Dict[int, int] = {}
        self.previous_value_texts: Dict[int, str] = {}
        self.register_flash_tokens: Dict[int, int] = {}
        self.register_flash_colors: Dict[int, QColor] = {}
        # Display-/DWIN-Diagnosewerte strikt getrennt von der Warmlink-Hauptliste.
        self.display_latest_regs: Dict[int, object] = {}
        self.display_last_values: Dict[int, int] = {}
        self.display_previous_value_texts: Dict[int, str] = {}
        self.raw_dump = bytearray()
        self.connected = False
        self.foreign_frame_count = 0
        self.bus_rows: Dict[int, int] = {}
        self.bus_stats: Dict[int, dict] = {}
        # V0.2.44 PUBLIC: stark wiederholte Bus-Diagnosezeilen werden
        # zusammengefasst, damit das GUI-Log bei Poll-Stuermen (z. B.
        # 0x02/3001) nicht tausende identische Zeilen pro Sekunde anhaengt.
        self.log_throttle_state: Dict[tuple[Any, ...], dict[str, Any]] = {}
        self.warmlink_capture: Optional[WarmlinkRawCapture] = None
        self.warmlink_capture_dialog: Optional[WarmlinkCaptureDialog] = None
        self.capture_power_inhibit_active = False
        self.capture_log_queue: queue.Queue[str] = queue.Queue()
        self.capture_special_frame_queue: queue.Queue[dict[str, Any]] = queue.Queue()
        # Register, deren Wert sich seit dem letzten "Hauptfenster leeren" geändert hat.
        # Die Markierung bleibt bewusst dauerhaft stehen, bis die Hauptliste geleert wird.
        self.register_change_highlights: set[int] = set()
        self.pending_read_requests: list[dict[str, Any]] = []
        self.warmlink_read_scheduler = WarmlinkRequestScheduler(self, self._send_warmlink_read, self._warmlink_read_timeout, self._warmlink_queue_log, self._recover_warmlink_stream)
        self._reader_epoch = 0
        self._reader_signal_guard = None
        self._reader_connection_settings = None
        self._warmlink_recovery = None
        self._warmlink_recovery_attempts = 0
        self._warmlink_recovery_error = ""
        self._warmlink_closing = False
        self._close_after_reader = False
        self._warmlink_reconnect_timer = QTimer(self)
        self._warmlink_reconnect_timer.setSingleShot(True)
        self._warmlink_reconnect_timer.timeout.connect(self._attempt_warmlink_reconnect)
        self.pending_write_requests: list[dict[str, Any]] = []
        self.device_info_tracker = DeviceInfoTracker()
        self.device_info_dialog: Optional[DeviceInfoDialog] = None
        self.pending_read_timeout_timer = QTimer(self)
        self.pending_read_timeout_timer.setInterval(500)
        self.pending_read_timeout_timer.timeout.connect(self._check_pending_read_timeouts)
        self.pending_read_timeout_timer.start()
        self.display_last_frame_monotonic = 0.0
        self.display_init_retry_items: list[tuple[int, int, str, int, int]] = []
        self.display_init_retry_round = False
        self.display_init_waiting_since = 0.0
        self.display_init_timeout_s = 8.0
        self.display_init_bus_idle_ms = 450
        self.observed_display_read_requests: list[dict[str, Any]] = []
        # Display-/HMI-Diagnose: Rohblock-Snapshots fuer Kandidatensuche.
        # Diese Werte werden bewusst getrennt von der Haupt-Registerliste gehalten.
        self.display_hmi_block_snapshots: Dict[tuple[int, int, str], list[int]] = {}
        self.display_valid_param_packet_times: Dict[int, float] = {}
        self.display_hmi_block_snapshot_times: Dict[tuple[int, int, str], float] = {}
        # PRIVATE Display-Tests: ACK-Zeitstempel fuer aktiv injizierte FC16-Schreibbefehle.
        # Key: (slave, start_addr, qty). Wichtig, weil die bisherigen Tests fast immer
        # nur dann wirken, wenn das Display Unit 0x03 den Write wirklich quittiert.
        self.display_write_ack_times: Dict[tuple[int, int, int], float] = {}
        self.display_fake_reboot_state: dict[str, Any] = {}
        # fix12: Display-Reboot-Fake ist am Display-Bus die Standard-Snapshot-Methode
        # fuer "Alle Register lesen" und Popup-Aktualisierungen. Cooldown verhindert,
        # dass mehrere Popup-Reads denselben Reboot-Snapshot mehrfach starten.
        self.display_fake_reboot_last_success_time: float = 0.0
        self.display_fake_reboot_last_source: str = ""
        self.display_user_value_state: dict[str, Any] = {}
        # V0.2.41 PRIVATE: Timer-/Popup-Mehrfachwrites am Displaybus laufen ACK-gesteuert
        # und bevorzugt als kompakte FC16-Blockwrites, damit keine Einzelwrites im
        # normalen Displaybus-Verkehr verloren gehen.
        self.display_timer_batch_state: dict[str, Any] = {}
        # V0.2.41 PRIVATE: Merker, damit der automatische Hinweis/Init-Lauf bei
        # fehlenden Display-Parameterpaketen nicht bei jedem Klick neu nervt.
        self.display_param_init_prompted_contexts: set[str] = set()
        # V0.2.41 fix5: Popup-Oeffnung kann warten, bis die benoetigten
        # Display-Parameterpakete wirklich angekommen sind. Key = Kontextname,
        # Value = Startzeit monotonic.
        self.display_pending_popup_open_started: dict[str, float] = {}
        # V0.2.41 fix5: sichtbarer, nicht blockierender Hinweis beim Klick auf
        # ein Popup, solange die benoetigten Display-Live-/Parameterwerte laden.
        self.display_pending_popup_wait_messages: dict[str, QMessageBox] = {}
        # fix9: normale Display-Parameterwrites (Rechtsklick/Popups) laufen
        # nacheinander ACK-gesteuert ueber den 23xx-Bedienwertpfad.
        self.display_user_value_queue: list[dict[str, Any]] = []
        self.display_hmi_no_response_requests: list[dict[str, Any]] = []
        self.value_search_target: Optional[float] = None
        self.value_search_tolerance: float = 0.0
        self.value_search_mode: str = "raw"
        self.value_search_matches: set[int] = set()
        self.value_search_context: set[int] = set()
        self.name_search_matches: set[int] = set()
        self.contact_dialog: Optional[ContactDecoderDialog] = None
        self.load_output_dialog: Optional[LoadOutputDecoderDialog] = None
        self.system_io_dialog: Optional[SystemIOStatusDecoderDialog] = None
        self.fault_dialog: Optional[FaultDecoderDialog] = None
        self.timer_dialog: Optional[TimerEditorDialog] = None
        self.onoff_timer_dialog: Optional[OnOffTimerEditorDialog] = None
        self.silent_timer_dialog: Optional[SilentTimerDialog] = None
        self.sg_dialog: Optional[SGReadyEditorDialog] = None
        self.wp_control_dialog: Optional[WPControlDialog] = None
        self.at_comp_dialog: Optional[ATCompensationDialog] = None
        self.parameter_dialog: Optional[ParameterSettingsDialog] = None
        self.manual_register_dialog: Optional[ManualRegisterDialog] = None
        self.bus_dialog: Optional[BusAddressDialog] = None
        self.offline_dialog: Optional[OfflineRegisterBrowserDialog] = None
        self.backup_restore_dialog: Optional[BackupRestoreDialog] = None
        self.init_progress_timer = QTimer(self)
        self.init_progress_timer.setInterval(300)
        self.init_progress_timer.timeout.connect(self._update_init_read_progress)
        self.init_progress_timer.start()
        self.dual_logger_dialog: Optional[DualBusLoggerDialog] = None
        self.warmlink_cloud_dialog: Optional[WarmLinkCloudDialog] = None
        self.cloud_write_thread: Optional[QThread] = None
        self.cloud_write_worker: Optional[WarmLinkCloudCommandWorker] = None
        self.cloud_write_code: str = ""
        self.cloud_read_thread: Optional[QThread] = None
        self.cloud_read_worker: Optional[WarmLinkCloudReadWorker] = None
        self._close_after_cloud_read = False
        self._close_after_cloud_write = False
        self._close_after_cloud_poll = False
        self.cloud_read_reg_no: int | None = None
        self.cloud_read_code = ""
        self._cloud_read_token = None
        self._cloud_read_token_username = ""
        self._cloud_manually_disconnected = False
        self._cloud_disconnect_pending = False
        self.cloud_session_authenticated = False
        self.cloud_session_device_code = ""
        self.cloud_overlay_by_reg: dict[int, dict[str, Any]] = {}
        self.cloud_previous_value_by_reg: dict[int, str] = {}
        self.cloud_change_highlights: set[int] = set()
        self.cloud_session = CloudSession()
        self.cloud_credentials_cache = {}
        self.cloud_timing_state = CloudTimingState()
        self.cloud_last_rows: list[dict[str, Any]] = []
        self.csv_logger_controller = CsvLoggerController(self)
        self.csv_logger_dialog = None
        self.about_dialog: Optional[AboutDialog] = None
        self.update_thread: Optional[QThread] = None
        self.update_worker: Optional[UpdateCheckWorker] = None
        self.register_write_dialogs: Dict[tuple[int, int], RegisterQuickWriteDialog] = {}
        self.last_contact_value: Optional[int] = None
        self.last_load_output_value: Optional[int] = None
        self.init_read_queue: list[tuple[int, int, str, int]] = []
        self.init_read_active = False
        self.warmlink_init_controller = WarmlinkInitReadController(self)
        self.standard_modbus_init_controller = StandardModbusInitReadController(self)
        # V0.2.41: Display-Init liest 90er-WP-Paketblöcke sequenziell.
        # Nicht mehr nach fixer Pause alles raushauen, sondern Antwort/Timeout abwarten.
        self.init_display_packet_mode = False
        self.init_waiting_for_display_packet = False
        self.display_init_progress_text = "Bereit"
        self.display_init_progress_active = False
        self.display_init_progress_busy_state = False
        self._suppress_name_resize = False

        self._build_ui()
        self._setup_capture_gui_log_timer()
        self._setup_help_actions()
        # V0.2.38: alter GUI-Init-Timer entfernt.
        # Init-Lesen wird jetzt je Backend durch eigene Controller gesteuert.
        self.init_read_timer = None
        self.live_poll_timer = QTimer(self)
        self.live_poll_timer.timeout.connect(self._live_poll_tick)
        self.live_poll_next = QTimer(self)
        self.live_poll_next.setSingleShot(True)
        self.live_poll_next.timeout.connect(self._live_poll_read_next)
        self._apply_live_poll_timer_state()
        self._log(f"Register-Mapping: {self.regmap_path} ({len(self.regmap)} Einträge)")
        if os.path.exists(self.display_regmap_path):
            self._log(f"Display-Diagnose-Mapping: {self.display_regmap_path} ({len(self.display_regmap)} Einträge, getrennt von Warmlink)")
        # PRIVATE fix16: Bereichsfarben nach dem ersten Qt-Layout/Stylesheet-Pass
        # nochmal setzen. Dadurch greifen 10xx/30xx-Farben auch direkt nach
        # Programmstart/Cache-Aufbau, nicht erst nach dem ersten Live-Read.
        QTimer.singleShot(0, self._refresh_search_highlights)
        QTimer.singleShot(250, self._refresh_search_highlights)
        QTimer.singleShot(1000, self._refresh_search_highlights)
        self._log(f"Benutzerdaten: {self.user_data_dir}")
        QTimer.singleShot(700, self._autoconnect_if_enabled)
        QTimer.singleShot(1700, self._autostart_warmlink_cloud_if_enabled)
        if APP_EDITION.upper() == "PUBLIC":
            QTimer.singleShot(2500, self.check_for_updates_on_startup)

    def _setup_help_actions(self):
        # Kein sichtbares Menue mehr: Die alte Menueleiste mit "Hilfe" belegte
        # unter Windows eine eigene Zeile. F1 bleibt als unsichtbare Aktion aktiv;
        # zusaetzlich gibt es einen kleinen About-Button in der oberen Kopfzeile.
        about_action = QAction("About", self)
        about_action.setShortcut("F1")
        about_action.triggered.connect(self.open_about_dialog)
        self.addAction(about_action)

    def open_about_dialog(self):
        if self.about_dialog is None or not self.about_dialog.isVisible():
            self.about_dialog = AboutDialog(self)
            self.about_dialog.finished.connect(lambda _=None: setattr(self, "about_dialog", None))
            self.about_dialog.show()
        else:
            self.about_dialog.raise_()
            self.about_dialog.activateWindow()

    def open_device_info_dialog(self):
        cached = {int(reg): int(item.raw_value) for reg, item in self.latest_regs.items()}
        self.device_info_tracker.hydrate_cache(cached)
        if self.device_info_dialog is None:
            self.device_info_dialog = DeviceInfoDialog(self)
            self.device_info_dialog.finished.connect(lambda _=None: setattr(self, "device_info_dialog", None))
        self.device_info_dialog.show()
        self.device_info_dialog.raise_()
        self.device_info_dialog.activateWindow()

    def start_device_info_cycle(self):
        """Ask the LTE modem to publish the device information to the cloud."""
        worker = self._active_io_worker()
        if worker is None:
            QMessageBox.warning(self, "Geräte-Info", "Keine aktive Busverbindung.")
            return
        answer = QMessageBox.question(
            self,
            "Sonderfunktion Update Anfrage Cloud",
            "Diese Sonderfunktion liest die Geräteinformationen nicht direkt aus.\n\n"
            "Das LTE-Modem wird veranlasst, ein MQTT-Telegramm mit den Geräteinformationen "
            "an die Cloud zu senden. Anfrage wirklich auslösen?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.device_info_tracker.start()
        self._log("Sonderfunktion Update Anfrage Cloud: LTE-Modem sendet Geräteinformationen per MQTT an die Cloud.")
        if self.current_backend_key() == "warmlink_raw":
            self.send_read_request(4, 1, slave_addr=0x63, label="Geräte-Info Cloud-Anfrage", expect_response=False)
        else:
            worker.enqueue_read(4, 1, slave_addr=0x63, post_delay_ms=0)
        if self.device_info_dialog is not None:
            self.device_info_dialog.refresh()

    def read_device_info_registers(self):
        """Read the available device information via the documented FC03 requests."""
        worker = self._active_io_worker()
        if worker is None:
            QMessageBox.warning(self, "Geräte-Info", "Keine aktive Busverbindung.")
            return
        pause_ms = 1000
        self._log(
            "Geräte-Info wird per FC03 gelesen: 200/1, 2001/8 und 50500/13 "
            f"(je {pause_ms} ms Pause zwischen den Registerblöcken)."
        )
        # The communication module stops answering when these three requests
        # arrive back-to-back. Worker-side post delays keep their order while
        # leaving the GUI responsive.
        self.send_read_request(200, 1, slave_addr=0x63, label="Geräte-Info Sonderread 200", delay_ms=pause_ms)
        self.send_read_request(2001, 8, slave_addr=0x63, label="Geräte-Info WiFi-ID", delay_ms=pause_ms)
        self.send_read_request(50500, 13, slave_addr=0x63, label="Geräte-Info C544")

    def _ensure_warmlink_cloud_dialog(self):
        if self.warmlink_cloud_dialog is None:
            self.warmlink_cloud_dialog = WarmLinkCloudDialog(self)
            self.warmlink_cloud_dialog.finished.connect(lambda _=None: setattr(self, "warmlink_cloud_dialog", None))
        return self.warmlink_cloud_dialog

    def open_warmlink_cloud_dialog(self):
        dialog = self._ensure_warmlink_cloud_dialog()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def toggle_cloud_connection(self):
        if getattr(self, "_cloud_disconnect_pending", False):
            return
        dialog = self._ensure_warmlink_cloud_dialog()
        if self.is_cloud_connected():
            dialog.disconnect_session()
        else:
            dialog.quick_connect()

    def _update_cloud_quick_button(self):
        button = getattr(self, "cloud_quick_btn", None)
        if button is None:
            return
        dialog = getattr(self, "warmlink_cloud_dialog", None)
        state = getattr(self, "cloud_ui_state", "DISCONNECTED")
        if getattr(self, "_cloud_disconnect_pending", False):
            text, enabled = "Trenne …", False
        elif getattr(dialog, "_quick_connect_pending", False) or state == "CONNECTING":
            text, enabled = "Verbinde …", False
        elif self.is_cloud_connected():
            text, enabled = "Trennen", True
        elif getattr(dialog, "cloud_thread", None) is not None:
            text, enabled = "Verbinde …", False
        else:
            text, enabled = "Verbinden", True
        button.setText(text)  # Text fallback if the bundled SVG is unavailable.
        disconnect = self.is_cloud_connected() or getattr(self, "_cloud_disconnect_pending", False)
        action = "disconnect" if disconnect else "connect"
        tooltip = f"WarmLink Cloud: {text}"
        apply_button_icon(button, f"assets/icons/cloud_{action}.svg", tooltip, f"Cloud: {text}")
        button.setMaximumWidth(40 if not button.text() else 100)
        button.setEnabled(enabled and not getattr(self, "_warmlink_closing", False))

    def _autostart_warmlink_cloud_if_enabled(self):
        if getattr(self, "_cloud_manually_disconnected", False):
            return
        dialog = self.warmlink_cloud_dialog
        if dialog is not None and (dialog.cloud_thread is not None or dialog._quick_connect_pending):
            return
        cfg = self.settings.get("warmlink_cloud", {})
        if not isinstance(cfg, dict) or not cfg.get("auto_start_polling"):
            return
        username = str(cfg.get("username", "")).strip()
        if not username:
            self._log("WarmLink Cloud Autostart übersprungen: keine E-Mail gespeichert")
            return
        if self.warmlink_cloud_dialog is None:
            self.warmlink_cloud_dialog = WarmLinkCloudDialog(self)
            self.warmlink_cloud_dialog.finished.connect(lambda _=None: setattr(self, "warmlink_cloud_dialog", None))
        self._log("WarmLink Cloud Autostart: Polling im Hintergrund startet ...")
        self.warmlink_cloud_dialog._start_worker(poll_once=False)

    def _autoconnect_if_enabled(self):
        if self.autoconnect_cb.isChecked() and not self.connected:
            self._log("Autoconnect aktiv: verbinde mit letzter IP/Port ...")
            self.connect_to_device()

    def _load_knowledge_defs(self) -> dict[str, Any]:
        try:
            path = self.knowledge_path if os.path.exists(self.knowledge_path) else getattr(self, "bundled_knowledge_path", self.knowledge_path)
            if not os.path.exists(path):
                return {}
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return raw if isinstance(raw, dict) else {}
        except Exception as exc:
            print(f"Knowledge-Datei konnte nicht gelesen werden: {exc}")
            return {}

    def _load_register_defs(self) -> dict[str, Any]:
        try:
            with open(self.regmap_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            defs = raw if isinstance(raw, dict) else {}
        except Exception:
            return {}
        # Mapping beim Laden normalisieren: neue Struktur code/block/name, alte "A40 / Name" bleibt kompatibel.
        for _key, _data in list(defs.items()):
            if isinstance(_data, dict):
                block, code, clean = register_meta_parts(_data)
                if clean:
                    _data["name"] = clean
                # display_code is a UI label, never the Cloud routing identity.
                if code and not (_data.get("code") or _data.get("display_code")):
                    _data["code"] = code
                if block:
                    _data["block"] = block
        # Wissensdatenbank überlagert nur Erklär-/Notizfelder, nicht technische Basisfelder.
        # These obsolete bundled descriptions were also copied into user files
        # when saving unrelated notes. Keep custom notes, but use the corrected
        # catalog text/source instead of importing the old known mistakes.
        retired_descriptions = {
            "2016": "Solltemperatur wie 2013/2014, °C, Skalierung /10.",
            "2017": "0",
            "1049": "Quelle Forum - Stimmt mit WarmeLink überein; ASM: A31, Celsius-Grenzwert max. 60°C / Fahrenheit-Behandlung",
            "1050": "Quelle Forum - Stimmt mit WarmeLink überein; App: Electric Heater Delays Comp. On Time, Minuten",
        }
        retired_heating_descriptions = {
            "2013": "V3.5: Gesondert aufbereiteter interner Regelsollwert aus 0x200164C8 +0x06, signed int16, RAW / 10 °C. Eigenes internes Feld; nicht pauschal identisch mit 2014/2016. Eine weitergehende Regelstufe oder Begrenzungssemantik ist nicht abschließend bewiesen.",
            "2014": "V3.5: Betriebsabhängig ausgewählter Solltemperaturwert aus 0x200164C8 +0x56, signed int16, RAW / 10 °C. Je nach ausgewählter Betriebsart Heiz-, Warmwasser- oder Kühlsollwertpfad; echte Spiegelquelle von MAIN:2016. MAIN:2013 stammt aus einem anderen internen Feld.",
            "2016": "V3.5: Betriebsabhängig ausgewählter Solltemperaturwert aus 0x200164C8 +0x56, signed int16, RAW / 10 °C. Identische Quelle wie MAIN:2014 (echter Spiegel), je nach Betriebsart Heiz-, Warmwasser- oder Kühlsollwertpfad. Nicht pauschal identisch mit MAIN:2013.",
            "2017": "Ab V3.5: Effektiver berechneter Heiz-Wassersollwert aus Getter 0x0808261C, signed int16, RAW / 10 °C. Enthält wirksame Regelkorrekturen, Heizkurven-/Timerpfade und die normale Heiztemperaturbegrenzung (R10/R11). Wird unabhängig davon berechnet, ob Heizen aktuell aktiv ist; nicht in jeder Betriebsart mit einem aktuell aktiven Vorlaufsollwert gleichzusetzen. Statuspuffer 0x20012790 +0x840; 0x820 + 2*(2017-2001). Ersetzt die ungültige frühere Zuordnung MAIN:1557. In V3.3 reserviert/unbenutzt.",
            "1160": "0 bis 10°C",
            "1161": "0 bis 10°C",
            "1174": "0,0 bis 10,0°C",
            "1175": "0,0 bis 10,0°C",
        }
        retired_diag_descriptions = {
            "Raw I/O-/Switch-Diagnosewort; Einzelbitsemantik offen.",
            "Bekannte Codes 0, 1, 2, 3, 4 und 16; Klartextbedeutungen offen.",
            "Weiteres Raw-I/O-Diagnosewort; Einzelbitsemantik offen.",
            "Boolean aus internem Statusbit 7; Bedeutung offen.",
            "Config-/Gerätevarianten-Diagnosewert; Bedeutung offen.",
            "Gleiche Quelle wie MAIN:2047; raw / 10 °C. 0x7FFF bedeutet ungültig / nicht verfügbar.",
            "Gleiche Quelle und bestätigte /100-m³/h-Skalierung wie MAIN:2077. 0x7FFF bedeutet nicht verfügbar / Sensor nicht vorhanden.",
            "Gleicher RAW-Wert wie MAIN:2032; keine davon abweichende Zeiteinheit angenommen.",
            "Engineering/DIAG digital I/O/status bitmap. Bekannte Quellbit-Zuordnungen sind im Bit-Mapping dokumentiert; übrige Bits offen.",
            "Engineering/DIAG digital I/O/status bitmap. Quellbit- und Signalzuordnungen offen.",
        }
        for key, extra in getattr(self, "knowledge_defs", {}).items():
            if not isinstance(extra, dict):
                continue
            skey = str(key)
            # Old user knowledge files may still contain the invalid V3.5
            # buffer-offset alias. It must not reappear as a readable register.
            if skey == "1557":
                continue
            base = defs.setdefault(skey, {})
            if not isinstance(base, dict):
                continue
            description = str(extra.get("description") or "")
            is_retired = description in (retired_descriptions.get(skey), retired_heating_descriptions.get(skey)) or (
                base.get("block") == "DIAG" and description in retired_diag_descriptions
            )
            for field in ("description", "knowledge", "notes", "hint", "explanation", "default", "source", "source_app_video"):
                if is_retired and field in ("description", "source"):
                    continue
                if (base.get("audit_description") or "#212/#214" in base.get("source", "")) and field in ("description", "default", "source"):
                    continue
                if field in extra and str(extra.get(field, "")).strip():
                    base[field] = extra[field]
            if isinstance(extra.get("default_by_device"), dict):
                cleaned = {str(k): str(v) for k, v in extra["default_by_device"].items() if str(v).strip()}
                if cleaned:
                    base["default_by_device"] = cleaned
        return defs

    def get_register_knowledge(self, reg_no: int) -> dict[str, Any]:
        raw = getattr(self, "knowledge_defs", {}).get(str(int(reg_no)), {})
        return dict(raw) if isinstance(raw, dict) else {}

    def set_register_knowledge(self, reg_no: int, data: dict[str, Any]):
        reg_key = str(int(reg_no))
        clean = {}
        effective_min = self.get_register_knowledge(reg_no).get("effective_min")
        if isinstance(effective_min, dict):
            clean["effective_min"] = effective_min
        for k, v in data.items():
            if k == "default_by_device" and isinstance(v, dict):
                dv = {str(dk): str(dv) for dk, dv in v.items() if str(dv).strip()}
                if dv:
                    clean[k] = dv
            elif str(v).strip():
                clean[k] = v
        if clean:
            self.knowledge_defs[reg_key] = clean
        else:
            self.knowledge_defs.pop(reg_key, None)
        os.makedirs(os.path.dirname(self.knowledge_path), exist_ok=True)
        with open(self.knowledge_path, "w", encoding="utf-8") as f:
            json.dump(self.knowledge_defs, f, ensure_ascii=False, indent=2)
        self.register_defs = self._load_register_defs()
        self._log(f"Wissensdatenbank gespeichert: Register {reg_no} ({self.knowledge_path})")

    def edit_register_knowledge(self, reg_no: int) -> bool:
        dlg = KnowledgeEditorDialog(self, int(reg_no))
        return dlg.exec() == QDialog.Accepted

    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)

        top = QHBoxLayout()
        main_layout.addLayout(top)

        self.public_warning_label = QLabel(PUBLIC_WARNING_TEXT)
        self.public_warning_label.setWordWrap(True)
        self.public_warning_label.setStyleSheet("color: #8a4b00; background: #fff3cd; border: 1px solid #ffd27a; padding: 4px; font-weight: bold;")
        self.public_warning_label.setVisible(bool(self.settings.get("show_public_warning", True)))
        main_layout.addWidget(self.public_warning_label)

        self.backend_combo = QComboBox()
        for key, label in BACKEND_CHOICES:
            self.backend_combo.addItem(label, key)
        backend_saved = str(self.settings.get("backend", "standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw"))
        if backend_saved not in BACKEND_LABELS:
            backend_saved = "standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw"
        idx = self.backend_combo.findData(backend_saved)
        self.backend_combo.setCurrentIndex(idx if idx >= 0 else 0)

        active_cfg = self._backend_settings(backend_saved)
        self.host_edit = QLineEdit(str(active_cfg.get("host", DEFAULT_HOST)))
        self.port_edit = QSpinBox()
        self.port_edit.setRange(1, 65535)
        self.port_edit.setValue(int(active_cfg.get("port", DEFAULT_PORT)))
        self.unit_spin = QSpinBox()
        self.unit_spin.setRange(1, 247)
        self.unit_spin.setValue(int(active_cfg.get("unit_id", DEFAULT_BUS_ADDR)))
        self.unit_spin.setMaximumWidth(70)
        self.display_translate_cb = QCheckBox("Display +0x2000")
        self.display_translate_cb.setToolTip("Entfernt: Display-Modbus schreibt/liest Register jetzt ohne automatische +0x2000-Übersetzung.")
        self.display_translate_cb.setChecked(False)
        self.display_translate_cb.setVisible(False)
        self.comm_settings_btn = QPushButton("Programm-Einstellungen ...")
        self.cloud_quick_btn = CloudStatusButton("Verbinden")
        self.cloud_quick_btn.setMaximumWidth(100)
        self.cloud_quick_btn.setAccessibleName("Cloud verbinden oder trennen")
        self.cloud_quick_btn.setToolTip("WarmLink Cloud mit gespeichertem Zugang verbinden oder Sitzung trennen.")
        self.cloud_btn = QPushButton("WarmLink Cloud / LTE ...")
        self.cloud_btn.setToolTip("Optionale WarmLink/Linked-Go Cloud-Anbindung: lesen, Overlay, Wertefinder und Schreiben bekannter Cloud-Codes.")
        self.comm_summary_label = QLabel("")
        self.comm_summary_label.setMinimumWidth(360)

        self.connect_btn = QPushButton("Connect")
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.setEnabled(False)
        self.autoconnect_cb = QCheckBox("Autoconnect")
        self.autoconnect_cb.setToolTip("Beim Programmstart automatisch mit letzter IP/Port verbinden.")
        self.autoconnect_cb.setChecked(bool(self.settings.get("autoconnect_on_start", APP_EDITION == "PRIVATE")))

        self.known_only_cb = QCheckBox("nur bekannte Register anzeigen")
        self.known_only_cb.setChecked(False)
        self.log_changes_only_cb = QCheckBox("nur Änderungen loggen")
        self.log_changes_only_cb.setChecked(True)
        self.log_level_combo = QComboBox()
        self.log_level_combo.setToolTip("Log-Level 1=ruhig, 7=Debug/alles. Für Chat-Diagnose Level 4; RAW/TX nur mit RAW anzeigen oder Level 6/7.")
        for level, label in LOG_LEVEL_LABELS:
            self.log_level_combo.addItem(label, level)
        saved_log_level = int(self.settings.get("log_level", 2))
        lvl_idx = self.log_level_combo.findData(saved_log_level)
        self.log_level_combo.setCurrentIndex(lvl_idx if lvl_idx >= 0 else 1)
        self.raw_log_cb = QCheckBox("RAW anzeigen (HEX+ASCII)")
        self.raw_log_cb.setToolTip("Zeigt Rohbytes im sichtbaren Log als HEX+ASCII. Nur für Debug nötig; RAW-Datei-Mitschrift bleibt separat.")
        self.raw_ascii_cb = QCheckBox("Raw ASCII-Vorschau")
        self.raw_ascii_cb.setChecked(True)
        self.raw_ascii_cb.setVisible(False)
        self.clear_log_btn = QPushButton("Log leeren")
        self.clear_log_btn.setToolTip("Nur das sichtbare Logfenster leeren; Registerwerte bleiben erhalten.")
        self.clear_main_btn = QPushButton("Hauptfenster leeren")
        self.clear_main_btn.setToolTip("Registertabelle und Hauptwerte leeren; Verbindung und Log bleiben unverändert.")

        self.about_btn = QPushButton("About")
        self.about_btn.setMaximumWidth(86)
        self.device_info_btn = QPushButton("Geräte-Info")
        apply_button_icon(self.comm_settings_btn, "assets/icons/settings.svg", "Programmeinstellungen öffnen", "Einstellungen", "Programmeinstellungen öffnen")
        apply_button_icon(self.cloud_btn, "assets/icons/cloud.svg", "WarmLink Cloud-Einstellungen öffnen", "WarmLink Cloud-Einstellungen", "WarmLink Cloud-Einstellungen öffnen")
        apply_button_icon(self.connect_btn, "assets/icons/connect.svg", "Mit der Wärmepumpe verbinden", "Verbinden", "Mit der Wärmepumpe verbinden")
        apply_button_icon(self.disconnect_btn, "assets/icons/disconnect.svg", "Verbindung trennen", "Verbindung trennen", "Bestehende Verbindung zur Wärmepumpe trennen")
        apply_button_icon(self.about_btn, "assets/icons/about.svg", "Hilfe / Über FoxAir Control", "Hilfe / Über FoxAir Control", "Hilfe / Über FoxAir Control öffnen")
        apply_button_icon(self.device_info_btn, "assets/icons/device_info.svg", "Geräte-Info", "Geräte-Info", "Mainboard-, ProductKey- und Geräteidentitätsinformationen anzeigen", show_text=True)
        apply_button_icon(self.clear_log_btn, "assets/icons/clear_log.svg", "Nur das sichtbare Logfenster leeren; Registerwerte bleiben erhalten.", "Log leeren", "Nur das sichtbare Logfenster leeren; Registerwerte bleiben erhalten.", show_text=True)
        apply_button_icon(self.clear_main_btn, "assets/icons/clear_main.svg", "Registertabelle und Hauptwerte leeren; Verbindung und Log bleiben unverändert.", "Hauptfenster leeren", "Registertabelle und Hauptwerte leeren; Verbindung und Log bleiben unverändert.", show_text=True)

        top.addWidget(self.comm_settings_btn)
        self.set_cloud_ui_state("DISCONNECTED")
        top.addWidget(self.cloud_btn)
        top.addWidget(self.cloud_quick_btn)
        top.addWidget(self.comm_summary_label)
        top.addWidget(self.connect_btn)
        top.addWidget(self.disconnect_btn)
        top.addWidget(self.autoconnect_cb)
        top.addWidget(self.known_only_cb)
        top.addWidget(self.log_changes_only_cb)
        top.addWidget(QLabel("Log:"))
        top.addWidget(self.log_level_combo)
        top.addWidget(self.raw_log_cb)
        # V0.2.41 fix6: eigene RAW-ASCII-Option ist überflüssig;
        # RAW anzeigen liefert jetzt immer HEX+ASCII. Checkbox bleibt nur
        # intern/kompatibel, wird aber nicht mehr in die Kopfzeile gesetzt.
        top.addWidget(self.clear_log_btn)
        top.addWidget(self.clear_main_btn)
        top.addStretch(1)
        top.addWidget(self.device_info_btn)
        top.addWidget(self.about_btn)

        splitter = QSplitter(Qt.Vertical)
        main_layout.addWidget(splitter, 1)

        upper = QSplitter(Qt.Horizontal)
        splitter.addWidget(upper)

        self.register_table = QTableWidget(0, 15)
        self.register_table.setHorizontalHeaderLabels([
            "Reg", "Code", "Name", "Typ", "Rohwert", "Letzter Wert", "Signed", "Wert", "Frame", "Bus", "Zeit", "Cloud Wert", "Cloud vorher", "Cloud Code", "Cloud Abruf"
        ])
        self.main_table_columns = PersistentTableColumnWidths(
            self.register_table, self.settings, MAIN_TABLE_COLUMN_WIDTHS,
            lambda: self._save_settings(sync_main_fields=False),
        )
        self.register_table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.register_table.setWordWrap(False)
        self.register_table.setSortingEnabled(False)  # wichtig: sonst werden row-Indizes beim Live-Update falsch
        self.register_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.register_table.setAlternatingRowColors(False)
        self._enable_touch_scrolling_for_table(self.register_table)
        self.register_table.itemDoubleClicked.connect(self.open_register_quick_write_from_table_item)
        upper.addWidget(self.register_table)

        side = QWidget()
        side.setMinimumWidth(390)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(6, 6, 6, 6)
        side_layout.setSpacing(6)

        side_scroll = QScrollArea()
        side_scroll.setWidgetResizable(True)
        side_scroll.setWidget(side)
        side_scroll.setMinimumWidth(420)
        upper.addWidget(side_scroll)
        upper.setStretchFactor(0, 5)
        upper.setStretchFactor(1, 1)

        manual_box = QGroupBox("Lesen / Schreiben")
        side_layout.addWidget(manual_box)
        manual_layout = QGridLayout(manual_box)
        manual_layout.setContentsMargins(8, 8, 8, 8)

        self.write_bus_edit = QLineEdit(f"0x{DEFAULT_BUS_ADDR:02X}")
        self.write_addr_edit = QLineEdit("1334")
        self.write_value_edit = QLineEdit("0")
        self.write_dry_btn = QPushButton("Frame anzeigen")
        self.write_send_btn = QPushButton("ECHT senden")
        self.write_send_btn.setEnabled(False)
        self.read_count_spin = QSpinBox()
        self.read_count_spin.setRange(1, 125)
        self.read_count_spin.setValue(1)
        self.read_btn = QPushButton("FC03 lesen")
        self.manual_register_btn = QPushButton("Register lesen/schreiben ...")
        self.csv_logger_btn = QPushButton("CSV Logger ...")
        self.init_read_btn = QPushButton("Alle bekannten Register lesen")
        self.init_pause_spin = QSpinBox()
        self.init_pause_spin.setRange(100, 5000)
        self.init_pause_spin.setValue(int(self.settings.get("init_read_pause_ms", 500)))
        self.init_pause_spin.setSingleStep(100)
        self.init_pause_spin.setSuffix(" ms")
        self.init_pause_spin.setMaximumWidth(95)
        self.init_pause_spin.setToolTip("Pause zwischen den Init-Leseblöcken. Höher stellen, wenn die WP/Warmlink langsam antwortet.")

        self.init_progress_bar = QProgressBar()
        self.init_progress_bar.setRange(0, 100)
        self.init_progress_bar.setValue(0)
        self.init_progress_bar.setTextVisible(True)
        self.init_progress_bar.setFormat("Nicht verbunden")
        self.init_progress_bar.setStyleSheet(
            "QProgressBar { text-align: center; padding: 0px; } "
            "QProgressBar::chunk { background-color: #2fa84f; }"
        )
        self.init_progress_bar.setToolTip("Fortschritt für 'Alle bekannten Register lesen'.")
        self.init_progress_bar.setMinimumWidth(120)

        manual_layout.addWidget(self.init_read_btn, 0, 0)
        manual_layout.addWidget(self.init_progress_bar, 0, 1, 1, 3)
        manual_layout.addWidget(self.manual_register_btn, 1, 0, 1, 4)
        self.cloud_progress_bar = QProgressBar()
        self.cloud_progress_bar.setStyleSheet(self.init_progress_bar.styleSheet())
        self.cloud_progress_bar.setFixedHeight(20)
        self.cloud_progress_bar.hide()
        manual_layout.addWidget(self.cloud_progress_bar, 2, 0, 1, 4)
        self.cloud_countdown_timer = QTimer(self)
        self.cloud_countdown_timer.setInterval(250)
        self.cloud_countdown_timer.timeout.connect(self._refresh_cloud_countdown)
        manual_layout.setColumnStretch(3, 1)

        display_exp_box = QGroupBox("Display-Experimente PRIVATE")
        # fix11: Der PRIVATE Display-Testbereich bleibt im Code vorhanden,
        # wird aber in der normalen UI ausgeblendet. Bei Bedarf kann er zum
        # Debuggen sehr schnell wieder sichtbar gemacht werden.
        self.display_exp_box = display_exp_box
        side_layout.addWidget(display_exp_box)
        display_exp_box.setVisible(False)
        display_exp_layout = QGridLayout(display_exp_box)
        display_exp_layout.setContentsMargins(8, 8, 8, 8)
        display_exp_layout.setHorizontalSpacing(6)
        display_exp_layout.setVerticalSpacing(4)
        self.display_fake_reboot_btn = QPushButton("Display Reboot Fake")
        self.display_fake_reboot_btn.setToolTip("fix9: ACK-gesteuert. Erst 5112H=0 mit ACK, dann 0BC3H=8000 mit ACK/Retry. Der echte Master sollte danach die Parameterpakete 1001/1091/... an Unit 3 schreiben.")
        self.display_sim_reg_edit = QLineEdit("1012")
        self.display_sim_reg_edit.setMaximumWidth(82)
        self.display_sim_value_edit = QLineEdit("1")
        self.display_sim_value_edit.setMaximumWidth(82)
        self.display_sim_variant_combo = QComboBox()
        self.display_sim_variant_combo.addItem("A: nur Benutzerwert", "A")
        self.display_sim_variant_combo.addItem("B: Benutzerwert + 0BC3", "B")
        self.display_sim_variant_combo.addItem("C: Paketwert + Benutzerwert + 0BC3", "C")
        self.display_sim_variant_combo.setCurrentIndex(0)
        self.display_sim_variant_combo.setToolTip(
            "PRIVATE Testmatrix fuer Display-Bedienung. fix9-Default ist A: nur Register+0x2000. "
            "Das Display soll 0BC3 selbst setzen. B/C bleiben als Fallback-/Diagnosevarianten."
        )
        self.display_sim_user_change_btn = QPushButton("Display-Wert testen")
        self.display_sim_heat_btn = QPushButton("Heizen")
        self.display_sim_cool_btn = QPushButton("Kühlen")
        self.display_sim_ww_btn = QPushButton("WW")
        self.display_sim_ww_btn.setToolTip("Setzt Modus-Register 1012 auf 0 = Warmwasser (laut MODE_0_4 Mapping).")
        display_exp_layout.addWidget(self.display_fake_reboot_btn, 0, 0, 1, 4)
        display_exp_layout.addWidget(QLabel("Reg:"), 1, 0)
        display_exp_layout.addWidget(self.display_sim_reg_edit, 1, 1)
        display_exp_layout.addWidget(QLabel("Wert:"), 1, 2)
        display_exp_layout.addWidget(self.display_sim_value_edit, 1, 3)
        display_exp_layout.addWidget(QLabel("Variante:"), 2, 0)
        display_exp_layout.addWidget(self.display_sim_variant_combo, 2, 1, 1, 3)
        display_exp_layout.addWidget(self.display_sim_user_change_btn, 3, 0, 1, 4)
        display_exp_layout.addWidget(self.display_sim_heat_btn, 4, 0, 1, 1)
        display_exp_layout.addWidget(self.display_sim_cool_btn, 4, 1, 1, 1)
        display_exp_layout.addWidget(self.display_sim_ww_btn, 4, 2, 1, 2)

        search_box = QGroupBox("Wertsuche")
        side_layout.addWidget(search_box)
        search_layout = QGridLayout(search_box)
        search_layout.setContentsMargins(8, 8, 8, 8)
        search_layout.setHorizontalSpacing(6)
        search_layout.setVerticalSpacing(4)
        self.search_value_edit = QLineEdit("55")
        self.search_value_edit.setToolTip("Dezimal/Hex bei Rohwert, Dezimalzahl bei decodiertem Wert, z. B. 55, 0x0037 oder 34.5.")
        self.search_tolerance_spin = QDoubleSpinBox()
        self.search_tolerance_spin.setRange(0.0, 100000.0)
        self.search_tolerance_spin.setDecimals(3)
        self.search_tolerance_spin.setValue(0.0)
        self.search_tolerance_spin.setMaximumWidth(90)
        self.search_tolerance_spin.setToolTip("Wert-Toleranz: Suchwert 340, Toleranz 5 findet 335..345.")
        self.search_decoded_cb = QCheckBox("dec.")
        self.search_decoded_cb.setToolTip("Aus: Rohwert/signed. An: decodierter Wert nach Typ/Skalierung.")
        self.value_search_live_cb = QCheckBox("Live")
        self.value_search_live_cb.setChecked(True)
        self.value_search_count_label = QLabel("0 Treffer")
        self.search_value_btn = QPushButton("Suchen")
        self.clear_search_btn = QPushButton("X")
        self.clear_search_btn.setMaximumWidth(34)
        search_layout.addWidget(QLabel("Wert:"), 0, 0)
        search_layout.addWidget(self.search_value_edit, 0, 1, 1, 3)
        search_layout.addWidget(QLabel("±"), 1, 0)
        search_layout.addWidget(self.search_tolerance_spin, 1, 1)
        search_layout.addWidget(self.search_decoded_cb, 1, 2)
        search_layout.addWidget(self.value_search_live_cb, 1, 3)
        search_layout.addWidget(self.search_value_btn, 2, 0, 1, 2)
        search_layout.addWidget(self.clear_search_btn, 2, 2)
        search_layout.addWidget(self.value_search_count_label, 2, 3)

        name_search_box = QGroupBox("Namenssuche")
        side_layout.addWidget(name_search_box)
        name_search_layout = QGridLayout(name_search_box)
        name_search_layout.setContentsMargins(8, 8, 8, 8)
        name_search_layout.setHorizontalSpacing(6)
        name_search_layout.setVerticalSpacing(4)
        self.name_search_edit = QLineEdit()
        self.name_search_edit.setPlaceholderText("Timer|SG|Schalter")
        self.name_search_regex_cb = QCheckBox("Regex")
        self.name_search_btn = QPushButton("Suchen")
        self.clear_name_search_btn = QPushButton("X")
        self.clear_name_search_btn.setMaximumWidth(34)
        self.name_search_count_label = QLabel("0 Treffer")
        name_search_layout.addWidget(QLabel("Name:"), 0, 0)
        name_search_layout.addWidget(self.name_search_edit, 0, 1, 1, 3)
        name_search_layout.addWidget(self.name_search_regex_cb, 1, 0)
        name_search_layout.addWidget(self.name_search_btn, 1, 1)
        name_search_layout.addWidget(self.clear_name_search_btn, 1, 2)
        name_search_layout.addWidget(self.name_search_count_label, 1, 3)

        special_box = QGroupBox("Funktionen")
        side_layout.addWidget(special_box)
        special_layout = QGridLayout(special_box)
        special_layout.setContentsMargins(8, 8, 8, 8)
        self.contact_value_label = QLabel("2034: --")
        self.contact_popup_btn = QPushButton("Kontaktdecoder ...")
        self.load_output_popup_btn = QPushButton("Lastausgangdecoder ...")
        self.system_io_popup_btn = QPushButton("System-/I/O-Status ...")
        self.fault_popup_btn = QPushButton("Störungen / Fehler ...")
        self.sg_popup_btn = QPushButton("SG Ready Editor ...")
        self.timer_editor_btn = QPushButton("Betriebsart Timer 1-6 ...")
        self.onoff_timer_btn = QPushButton("WP Ein/Aus Timer ...")
        self.param_settings_btn = QPushButton("Parameter Einstellungen ...")
        self.offline_browser_btn = QPushButton("Offline Register-Browser ...")
        self.bus_popup_btn = QPushButton("Gesehene Bus-Adressen ...")
        self.dual_logger_btn = QPushButton("Dual-Bus Logger (Diagnose) ...")
        self.dual_logger_btn.setToolTip("Nur bei Modbus Display/HMI sichtbar, wenn in Programm-Einstellungen aktiviert.")
        self.warmlink_capture_btn = QPushButton("Langzeit-Capture ...")
        self.warmlink_capture_btn.setToolTip("Warmlink Langzeit-Capture öffnen")
        self.backup_restore_btn = QPushButton("Backup / Restore ...")
        self.wp_control_btn = QPushButton("WP-Steuerung ...")
        self.at_comp_btn = QPushButton("AT-Kompensation ...")
        self.contact_value_label.setVisible(False)
        special_layout.addWidget(self.wp_control_btn, 0, 0, 1, 2)
        special_layout.addWidget(self.at_comp_btn, 1, 0, 1, 2)
        special_layout.addWidget(self.param_settings_btn, 2, 0, 1, 2)
        special_layout.addWidget(self.onoff_timer_btn, 3, 0, 1, 2)
        special_layout.addWidget(self.timer_editor_btn, 4, 0, 1, 2)
        special_layout.addWidget(self.sg_popup_btn, 5, 0, 1, 2)
        special_layout.addWidget(self.contact_popup_btn, 6, 0, 1, 2)
        special_layout.addWidget(self.load_output_popup_btn, 7, 0, 1, 2)
        special_layout.addWidget(self.system_io_popup_btn, 8, 0, 1, 2)
        special_layout.addWidget(self.fault_popup_btn, 9, 0, 1, 2)
        special_layout.addWidget(self.backup_restore_btn, 10, 0, 1, 2)
        special_layout.addWidget(self.offline_browser_btn, 11, 0, 1, 2)
        special_layout.addWidget(self.bus_popup_btn, 12, 0, 1, 2)
        special_layout.addWidget(self.dual_logger_btn, 13, 0, 1, 2)
        special_layout.addWidget(self.warmlink_capture_btn, 14, 0, 1, 2)
        special_layout.addWidget(self.csv_logger_btn, 14, 0, 1, 2)
        self._update_contact_table(None)
        self._update_fault_button_style()

        # Tabelle fuer Bus-Adressen bleibt intern bestehen, wird aber nicht mehr
        # in der Seitenleiste angezeigt. Sichtbar ist sie ueber das Popup.
        self.bus_table = QTableWidget(0, 6)
        self.bus_table.setHorizontalHeaderLabels([
            "Bus", "Frames", "CRC OK", "CRC BAD", "Letzter Frame", "Vermutung"
        ])
        self.bus_table.verticalHeader().setVisible(False)
        self.bus_table.setSortingEnabled(False)

        stats_box = QGroupBox("Status")
        side_layout.addWidget(stats_box)
        stats_layout = QGridLayout(stats_box)
        self.status_label = QLabel("getrennt")
        self.frame_count_label = QLabel("0")
        self.reg_count_label = QLabel("0")
        self.last_crc_label = QLabel("--")
        self.last_bus_label = QLabel("--")
        self.direction_label = QLabel("--")
        self.foreign_count_label = QLabel("0")
        stats_layout.addWidget(QLabel("Verbindung:"), 0, 0)
        stats_layout.addWidget(self.status_label, 0, 1)
        stats_layout.addWidget(QLabel("Frames:"), 1, 0)
        stats_layout.addWidget(self.frame_count_label, 1, 1)
        stats_layout.addWidget(QLabel("Register:"), 2, 0)
        stats_layout.addWidget(self.reg_count_label, 2, 1)
        stats_layout.addWidget(QLabel("Letzte CRC:"), 3, 0)
        stats_layout.addWidget(self.last_crc_label, 3, 1)
        stats_layout.addWidget(QLabel("Letzte Bus-Adresse:"), 4, 0)
        stats_layout.addWidget(self.last_bus_label, 4, 1)
        stats_layout.addWidget(QLabel("Richtung/Vermutung:"), 5, 0)
        stats_layout.addWidget(self.direction_label, 5, 1)
        stats_layout.addWidget(QLabel("Fremdframes:"), 6, 0)
        stats_layout.addWidget(self.foreign_count_label, 6, 1)
        side_layout.addStretch(1)

        self.log_text = QTextEdit()
        self.log_text.setObjectName("log_view")
        self.log_text.setReadOnly(True)
        if hasattr(self.log_text.document(), "setMaximumBlockCount"):
            self.log_text.document().setMaximumBlockCount(int(self.settings.get("max_log_lines", 3000)))
        splitter.addWidget(self.log_text)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([620, 240])
        self.log_text.setMinimumHeight(170)

        self.comm_settings_btn.clicked.connect(self.open_communication_settings)
        self.about_btn.clicked.connect(self.open_about_dialog)
        self.device_info_btn.clicked.connect(self.open_device_info_dialog)
        self.cloud_btn.clicked.connect(self.open_warmlink_cloud_dialog)
        self.cloud_quick_btn.clicked.connect(self.toggle_cloud_connection)
        self.connect_btn.clicked.connect(self.connect_to_device)
        self.disconnect_btn.clicked.connect(self.disconnect_from_device)
        self.write_dry_btn.clicked.connect(self.show_write_frame)
        self.write_send_btn.clicked.connect(self.send_write_frame)
        self.read_btn.clicked.connect(self.send_read_from_fields)
        self.manual_register_btn.clicked.connect(self.open_manual_register_dialog)
        self.display_fake_reboot_btn.clicked.connect(self.send_display_fake_reboot)
        self.display_sim_user_change_btn.clicked.connect(self.send_display_simulated_user_value_from_fields)
        self.display_sim_heat_btn.clicked.connect(lambda: self.send_display_simulated_mode(1))
        self.display_sim_cool_btn.clicked.connect(lambda: self.send_display_simulated_mode(2))
        self.display_sim_ww_btn.clicked.connect(lambda: self.send_display_simulated_mode(0))
        self.timer_editor_btn.clicked.connect(self.open_timer_editor)
        self.onoff_timer_btn.clicked.connect(self.open_onoff_timer_editor)
        self.init_read_btn.clicked.connect(self.send_init_reads)
        self.csv_logger_btn.clicked.connect(self.open_csv_logger)
        self.search_value_btn.clicked.connect(self.search_value_now)
        self.clear_search_btn.clicked.connect(self.clear_value_search)
        self.search_value_edit.returnPressed.connect(self.search_value_now)
        self.search_decoded_cb.stateChanged.connect(lambda _=None: self.search_value_now())
        self.search_tolerance_spin.valueChanged.connect(lambda _=None: self.search_value_now())
        self.name_search_btn.clicked.connect(self.search_name_now)
        self.clear_name_search_btn.clicked.connect(self.clear_name_search)
        self.name_search_edit.returnPressed.connect(self.search_name_now)
        self.known_only_cb.stateChanged.connect(lambda _=None: self.rebuild_table_filter())
        self.log_level_combo.currentIndexChanged.connect(lambda _=None: self._on_log_level_changed())
        self.clear_log_btn.clicked.connect(self.clear_log)
        self.clear_main_btn.clicked.connect(self.clear_main_window_values)
        self.contact_popup_btn.clicked.connect(self.open_contact_decoder)
        self.load_output_popup_btn.clicked.connect(self.open_load_output_decoder)
        self.system_io_popup_btn.clicked.connect(self.open_system_io_decoder)
        self.fault_popup_btn.clicked.connect(self.open_fault_decoder)
        self.sg_popup_btn.clicked.connect(self.open_sg_editor)
        self.wp_control_btn.clicked.connect(self.open_wp_control)
        self.at_comp_btn.clicked.connect(self.open_at_compensation)
        self.param_settings_btn.clicked.connect(self.open_parameter_settings)
        self.offline_browser_btn.clicked.connect(self.open_offline_browser)
        self.bus_popup_btn.clicked.connect(self.open_bus_addresses)
        self.dual_logger_btn.clicked.connect(self.open_dual_logger_dialog)
        self.warmlink_capture_btn.clicked.connect(self.open_warmlink_capture_dialog)
        self.backup_restore_btn.clicked.connect(self.open_backup_restore)
        self.register_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.register_table.customContextMenuRequested.connect(self.open_register_context_menu)

        self.frame_count = 0
        self._backend_changed()
        self._update_dual_logger_button_visibility()
        self._update_connection_button_icons()
        QTimer.singleShot(0, self._refresh_search_highlights)

    def _load_settings(self) -> dict:
        for path in (self.settings_path, getattr(self, "old_settings_path", "")):
            if path and os.path.exists(path):
                data = load_settings(path)
                if isinstance(data, dict):
                    data = ensure_defaults(data)
                    # Migrate the old flat profile before any unrelated setting
                    # rewrites the file in the per-backend format.
                    profiles = data.get("backend_settings")
                    if not isinstance(profiles, dict):
                        profiles = data["backend_settings"] = {}
                    backend = data.get("backend", "warmlink_raw" if APP_EDITION.upper() == "PRIVATE" else "standard_modbus")
                    if backend in BACKEND_DEFAULTS and not profiles.get(backend):
                        legacy = {key: data[key] for key in BACKEND_DEFAULTS[backend] if key in data}
                        if legacy:
                            profiles[backend] = legacy
                    return data
        return ensure_defaults({})

    def _settings_data_snapshot(self) -> dict:
        """Erzeugt die persistente Settings-Struktur.

        Wichtig: backend_settings wird direkt aus self.settings genommen. Dadurch
        werden Werte aus den Programm-Einstellungen nicht versehentlich wieder
        durch alte Hauptfenster-Felder überschrieben.
        """
        return {
            "backend": self.current_backend_key(),
            "backend_settings": self.settings.get("backend_settings", {}),
            "device_model": self.current_device_model(),
            "autoconnect_on_start": self.autoconnect_cb.isChecked(),
            "show_public_warning": bool(self.settings.get("show_public_warning", True)),
            "show_engineering_parameters": bool(
                self.settings.get("show_engineering_parameters", False)
            ),
            "theme": str(self.settings.get("theme", "system")),
            "update_asset_mode": str(self.settings.get("update_asset_mode", "auto")),
            "auto_read_init_on_startup": bool(self.settings.get("auto_read_init_on_startup", False)),
            "auto_poll_live_values": bool(self.settings.get("auto_poll_live_values", False)),
            "live_poll_interval_s": int(self.settings.get("live_poll_interval_s", 30)),
            "tab_auto_poll": bool(self.settings.get("tab_auto_poll", False)),
            "tab_poll_interval_s": int(self.settings.get("tab_poll_interval_s", 30)),
            "display_write_mode": str(self.settings.get("display_write_mode", "fc16")),
            "manual_register_dialog": self.settings.get("manual_register_dialog", {}),
            "show_dual_logger_button_display": bool(self.settings.get("show_dual_logger_button_display", False)),
            "log_level": int(self.settings.get("log_level", 2)),
            "udp_diagnostic": self.settings.get("udp_diagnostic", {}),
            "main_window": self.settings.get("main_window", {}),
            "main_table_column_widths": self.settings.get("main_table_column_widths", {}),
            "warmlink_cloud": self.settings.get("warmlink_cloud", {}),
            "warmlink_raw_capture": self.settings.get("warmlink_raw_capture", {}),
        }

    def _write_settings_file(self):
        data = save_settings(self.settings_path, self._settings_data_snapshot())
        self.settings.update(data)

    def _restore_main_window_size(self):
        cfg = self.settings.get("main_window", {})
        if not isinstance(cfg, dict):
            cfg = {}
        try:
            width = max(900, int(cfg.get("width", 1400) or 1400))
        except Exception:
            width = 1400
        try:
            height = max(600, int(cfg.get("height", 900) or 900))
        except Exception:
            height = 900
        self.settings["main_window"] = {
            "width": width,
            "height": height,
            "maximized": bool(cfg.get("maximized", False)),
        }
        if self.settings["main_window"]["maximized"]:
            QTimer.singleShot(0, self.showMaximized)
        else:
            self.resize(width, height)

    def _update_main_window_settings(self):
        maximized = bool(self.isMaximized())
        size_source = self.normalGeometry().size() if maximized and self.normalGeometry().isValid() else self.size()
        self.settings["main_window"] = {
            "width": max(900, int(size_source.width())),
            "height": max(600, int(size_source.height())),
            "maximized": maximized,
        }

    def current_device_model(self) -> str:
        dev = str(self.settings.get("device_model", DEFAULT_DEVICE_MODEL))
        # alte Testbezeichnung korrigieren: eine BlueLine GL8 gibt es nicht, nur BL8.
        if dev == "foxair_blue_gl8_1":
            dev = "foxair_blue_bl8_1"
            self.settings["device_model"] = dev
        if dev not in DEVICE_MODEL_LABELS:
            dev = DEFAULT_DEVICE_MODEL
        return dev

    def set_current_device_model(self, device_model: str, save: bool = True):
        dev = str(device_model or DEFAULT_DEVICE_MODEL)
        if dev == "foxair_blue_gl8_1":
            dev = "foxair_blue_bl8_1"
        if dev not in DEVICE_MODEL_LABELS:
            dev = DEFAULT_DEVICE_MODEL
        self.settings["device_model"] = dev
        if save:
            self._save_settings(sync_main_fields=False)
        label = DEVICE_MODEL_LABELS.get(dev, dev)
        self._log(f"Geräteauswahl für Defaultwerte: {label} ({DEVICE_MODEL_HINT})")
        if self.parameter_dialog is not None and self.parameter_dialog.isVisible():
            self.parameter_dialog.refresh_table()
        if self.offline_dialog is not None and self.offline_dialog.isVisible():
            self.offline_dialog.items = self.offline_dialog._collect_items()
            self.offline_dialog.refresh()

    def _save_settings(self, sync_main_fields: bool = True):
        try:
            if sync_main_fields:
                cfg = self._backend_settings(self.current_backend_key())
                self._set_backend_settings(
                    backend=self.current_backend_key(),
                    transport=str(cfg.get("transport", "tcp")),
                    host=self.host_edit.text().strip(),
                    port=int(self.port_edit.value()),
                    unit_id=int(self.unit_spin.value()),
                    display_translate=False,
                    serial_port=str(cfg.get("serial_port", "COM3")),
                    baudrate=int(cfg.get("baudrate", 9600)),
                    parity=str(cfg.get("parity", "N")),
                    bytesize=int(cfg.get("bytesize", 8)),
                    stopbits=float(cfg.get("stopbits", 1.0)),
                )
            self._write_settings_file()
        except PermissionError as exc:
            self._log(f"SETTINGS speichern fehlgeschlagen: {exc}")
            self._log(f"Hinweis: Einstellungsdatei liegt bei {self.settings_path}. Bitte Schreibrechte für diesen Ordner prüfen.")
        except Exception as exc:
            self._log(f"SETTINGS speichern fehlgeschlagen: {exc}")

    def _backend_settings(self, backend: str) -> dict:
        backend = backend if backend in BACKEND_LABELS else ("standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw")
        defaults = dict(BACKEND_DEFAULTS.get(backend, BACKEND_DEFAULTS["standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw"]))
        all_settings = self.settings.setdefault("backend_settings", {})
        saved = all_settings.get(backend, {})
        if not isinstance(saved, dict):
            saved = {}
        defaults.update(saved)
        allowed_transports = ("serial", "tcp", MODBUS_TCP) if backend == "standard_modbus" else ("serial", "tcp")
        if defaults["transport"] not in allowed_transports:
            defaults["transport"] = "tcp"
        if backend == "warmlink_raw":
            defaults["unit_id"] = DEFAULT_BUS_ADDR
        if backend == "display_modbus":
            defaults["display_translate_0x2000"] = False
        return defaults

    def _set_backend_settings(self, backend: str, transport: str, host: str, port: int, unit_id: int, display_translate: bool,
                              serial_port: str = "COM3", baudrate: int = 9600, parity: str = "N", bytesize: int = 8, stopbits: float = 1.0):
        backend = backend if backend in BACKEND_LABELS else "warmlink_raw"
        transport = transport if transport in ("tcp", "serial") or (backend == "standard_modbus" and transport == MODBUS_TCP) else "tcp"
        profiles = self.settings.setdefault("backend_settings", {})
        previous = self._backend_settings(backend)
        cfg = {
            "transport": transport,
            "host": str(host).strip(),
            "port": int(port),
            "serial_port": str(serial_port).strip() or "COM3",
            "baudrate": int(baudrate),
            "parity": str(parity or "N").upper()[0],
            "bytesize": int(bytesize),
            "stopbits": float(stopbits),
            "unit_id": DEFAULT_BUS_ADDR if backend == "warmlink_raw" else int(unit_id),
            "display_translate_0x2000": False,
        }
        if backend == "standard_modbus":
            alternate = previous.pop("alternate_transport_profile", None)
            if (previous.get("transport") == MODBUS_TCP) != (transport == MODBUS_TCP):
                alternate = previous
            if alternate:
                cfg["alternate_transport_profile"] = alternate
        profiles[backend] = cfg

    def apply_communication_settings(self, backend: str, save: bool = True):
        backend = backend if backend in BACKEND_LABELS else ("standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw")
        idx = self.backend_combo.findData(backend)
        if idx >= 0:
            self.backend_combo.setCurrentIndex(idx)
        cfg = self._backend_settings(backend)
        self.host_edit.setText(str(cfg.get("host", DEFAULT_HOST)))
        self.port_edit.setValue(int(cfg.get("port", DEFAULT_PORT)))
        self.unit_spin.setValue(int(cfg.get("unit_id", DEFAULT_BUS_ADDR)))
        self.display_translate_cb.setChecked(False)
        if hasattr(self, "write_bus_edit"):
            self.write_bus_edit.setText(f"0x{int(self.unit_spin.value()):02X}")
        self._update_comm_summary()
        if save:
            self._save_settings(sync_main_fields=False)
        self._log(f"Kommunikation eingestellt: {self._communication_summary_text()}")

    def open_communication_settings(self):
        dlg = CommunicationSettingsDialog(self)
        dlg.exec()

    def open_warmlink_capture_dialog(self):
        dialog = self.warmlink_capture_dialog
        if dialog is None:
            dialog = WarmlinkCaptureDialog(self)
            self.warmlink_capture_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        dialog.refresh_status()

    def _update_warmlink_capture_button(self):
        if not hasattr(self, "warmlink_capture_btn"):
            return
        cap = getattr(self, "warmlink_capture", None)
        status = cap.get_status() if cap is not None else None
        active = bool(status and status.active)
        firmware = active and str(self._capture_settings().get("mode", "normal")) == "firmware"
        self.warmlink_capture_btn.setText(
            "● Firmware-Capture AKTIV" if firmware else
            ("● Langzeit-Capture AKTIV" if active else "Langzeit-Capture ...")
        )
        self.warmlink_capture_btn.setStyleSheet(
            "QPushButton { border: 2px solid #2e9d55; color: #2e9d55; font-weight: bold; }" if active else ""
        )

    def _communication_summary_text(self) -> str:
        backend = self.current_backend_key()
        cfg = self._backend_settings(backend)
        parts = [self.current_backend_label()]
        if str(cfg.get("transport", "tcp")) == "serial":
            parts.append(f"{cfg.get('serial_port', 'COM3')} {int(cfg.get('baudrate', 9600))},{int(cfg.get('bytesize', 8))}{str(cfg.get('parity', 'N')).upper()[0]}{float(cfg.get('stopbits', 1.0)):g}")
        else:
            parts.append(f"{self.host_edit.text().strip()}:{int(self.port_edit.value())}")
        if backend in ("display_modbus", "standard_modbus"):
            parts.append(f"Unit {int(self.unit_spin.value())}")
        return " | ".join(parts)

    def _update_comm_summary(self):
        if not hasattr(self, "comm_summary_label"):
            return
        self.comm_summary_label.setText(self._communication_summary_text())


    def _apply_live_poll_timer_state(self):
        if not hasattr(self, "live_poll_timer"):
            return
        if bool(self.settings.get("auto_poll_live_values", False)) and self.connected and not self._is_firmware_capture_mode():
            interval_s = max(5, int(self.settings.get("live_poll_interval_s", 30)))
            self.live_poll_timer.start(interval_s * 1000)
            self._log(f"Livewerte-Auto-Poll aktiv: alle {interval_s} s (Registerblöcke 2001/2091)")
        else:
            self.live_poll_timer.stop()
            self.live_poll_next.stop()

    def _live_poll_tick(self):
        if not self.connected or not self.worker:
            if hasattr(self, "live_poll_timer"):
                self.live_poll_timer.stop()
            return
        if self._is_firmware_capture_mode():
            return
        if not self.live_poll_next.isActive():
            self._live_poll_read(2001, "Auto-Poll Start")

    def _live_poll_read(self, address, label):
        requested_unit = DEFAULT_BUS_ADDR
        if self.current_backend_key() == "display_modbus":
            try:
                requested_unit = self._parse_int_text(self.write_bus_edit.text())
            except (TypeError, ValueError):
                pass
        wire_unit = self._wire_slave_addr(requested_unit)
        # An RTU response carries neither a start address nor a transaction ID.
        if self.init_read_active or any(r["slave_addr"] == wire_unit and r["quantity"] == 90
                                        for r in self.pending_read_requests):
            return
        self.send_read_request(address, 90, slave_addr=requested_unit, label=label)

    def _live_poll_read_next(self):
        if (self.live_poll_timer.isActive() and self.connected and self.worker
                and not self._is_firmware_capture_mode()):
            self._live_poll_read(2091, "Auto-Poll Status")

    def _display_parts_for_register(self, reg_no: int, fallback_name: str = "") -> tuple[str, str, str]:
        data = getattr(self, "register_defs", {}).get(str(int(reg_no)), {})
        display_map = getattr(self, "display_regmap", None)
        if not data and display_map is not None:
            data = display_map.get(int(reg_no)).metadata or {}
        if isinstance(data, dict):
            block, code, clean = register_meta_parts(data)
            if code or block or clean:
                return block, code, clean
        ota_code, ota_name = ota_table_display_parts(int(reg_no))
        if ota_code or ota_name:
            block = "Board-Geräteinfo" if ota_code.startswith("BOARD ") else "Firmware-Update"
            return block, ota_code, ota_name
        return register_block_and_clean_name(fallback_name)

    def _code_for_register(self, reg_no: int) -> str:
        block, code, _clean = self._display_parts_for_register(int(reg_no), "")
        return code or block

    def _name_for_register(self, reg_no: int, fallback_name: str = "") -> str:
        _block, _code, clean = self._display_parts_for_register(int(reg_no), fallback_name)
        return clean or fallback_name

    def _unit_for_register(self, reg_no: int) -> str:
        data = getattr(self, "register_defs", {}).get(str(int(reg_no)), {})
        display_map = getattr(self, "display_regmap", None)
        if not data and display_map is not None:
            data = display_map.get(int(reg_no)).metadata or {}
        if isinstance(data, dict):
            return str(data.get("unit", "") or "").strip()
        return ""

    @staticmethod
    def _decode_printable_ascii_word(raw_value: int) -> str:
        """Dekodiert ein 16-Bit-Big-Endian-Wort byteweise als druckbares ASCII."""
        raw = int(raw_value) & 0xFFFF
        chars: list[str] = []
        for ch in ((raw >> 8) & 0xFF, raw & 0xFF):
            if ch in (0x00, 0xFF):
                continue
            if 32 <= ch <= 126:
                chars.append(chr(ch))
        return "".join(chars)

    @staticmethod
    def _is_ascii_block_header_register(reg_no: int) -> bool:
        reg_no = int(reg_no)
        return any(
            start <= reg_no <= end
            for start, end in (
                (200, 205),
                (1001, 1007),
                (1091, 1096),
                (1181, 1186),
                (1271, 1276),
                (1361, 1366),
                (1451, 1456),
                (2001, 2006),
                (2091, 2096),
            )
        )

    def _register_info_for_value(self, reg: DecodedRegister):
        display_map = getattr(self, "display_regmap", None)
        if display_map is not None and (
            (is_virtual_register(reg.reg) and int(reg.slave_addr) == 1)
            or (int(reg.slave_addr) in (2, 3) and int(reg.reg) in display_map.items)
        ):
            return display_map.get(int(reg.reg))
        return self.regmap.get(int(reg.reg))

    def _display_value_for_main_table(self, reg: DecodedRegister) -> str:
        if int(getattr(reg, "slave_addr", -1)) == 0xC1 and int(getattr(reg, "frame_type", -1)) == 0xC10D:
            # getDataByCode already returns an engineering value.
            return str(reg.display_value)
        if self._is_ascii_block_header_register(int(reg.reg)):
            ascii_text = self._decode_printable_ascii_word(int(reg.raw_value))
            return ascii_text or "Reserve"
        info = self._register_info_for_value(reg)
        unit = self._unit_for_register(int(reg.reg))
        rules = (info.metadata or {}).get("availability", {})
        dependencies = set().union(*(rules.get(key, {}) for key in (
            "requires", "fault_bits", "engineering_baseline_min")))
        context = {}
        for address in map(int, dependencies):
            other = self.latest_regs.get(address)
            if (other is not None and other.local_raw_value is not None and other.slave_addr == reg.slave_addr
                    and abs(other.timestamp - reg.timestamp) <= 120):
                context[address] = other.local_raw_value
        return format_register_value(reg.raw_value, info, context, unit=unit)

    def _refresh_audited_diagnostics(self, registers):
        received = {str(reg.reg) for reg in registers}
        if not received.intersection({"1036", "1069", "1387", "2086", "2088", "2179"}):
            return
        for address in (2068, 2160, 2161, 2162, 2178, 2179, 2180):
            reg = self.latest_regs.get(address)
            row = self.table_rows.get(address)
            if reg is None or reg.local_raw_value is None or row is None:
                continue
            item = self.register_table.item(row, 7)
            if item is not None:
                value = self._display_value_for_main_table(reg)
                item.setText(value)
                definition = self.register_defs.get(str(address), {})
                item.setToolTip(f"{value}\n{definition.get('description', '')}")

    def _display_value_with_register_unit(self, reg_no: int, display_value: str) -> str:
        unit = self._unit_for_register(int(reg_no))
        text = str(display_value)
        if not unit:
            return text

        known_units = (
            "m³/h",
            "kW/h",
            "days",
            "kWh",
            "rpm",
            "bar",
            "°C",
            "kW",
            "COP",
            "K",
            "%",
            "A",
            "V",
            "W",
            "Hz",
            "min",
            "s",
            "h",
            "N",
        )
        suffix_match = re.search(
            rf"(^|\s)({'|'.join(re.escape(suffix) for suffix in known_units)})$",
            text,
        )
        if suffix_match:
            display_unit = suffix_match.group(2)
            if display_unit != unit:
                self._log(
                    f"Einheit nicht angehängt, display_value enthält bereits Einheit: "
                    f"reg={int(reg_no)}, display_value={text!r}, register_unit={unit!r}",
                    level=7,
                )
            return text
        return f"{text} {unit}".strip()




    def check_for_updates_on_startup(self):
        self.check_for_updates(silent_no_update=True)

    def check_for_updates(self, silent_no_update: bool = False):
        if self.update_thread is not None:
            if not silent_no_update:
                QMessageBox.information(self, "Update", "Update-Prüfung läuft bereits.")
            return
        self.update_check_silent_no_update = bool(silent_no_update)
        if hasattr(self, "update_check_btn"):
            self.update_check_btn.setEnabled(False)
            self.update_check_btn.setText("prüfe ...")
        self._log(f"Update-Prüfung: {UPDATE_REPO} Releases ...")

        self.update_thread = QThread(self)
        self.update_worker = UpdateCheckWorker(APP_VERSION)
        self.update_worker.moveToThread(self.update_thread)
        self.update_thread.started.connect(self.update_worker.run)
        self.update_worker.result.connect(self._update_check_finished)
        self.update_worker.error.connect(self._update_check_error)
        self.update_worker.finished.connect(self.update_thread.quit)
        self.update_worker.finished.connect(self.update_worker.deleteLater)
        self.update_thread.finished.connect(self._update_check_cleanup)
        self.update_thread.start()

    def _detect_installation_kind(self) -> str:
        """Best effort: setup/portable erkennen. Manuell über Einstellungen übersteuerbar."""
        if getattr(sys, "frozen", False):
            exe_dir = os.path.abspath(os.path.dirname(sys.executable)).lower()
            program_files = [os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("LOCALAPPDATA", "")]
            for root in program_files:
                root = os.path.abspath(root).lower() if root else ""
                if root and exe_dir.startswith(root.lower()):
                    return "setup"
        return "portable"

    def _select_update_asset(self, assets: list) -> Optional[dict]:
        valid = []
        for a in assets or []:
            if not isinstance(a, dict):
                continue
            name = str(a.get("name", "")).lower()
            dl = str(a.get("browser_download_url") or a.get("url") or "").strip()
            if not dl or "source" in name or name.endswith(".txt"):
                continue
            valid.append(a)
        mode = str(self.settings.get("update_asset_mode", "auto")).lower()
        if mode == "auto":
            mode = self._detect_installation_kind()
        def has(asset: dict, word: str) -> bool:
            return word in str(asset.get("name", "")).lower()
        if mode == "setup":
            preferred = next((a for a in valid if has(a, "setup") or has(a, "installer")), None)
            if preferred:
                return preferred
        if mode == "portable":
            preferred = next((a for a in valid if has(a, "portable")), None)
            if preferred:
                return preferred
        return next((a for a in valid if not has(a, "source")), None)

    @Slot(dict)
    def _update_check_finished(self, info: dict):
        tag = str(info.get("tag") or "").strip()
        url = str(info.get("html_url") or UPDATE_RELEASES_URL).strip()
        assets = info.get("assets") if isinstance(info.get("assets"), list) else []
        current = parse_version_tuple(APP_VERSION)
        latest = parse_version_tuple(tag)

        primary_asset = self._select_update_asset(assets)
        primary_url = str((primary_asset or {}).get("browser_download_url") or (primary_asset or {}).get("url") or url)

        if latest > current:
            asset_lines = []
            for a in assets[:6]:
                asset_lines.append(f"- {a.get('name')}")
            asset_text = "\n".join(asset_lines) if asset_lines else "Keine Assets gefunden. Release-Seite öffnen."
            box = QMessageBox(self)
            box.setWindowTitle("Update verfügbar")
            box.setIcon(QMessageBox.Information)
            box.setText(f"Neue Version verfügbar: {tag}\nAktuell installiert: V{APP_VERSION}")
            box.setInformativeText(f"Download/Release:\n{asset_text}")
            open_btn = box.addButton("Download öffnen", QMessageBox.AcceptRole)
            box.addButton("Später", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() == open_btn:
                open_update_url(primary_url)
            self._log(f"Update verfügbar: {tag} ({url})")
        else:
            if not getattr(self, "update_check_silent_no_update", False):
                QMessageBox.information(self, "Update", f"Keine neuere Version gefunden.\nAktuell: V{APP_VERSION}\nGitHub: {tag or 'unbekannt'}")
            self._log(f"Update-Prüfung: keine neuere Version gefunden ({tag or 'unbekannt'}).")

    @Slot(str)
    def _update_check_error(self, message: str):
        if not getattr(self, "update_check_silent_no_update", False):
            QMessageBox.warning(self, "Update-Prüfung fehlgeschlagen", f"GitHub konnte nicht geprüft werden.\n\n{message}")
        self._log(f"Update-Prüfung fehlgeschlagen: {message}")

    def _update_check_cleanup(self):
        self.update_thread = None
        self.update_worker = None
        self.update_check_silent_no_update = False
        if hasattr(self, "update_check_btn"):
            self.update_check_btn.setEnabled(True)
            self.update_check_btn.setText("Update prüfen ...")

    def current_log_level(self) -> int:
        try:
            if hasattr(self, "log_level_combo"):
                return int(self.log_level_combo.currentData() or 2)
        except Exception:
            pass
        try:
            return int(self.settings.get("log_level", 2))
        except Exception:
            return 2

    def _infer_log_level(self, text: str) -> int:
        """Ordnet bestehende Logtexte in Level 1..7 ein.

        fix7-Ziel: Level 4 soll fuer Chat-Diagnose reichen, aber ohne
        Fremdframe-/RAW-/Nullblock-Spam. Rohbytes, TX und lange Wertebloecke
        wandern nach Level 6; reine Busbeobachtung nach Level 5.
        """
        t = str(text or "")
        u = t.upper()

        # Immer wichtig / ruhig sichtbar.
        if any(k in u for k in ("FEHLER", "ERROR", "WARN", "FEHLGESCHLAGEN", "ABBRUCH", "ABGEBROCHEN", "TIMEOUT")):
            return 1
        if t.startswith("REG ") or t.startswith("DREG "):
            return 1
        if any(k in u for k in ("ERFOLGREICH", "ÜBERNOMMEN", "UEBERNOMMEN", "GEÄNDERT", "GEAENDERT")):
            return 1

        # Explizite Roh-/Trace-Daten zuerst nach oben ziehen, auch wenn darin
        # z. B. FC16, DISPLAY-HMI oder FREMD-FRAME vorkommt.
        if t.startswith("RX ") or "RAW=" in u or "TX=" in u or "ROHDATEN" in u:
            return 6
        if "SENDEWARTESCHLANGE" in u or "WRITE GESENDET" in u or "BLOCKWRITE WIRD GESENDET" in u:
            return 6
        if "PASSIVE WERTE" in u or "READ WERTE:" in u:
            return 6

        # Bedienung, Verbindung, allgemeiner Status.
        if any(k in u for k in ("VERBINDE", "VERBUNDEN", "GETRENNT", "AUTOCONNECT", "CACHE", "BENUTZERDATEN", "REGISTER-MAPPING", "DISPLAY-DIAGNOSE-MAPPING", "LOG GELEERT", "HAUPTFENSTER GELEERT", "UPDATE", "POPUP", "BITTE WARTEN", "KOMMUNIKATION EINGESTELLT", "LOG-LEVEL GESETZT")):
            return 2

        # Schreib-/Timer-Diagnose: wichtig fuer normale Chat-Analyse.
        if any(k in u for k in ("TIMER", "SG READY", "AT-KOMP", "WP EIN/AUS", "SILENT", "PARAMETERWRITE", "WRITE/ACK", "WRITE/ECHO", "0BC3", "ACK", "FC16 WIRD GESENDET", "FC06 WIRD GESENDET", "BEDIENWERT", "USERWERT", "DISPLAY-INIT", "REBOOT FAKE")):
            return 3

        # Level 4: bestaetigende Diagnose ohne volle Rohdaten.
        if any(k in u for k in ("READ/RESPONSE PASST ZU ANFRAGE", "DREG ", "DISPLAY-HMI DIFF", "DISPLAY-HMI SNAPSHOT", "DISPLAY-HMI DISPLAY-PARAMETERPAKET", "BEKANNTES 10XX", "BEKANNTES 11XX", "BEKANNTES 12XX", "BEKANNTES 13XX", "BEKANNTES 14XX", "BEKANNTES 15XX", "KANDIDAT ISTMODUS", "VALIDIERT")):
            return 4

        # Level 5: Bus-/Read-Beobachtung, Fremdteilnehmer, passive Zuordnung.
        if any(k in u for k in ("READ/REQUEST", "READ/RESPONSE", "PASSIVE RESPONSE", "PAKETBLOCK", "FREMD-FRAME", "BUS NEU", "BUS=0X", "VERMUTUNG=", "ROHSTATUS", "DISPLAY-HMI", "WARMLINK/WP PAKETTEST")):
            return 5

        # Level 6: sonstige Queue/TX/lokale Worker-Details.
        if any(k in u for k in (" GESENDET", "SERIAL RX", "QUEUE", "TRACE")):
            return 6

        return 2

    def _enable_touch_scrolling_for_table(self, table: QTableWidget) -> None:
        """Enable native touch panning for table viewports without changing mouse behavior."""
        try:
            table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
            table.viewport().setAttribute(Qt.WA_AcceptTouchEvents, True)
            QScroller.grabGesture(table.viewport(), QScroller.TouchGesture)
        except Exception as exc:
            if hasattr(self, "log_text"):
                self._log(f"Touch-Scrolling konnte nicht aktiviert werden: {exc}", level=4)

    def _should_log_message(self, text: str, level: Optional[int] = None, force: bool = False) -> bool:
        if force:
            return True
        needed = int(level) if level is not None else self._infer_log_level(str(text))
        return int(needed) <= int(self.current_log_level())

    def _log(self, text: str, level: Optional[int] = None, force: bool = False):
        if not self._should_log_message(str(text), level=level, force=force):
            return
        stamp = time.strftime("%H:%M:%S")
        self.log_text.append(f"[{stamp}] {text}")
        self._trim_gui_log()

    def _trim_gui_log(self):
        max_lines = int(self.settings.get("max_log_lines", 3000)) if hasattr(self, "settings") else 3000
        doc = self.log_text.document()
        if hasattr(doc, "setMaximumBlockCount"):
            if int(doc.maximumBlockCount()) != max_lines:
                doc.setMaximumBlockCount(max_lines)
            return
        overflow = doc.blockCount() - max_lines
        if overflow <= 0:
            return
        cursor = self.log_text.textCursor()
        cursor.movePosition(cursor.Start)
        for _ in range(min(overflow, 500)):
            cursor.select(cursor.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()

    def _log_throttled(
        self,
        throttle_key: tuple[Any, ...],
        text: str,
        *,
        summary_text: Optional[str] = None,
        level: Optional[int] = None,
        interval_s: float = 1.0,
        reset_s: float = 3.0,
        force: bool = False,
    ):
        """Loggt die erste Zeile sofort und fasst schnelle Wiederholungen zusammen.

        Die Bus-/Frame-Verarbeitung selbst bleibt unveraendert; nur die
        Textausgabe wird gedrosselt. Dadurch gehen keine Werte verloren, aber
        Poll-Stuerme wie 0x02/3001 blockieren die GUI nicht mehr mit Log-Spam.
        """
        text = str(text)
        if not self._should_log_message(text, level=level, force=force):
            return

        now = time.monotonic()
        state = self.log_throttle_state.get(throttle_key)
        if not state or now - float(state.get("last_seen", 0.0)) > reset_s:
            self.log_throttle_state[throttle_key] = {
                "first_seen": now,
                "last_seen": now,
                "last_summary": now,
                "suppressed": 0,
                "summary": summary_text or text,
            }
            self._log(text, level=level, force=True)
            return

        state["last_seen"] = now
        state["suppressed"] = int(state.get("suppressed", 0)) + 1
        if now - float(state.get("last_summary", 0.0)) >= interval_s:
            suppressed = int(state.get("suppressed", 0))
            elapsed = max(0.1, now - float(state.get("first_seen", now)))
            summary = str(state.get("summary") or summary_text or text)
            self._log(f"{summary} - wiederholt {suppressed}x in {elapsed:.1f}s", level=level, force=True)
            state["first_seen"] = now
            state["last_summary"] = now
            state["suppressed"] = 0

    def _on_log_level_changed(self):
        try:
            level = int(self.log_level_combo.currentData() or 2)
        except Exception:
            level = 2
        self.settings["log_level"] = level
        try:
            self._save_settings(sync_main_fields=False)
        except Exception:
            pass
        label = self.log_level_combo.currentText() if hasattr(self, "log_level_combo") else str(level)
        self._log(f"Log-Level gesetzt: {label}", force=True)

    def clear_log(self):
        self.log_text.clear()
        self._log("Log geleert. Registerwerte unverändert.")

    def clear_main_window_values(self):
        """Nur die Haupt-Registeransicht leeren, ohne Log oder Verbindung anzufassen."""
        old_count = len(self.last_values)
        self.register_table.setSortingEnabled(False)
        self.register_table.setUpdatesEnabled(False)
        try:
            self.register_table.setRowCount(0)
            self.table_rows.clear()
            self.latest_regs.clear()
            self.last_values.clear()
            self.previous_value_texts.clear()
            self.register_change_highlights.clear()
            self.cloud_previous_value_by_reg.clear()
            self.cloud_change_highlights.clear()
            self.register_flash_tokens.clear()
            self.register_flash_colors.clear()
            self.cloud_overlay_by_reg.clear()
            self.cloud_last_rows.clear()
            self.last_contact_value = None
            self.last_load_output_value = None
            self._update_contact_table(None)
            self._update_load_output_decoder(None)
            if self.system_io_dialog is not None and self.system_io_dialog.isVisible():
                self.system_io_dialog.clear_values("Hauptfenster geleert.")
            self._update_fault_button_style()
            if self.value_search_target is not None:
                self.value_search_matches = []
                self._refresh_search_highlights()
            if self.name_search_edit.text().strip():
                self.name_search_matches = []
            self.reg_count_label.setText("0")
        finally:
            self.register_table.setUpdatesEnabled(True)
        self._log(f"Hauptfenster geleert: {old_count} Registerwert(e) entfernt. Log und Verbindung unverändert.")

    def _parse_int_text(self, text: str) -> int:
        text = str(text).strip().replace("_", "")
        if not text:
            raise ValueError("Leere Eingabe")
        # Erlaubt neben Dezimal und 0x... auch DWIN/ASM-Schreibweise wie 0BC3H oder 5112H.
        # Wichtig fuer Display-Diagnose: 5112H ist 0x5112 / dez. 20754, nicht dezimal 5112.
        sign = 1
        if text[0] in "+-":
            if text[0] == "-":
                sign = -1
            text = text[1:].strip()
        lower = text.lower()
        if lower.endswith("h"):
            return sign * int(text[:-1], 16)
        if lower.startswith("0x"):
            return sign * int(text, 16)
        if any(c in "abcdefABCDEF" for c in text):
            return sign * int(text, 16)
        return sign * int(text, 10)

    def _write_scale_for_dtype(self, dtype: str) -> Decimal | None:
        dtype = (dtype or "RAW").upper()
        if dtype in ("TEMP", "TEMP1", "DIGI5", "POWER_KW_X10", "KW_X10", "BAR_X10", "PRESSURE_BAR_X10", "FLOW_M3H_X10", "FLOW_X10", "AMP_X10", "CURRENT_A_X10"):
            return Decimal("10")
        if dtype in ("TEMP05", "TEMP_0_5", "STEP_0_5C", "AMP_X2", "CURRENT_A_X2"):
            return Decimal("2")
        if dtype in ("FLOW_M3H_X100", "FLOW_X100", "COP_X100", "COP100", "DIGI19"):
            return Decimal("100")
        if dtype == "DIGI6":
            return Decimal("1000")
        if dtype == "DIGI4":
            return Decimal("5")
        return None

    def _write_scale_hint(self, reg_no: int) -> str:
        info = self.regmap.get(int(reg_no))
        dtype = info.dtype if info else "RAW"
        scale = self._write_scale_for_dtype(dtype)
        if scale is None:
            return ""
        if info and (info.metadata or {}).get("unit") == "K":
            return "Temperaturdifferenz in K"
        return f"{dtype}: Benutzerwert, raw×{scale}"

    def _parse_decimal_text(self, text: str) -> Decimal:
        original = str(text).strip()
        normalized = original.replace("_", "").replace(",", ".")
        if not normalized:
            raise ValueError("Leere Eingabe")
        try:
            return Decimal(normalized)
        except InvalidOperation as exc:
            raise ValueError(f"Ungültiger Zahlenwert: {original}") from exc

    def parse_register_write_value(self, reg_no: int, text: str, *, raw: bool = False) -> int:
        """Parst Schreibwerte aus Register-Kontexten.

        Standard ist der Benutzerwert des bekannten Registertyps (z. B. TEMP1:
        1,5 °C -> raw 15). Explizite Raw-Schreibpfade rufen diese Methode mit
        raw=True auf oder verwenden weiterhin _parse_int_text().
        """
        info = self.regmap.get(int(reg_no))
        if raw:
            return validate_register_write_value(self._parse_int_text(text), info)
        dtype = info.dtype if info else "RAW"
        scale = self._write_scale_for_dtype(dtype)
        if scale is None:
            try:
                raw_value = self._parse_int_text(text)
            except ValueError as exc:
                original = str(text).strip()
                if "," in original or "." in original:
                    raise ValueError(f"Ungültiger Zahlenwert: {original}") from exc
                raise
        else:
            dec = self._parse_decimal_text(text)
            scaled = dec * scale
            rounded = scaled.to_integral_value(rounding=ROUND_HALF_UP)
            if (info.metadata or {}).get("write_max") is not None and (not scaled.is_finite() or scaled != rounded):
                raise ValueError("Wert liegt zwischen zwei unterstützten Schritten.")
            raw_value = int(rounded)
        return validate_register_write_value(raw_value, info)

    def _display_write_input_for_register(self, reg_no: int, raw_value: int) -> str:
        info = self.regmap.get(int(reg_no))
        dtype = info.dtype if info else "RAW"
        if self._write_scale_for_dtype(dtype) is None:
            return str(int(raw_value) & 0xFFFF)
        value = numeric_value_by_type(int(raw_value) & 0xFFFF, dtype)
        return f"{value:.3f}".rstrip("0").rstrip(".")

    def current_backend_key(self) -> str:
        if hasattr(self, "backend_combo"):
            return str(self.backend_combo.currentData() or "warmlink_raw")
        return "standard_modbus" if APP_EDITION.upper() == "PUBLIC" else "warmlink_raw"

    def current_backend_label(self) -> str:
        if self._native_modbus_tcp():
            return "Modbus TCP"
        if hasattr(self, "backend_combo"):
            return str(self.backend_combo.currentText())
        return "Warmlink RAW TCP"

    def current_unit_id(self) -> int:
        try:
            return int(self.unit_spin.value())
        except Exception:
            return DEFAULT_BUS_ADDR

    def _translate_register_for_backend(self, addr: int) -> tuple[int, str]:
        # Display-Modbus: keine automatische +0x2000-Übersetzung mehr.
        # DWIN/XRAM-Adressen bitte direkt eingeben, z.B. 0x0BC3 oder 0x5112.
        return int(addr), ""

    def _wire_slave_addr(self, requested: Optional[int] = None) -> int:
        backend = self.current_backend_key()
        if backend == "display_modbus":
            # Display/HMI-Bus: Standard ist die Unit aus den Einstellungen (meist 3).
            # Für manuelle Diagnose im Lesen/Schreiben-Feld muss eine abweichende
            # Busadresse aber wirklich verwendet werden. Bisher wurde hier immer
            # die Einstellungs-Unit genommen, dadurch gingen Tests auf 4/5/6
            # trotzdem an 3. Andere Backends bleiben unverändert.
            if requested is not None and int(requested) != DEFAULT_BUS_ADDR:
                return int(requested)
            return self.current_unit_id()
        if backend == "standard_modbus":
            return self.current_unit_id()
        return int(requested if requested is not None else DEFAULT_BUS_ADDR)

    def _display_write_mode(self) -> str:
        # V0.2.41 fix7: Für den Display-Modus ist FC16-Single-Register der
        # normale Schreibmodus. FC06 bleibt nur noch in altem Settingbestand
        # erhalten, wird aber nicht mehr aktiv benutzt. Spezialpfade/Fallbacks
        # haben eigene explizite Logik.
        return "fc16"

    def _write_single_for_backend(self) -> bool:
        backend = self.current_backend_key()
        if backend == "display_modbus":
            return self._display_write_mode() == "fc06"
        return backend == "standard_modbus"

    def _native_modbus_tcp(self):
        return (self.current_backend_key() == "standard_modbus"
                and self._backend_settings("standard_modbus").get("transport") == MODBUS_TCP)

    def _build_write_frame_for_backend(self, addr: int, value: int, slave_addr: int) -> tuple[bytes, int, int, str, str]:
        wire_slave = self._wire_slave_addr(slave_addr)
        wire_addr, note = self._translate_register_for_backend(addr)
        if self._write_single_for_backend():
            frame, function = build_write_single_frame(wire_addr, value, slave_addr=wire_slave), "FC06"
        else:
            frame, function = build_write_frame(wire_addr, value, slave_addr=wire_slave), "FC16"
        if self._native_modbus_tcp():
            frame, note = encode_adu(frame, 0), "MBAP-Vorschau mit Transaktion 0"
        return frame, wire_addr, wire_slave, note, function

    def _build_read_frame_for_backend(self, addr: int, quantity: int, slave_addr: int) -> tuple[bytes, int, int, str]:
        wire_slave = self._wire_slave_addr(slave_addr)
        wire_addr, note = self._translate_register_for_backend(addr)
        frame = build_read_frame(wire_addr, quantity, slave_addr=wire_slave)
        if self._native_modbus_tcp():
            frame, note = encode_adu(frame, 0), "MBAP-Vorschau mit Transaktion 0"
        return frame, wire_addr, wire_slave, note

    def _backend_changed(self):
        self._warmlink_recovery_error = ""
        if self._warmlink_recovery is not None:
            self.disconnect_from_device()
        # Kompatibilitätsmethode für alte Signalpfade; Werte werden jetzt über das Kommunikations-Popup gesetzt.
        if hasattr(self, "write_bus_edit"):
            self.write_bus_edit.setText(f"0x{int(self.unit_spin.value()):02X}")
        # Fix34: Beim Wechsel von Display auf Warmlink/Standard darf ein alter
        # Display-INIT/DisplayWorker-Zustand den Init-Button nicht dauerhaft sperren.
        if self.current_backend_key() != "display_modbus":
            self.display_fake_reboot_state = {}
            self.display_init_progress_active = False
            self.display_init_progress_busy_state = False
            self.display_init_progress_text = "Bereit"
            if hasattr(self, "init_progress_bar"):
                self.init_progress_bar.setRange(0, 100)
                self.init_progress_bar.setValue(0)
                self._set_init_progress_text("Bereit")
        if self.current_backend_key() != "display_modbus" and bool(getattr(self, "display_aux_takeover_active", False)):
            try:
                dlg = getattr(self, "dual_logger_dialog", None)
                if dlg is not None:
                    dlg.stop()
            except Exception as exc:
                self._log(f"DisplayWorker Stop bei Backendwechsel fehlgeschlagen: {exc}")
            self.display_aux_takeover_active = False
        self._update_init_read_button_state()
        self._update_comm_summary()
        self._update_dual_logger_button_visibility()
        self._refresh_search_highlights()

    def _init_read_progress_counts(self) -> tuple[int, int, bool]:
        backend = self.current_backend_key()
        if backend == "standard_modbus":
            ctrl = getattr(self, "standard_modbus_init_controller", None)
            total = len(STANDARD_MODBUS_INIT_BLOCKS)
            if ctrl is not None and bool(getattr(ctrl, "active", False)):
                remaining = len(getattr(ctrl, "queue", []) or []) + (1 if getattr(ctrl, "current", None) is not None else 0) + len(getattr(ctrl, "retry_items", []) or [])
                return max(0, total - remaining), total, True
            return total if bool(getattr(self, "init_read_active", False)) else 0, total, False
        if backend == "display_modbus":
            if bool(getattr(getattr(self, "display_fake_reboot_state", {}), "get", lambda _k, _d=None: _d)("active", False)):
                attempt = int(self.display_fake_reboot_state.get("attempt", 0) or 0)
                max_attempts = int(self.display_fake_reboot_state.get("max_attempts", 3) or 3)
                return max(0, min(attempt, max_attempts)), max_attempts, True
            dlg = getattr(self, "dual_logger_dialog", None)
            total = len(DISPLAY_KNOWN_PACKET_READS)
            active = bool(dlg is not None and getattr(dlg, "display_known_init_active", False))
            if active:
                progress_total = int(getattr(dlg, "display_known_init_progress_total", total) or total)
                progress_done = int(getattr(dlg, "display_known_init_progress_done", 0) or 0)
                return min(progress_done, progress_total), progress_total, True
            return 0, total, False
        ctrl = getattr(self, "warmlink_init_controller", None)
        total = len(WARMLINK_INIT_BLOCKS)
        if ctrl is not None and bool(getattr(ctrl, "active", False)):
            remaining = len(getattr(ctrl, "queue", []) or []) + (1 if getattr(ctrl, "current", None) is not None else 0) + len(getattr(ctrl, "retry_items", []) or [])
            return max(0, total - remaining), total, True
        return total if bool(getattr(self, "init_read_active", False)) else 0, total, False

    def _set_init_progress_text(self, text: str) -> None:
        text = str(text or "Bereit")
        if hasattr(self, "init_progress_bar"):
            self.init_progress_bar.setTextVisible(True)
            self.init_progress_bar.setFormat(text)
        if hasattr(self, "status_label"):
            recovery_text = ("LTE: Verbindung wird wiederhergestellt …"
                             if getattr(self, "_warmlink_recovery", None) is not None else "")
            self.status_label.setText(getattr(self, "_warmlink_recovery_error", "") or recovery_text or text)

    def _compact_init_progress_format(self, done: int | None = None, total: int | None = None, fallback: str = "") -> str:
        if done is not None and total is not None:
            return f"{max(0, int(done))}/{max(1, int(total))} Schritte"
        return str(fallback or "warte...")


    def _display_reboot_progress(self, text: str, *, busy: bool = False, done: int | None = None, total: int | None = None, finished: bool = False, failed: bool = False) -> None:
        if not hasattr(self, "init_progress_bar"):
            return
        self.display_init_progress_text = str(text or "Display: läuft ...")
        self.display_init_progress_active = not finished
        self.display_init_progress_busy_state = bool(busy)
        self.init_progress_bar.setTextVisible(True)
        if busy:
            self.init_progress_bar.setRange(0, 0)
        else:
            total_value = max(1, int(total if total is not None else 3))
            done_value = total_value if finished and not failed else max(0, min(int(done if done is not None else 0), total_value))
            self.init_progress_bar.setRange(0, total_value)
            self.init_progress_bar.setValue(done_value)
        self._set_init_progress_text(self.display_init_progress_text)
        self._update_init_read_button_state()

    def _display_reboot_finish(self, text: str, *, failed: bool = False) -> None:
        state = self.display_fake_reboot_state
        fresh = self._display_reboot_fresh_param_blocks(float(state.get("packets_since", state.get("started", time.monotonic()))))
        received = [start for start in REQUIRED_PARAMETER_PACKETS if start in fresh]
        missing = [start for start in REQUIRED_PARAMETER_PACKETS if start not in fresh]
        self.display_last_sync_result = {
            "complete": not failed and not missing,
            "received": received, "missing": missing,
            "optional_received": [start for start in OPTIONAL_PARAMETER_PACKETS if start in fresh],
        }
        self._display_reboot_progress(text, busy=False, done=len(received), total=len(REQUIRED_PARAMETER_PACKETS), finished=True, failed=failed)
        self.display_init_progress_active = False
        self.display_init_progress_busy_state = False
        self._update_init_read_button_state()

    def display_init_progress_changed(self, done: int, total: int, text: str):
        if not hasattr(self, "init_progress_bar"):
            return
        total = max(1, int(total))
        done = max(0, min(int(done), total))
        self.display_init_progress_text = str(text)
        self.display_init_progress_active = True
        self.display_init_progress_busy_state = False
        self.init_progress_bar.setTextVisible(True)
        self.init_progress_bar.setRange(0, total)
        self.init_progress_bar.setValue(done)
        self._set_init_progress_text(self._compact_init_progress_format(done, total, self.display_init_progress_text))
        self._log(f"Display-Abfrage Progress: {done}/{total} - {text}", level=5)

    def display_init_progress_busy(self, text: str):
        if not hasattr(self, "init_progress_bar"):
            return
        self.display_init_progress_text = str(text)
        self.display_init_progress_active = True
        self.display_init_progress_busy_state = True
        self.init_progress_bar.setTextVisible(True)
        self.init_progress_bar.setRange(0, 0)
        self._set_init_progress_text(self.display_init_progress_text)
        self._log(f"Display-Abfrage: {text}", level=3)

    def display_init_progress_finished(self, text: str):
        if not hasattr(self, "init_progress_bar"):
            return
        self.display_init_progress_text = str(text)
        self.display_init_progress_active = False
        self.display_init_progress_busy_state = False
        total = max(1, len(DISPLAY_KNOWN_PACKET_READS) * 3 + 2)
        try:
            total = max(total, int(self.init_progress_bar.maximum() or 0))
        except Exception:
            pass
        self.init_progress_bar.setTextVisible(True)
        self.init_progress_bar.setRange(0, total)
        self.init_progress_bar.setValue(total)
        self._set_init_progress_text(self.display_init_progress_text or "Fertig")
        self._log(str(text), level=2)

    def display_init_progress_failed(self, text: str):
        if not hasattr(self, "init_progress_bar"):
            return
        self.display_init_progress_text = str(text)
        self.display_init_progress_active = True
        self.display_init_progress_busy_state = False
        if self.init_progress_bar.maximum() == 0:
            self.init_progress_bar.setRange(0, max(1, len(DISPLAY_KNOWN_PACKET_READS) * 3 + 2))
        self._set_init_progress_text(self.display_init_progress_text or "Fehler/Timeout")
        self._log(str(text), level=2, force=True)

    def _update_init_read_progress(self):
        if not hasattr(self, "init_progress_bar"):
            return
        if not bool(getattr(self, "connected", False)):
            self.display_init_progress_active = False
            self.display_init_progress_busy_state = False
            self.display_init_progress_text = "Nicht verbunden"
            self.init_progress_bar.setRange(0, 100)
            self.init_progress_bar.setValue(0)
            self.init_progress_bar.setFormat("Nicht verbunden")
            self._set_init_progress_text("Nicht verbunden")
            return
        done, total, active = self._init_read_progress_counts()
        is_display = self.current_backend_key() == "display_modbus"
        if active:
            if is_display and bool(getattr(self, "display_init_progress_busy_state", False)):
                self._set_init_progress_text(getattr(self, "display_init_progress_text", "Display-Modbus: warte ..."))
                return
            self.init_progress_bar.setRange(0, max(1, total))
            self.init_progress_bar.setValue(done)
            if is_display:
                self.display_init_progress_active = True
                self._set_init_progress_text(getattr(self, "display_init_progress_text", self._compact_init_progress_format(done, total)))
            else:
                self._set_init_progress_text(f"{done}/{total} Blöcke")
        elif self.init_progress_bar.value() and self.init_progress_bar.value() < self.init_progress_bar.maximum():
            self.init_progress_bar.setValue(self.init_progress_bar.maximum())
            self.init_progress_bar.setFormat("Fertig")
            if not (is_display and getattr(self, "display_init_progress_text", "")):
                self._set_init_progress_text("Fertig")
        elif not self.init_progress_bar.value():
            self.init_progress_bar.setFormat("Bereit")
            if not (is_display and getattr(self, "display_init_progress_text", "") not in ("", "Nicht verbunden")):
                self._set_init_progress_text("Bereit")

    def _update_init_read_button_state(self):
        if not hasattr(self, "init_read_btn"):
            return
        display_active = bool(getattr(getattr(self, "display_fake_reboot_state", {}), "get", lambda _k, _d=None: _d)("active", False))
        try:
            dlg = getattr(self, "dual_logger_dialog", None)
            display_active = display_active or bool(dlg is not None and getattr(dlg, "display_known_init_active", False))
        except Exception:
            pass
        warmlink_active = bool(getattr(getattr(self, "warmlink_init_controller", None), "active", False))
        standard_active = bool(getattr(getattr(self, "standard_modbus_init_controller", None), "active", False))
        generic_active = bool(getattr(self, "init_read_active", False)) and (display_active or warmlink_active or standard_active)
        if display_active:
            self.init_read_btn.setEnabled(False)
            self.init_read_btn.setText("Display-Synchronisation läuft ...")
        elif warmlink_active or standard_active or generic_active:
            self.init_read_btn.setEnabled(False)
            self.init_read_btn.setText("Init läuft ...")
        elif self._is_firmware_capture_mode():
            self.init_read_btn.setEnabled(False)
            self.init_read_btn.setText("Firmware-Capture: Senden gesperrt")
        else:
            self.init_read_btn.setEnabled(True)
            self.init_read_btn.setText("Display-Parameter synchronisieren" if self.current_backend_key() == "display_modbus" else "Alle bekannten Register lesen")

    def connect_to_device(self, *, recovering=False):
        if self.thread:
            return

        host = self.host_edit.text().strip()
        port = int(self.port_edit.value())
        cfg = self._backend_settings(self.current_backend_key())
        if str(cfg.get("transport", "tcp")) != "serial" and not host:
            QMessageBox.warning(self, "Kommunikation", "Bitte in Programm-Einstellungen ... zuerst Host/IP eintragen.")
            return

        if not recovering:
            self._cancel_warmlink_recovery()
            self._warmlink_recovery_attempts = 0
        self._reader_connection_settings = self._current_reader_settings()
        self._reader_epoch += 1
        guard = self._reader_signal_guard = ReaderSessionGuard(self, self._reader_epoch)
        self.thread = QThread(self)
        self.worker = ReaderWorker(
            host, port, self.regmap,
            backend_label=self.current_backend_label(),
            write_single=self._write_single_for_backend(),
            transport=str(cfg.get("transport", "tcp")),
            serial_port=str(cfg.get("serial_port", "COM3")),
            baudrate=int(cfg.get("baudrate", 9600)),
            parity=str(cfg.get("parity", "N")),
            bytesize=int(cfg.get("bytesize", 8)),
            stopbits=float(cfg.get("stopbits", 1.0)),
        )
        # The barrier is installed before the worker thread can connect or emit
        # connected; there is therefore no post-connect active-send window.
        self.worker.set_tx_blocked(self._is_firmware_capture_mode())
        self.worker.moveToThread(self.thread)

        self.thread.started.connect(self.worker.run)
        self.worker.connected.connect(guard.connected)
        self.worker.disconnected.connect(guard.disconnected)
        self.worker.error.connect(self.on_error)
        self.worker.log.connect(self._log)
        self.worker.frame_decoded.connect(guard.frame)
        self.worker.read_sent.connect(guard.sent)
        self.worker.read_failed.connect(guard.failed)
        self.worker.modbus_tcp_failed.connect(guard.tcp_failed)
        self.worker.raw_chunk.connect(self.on_raw_chunk)
        self.worker.tx_chunk.connect(self.on_tx_chunk)
        self.worker.tx_blocked_attempt.connect(self._on_passive_tx_blocked)
        self.worker.disconnected.connect(self.thread.quit)
        self.worker.disconnected.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._clear_thread_refs)

        self.thread.start()

    def disconnect_from_device(self):
        recovering = self._warmlink_recovery is not None
        self._cancel_warmlink_recovery()
        if recovering:
            self._reader_epoch += 1
            self.on_disconnected()
        # Wenn Display-INIT den ausgelagerten DisplayWorker benutzt, ist die
        # normale Hauptverbindung eventuell schon per EOF weg. Disconnect soll
        # dann trotzdem den noch laufenden Display-/Warmlink-Hilfsworker stoppen.
        if bool(getattr(self, "display_aux_takeover_active", False)):
            dlg = getattr(self, "dual_logger_dialog", None)
            if dlg is not None:
                try:
                    dlg.stop()
                except Exception as exc:
                    self._log(f"DisplayWorker Stop-Fehler: {exc}")
            self.display_aux_takeover_active = False
            self.connected = False
            self.status_label.setText("getrennt")
            self.connect_btn.setEnabled(True)
            self.disconnect_btn.setEnabled(False)
            self.write_send_btn.setEnabled(False)
            self._update_connection_button_icons()
            self._update_init_read_progress()
            if hasattr(self, "live_poll_timer"):
                self.live_poll_timer.stop()
            self._log("DisplayWorker/Display-INIT Verbindung gestoppt.")
            return

        if self.worker:
            self.worker.stop()

    @Slot()
    def _clear_thread_refs(self):
        thread = self.thread
        # finished precedes thread-local cleanup. Keep both Python wrappers
        # alive until a zero-wait probe confirms the native thread has exited.
        # Never block the GUI or delete QThread while that cleanup still runs.
        if thread is not None and not thread.wait(0):
            QTimer.singleShot(10, self._clear_thread_refs)
            return
        self.thread = None
        self.worker = None
        if thread is not None:
            thread.deleteLater()
        if self._reader_signal_guard is not None:
            self._reader_signal_guard.deleteLater()
            self._reader_signal_guard = None
        if self._close_after_reader:
            QTimer.singleShot(0, self.close)
        elif self._warmlink_recovery is not None:
            self._schedule_warmlink_reconnect()

    def _current_reader_settings(self):
        backend = self.current_backend_key()
        cfg = self._backend_settings(backend)
        return (backend, self.host_edit.text().strip(), int(self.port_edit.value()),
                str(cfg.get("transport", "tcp")), str(cfg.get("serial_port", "COM3")),
                int(cfg.get("baudrate", 9600)), str(cfg.get("parity", "N")),
                int(cfg.get("bytesize", 8)), float(cfg.get("stopbits", 1.0)))

    def _cancel_warmlink_recovery(self):
        recovering = self._warmlink_recovery is not None
        self._warmlink_recovery_error = ""
        self._warmlink_reconnect_timer.stop()
        self._warmlink_recovery = None
        self.warmlink_read_scheduler.cancel()
        self.pending_read_requests = [r for r in self.pending_read_requests if not r.get("scheduler")]
        if recovering and not self.connected:
            self.status_label.setText("getrennt")
            self.disconnect_btn.setEnabled(False)
            self._update_connection_button_icons()

    def _recover_warmlink_stream(self, request):
        # Automatic recovery is only a TCP connection replacement. Reopening a
        # serial port cannot establish a new remote RTU session.
        settings = self._reader_connection_settings
        if (self._warmlink_closing or self._warmlink_recovery is not None
                or not self.connected or self.worker is None or self.thread is None
                or self._is_firmware_capture_mode() or settings is None
                or settings != self._current_reader_settings()
                or settings[0] != "warmlink_raw" or settings[3] != "tcp"):
            self._log("LTE-Neuverbindung nicht gestartet: Transport geändert, getrennt oder nicht als TCP-Verbindung verfügbar.")
            return False
        self._warmlink_recovery = {"settings": settings}
        self._reader_epoch += 1  # Retire even already-queued old signals before closing.
        self.worker.set_tx_blocked(True)  # Discard old queued reads AND writes.
        self.pending_write_requests.clear()  # Never replay an unacknowledged write.
        controller = getattr(self, "warmlink_init_controller", None)
        if controller is not None and controller.active:
            controller.cancel("WARMLINK-INIT wegen LTE-Neuverbindung abgebrochen.")
        self._log(f"LTE-Neuverbindung: FC03 für Register {request['addr']} verloren; alte Verbindung wird geschlossen.")
        self.worker.stop()
        self.on_disconnected()
        self.status_label.setText("LTE: Verbindung wird wiederhergestellt …")
        # _clear_thread_refs schedules reconnection only after QThread.finished.
        return True

    def _schedule_warmlink_reconnect(self):
        state = self._warmlink_recovery
        if state is None:
            return
        if (self._warmlink_closing or state["settings"] != self._current_reader_settings()
                or self._is_firmware_capture_mode()):
            self._cancel_warmlink_recovery()
            return
        if self._warmlink_recovery_attempts >= len(WARMLINK_RECONNECT_DELAYS_MS):
            self._cancel_warmlink_recovery()
            self._warmlink_recovery_error = "LTE-Wiederherstellung fehlgeschlagen; bitte Verbindung prüfen und manuell verbinden."
            self.status_label.setText(self._warmlink_recovery_error)
            self._log("LTE-Neuverbindung: Versuchslimit erreicht; keine weiteren automatischen Verbindungsversuche.")
            return
        delay = WARMLINK_RECONNECT_DELAYS_MS[self._warmlink_recovery_attempts]
        self._warmlink_reconnect_timer.start(delay)

    def _attempt_warmlink_reconnect(self):
        state = self._warmlink_recovery
        if state is None or self.thread is not None:
            return
        if (self._warmlink_closing or state["settings"] != self._current_reader_settings()
                or self._is_firmware_capture_mode()):
            self._cancel_warmlink_recovery()
            return
        self._warmlink_recovery_attempts += 1
        self._log(f"LTE-Neuverbindung: Versuch {self._warmlink_recovery_attempts}/{len(WARMLINK_RECONNECT_DELAYS_MS)}.")
        self.connect_to_device(recovering=True)

    def _update_connection_button_icons(self):
        if not hasattr(self, "connect_btn") or not hasattr(self, "disconnect_btn"):
            return
        if bool(getattr(self, "connected", False)):
            apply_button_icon(self.connect_btn, "assets/icons/connect.svg", "Bereits verbunden", "Verbinden", "Verbindung ist bereits aktiv")
            apply_button_icon(self.disconnect_btn, "assets/icons/disconnect.svg", "Verbindung trennen", "Verbindung trennen", "Bestehende Verbindung zur Wärmepumpe trennen")
        else:
            apply_button_icon(self.connect_btn, "assets/icons/connect.svg", "Mit der Wärmepumpe verbinden", "Verbinden", "Mit der Wärmepumpe verbinden")
            apply_button_icon(self.disconnect_btn, "assets/icons/disconnect.svg", "Nicht verbunden", "Verbindung trennen", "Keine aktive Verbindung")

    @Slot()
    def on_connected(self):
        state = self._warmlink_recovery
        if state is not None and (self._warmlink_closing or self._is_firmware_capture_mode()
                                  or state["settings"] != self._current_reader_settings()):
            self.disconnect_from_device()
            return
        recovering = state is not None
        self._warmlink_recovery = None
        self.connected = True
        self.status_label.setText("verbunden")
        self.connect_btn.setEnabled(False)
        self.disconnect_btn.setEnabled(True)
        passive = self._is_firmware_capture_mode()
        self._set_firmware_capture_guard(passive)
        self.write_send_btn.setEnabled(not passive)
        self._update_connection_button_icons()
        self._update_init_read_progress()
        self._update_init_read_button_state()
        self._start_warmlink_capture_if_enabled()
        if bool(self.settings.get("auto_read_init_on_startup", False)) and not passive:
            QTimer.singleShot(800, self.send_init_reads)
        self._apply_live_poll_timer_state()
        controller = getattr(self, "csv_logger_controller", None)
        if controller is not None:
            controller.source_changed()
        self._notify_control_connection_changed()
        if recovering:
            self.warmlink_read_scheduler.transport_reconnected()
            self._log("LTE-Neuverbindung erfolgreich: Scheduler zurückgesetzt; wartende Reads werden auf der neuen Verbindung fortgesetzt.")

    @Slot()
    def on_disconnected(self):
        scheduler = getattr(self, "warmlink_read_scheduler", None)
        if scheduler:
            if self._warmlink_recovery is None:
                scheduler.cancel()
            self.pending_read_requests = [r for r in self.pending_read_requests if not r.get("scheduler")]
        # Beim Backend "Modbus Display" wird fuer "Alle bekannten Register lesen"
        # absichtlich der robuste DisplayWorker-Pfad benutzt. Dadurch trennt die
        # urspruengliche Hauptverbindung auf Port 2002 (EOF), waehrend der
        # DisplayWorker weiter laeuft und Werte ins Hauptfenster liefert. Das darf
        # die Haupt-UI nicht auf "getrennt" setzen, sonst wirkt die App kaputt
        # und ein zweiter Init-Lauf wird unnoetig blockiert.
        if bool(getattr(self, "display_aux_takeover_active", False)):
            self.connected = True
            self.status_label.setText("DisplayWorker aktiv")
            self.connect_btn.setEnabled(False)
            self.disconnect_btn.setEnabled(True)
            # Schreiben/Lesen läuft in diesem Zustand über den aktiven DisplayWorker.
            self.write_send_btn.setEnabled(True)
            self._update_connection_button_icons()
            if hasattr(self, "live_poll_timer"):
                self.live_poll_timer.stop()
            self._log("Display-Hauptverbindung wurde vom DisplayWorker abgeloest; UI bleibt verbunden, Disconnect stoppt den DisplayWorker.")
            return

        self.connected = False
        self.status_label.setText("getrennt")
        self.connect_btn.setEnabled(True)
        self.disconnect_btn.setEnabled(False)
        self.write_send_btn.setEnabled(False)
        self._update_connection_button_icons()
        self._update_init_read_progress()
        self._update_init_read_button_state()
        if hasattr(self, "live_poll_timer"):
            self._apply_live_poll_timer_state()
        self.remove_pending_read_requests_by_label({"Auto-Poll Start", "Auto-Poll Status"})
        self._stop_warmlink_capture("gestoppt")
        controller = getattr(self, "csv_logger_controller", None)
        if controller is not None:
            controller.source_changed()
        self._notify_control_connection_changed()
        if self._warmlink_recovery is not None:
            self.status_label.setText("LTE: Verbindung wird wiederhergestellt …")
            self.disconnect_btn.setEnabled(True)
            self.disconnect_btn.setToolTip("Automatische LTE-Wiederherstellung abbrechen")

    @Slot(str)
    def on_error(self, text: str):
        self._log(f"FEHLER: {text}")

    def _setup_capture_gui_log_timer(self):
        self.capture_gui_log_timer = QTimer(self)
        self.capture_gui_log_timer.setInterval(500)
        self.capture_gui_log_timer.timeout.connect(self._drain_capture_gui_log_queue)
        self.capture_gui_log_timer.start()

    def _capture_thread_log(self, text: str):
        try:
            self.capture_log_queue.put_nowait(str(text))
        except queue.Full:
            pass

    def _capture_thread_special_frame(self, event: dict[str, Any]) -> None:
        """Thread-sichere Übergabe erkannter PHNIX-Frames ans Hauptfenster."""
        try:
            self.capture_special_frame_queue.put_nowait(dict(event))
        except queue.Full:
            pass

    @Slot()
    def _drain_capture_gui_log_queue(self):
        self._update_warmlink_capture_button()
        for _ in range(50):
            try:
                text = self.capture_log_queue.get_nowait()
            except queue.Empty:
                break
            self._log(text)
        # Firmware-Capture bleibt absichtlich ruhig/passiv. Im normalen
        # LTE-Modbus-Capture werden die neu erkannten Frames dagegen direkt im
        # Hauptfenster-Log sichtbar, ohne OTA-Binaerdaten dort auszugeben.
        normal_lte_capture = (
            self._is_warmlink_backend_key(self.current_backend_key())
            and str(self._capture_settings().get("mode", "normal")) == "normal"
        )
        for _ in range(50):
            try:
                event = self.capture_special_frame_queue.get_nowait()
            except queue.Empty:
                break
            if not normal_lte_capture:
                continue
            self._log(format_special_frame_for_main_log(event))

    def _capture_settings(self) -> dict:
        cfg = dict(DEFAULT_CAPTURE_SETTINGS)
        saved = self.settings.get("warmlink_raw_capture", {})
        if isinstance(saved, dict):
            cfg.update(saved)
        return cfg

    def _is_firmware_capture_mode(self) -> bool:
        cfg = self._capture_settings()
        return (self._is_warmlink_backend_key(self.current_backend_key()) and
                bool(cfg.get("enabled", False)) and str(cfg.get("mode", "normal")) == "firmware")

    def _set_firmware_capture_guard(self, active: bool) -> None:
        active = bool(active and self._is_warmlink_backend_key(self.current_backend_key()))
        if active and self._warmlink_recovery is not None:
            self.disconnect_from_device()
        worker = getattr(self, "worker", None)
        # FIRST: close the final TX gate on every Warmlink ReaderWorker. Only
        # after that may timers/controllers/queues be touched.
        dropped = worker.set_tx_blocked(active) if worker is not None else 0
        dual = getattr(self, "dual_logger_dialog", None)
        dual_worker = getattr(dual, "warmlink_worker", None) if dual is not None else None
        if dual_worker is not None:
            dropped += dual_worker.set_tx_blocked(active)
        if active:
            if dual is not None and getattr(dual, "warmlink_thread", None) is not None:
                dual.stop()
                self._log("Firmware-Capture aktiv – aktive Warmlink-Diagnose gesperrt.")
            if hasattr(self, "live_poll_timer"): self.live_poll_timer.stop()
            controller = getattr(self, "warmlink_init_controller", None)
            if controller is not None and getattr(controller, "active", False): controller.cancel()
            self.pending_read_requests = []
            scheduler = getattr(self, "warmlink_read_scheduler", None)
            if scheduler:
                scheduler.cancel()
            if hasattr(self, "write_send_btn"): self.write_send_btn.setEnabled(False)
            if hasattr(self, "init_read_btn"): self.init_read_btn.setEnabled(False)
            self._log(f"Firmware-Capture: TX-Sperre AKTIV – streng passiv; {dropped} Queue-Einträge verworfen.")
        else:
            if hasattr(self, "write_send_btn"):
                self.write_send_btn.setEnabled(bool(self.connected))
            self._update_init_read_button_state()
            self._apply_live_poll_timer_state()
        self._notify_control_connection_changed()

    @Slot(str, int, int, int)
    def _on_passive_tx_blocked(self, kind: str, slave: int, addr: int, size: int) -> None:
        self._log(f"Firmware-Capture blockierte {kind}: bus=0x{slave:02X}, addr={addr}, Bytes/Elemente={size}")
        cap = getattr(self, "warmlink_capture", None)
        if cap is not None:
            cap.note_event("passive_tx_blocked", command=kind, bus=slave, address=addr, byte_count=size)

    def _set_capture_power_inhibit(self, active: bool) -> None:
        self.capture_power_inhibit_active = bool(active)
        if sys.platform != "win32": return
        try:
            flags = 0x80000000 | (0x00000001 if active else 0)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
            ctypes.windll.kernel32.SetThreadExecutionState(flags)
        except Exception as exc:
            self._log(f"Energiespar-Sperre konnte nicht geändert werden: {exc}")

    def _is_warmlink_backend_key(self, key: str) -> bool:
        return str(key or "") == "warmlink_raw"

    def _start_warmlink_capture_if_enabled(self):
        if not self._is_warmlink_backend_key(self.current_backend_key()):
            self.warmlink_capture = None
            cfg = self._capture_settings()
            if bool(cfg.get("enabled", False)):
                self._log("Warmlink Capture nicht gestartet: Backend ist nicht Modbus Warmlink LTE.")
            return
        cfg = self._capture_settings()
        if not bool(cfg.get("enabled", False)):
            self.warmlink_capture = None
            return
        existing = getattr(self, "warmlink_capture", None)
        if existing is not None and existing.get_status().active:
            return
        baseline = None
        try:
            if 2104 in self.latest_regs:
                baseline = int(self.latest_regs[2104].raw_value)
        except Exception:
            baseline = None
        self.warmlink_capture = WarmlinkRawCapture(
            cfg,
            getattr(self, "user_data_dir", self.base_dir),
            self._capture_thread_log,
            getattr(self, "_capture_thread_special_frame", None),
        )
        self.warmlink_capture.start(baseline=baseline)
        self._set_capture_power_inhibit(str(cfg.get("mode", "normal")) == "firmware" or bool(cfg.get("prevent_standby", True)))

    def _stop_warmlink_capture(self, reason: str = "gestoppt"):
        cap = getattr(self, "warmlink_capture", None)
        if cap is not None:
            cap.stop(reason, join=True, timeout=3.0)
            self.warmlink_capture = None
        self._set_capture_power_inhibit(False)
        self._drain_capture_gui_log_queue()
    def _send_udp_raw_bus(self, direction: str, chunk: bytes) -> None:
        diag = getattr(self, "udp_diagnostic", None)
        if diag is not None:
            diag.send_raw_bus(backend=self.current_backend_key(), direction=direction, data=chunk)

    def _send_udp_register_change(self, reg, old_raw) -> None:
        diag = getattr(self, "udp_diagnostic", None)
        if diag is not None:
            diag.send_register_change(
                backend=self.current_backend_key(),
                reg=int(getattr(reg, "reg", 0)),
                old_raw=old_raw,
                raw=int(getattr(reg, "raw_value", 0)),
                value=str(getattr(reg, "display_value", "") or ""),
                name=str(getattr(reg, "name", "") or ""),
            )

    @Slot(bytes)
    def on_tx_chunk(self, chunk: bytes):
        self._send_udp_raw_bus("tx", chunk)
        cap = getattr(self, "warmlink_capture", None)
        if cap is not None:
            cap.capture_tx(chunk)

    @Slot(bytes)
    def on_raw_chunk(self, chunk: bytes):
        self._send_udp_raw_bus("rx", chunk)
        cap = getattr(self, "warmlink_capture", None)
        if cap is not None:
            cap.capture_rx(chunk)
        self.raw_dump.extend(chunk)
        pending_count = len(getattr(self, "pending_read_requests", []) or [])
        if pending_count:
            pending_preview = ", ".join(
                f"0x{int(r.get('slave_addr', 0)):02X}:{int(r.get('addr', 0))}/{int(r.get('quantity', 0))}"
                for r in list(getattr(self, "pending_read_requests", []) or [])[:4]
            )
            more = "" if pending_count <= 4 else f" ... (+{pending_count - 4})"
            self._log(f"DEBUG RX: {len(chunk)} Byte eingegangen, Pending-Read offen: {pending_preview}{more}", level=7, force=True)
        else:
            self._log(f"DEBUG RX: {len(chunk)} Byte eingegangen, kein Pending-Read offen", level=7)
        if self.raw_log_cb.isChecked():
            # V0.2.41 fix6: RAW anzeigen liefert immer HEX+ASCII.
            # Die separate RAW-ASCII-Checkbox ist damit überflüssig.
            # Explizit eingeschaltetes RAW wird unabhängig vom Log-Level angezeigt.
            self._log(f"RX {len(chunk)}B: {hex_ascii_line(chunk, -1)}", level=7, force=True)

    def _frame_direction_text(self, frame) -> str:
        if frame.slave_addr == DEFAULT_BUS_ADDR:
            if frame.mode in ("short-write", "write-request", "write-response") or frame.func == 0x03:
                return f"RX FC{frame.func:02X} WP 0x63"
            return f"RX Daten WP 0x63 / FC{frame.func:02X}"
        return f"RX andere Adresse 0x{frame.slave_addr:02X} ({guess_device_name(frame.slave_addr, frame.crc_ok)})"


    def _sorted_row_for_bus(self, addr: int) -> int:
        row = 0
        for existing_addr in sorted(self.bus_rows):
            if existing_addr >= addr:
                break
            row += 1
        return row

    def _insert_sorted_bus_row(self, addr: int) -> int:
        row = self._sorted_row_for_bus(addr)
        self.bus_table.insertRow(row)
        for existing_addr, existing_row in list(self.bus_rows.items()):
            if existing_row >= row:
                self.bus_rows[existing_addr] = existing_row + 1
        self.bus_rows[addr] = row
        return row

    def _update_bus_table(self, frame):
        addr = frame.slave_addr
        is_new = addr not in self.bus_stats
        stats = self.bus_stats.setdefault(addr, {
            "frames": 0,
            "crc_ok": 0,
            "crc_bad": 0,
            "last_frame": "",
            "guess": guess_device_name(addr, frame.crc_ok),
        })
        stats["frames"] += 1
        if frame.crc_ok:
            stats["crc_ok"] += 1
        else:
            stats["crc_bad"] += 1
        stats["last_frame"] = f"FC{frame.func:02X} 0x{frame.typ:04X} / {frame.mode} / {time.strftime('%H:%M:%S')}"
        # Wenn dieselbe Adresse mal mit CRC OK gesehen wird, ist sie eher echt als Resync-Muell.
        stats["guess"] = guess_device_name(addr, frame.crc_ok or stats["crc_ok"] > 0)

        row = self.bus_rows.get(addr)
        if row is None:
            row = self._insert_sorted_bus_row(addr)

        values = [
            f"0x{addr:02X}",
            str(stats["frames"]),
            str(stats["crc_ok"]),
            str(stats["crc_bad"]),
            stats["last_frame"],
            stats["guess"],
        ]
        for col, value in enumerate(values):
            item = self.bus_table.item(row, col)
            if item is None:
                item = QTableWidgetItem()
                self.bus_table.setItem(row, col, item)
            item.setText(value)
            if col in (0, 1, 2, 3):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)

        if self.bus_dialog is not None and self.bus_dialog.isVisible():
            self.bus_dialog.refresh()

        if is_new:
            self._log(f"BUS neu gesehen: 0x{addr:02X} -> {stats['guess']}")

    @Slot(object)
    def on_frame_decoded(self, frame):
        self.frame_count += 1
        self.frame_count_label.setText(str(self.frame_count))
        if self.current_backend_key() == "display_modbus":
            self.display_last_frame_monotonic = time.monotonic()
        tcp_frame = getattr(frame, "transaction_id", None) is not None
        self.last_crc_label.setText(
            f"MBAP · Transaktion {frame.transaction_id}" if tcp_frame else f"0x{frame.crc_got:04X} / calc 0x{frame.crc_calc:04X} / {'OK' if frame.crc_ok else 'BAD'}"
        )
        direction = self._frame_direction_text(frame)
        self.last_bus_label.setText(f"0x{frame.slave_addr:02X}")
        self.direction_label.setText(direction)
        self._update_bus_table(frame)
        if frame.crc_ok and not tcp_frame:
            if frame.mode == "read-request":
                self.device_info_tracker.feed_read_request(int(frame.typ))
            if self.device_info_tracker.feed_fc16(bytes(frame.raw)):
                dlg = self.device_info_dialog
                if dlg is not None and dlg.isVisible():
                    dlg.refresh()
        matched_pending_read = self._apply_pending_read_response(frame)
        matched_passive_read = False
        if self.current_backend_key() == "display_modbus" and not matched_pending_read:
            matched_passive_read = self._apply_observed_display_read_response(frame)

        expected_slave = self._wire_slave_addr(DEFAULT_BUS_ADDR)
        throttle_repeated_bus = self.current_backend_key() == "display_modbus" and getattr(frame, "crc_ok", False)
        throttle_key_base = (
            int(frame.slave_addr),
            int(frame.func),
            int(frame.typ),
            str(frame.mode),
            int(frame.length_field),
        )

        if frame.slave_addr != expected_slave:
            self.foreign_frame_count += 1
            self.foreign_count_label.setText(str(self.foreign_frame_count))
            foreign_text = (
                f"FREMD-FRAME: addr=0x{frame.slave_addr:02X}, func=0x{frame.func:02X}, "
                f"typ=0x{frame.typ:04X}, mode={frame.mode}, "
                f"{'MBAP OK' if tcp_frame else ('CRC OK' if frame.crc_ok else 'CRC BAD')}, "
                f"vermutung={guess_device_name(frame.slave_addr, frame.crc_ok)}, "
                f"RAW={hexdump(frame.raw, -1)}"
            )
            if throttle_repeated_bus:
                self._log_throttled(
                    ("foreign-frame",) + throttle_key_base,
                    foreign_text,
                    summary_text=(
                        f"FREMD-FRAME zusammengefasst: addr=0x{frame.slave_addr:02X}, "
                        f"func=0x{frame.func:02X}, typ=0x{frame.typ:04X}, mode={frame.mode}"
                    ),
                    level=6,
                )
            else:
                self._log(foreign_text)

        if frame.mode == "read-request":
            read_text = (
                f"READ/Request gesehen: bus=0x{frame.slave_addr:02X}, "
                f"addr={frame.typ} / 0x{frame.typ:04X}, anzahl={frame.length_field}"
            )
            if throttle_repeated_bus:
                self._log_throttled(
                    ("read-request",) + throttle_key_base,
                    read_text,
                    summary_text=(
                        f"READ/Request zusammengefasst: bus=0x{frame.slave_addr:02X}, "
                        f"addr={frame.typ} / 0x{frame.typ:04X}, anzahl={frame.length_field}"
                    ),
                    level=5,
                )
            else:
                self._log(read_text)
            self._remember_display_read_request(frame)
        elif frame.mode == "read-response":
            if frame.registers:
                self._log(
                    f"READ/Response zugeordnet: bus=0x{frame.slave_addr:02X}, "
                    f"addr={frame.typ} / 0x{frame.typ:04X}, register={len(frame.registers)}"
                )
            else:
                self._log(
                    f"READ/Response gesehen: bus=0x{frame.slave_addr:02X}, "
                    f"bytes={frame.length_field}, RAW={hexdump(frame.raw, -1)}"
                )

        write_value = get_write_value(frame.payload)
        if write_value is not None:
            self._log(
                f"WRITE/Echo gesehen: bus=0x{frame.slave_addr:02X}, addr={frame.typ} / 0x{frame.typ:04X}, "
                f"value={write_value} / 0x{write_value:04X}"
            )
            if self.current_backend_key() == "display_modbus" and int(frame.typ) == 3011:
                self._log(
                    "DISPLAY-HMI: 3011/0x0BC3 gesehen = DWIN/Parameter-Sync-Flag, "
                    "nicht als normales WP-Register werten."
                )
        if frame.mode == "write-response":
            self._log(
                f"WRITE/ACK gesehen: bus=0x{frame.slave_addr:02X}, "
                f"addr={frame.typ} / 0x{frame.typ:04X}, anzahl={frame.length_field}"
            )
            self._remember_display_write_ack(frame)
            self._apply_pending_write_ack(frame)


        if self.current_backend_key() == "display_modbus":
            self._display_hmi_log_block_diff(frame)
            self._display_hmi_log_safe_display_values(frame, matched_pending_read=matched_pending_read)

        apply_register_values = True
        if self.current_backend_key() == "display_modbus":
            apply_register_values = self._display_hmi_should_apply_registers(
                frame, expected_slave=expected_slave, matched_pending_read=matched_pending_read,
                matched_passive_read=matched_passive_read
            )

        changed_regs_for_live_search: list[int] = []
        bulk_table_update = apply_register_values and len(frame.registers) > 10
        old_table_updates = self.register_table.updatesEnabled()
        if bulk_table_update:
            self._suppress_name_resize = True
            self.register_table.setUpdatesEnabled(False)

        display_hmi_1012_fallback_value = None
        display_hmi_frame_had_true_2012 = False

        for reg in (frame.registers if apply_register_values else []):
            if int(getattr(reg, "reg", -1)) == 2104:
                cap = getattr(self, "warmlink_capture", None)
                if cap is not None:
                    cap.note_register_2104(getattr(reg, "raw_value", 0), str(getattr(reg, "display_value", getattr(reg, "raw_value", ""))))
            special_code, special_name = ota_table_display_parts(int(reg.reg))
            if self.known_only_cb.isChecked() and not reg.name and not (special_code or special_name):
                continue

            old_known = reg.reg in self.last_values
            old_value = self.last_values.get(reg.reg)
            value_diff = old_value != reg.raw_value
            # Der erste Live-Wert nach Programmstart/Leeren ist ein Initialwert
            # und wird erst ab dem zweiten echten Live-Wert als Änderung gewertet.
            changed = bool(old_known and value_diff)
            if value_diff:
                if old_value is None:
                    self.previous_value_texts.setdefault(reg.reg, "--")
                else:
                    self.previous_value_texts[reg.reg] = f"{old_value} / 0x{old_value:04X}"
            if changed:
                # Identity/ProductKey words stay local; do not leak them into
                # optional support/UDP diagnostics.
                if not (200 <= int(reg.reg) <= 215 or 2001 <= int(reg.reg) <= 2006):
                    self._send_udp_register_change(reg, old_value)
                changed_regs_for_live_search.append(reg.reg)
            self.last_values[reg.reg] = reg.raw_value

            if self.current_backend_key() == "display_modbus":
                if int(reg.reg) == 1012 and changed:
                    display_hmi_1012_fallback_value = int(reg.raw_value) & 0xFFFF
                elif int(reg.reg) == 2012:
                    display_hmi_frame_had_true_2012 = True

            if changed or reg.reg not in self.table_rows or self._is_cloud_only_register(reg.reg):
                self._upsert_register_row(reg, changed)

            if reg.reg == 2034:
                self._update_contact_table(reg.raw_value)
            if reg.reg == 2019:
                self._update_load_output_decoder(reg.raw_value)
                self._update_fault_decoder()
            if reg.reg in (2081, 2082, 2083, 2085, 2086, 2087, 2088, 2089, 2090):
                self._update_fault_decoder()
            if (reg.reg in SystemIOStatusDecoderDialog.STATUS_REGISTERS
                    and str(getattr(frame, "pending_read_label", "")) not in SystemIOStatusDecoderDialog.READ_LABELS
                    and self.system_io_dialog is not None and self.system_io_dialog.isVisible()):
                self.system_io_dialog.update_from_live_register(reg)

            if self.timer_dialog is not None and self.timer_dialog.isVisible():
                self.timer_dialog.update_from_live_register(reg)

            if self.onoff_timer_dialog is not None and self.onoff_timer_dialog.isVisible():
                self.onoff_timer_dialog.update_from_live_register(reg)

            if self.silent_timer_dialog is not None and self.silent_timer_dialog.isVisible():
                self.silent_timer_dialog.update_from_live_register(reg)

            if self.sg_dialog is not None and self.sg_dialog.isVisible():
                self.sg_dialog.update_from_live_register(reg)

            if self.parameter_dialog is not None and self.parameter_dialog.isVisible():
                self.parameter_dialog.update_from_live_register(reg)

            for dialog in list(self.register_write_dialogs.values()):
                if dialog.isVisible():
                    dialog.update_from_live_register(reg)

            if changed and (not self.log_changes_only_cb.isChecked() or reg.name):
                name = f" {reg.name}" if reg.name else ""
                if 200 <= int(reg.reg) <= 215 or 2001 <= int(reg.reg) <= 2006:
                    self._log(f"REG {reg.reg}{name}: [Geräteidentität maskiert]")
                else:
                    self._log(
                        f"REG {reg.reg}{name}: {old_value if old_value is not None else '--'} -> "
                        f"{reg.raw_value} ({reg.display_value})"
                    )

        if frame.crc_ok:
            self._refresh_audited_diagnostics(frame.registers)

        # Display-HMI: 1012 (Sollmodus) und 2012 (Ist-/Betriebsstatus) verwenden
        # unterschiedliche Codetabellen. Ein früherer Diagnose-Fallback 1012 -> 2012
        # hat dadurch falsche Werte erzeugt und wird bewusst nicht mehr angewendet.
        # 2012 wird im Display-Modbus nur noch aus echten 2012-Datenframes aktualisiert.
        if (
            self.current_backend_key() == "display_modbus"
            and display_hmi_1012_fallback_value is not None
            and not display_hmi_frame_had_true_2012
        ):
            self._log(
                "DISPLAY-HMI: 1012 geändert, 2012 aber nicht nachgeführt "
                "(1012=Sollmodus, 2012=Iststatus; unterschiedliche Codetabelle)."
            )

        if bulk_table_update:
            self._suppress_name_resize = False
            self.register_table.setUpdatesEnabled(old_table_updates)
            self._resize_name_column()

        # PRIVATE fix51: Nach Bulk-Updates die gespeicherten Aenderungsfarben
        # erneut setzen, weil Qt die Tabelle erst danach neu zeichnet.
        if changed_regs_for_live_search:
            self._apply_persistent_change_backgrounds(changed_regs_for_live_search)

        if self.value_search_target is not None and self.value_search_live_cb.isChecked():
            old_hits = set(self.value_search_matches)
            hits = self._recalculate_value_search()
            matched_changed = sorted(r for r in changed_regs_for_live_search if r in self.value_search_matches)
            if set(hits) != old_hits or matched_changed:
                self._refresh_search_highlights()
                hit_text = ", ".join(str(r) for r in hits[:30]) if hits else "kein Treffer"
                if len(hits) > 30:
                    hit_text += f", ... (+{len(hits) - 30})"
                changed_text = ""
                if matched_changed:
                    changed_text = "; neuer/passender Wert in: " + ", ".join(str(r) for r in matched_changed[:20])
                self._log(
                    f"WERTSUCHE live aktualisiert: {self._value_search_description()}: "
                    f"{len(hits)} Register(n): {hit_text}{changed_text}"
                )

        self.reg_count_label.setText(str(len(self.last_values)))

    def _display_hmi_apply_2012_fallback_from_1012(self, raw_value: int) -> None:
        """Display-HMI-Fallback: 2012 anhand 1012 nachführen.

        Auf dem Displaybus sehen wir die 1012-Änderung zuverlässig im
        Addr-0x03/1001ff-Parameterpaket. Der echte 2012-Statusblock kommt auf
        diesem Bus bisher nur initial bzw. nicht zyklisch als Nutzdaten. Für die
        Übersicht im Display-Diagnosemodus spiegeln wir daher 1012 nach 2012,
        aber nur mit eindeutiger Logmeldung.
        """
        raw_value = int(raw_value) & 0xFFFF
        info = self.regmap.get(2012)
        old_known = 2012 in self.last_values
        old_value = self.last_values.get(2012)
        value_diff = old_value != raw_value
        changed = bool(old_known and value_diff)
        if value_diff:
            if old_value is None:
                self.previous_value_texts.setdefault(2012, "--")
            else:
                self.previous_value_texts[2012] = f"{old_value} / 0x{old_value:04X}"
        reg = DecodedRegister(
            slave_addr=0x03,
            reg=2012,
            index=11,
            frame_type=0x03E9,
            raw_value=raw_value,
            signed_value=s16(raw_value),
            display_value=format_value_by_type(raw_value, info.dtype, info.value_map, info.bit_map),
            name=info.name,
            dtype=info.dtype,
            timestamp=time.time(),
        )
        self.last_values[2012] = raw_value
        if changed or 2012 not in self.table_rows:
            self._upsert_register_row(reg, changed)
        if changed:
            self._log(
                "DISPLAY-HMI Fallback: 2012 aus 1012 nachgeführt, "
                f"weil kein zyklischer echter 2012-Statusblock kam: "
                f"{old_value if old_value is not None else '--'} -> {raw_value} ({reg.display_value})"
            )
        if self.parameter_dialog is not None and self.parameter_dialog.isVisible():
            self.parameter_dialog.update_from_live_register(reg)
        for dialog in list(self.register_write_dialogs.values()):
            if dialog.isVisible():
                dialog.update_from_live_register(reg)
        self.reg_count_label.setText(str(len(self.last_values)))

    def _resize_name_column(self):
        """Keep the persistent interactive Name width unchanged during live updates."""

    def _sorted_row_for_reg(self, reg_no: int) -> int:
        # Neue Register werden nach Registernummer einsortiert, auch wenn sie
        # später empfangen werden. Dadurch bleibt die Live-Tabelle stabil ohne
        # Qt-Sortierung, die zuvor Werte optisch in falsche Zeilen schieben konnte.
        row = 0
        for existing_reg in sorted(self.table_rows):
            if existing_reg >= reg_no:
                break
            row += 1
        return row

    def _insert_sorted_register_row(self, reg_no: int) -> int:
        row = self._sorted_row_for_reg(reg_no)
        self.register_table.insertRow(row)
        for existing_reg, existing_row in list(self.table_rows.items()):
            if existing_row >= row:
                self.table_rows[existing_reg] = existing_row + 1
        self.table_rows[reg_no] = row
        return row

    def _register_area_color(self, reg_no: int, dark: bool) -> Optional[QColor]:
        """Dauerfarbe der Registerbereiche in der Haupttabelle."""
        reg_no = int(reg_no)
        # Virtuelle Diagnosebereiche zuerst pruefen, weil 91099ff sonst in
        # die allgemeine 3000+-DWIN-Farbe fallen wuerde.
        if 91000 <= reg_no < 91200:
            return QColor(28, 52, 58) if dark else QColor(220, 242, 252)
        if 1000 <= reg_no < 1600:
            return QColor(28, 50, 34) if dark else QColor(224, 246, 224)
        # PRIVATE fix52: Live-/Statuswerte ab 2000 bekommen im hellen Design
        # dauerhaft ein helles Orange. Aenderungen werden dunkler orange.
        # 3000+ bleibt ein eigener DWIN-/Displaybereich und wird deshalb vorher
        # nicht vom 2000er-Block abgefangen.
        if 2000 <= reg_no < 3000:
            return QColor(58, 43, 24) if dark else QColor(255, 239, 210)
        if reg_no >= 3000:
            return QColor(45, 38, 70) if dark else QColor(238, 230, 255)
        return None

    def _register_changed_color(self, reg_no: int, dark: bool) -> QColor:
        """Aenderungsfarbe, passend zum jeweiligen Bereich, deutlich kraeftiger.

        PRIVATE fix52: 2000er-Werte sind nun im Normalzustand hellorange und
        bei Aenderung dunkelorange. Geaenderte Register bleiben bis
        "Hauptfenster leeren" markiert.
        """
        reg_no = int(reg_no)
        if 91000 <= reg_no < 91200:
            return QColor(12, 104, 128) if dark else QColor(80, 185, 225)
        if 1000 <= reg_no < 1600:
            return QColor(18, 112, 45) if dark else QColor(85, 195, 95)
        if 2000 <= reg_no < 3000:
            return QColor(118, 70, 18) if dark else QColor(255, 172, 82)
        if reg_no >= 3000:
            return QColor(94, 58, 150) if dark else QColor(158, 112, 230)
        return QColor(120, 92, 20) if dark else QColor(255, 198, 45)

    def _register_search_color(self, dark: bool) -> QColor:
        """Deutliche Suchtreffer-Farbe, absichtlich nicht orange.

        So kollidiert die Suchmarkierung nicht mehr mit dem 2000er-Statusbereich.
        """
        return QColor(36, 72, 130) if dark else QColor(125, 205, 255)

    def _register_change_highlight_active(self, reg_no: int) -> bool:
        """True, wenn eine Zeile seit dem letzten Leeren geändert wurde."""
        return int(reg_no) in self.register_change_highlights

    def _mark_register_changed_for_color(self, reg_no: int) -> None:
        """Änderungsfarbe dauerhaft halten, bis "Hauptfenster leeren" gedrückt wird."""
        reg_no = int(reg_no)
        self.register_change_highlights.add(reg_no)
        # PRIVATE fix51: direkt auf die bestehende Zeile anwenden. Bisher war
        # die Markierung zwar gespeichert, konnte aber danach durch normale
        # Bereichs-/Such-Refreshes optisch wieder verschwinden.
        self._apply_register_row_visual_state(reg_no, force_changed=True)

    def _background_for_register(self, reg_no: int, changed: bool) -> QColor:
        dark = app_theme_is_dark()
        reg_no = int(reg_no)

        # Priorität: Suchtreffer und Änderungen. Änderungen bleiben bis
        # "Hauptfenster leeren" sichtbar; dadurch werden sie nicht von einem
        # Tabellen-/Such-Refresh wieder auf die normale Bereichsfarbe gesetzt.
        if reg_no in self.value_search_matches or reg_no in self.name_search_matches:
            return self._register_search_color(dark)
        if changed or self._register_change_highlight_active(reg_no) or reg_no in self.cloud_change_highlights:
            return self._register_changed_color(reg_no, dark)

        area = self._register_area_color(reg_no, dark)
        if area is not None:
            return area

        return QColor(37, 37, 37) if dark else QColor(255, 255, 255)

    def _set_table_item_background(self, item: QTableWidgetItem, color: QColor) -> None:
        # PRIVATE fix51: explizit QBrush setzen. Das ist robuster als QColor
        # direkt und verhindert, dass Stylesheet/alternating-row-color die
        # geaenderte Zeile optisch wieder auf die Grundfarbe zurueckzieht.
        brush = QBrush(color)
        item.setData(Qt.BackgroundRole, brush)
        item.setBackground(brush)

    def _apply_register_row_visual_state(self, reg_no: int, force_changed: bool = False) -> None:
        """Setzt Hintergrund/Fett fuer eine komplette Haupttabellen-Zeile.

        Das ist die eine zentrale Stelle fuer Bereichsfarbe + dauerhafte
        Aenderungsmarkierung. Sie wird nach Upsert sowie Such-/
        Filter-Rebuild und Theme-Wechsel verwendet.
        """
        reg_no = int(reg_no)
        row = self.table_rows.get(reg_no)
        if row is None:
            return
        active_changed = bool(force_changed or self._register_change_highlight_active(reg_no))
        color = self.register_flash_colors.get(reg_no, FLASH_CHANGED_ROW_COLOR) if reg_no in self.register_flash_tokens else self._background_for_register(reg_no, active_changed)
        reg = self.latest_regs.get(reg_no)
        is_block_row = is_block_dtype(getattr(reg, "dtype", ""))
        for col in range(self.register_table.columnCount()):
            item = self.register_table.item(row, col)
            if item is None:
                continue
            # Grundschrift/Farbe zuerst herstellen. PRIVATE fix52: Änderungen
            # werden nicht fett markiert. Nur aktive Suchtreffer werden bewusst
            # fett dargestellt, damit sie sich klar von Bereichsfarben abheben.
            apply_block_header_item_style(self.register_table, item, is_block_row)
            is_search_hit = reg_no in self.value_search_matches or reg_no in self.name_search_matches
            font = item.font()
            font.setBold(bool(is_search_hit))
            item.setFont(font)
            if is_search_hit:
                # Suchtreffer zusätzlich mit kontrastreicher Schriftfarbe darstellen.
                item.setForeground(QColor(0, 0, 0) if not app_theme_is_dark() else QColor(255, 255, 255))
            self._set_table_item_background(item, color)

    def flash_register_row(self, reg_no: int) -> None:
        reg_no = int(reg_no)
        token = self.register_flash_tokens.get(reg_no, 0) + 1
        self.register_flash_tokens[reg_no] = token

        def apply_flash_step(color: QColor) -> None:
            if self.register_flash_tokens.get(reg_no) != token:
                return
            self.register_flash_colors[reg_no] = color
            self._apply_register_row_visual_state(reg_no)

        for delay_ms, color in FLASH_CHANGED_ROW_FADE_STEPS:
            QTimer.singleShot(delay_ms, self, lambda c=color: apply_flash_step(c))

        def clear_flash() -> None:
            if self.register_flash_tokens.get(reg_no) != token:
                return
            self.register_flash_tokens.pop(reg_no, None)
            self.register_flash_colors.pop(reg_no, None)
            self._apply_register_row_visual_state(reg_no)
        QTimer.singleShot(FLASH_CHANGED_ROW_MS, self, clear_flash)

    def _apply_persistent_change_backgrounds(self, only_regs: Optional[list[int]] = None) -> None:
        """PRIVATE fix51: geaenderte Zeilen nach Refreshes erneut sichtbar machen."""
        regs = only_regs if only_regs is not None else list(self.table_rows.keys())
        for reg_no in regs:
            if int(reg_no) in self.table_rows:
                self._apply_register_row_visual_state(int(reg_no))
        self.register_table.viewport().update()

    def _upsert_register_row(self, reg, changed: bool):
        self.latest_regs[reg.reg] = reg
        row = self.table_rows.get(reg.reg)
        if row is None:
            row = self._insert_sorted_register_row(reg.reg)

        block, code, clean_name = self._display_parts_for_register(reg.reg, reg.name)
        ota_value = ota_table_display_value(reg.reg, reg.raw_value)
        values = [
            str(reg.reg),
            code or block,
            clean_name,
            reg.dtype,
            f"{reg.raw_value} / 0x{reg.raw_value:04X}",
            self.previous_value_texts.get(reg.reg, "--"),
            str(reg.signed_value),
            ota_value or self._display_value_for_main_table(reg),
            f"0x{reg.frame_type:04X}",
            f"0x{getattr(reg, 'slave_addr', DEFAULT_BUS_ADDR):02X}",
            time.strftime("%H:%M:%S", time.localtime(reg.timestamp)),
        ]
        if getattr(reg, "value_source", "modbus") == "cloud" and reg.dtype.upper() != "BITFIELD":
            values[4] = "--"
            values[6] = "--"
        if getattr(reg, "value_source", "modbus") == "cloud":
            values[5] = self.cloud_previous_value_by_reg.get(reg.reg, "--")
        cloud_info = self.cloud_overlay_by_reg.get(int(reg.reg), {})
        if cloud_info:
            values.extend([
                str(cloud_info.get("value", "")),
                self.cloud_previous_value_by_reg.get(reg.reg, "--"),
                str(cloud_info.get("code", "")),
                str(cloud_info.get("lastFetch", "")) + (" (zuletzt bekannt)" if cloud_info.get("stale") else ""),
            ])
        else:
            values.extend(["", "", "", ""])
        is_block_row = is_block_dtype(reg.dtype)
        self.register_table.setRowHeight(row, 19 if is_block_row else 24)
        if changed:
            self._mark_register_changed_for_color(reg.reg)
            self.flash_register_row(reg.reg)

        for col, value in enumerate(values):
            item = self.register_table.item(row, col)
            if item is None:
                item = QTableWidgetItem()
                self.register_table.setItem(row, col, item)
            item.setText(value)
            if col == 0:
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            elif col == 1:
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            elif col in (4, 5, 6):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if col == 2 and value:
                item.setToolTip(reg.name)
            elif col == 7:
                info = self._register_info_for_value(reg)
                definition = info.metadata or self.register_defs.get(str(reg.reg), {})
                details = format_bitfield_details(reg.raw_value, info) if info.dtype in ("BITFIELD", "FAULT_BITS") else str(value)
                provenance = "\n".join(str(definition.get(k) or "") for k in ("description", "notes", "source"))
                item.setToolTip(details + "\n" + provenance)
            elif col in (11, 12):
                item.setToolTip(value)
            apply_block_header_item_style(self.register_table, item, is_block_row)

        # PRIVATE fix51: Hintergrund nach dem kompletten Text-/Font-Update setzen,
        # damit er nicht mehr durch Style-/Refresh-Schritte verloren geht.
        self._apply_register_row_visual_state(reg.reg, force_changed=changed)
        self._apply_cloud_only_visibility_for_reg(reg.reg)

        if not getattr(self, "_suppress_name_resize", False):
            self._resize_name_column()


    def _parse_cloud_numeric_value(self, value: Any) -> tuple[int, str]:
        text = str(value if value is not None else "").strip()
        if not text:
            return 0, ""
        if set(text) <= {"0", "1"} and len(text) > 4:
            try:
                return int(text, 2), text
            except Exception:
                return 0, text
        try:
            fval = float(text.replace(",", "."))
            return int(round(fval)), text
        except Exception:
            return 0, text

    def _cloud_display_text(self, code: str, value: Any, live_metadata=None) -> str:
        """Cloud-Wert fuer die Haupttabelle wie lokale Werte anzeigen.

        Cloud-Werte kommen oft bereits skaliert (z.B. Temperaturen als 34.5),
        lokale Register brauchen aber teils Rohwerte (/10). Deshalb werden hier
        nur sichere Klartext-Maps angewendet; ansonsten bleibt der Cloud-Wert
        mit Einheit unveraendert.
        """
        text = str(value if value is not None else "").strip()
        if not text:
            return ""

        hint = cloud_hint(code)
        maps: list[Any] = [
            hint.get("write_values"),
            hint.get("value_map"),
            hint.get("values"),
        ]
        reg_no = cloud_modbus_register(code)
        reg_info = self.regmap.get(int(reg_no)) if reg_no is not None else None
        if reg_info is not None and getattr(reg_info, "value_map", None):
            maps.append(reg_info.value_map)

        raw_int: Optional[int] = None
        try:
            raw_int = int(float(text.replace(",", ".")))
        except Exception:
            raw_int = None

        for mapping in maps:
            if not isinstance(mapping, dict):
                continue
            if text in mapping:
                return f"{text} = {mapping[text]}"
            if raw_int is not None:
                if raw_int in mapping:
                    return f"{raw_int} = {mapping[raw_int]}"
                if str(raw_int) in mapping:
                    return f"{raw_int} = {mapping[str(raw_int)]}"

        unit = code_unit(code, live_metadata)
        return f"{text} {unit}".strip()

    def _cloud_only_enabled(self) -> bool:
        return True

    def _is_cloud_only_register(self, reg_no: int) -> bool:
        reg = self.latest_regs.get(int(reg_no))
        if reg is None:
            return False
        try:
            return int(getattr(reg, "slave_addr", -1)) == 0xC1 and int(getattr(reg, "frame_type", -1)) == 0xC10D
        except Exception:
            return False

    def _has_local_register_entry(self, reg_no: int) -> bool:
        """True, wenn die Haupttabelle bereits eine echte lokale Registerzeile hat."""
        reg = self.latest_regs.get(int(reg_no))
        if reg is None:
            return False
        return not self._is_cloud_only_register(int(reg_no))

    def _apply_cloud_only_visibility_for_reg(self, reg_no: int) -> None:
        row = self.table_rows.get(int(reg_no))
        if row is None:
            return
        hide = self._is_cloud_only_register(int(reg_no)) and not self._cloud_only_enabled()
        self.register_table.setRowHidden(row, bool(hide))

    def _apply_cloud_only_visibility(self) -> None:
        for reg_no in list(self.table_rows.keys()):
            self._apply_cloud_only_visibility_for_reg(int(reg_no))

    def _on_main_cloud_only_toggled(self) -> None:
        cfg = self.settings.setdefault("warmlink_cloud", {})
        cfg["show_cloud_only"] = self._cloud_only_enabled()
        try:
            self._save_settings(sync_main_fields=False)
        except Exception:
            pass
        if self._cloud_only_enabled() and self.cloud_last_rows:
            self.apply_cloud_rows_to_main(self.cloud_last_rows, show_cloud_only=True)
        else:
            self._apply_cloud_only_visibility()
        self._log(f"Cloud-only Zeilen: {'ein' if self._cloud_only_enabled() else 'aus'}", level=2)

    def _validated_cloud_modbus_register(self, cloud_code: str, hint: dict[str, Any] | None = None) -> tuple[int | None, str, str]:
        """Validate a Cloud hint against the static local register map.

        This intentionally uses data/foxair_phnix_registers.json via the loaded
        RegisterMap/register_defs and does not depend on already-read Modbus
        rows.
        """
        hint = hint or cloud_hint(cloud_code)
        reg_no = resolve_cloud_projection_register(cloud_code, hint, self.register_defs)
        if reg_no is None:
            return None, "", "no_register"
        try:
            reg_no = int(reg_no)
        except Exception:
            return None, "", "invalid_register"
        if reg_no not in getattr(self.regmap, "items", {}):
            return None, "", "unknown_register"
        local_code = self._code_for_register(reg_no)
        return reg_no, local_code, ""

    def register_value_sources(self, reg_no: int):
        """Shared source accessor for dialogs; Cloud engineering values stay separate."""
        return register_value_sources(self, int(reg_no))

    def control_context(self):
        local = bool(getattr(self, "connected", False))
        worker = self._active_io_worker()
        transport = select_control_transport(local or worker is not None,
                                             self.current_backend_key(), self.is_cloud_connected())
        if transport == "cloud":
            return ControlContext(transport, username=str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip(),
                                  device_code=self.cloud_session_device_code)
        return ControlContext(transport, local_worker=worker)

    def control_transport(self):
        return self.control_context().transport

    def control_requires_write_confirmation(self):
        return self.control_transport() != "cloud"

    def _cloud_write_context_is_current(self, context):
        origin = getattr(self, "_control_cloud_write_origin_context", context)
        return (origin == self.control_context() and self.is_cloud_connected()
                and context.username == str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip()
                and context.device_code == self.cloud_session_device_code)

    def _control_cloud_busy(self, *, write=False):
        dialog = getattr(self, "warmlink_cloud_dialog", None)
        busy = (getattr(self, "cloud_read_thread", None) is not None or
                getattr(self, "cloud_write_thread", None) is not None or
                getattr(dialog, "debug_thread", None) is not None)
        if write:
            busy = busy or any(getattr(getattr(self, name, None), "cloud_request", None) is not None
                              for name in ("at_comp_dialog", "wp_control_dialog", "sg_dialog", "parameter_dialog", "fault_dialog", "contact_dialog", "load_output_dialog", "silent_timer_dialog", "onoff_timer_dialog", "timer_dialog", "csv_logger_controller"))
            pending = getattr(getattr(dialog, "cloud_worker", None), "has_pending_snapshots", None)
            busy = busy or bool(pending and pending())
        return busy

    def _control_capability(self, registers, *, write=False):
        return register_control_capability(self.control_context(), registers,
            cloud_code_for_register,
            write=write, capture=self._is_firmware_capture_mode(), busy=self._control_cloud_busy(write=write))

    def control_can_read(self, *registers):
        return self._control_capability(registers)

    def control_can_write(self, *registers):
        for register in registers:
            definition = self.regmap.get(register).metadata or {}
            if definition.get("write_allowed") is False:
                return ControlCapability(False, f"Register {register} ist nur lesbar.")
            if definition.get("byte_fields"):
                return ControlCapability(False, f"Register {register}: Bytefeld im Registerdialog auswählen.")
            if definition.get("write_backends") and self.control_transport() not in definition["write_backends"]:
                return ControlCapability(False, f"Register {register} ist nur über Standard-Modbus schreibbar.")
        if 2133 in registers:
            return ControlCapability(False, "SG Status ist read-only.")
        if 8801 in registers and self.control_transport() != "standard_modbus":
            return ControlCapability(False, "8801 ist nur am direkten Mainboard-Modbus bestätigt.")
        return self._control_capability(registers, write=True)

    def control_write_register(self, register, raw_value, engineering_value=None, label="", *, expected_context=None):
        return self.control_write_registers(((register, raw_value, engineering_value),), label,
                                            expected_context=expected_context)

    def control_write_registers(self, writes, label="", *, expected_context=None, delay_ms=350, mask_baselines=None):
        """Preflight the whole action, then use one fixed existing I/O path."""
        context = expected_context or self.control_context()
        if context != self.control_context():
            return "Steuerverbindung oder Geräteauswahl geändert; Schreiben abgebrochen."
        writes = tuple(writes)
        capability = self.control_can_write(*(register for register, _raw, _value in writes))
        if not capability:
            return capability.reason
        try:
            validated = [(register, validate_register_write_value(int(raw), self.regmap.get(register)) & 0xFFFF, value)
                         for register, raw, value in writes]
            if context.transport == "cloud":
                commands = tuple((cloud_code_for_register(register, require_write_allowed=True),
                                  cloud_write_value_from_register_value(
                                      cloud_code_for_register(register, require_write_allowed=True), raw,
                                      self.regmap.get(register), value)) for register, raw, value in validated)
                if commands:
                    return self.send_cloud_write(*commands[0], device_code=context.device_code, label=label,
                        control_context=context, commands=commands if len(commands) > 1 else None,
                        **({"mask_baselines": mask_baselines} if mask_baselines is not None else {}))
            elif context.transport == "display_modbus" and label.startswith("SG Ready"):
                if self.display_timer_batch_state.get("active"):
                    return "Display-SG-Schreibsequenz läuft bereits; bitte Abschluss abwarten."
                plan = self._display_timer_batch_plan([(r, raw, label) for r, raw, _ in validated], DEFAULT_BUS_ADDR)
                if not plan:
                    return "Display-Werte noch nicht synchronisiert oder unverändert; bitte frisch lesen."
                self._send_display_timer_batch(plan, SG_LOCAL_WRITE_INTERVAL_MS, "SG Ready")
            else:
                for index, (register, raw, _value) in enumerate(validated):
                    self.send_register_write(register, raw, DEFAULT_BUS_ADDR, label=label,
                                             delay_ms=SG_LOCAL_WRITE_INTERVAL_MS if label.startswith("SG Ready") else index * delay_ms)
        except (ValueError, RuntimeError) as exc:
            return str(exc)
        return None

    def control_read_blocks(self, blocks, label, *, expected_context=None):
        context = expected_context or self.control_context()
        if context != self.control_context():
            return "Steuerverbindung geändert; Lesen abgebrochen."
        capability = self.control_can_read()
        if not capability:
            return capability.reason
        if context.transport not in LOCAL_TRANSPORTS:
            return "Lokaler Leseweg ist nicht verfügbar."
        try:
            for address, quantity in blocks:
                self.send_read_request(address, quantity, slave_addr=DEFAULT_BUS_ADDR,
                                       label=f"{label} {address}", delay_ms=250)
        except (ValueError, RuntimeError) as exc:
            return str(exc)
        return None

    def control_request_snapshot(self, request):
        context = self.control_context()
        if context.transport != "cloud":
            return "Cloud-Abfrage über den aktuellen Steuertransport nicht verfügbar."
        if (request.username, request.device_code) != (context.username, context.device_code):
            return "Cloud-Geräteauswahl geändert; Lesen abgebrochen."
        return self.request_cloud_snapshot(request)

    def _notify_control_connection_changed(self):
        context = getattr(self, "_control_cloud_write_context", None)
        if context is not None and (not self._cloud_write_context_is_current(context) or self._is_firmware_capture_mode()):
            self._control_cloud_write_cancelled.set()
        for name in ("wp_control_dialog", "at_comp_dialog", "sg_dialog", "parameter_dialog", "fault_dialog", "contact_dialog", "load_output_dialog", "silent_timer_dialog", "onoff_timer_dialog", "timer_dialog"):
            dialog = getattr(self, name, None)
            if dialog is not None:
                dialog.connection_changed()

    def _notify_cloud_register_update(self, reg_no: int):
        # New dialogs can opt in without changing the local register update path.
        for attribute in ("parameter_dialog", "at_comp_dialog", "wp_control_dialog", "sg_dialog", "fault_dialog"):
            dialog = getattr(self, attribute, None)
            callback = getattr(dialog, "update_from_cloud_register", None)
            if callback is not None:
                callback(reg_no)

    def apply_cloud_rows_to_main(self, rows: list[dict[str, Any]], show_cloud_only: bool = True) -> None:
        """Cloud-Werte als Overlay in der Haupttabelle anzeigen.

        Lokale Modbus-Werte bleiben die Quelle der Wahrheit; Cloud wird nur als
        Zusatzspalte angezeigt. Wenn ein gemapptes Register lokal noch nicht in
        der Tabelle existiert, kann eine Cloud-only-Zeile angelegt werden.
        """
        if rows is None or getattr(self, "_cloud_manually_disconnected", False):
            return
        self.cloud_session.merge(rows)
        cached_rows = {r.get("code"): dict(r) for r in self.cloud_last_rows}
        cached_rows.update({r.get("code"): dict(r) for r in rows if isinstance(r, dict)})
        self.cloud_last_rows = list(cached_rows.values())
        diagnostic_context = {}
        diagnostic_codes = {"H30": 1036, "Z01": 1069, "DP1": 1387, "Fault6": 2086, "Fault8": 2088, "DP5": 2179}
        for row in rows:
            if (not isinstance(row, dict) or not row.get("supported")
                    or any(row.get(flag) for flag in ("stale", "cached", "currentEmpty"))):
                continue
            code = row.get("code", "")
            if addr := diagnostic_codes.get(code):
                value = translate_cloud_value(code, row.get("value"), cloud_hint=cloud_hint(code), live_metadata=row).raw
                if isinstance(value, (int, float)):
                    diagnostic_context[addr] = value
        show_cloud_only = True
        changed_regs: list[int] = []
        value_changed_regs: list[int] = []
        new_cloud_row = False
        seen_cloud_codes: set[str] = set()
        seen_registers: set[int] = set()
        old_updates = self.register_table.updatesEnabled()
        old_suppress = getattr(self, "_suppress_name_resize", False)
        old_count = self.register_table.rowCount()
        self.register_table.setUpdatesEnabled(False)
        self._suppress_name_resize = True
        try:
            for row in rows:
                if not isinstance(row, dict):
                    continue
                code = str(row.get("code", "")).strip()
                if not code or code in seen_cloud_codes:
                    continue
                supported = bool(row.get("supported"))
                if not supported:
                    previous_address = cloud_modbus_register(code)
                    if (previous_address not in self.cloud_overlay_by_reg
                            or not self.register_defs.get(str(previous_address), {}).get("availability")):
                        continue
                seen_cloud_codes.add(code)
                hint = cloud_hint(code)
                reg_no, local_code, validation_error = self._validated_cloud_modbus_register(code, hint)
                raw_reg_no = cloud_modbus_register(code)
                if reg_no is None:
                    try:
                        stale_reg = int(raw_reg_no) if raw_reg_no is not None else None
                    except Exception:
                        stale_reg = None
                    if stale_reg is not None and stale_reg in self.cloud_overlay_by_reg:
                        self.cloud_overlay_by_reg.pop(stale_reg, None)
                        changed_regs.append(stale_reg)
                    if validation_error == "code_mismatch":
                        self._log(
                            f"Cloud mapping skipped: code mismatch cloud={code} "
                            f"local={local_code or '?'} reg={raw_reg_no}",
                            level=2,
                        )
                    continue
                if reg_no in seen_registers:
                    continue
                seen_registers.add(reg_no)
                has_local_register = self._has_local_register_entry(reg_no)
                value = row.get("value", "") if supported else None
                translated = translate_cloud_value(
                    code, value, self.register_defs.get(str(reg_no), {}), hint, row, context=diagnostic_context,
                )
                info = {
                    "code": code,
                    "value": translated.display,
                    "raw_value": value,
                    "raw": translated.raw,
                    "engineering_value": translated.raw,
                    "metadata": dict(row),
                    "active_bits": translated.active_bits,
                    "lastFetch": row.get("lastFetch", ""),
                    "confidence": code_confidence(code),
                    "source": "warmlink-cloud",
                    "dataType": row.get("dataType", ""),
                    "stale": any(row.get(flag) for flag in ("stale", "cached", "currentEmpty")),
                }
                old_info = self.cloud_overlay_by_reg.get(reg_no, {})
                if old_info == info:
                    continue
                # Compare the Cloud payload (already in engineering units),
                # independently of timestamps, types, units and stale flags.
                value_changed = bool(old_info and not info["stale"] and value is not None
                                     and not cloud_values_equal(old_info.get("raw_value"), value))
                if value_changed:
                    self.cloud_previous_value_by_reg[reg_no] = str(old_info["value"])
                    self.cloud_change_highlights.add(reg_no)
                    value_changed_regs.append(reg_no)
                self.cloud_overlay_by_reg[reg_no] = info
                changed_regs.append(reg_no)
                if reg_no == 2034 and isinstance(translated.raw, int) and not has_local_register:
                    if self.contact_dialog is not None and self.contact_dialog.isVisible() and self.control_transport() != "cloud":
                        self.contact_dialog.set_value(int(translated.raw))
                if reg_no == 2019 and isinstance(translated.raw, int) and not has_local_register:
                    if self.load_output_dialog is not None and self.load_output_dialog.isVisible() and self.control_transport() != "cloud":
                        self.load_output_dialog.set_value(int(translated.raw), "Cloud-Fallback")
                if show_cloud_only and not has_local_register and (old_info.get("value") != info["value"] or reg_no not in self.table_rows):
                    new_cloud_row = new_cloud_row or reg_no not in self.table_rows
                    reg_info = self.regmap.get(reg_no)
                    try:
                        raw_int = int(translated.raw)
                    except (TypeError, ValueError):
                        raw_int, _display_text = self._parse_cloud_numeric_value(value)
                    mapped_name = getattr(reg_info, "name", "") if reg_info is not None else ""
                    mapped_dtype = getattr(reg_info, "dtype", "") if reg_info is not None else ""
                    name = str(hint.get("name") or mapped_name or f"Cloud {code}")
                    dtype = str(mapped_dtype or row.get("dataType") or "CLOUD")
                    # raw_value remains a legacy numeric carrier for existing
                    # projections/bit decoders. value_source marks it as Cloud;
                    # local_raw_value is None, cloud_value retains full precision.
                    disp = translated.display
                    try:
                        signed = s16(raw_int & 0xFFFF)
                    except Exception:
                        signed = raw_int
                    self._upsert_register_row(DecodedRegister(
                        slave_addr=0xC1,
                        reg=int(reg_no),
                        index=0,
                        frame_type=0xC10D,
                        raw_value=raw_int & 0xFFFF,
                        signed_value=signed,
                        display_value=disp,
                        name=name,
                        dtype=dtype,
                        timestamp=time.time(),
                        value_source="cloud",
                        cloud_value=translated.raw,
                    ), changed=False)
                self._notify_cloud_register_update(reg_no)
                for dialog in list(self.register_write_dialogs.values()):
                    if dialog.reg_no == reg_no:
                        dialog.update_from_cloud_value()
            if new_cloud_row:
                self._apply_cloud_only_visibility()
            for reg_no in changed_regs:
                self._refresh_cloud_cells_for_register(reg_no)
            for reg_no in value_changed_regs:
                self.flash_register_row(reg_no)
            if changed_regs:
                if any(reg == 2019 or 2081 <= reg <= 2090 for reg in changed_regs):
                    self._update_fault_decoder()
                self.register_table.viewport().update()
        finally:
            self._suppress_name_resize = old_suppress
            self.register_table.setUpdatesEnabled(old_updates)
        if old_count != self.register_table.rowCount() and not old_suppress:
            self._resize_name_column()

    def _mark_cloud_values_stale(self):
        """Retain Cloud display/provenance without treating it as a fresh response."""
        self.cloud_session.mark_stale()
        self.cloud_last_rows = [{**row, "stale": True, "cached": True}
                                for row in self.cloud_last_rows]
        self.cloud_change_highlights.clear()
        for reg_no, info in self.cloud_overlay_by_reg.items():
            info["stale"] = True
            info["metadata"] = {**info.get("metadata", {}), "stale": True, "cached": True}
            if self.register_defs.get(str(reg_no), {}).get("availability"):
                info["engineering_value"] = None
                info["value"] = "Nicht verfügbar (veraltet)"
                if self._is_cloud_only_register(reg_no):
                    self.latest_regs[reg_no].display_value = info["value"]
                    self.latest_regs[reg_no].cloud_value = None
            if self._is_cloud_only_register(reg_no):
                self.register_change_highlights.discard(reg_no)
                self.register_flash_tokens.pop(reg_no, None)
                self.register_flash_colors.pop(reg_no, None)
            self._refresh_cloud_cells_for_register(reg_no)
            self._notify_cloud_register_update(reg_no)
        for dialog in self.register_write_dialogs.values():
            dialog.refresh_from_live()

    def clear_cloud_device_values(self):
        """Discard values of the previous cloud device, retaining local registers."""
        if getattr(self, "_retained_cloud_identity", None):
            self.cloud_session.rows.clear()
            self.cloud_session.scanned = self.cloud_session.validated = False
            for dialog in self.findChildren(WarmLinkCloudDialog):
                dialog.data_rows = []
                dialog._pending_overlay.clear()
                dialog._overlay_timer.stop()
                dialog._pending_data_rows.clear()
                dialog._data_render_timer.stop()
                dialog._compare_dirty = True
                dialog.refresh_data()
        self._retained_cloud_identity = None
        self.clear_cloud_overlay()
        for reg_no in list(self.latest_regs):
            if not self._is_cloud_only_register(reg_no):
                continue
            self.latest_regs.pop(reg_no, None)
            row = self.table_rows.pop(reg_no, None)
            if row is not None:
                self.register_table.removeRow(row)
                for key in self.table_rows:
                    if self.table_rows[key] > row:
                        self.table_rows[key] -= 1
        for dialog in self.register_write_dialogs.values():
            dialog.refresh_from_live()
        self._update_fault_decoder()
        self._notify_control_connection_changed()

    def clear_cloud_overlay(self) -> None:
        regs = list(self.cloud_overlay_by_reg.keys())
        self.cloud_overlay_by_reg.clear()
        self.cloud_previous_value_by_reg.clear()
        self.cloud_change_highlights.clear()
        self.cloud_last_rows = []
        for reg_no in regs:
            self._refresh_cloud_cells_for_register(reg_no)
            self._notify_cloud_register_update(reg_no)
        self._apply_cloud_only_visibility()

    def _refresh_cloud_cells_for_register(self, reg_no: int) -> None:
        row = self.table_rows.get(int(reg_no))
        if row is None:
            return
        cloud_info = self.cloud_overlay_by_reg.get(int(reg_no), {})
        vals = [
            str(cloud_info.get("value", "")) if cloud_info else "",
            self.cloud_previous_value_by_reg.get(reg_no, "--") if cloud_info else "",
            str(cloud_info.get("code", "")) if cloud_info else "",
            (str(cloud_info.get("lastFetch", "")) + (" (zuletzt bekannt)" if cloud_info.get("stale") else "")) if cloud_info else "",
        ]
        for off, val in enumerate(vals):
            col = 11 + off
            item = self.register_table.item(row, col)
            if item is None:
                item = QTableWidgetItem()
                self.register_table.setItem(row, col, item)
            if item.text() != val:
                item.setText(val)
            context = f"Cloud {cloud_info.get('code')} ({cloud_info.get('confidence', '')})" if cloud_info else ""
            if cloud_info.get("stale"):
                context += "\nZuletzt bekannter Cloudwert – keine aktuelle Messung."
            item.setToolTip(f"{val}\n{context}" if cloud_info and col in (11, 12) else context)
        if self._is_cloud_only_register(reg_no):
            item = self.register_table.item(row, 7)
            if item is not None:
                if self.register_defs.get(str(reg_no), {}).get("availability"):
                    item.setText(str(cloud_info.get("value", "Nicht verfügbar")))
                item.setToolTip(str(cloud_info.get("value", "")) + (
                    "\nZuletzt bekannter Cloudwert – keine aktuelle Messung." if cloud_info.get("stale") else ""))
        if self._is_cloud_only_register(reg_no):
            item = self.register_table.item(row, 5)
            if item is not None:
                item.setText(self.cloud_previous_value_by_reg.get(reg_no, "--"))
        self._apply_register_row_visual_state(int(reg_no))

    def _update_contact_table(self, value: Optional[int]):
        self.last_contact_value = value
        if value is None:
            self.contact_value_label.setText("2034: --")
        else:
            active_bits = [str(bit) for bit, bit_value, _name, _state, _meaning in decode_contact_bits(value) if bit_value]
            active_text = ",".join(active_bits) if active_bits else "keine"
            self.contact_value_label.setText(f"2034: 0x{value:04X} / Bits: {active_text}")
        if self.contact_dialog is not None and self.contact_dialog.isVisible() and self.control_transport() != "cloud":
            self.contact_dialog.set_value(value)

    def _update_load_output_decoder(self, value: Optional[int]):
        self.last_load_output_value = value
        if self.load_output_dialog is not None and self.load_output_dialog.isVisible() and self.control_transport() != "cloud":
            self.load_output_dialog.set_value(value)

    def _fault_alarm_active(self) -> bool:
        value = self.last_values.get(2019)
        if value is None:
            value = self.cloud_overlay_by_reg.get(2019, {}).get("raw")
        try:
            return bool(int(value) & (1 << 10)) if value is not None else False
        except Exception:
            return False

    def _active_fault_count(self) -> int:
        count = 0
        from dialogs.decoder_dialogs import FaultDecoderDialog
        for reg_no in FaultDecoderDialog.FAULT_REGS:
            try:
                value = self.last_values.get(reg_no)
                if value is None:
                    value = self.cloud_overlay_by_reg.get(reg_no, {}).get("raw", 0)
                raw = int(value) & 0xFFFF
            except Exception:
                raw = 0
            count += raw.bit_count()
        return count

    def _update_fault_button_style(self):
        alarm = self._fault_alarm_active()
        cnt = self._active_fault_count()
        if alarm or cnt:
            text = "Störungen / Fehler ..."
            if cnt:
                text += f" ({cnt})"
            self.fault_popup_btn.setText(text)
            self.fault_popup_btn.setStyleSheet("QPushButton { background-color: #b00020; color: white; font-weight: bold; }")
        else:
            self.fault_popup_btn.setText("Störungen / Fehler ...")
            self.fault_popup_btn.setStyleSheet("")

    def _update_fault_decoder(self):
        self._update_fault_button_style()
        if self.fault_dialog is not None and self.fault_dialog.isVisible():
            self.fault_dialog.refresh()


    def open_manual_register_dialog(self):
        self._show_manual_register_dialog()

    def _show_manual_register_dialog(self) -> ManualRegisterDialog:
        if self.manual_register_dialog is None or not self.manual_register_dialog.isVisible():
            self.manual_register_dialog = ManualRegisterDialog(self)
            self.manual_register_dialog.finished.connect(lambda _=None: setattr(self, "manual_register_dialog", None))
            self.manual_register_dialog.show()
        else:
            self.manual_register_dialog.show()
            self.manual_register_dialog.raise_()
            self.manual_register_dialog.activateWindow()
        return self.manual_register_dialog

    def _open_manual_register_dialog_for_register(self, reg_no: int, slave_addr: int | None = None):
        dialog = self._show_manual_register_dialog()
        if slave_addr is None:
            slave_addr = DEFAULT_BUS_ADDR
        dialog.set_address(int(reg_no), int(slave_addr))
        dialog.raise_()
        dialog.activateWindow()

    def open_bus_addresses(self):
        if self.bus_dialog is None or not self.bus_dialog.isVisible():
            self.bus_dialog = BusAddressDialog(self)
            self.bus_dialog.finished.connect(lambda _=None: setattr(self, "bus_dialog", None))
            self.bus_dialog.show()
        else:
            self.bus_dialog.refresh()
            self.bus_dialog.raise_()
            self.bus_dialog.activateWindow()

    def open_offline_browser(self):
        if self.offline_dialog is None or not self.offline_dialog.isVisible():
            self.offline_dialog = OfflineRegisterBrowserDialog(self)
            self.offline_dialog.finished.connect(lambda _=None: setattr(self, "offline_dialog", None))
            self.offline_dialog.show()
        else:
            self.offline_dialog.refresh()
            self.offline_dialog.raise_()
            self.offline_dialog.activateWindow()

    def open_csv_logger(self):
        if self.csv_logger_dialog is None:
            self.csv_logger_dialog = CsvLoggerDialog(self)
            self.csv_logger_dialog.finished.connect(lambda _=None: setattr(self, "csv_logger_dialog", None))
        self.csv_logger_dialog.show()
        self.csv_logger_dialog.raise_()
        self.csv_logger_dialog.activateWindow()

    def request_csv_cloud_snapshot(self, request):
        return self.request_cloud_snapshot(request)

    def request_cloud_snapshot(self, request):
        if getattr(self, "_warmlink_closing", False):
            return "Programm wird beendet; Cloud-Abfrage abgebrochen."
        if self._is_firmware_capture_mode():
            return "Firmware-Capture aktiv – aktive Cloud-Abfragen sind gesperrt."
        if not self.is_cloud_connected() or request.device_code != self.cloud_session_device_code or request.username != str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip():
            return "Keine gültige Cloud-Verbindung mit ausgewähltem Gerät."
        if self.cloud_read_thread is not None or self.cloud_write_thread is not None:
            return "Ein Cloud-Einzelread oder Schreibbefehl läuft; bitte danach erneut lesen."
        if self.warmlink_cloud_dialog is None:
            self.warmlink_cloud_dialog = WarmLinkCloudDialog(self)
            self.warmlink_cloud_dialog.finished.connect(lambda _=None: setattr(self, "warmlink_cloud_dialog", None))
        return self.warmlink_cloud_dialog.request_snapshot(request)

    def open_dual_logger_dialog(self):
        if self.dual_logger_dialog is None or not self.dual_logger_dialog.isVisible():
            self.dual_logger_dialog = DualBusLoggerDialog(self)
            self.dual_logger_dialog.finished.connect(lambda _=None: setattr(self, "dual_logger_dialog", None))
            self.dual_logger_dialog.show()
        else:
            self.dual_logger_dialog.raise_()
            self.dual_logger_dialog.activateWindow()

    def open_contact_decoder(self):
        if self.contact_dialog is None or not self.contact_dialog.isVisible():
            value = self.last_values.get(2034)
            if value is None:
                value = self.cloud_overlay_by_reg.get(2034, {}).get("raw")
            self.contact_dialog = ContactDecoderDialog(self, value)
            self.contact_dialog.finished.connect(lambda _=None: setattr(self, "contact_dialog", None))
            self.contact_dialog.show()
        else:
            self.contact_dialog.raise_()
            self.contact_dialog.activateWindow()

    def open_load_output_decoder(self):
        if self.load_output_dialog is None or not self.load_output_dialog.isVisible():
            value = self.last_values.get(2019)
            if value is None:
                value = self.cloud_overlay_by_reg.get(2019, {}).get("raw")
            self.load_output_dialog = LoadOutputDecoderDialog(self, value)
            self.load_output_dialog.finished.connect(lambda _=None: setattr(self, "load_output_dialog", None))
            self.load_output_dialog.show()
        else:
            self.load_output_dialog.raise_()
            self.load_output_dialog.activateWindow()

    def open_system_io_decoder(self):
        if self.system_io_dialog is None or not self.system_io_dialog.isVisible():
            self.system_io_dialog = SystemIOStatusDecoderDialog(self)
            self.system_io_dialog.finished.connect(lambda _=None: setattr(self, "system_io_dialog", None))
            self.system_io_dialog.show()
        else:
            self.system_io_dialog.raise_()
            self.system_io_dialog.activateWindow()

    def open_fault_decoder(self):
        if self.fault_dialog is None or not self.fault_dialog.isVisible():
            self.fault_dialog = FaultDecoderDialog(self)
            self.fault_dialog.finished.connect(lambda _=None: setattr(self, "fault_dialog", None))
            self.fault_dialog.show()
        else:
            self.fault_dialog.refresh()
            self.fault_dialog.raise_()
            self.fault_dialog.activateWindow()


    def open_backup_restore(self):
        if self.backup_restore_dialog is None or not self.backup_restore_dialog.isVisible():
            self.backup_restore_dialog = BackupRestoreDialog(
                self,
                app_icon_fn=app_icon,
                app_version=APP_VERSION,
                default_bus_addr=DEFAULT_BUS_ADDR,
                device_model_labels=DEVICE_MODEL_LABELS,
            )
            self.backup_restore_dialog.finished.connect(lambda _=None: setattr(self, "backup_restore_dialog", None))
            self.backup_restore_dialog.show()
        else:
            self.backup_restore_dialog.raise_()
            self.backup_restore_dialog.activateWindow()

    def _update_dual_logger_button_visibility(self):
        if not hasattr(self, "dual_logger_btn"):
            return
        visible = (
            self.current_backend_key() == "display_modbus"
            and bool(self.settings.get("show_dual_logger_button_display", False))
        )
        self.dual_logger_btn.setVisible(visible)


    def _refresh_search_highlights(self):
        # PRIVATE fix51: Such-/Bereichs-/Aenderungsfarben immer ueber die
        # zentrale Zeilenfunktion setzen. So bleiben dauerhaft geaenderte
        # Register dunkler, bis "Hauptfenster leeren" gedrueckt wird.
        self._apply_persistent_change_backgrounds()

    def _parse_search_target(self) -> float:
        text = self.search_value_edit.text().strip().replace(",", ".")
        if not text:
            raise ValueError("Leerer Suchwert")
        mode = "decoded" if self.search_decoded_cb.isChecked() else "raw"
        if mode == "raw":
            return float(int(text, 0))
        if text.lower().startswith("0x"):
            return float(int(text, 16))
        return float(text)

    def _value_search_description(self) -> str:
        if self.value_search_target is None:
            return "inaktiv"
        mode_text = "Rohwert/signed" if self.value_search_mode == "raw" else "decodiert"
        return f"{mode_text} {self.value_search_target:g} ±{self.value_search_tolerance:g}"

    def _set_value_search_count(self, count: int):
        if hasattr(self, "value_search_count_label"):
            self.value_search_count_label.setText(f"{count} Treffer")

    def _set_name_search_count(self, count: int):
        if hasattr(self, "name_search_count_label"):
            self.name_search_count_label.setText(f"{count} Treffer")

    def _reg_matches_value_search(self, reg) -> bool:
        if self.value_search_target is None:
            return False
        target = float(self.value_search_target)
        tol = float(self.value_search_tolerance)
        if self.value_search_mode == "decoded":
            candidate = numeric_value_by_type(int(reg.raw_value), str(reg.dtype))
            return abs(candidate - target) <= tol
        raw = int(reg.raw_value)
        signed = s16(raw)
        return abs(float(raw) - target) <= tol or abs(float(signed) - target) <= tol

    def _recalculate_value_search(self) -> list[int]:
        self.value_search_matches = set()
        self.value_search_context = set()
        if self.value_search_target is None:
            self._set_value_search_count(0)
            return []

        for reg_no, reg in self.latest_regs.items():
            if self._reg_matches_value_search(reg):
                self.value_search_matches.add(reg_no)
        hits = sorted(self.value_search_matches)
        self._set_value_search_count(len(hits))
        return hits

    def search_value_now(self):
        try:
            self.value_search_mode = "decoded" if self.search_decoded_cb.isChecked() else "raw"
            self.value_search_target = self._parse_search_target()
            self.value_search_tolerance = float(self.search_tolerance_spin.value())
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Wertsuche", str(exc))
            return

        hits = self._recalculate_value_search()
        self._refresh_search_highlights()

        if hits:
            hit_text = ", ".join(str(r) for r in hits[:30])
            if len(hits) > 30:
                hit_text += f", ... (+{len(hits) - 30})"
            self._log(
                f"WERTSUCHE {self._value_search_description()}: "
                f"{len(hits)} Treffer in Register(n): {hit_text}. "
                f"Live={'an' if self.value_search_live_cb.isChecked() else 'aus'}."
            )
            first_row = self.table_rows.get(hits[0])
            if first_row is not None:
                self.register_table.scrollToItem(self.register_table.item(first_row, 0))
        else:
            self._log(
                f"WERTSUCHE {self._value_search_description()}: "
                f"kein Treffer in aktuell empfangenen Registern. "
                f"Live={'an' if self.value_search_live_cb.isChecked() else 'aus'}."
            )

    def clear_value_search(self):
        self.value_search_target = None
        self.value_search_matches = set()
        self.value_search_context = set()
        self._set_value_search_count(0)
        self._refresh_search_highlights()
        self._log("WERTSUCHE Markierung gelöscht.")

    def _recalculate_name_search(self) -> list[int]:
        self.name_search_matches = set()
        text = self.name_search_edit.text().strip() if hasattr(self, "name_search_edit") else ""
        if not text:
            self._set_name_search_count(0)
            return []
        try:
            if self.name_search_regex_cb.isChecked():
                pattern = re.compile(text, re.IGNORECASE)
                for reg_no, reg in self.latest_regs.items():
                    if pattern.search(str(reg.name or "")):
                        self.name_search_matches.add(reg_no)
            else:
                needle = text.lower()
                for reg_no, reg in self.latest_regs.items():
                    if needle in str(reg.name or "").lower():
                        self.name_search_matches.add(reg_no)
        except re.error as exc:
            raise ValueError(f"Regex ungültig: {exc}")
        hits = sorted(self.name_search_matches)
        self._set_name_search_count(len(hits))
        return hits

    def search_name_now(self):
        try:
            hits = self._recalculate_name_search()
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Namenssuche", str(exc))
            return
        self._refresh_search_highlights()
        text = self.name_search_edit.text().strip()
        if hits:
            hit_text = ", ".join(str(r) for r in hits[:30])
            if len(hits) > 30:
                hit_text += f", ... (+{len(hits) - 30})"
            self._log(f"NAMENSSUCHE '{text}': {len(hits)} Treffer: {hit_text}")
            first_row = self.table_rows.get(hits[0])
            if first_row is not None:
                self.register_table.scrollToItem(self.register_table.item(first_row, 0))
        else:
            self._log(f"NAMENSSUCHE '{text}': kein Treffer im Namensfeld.")

    def clear_name_search(self):
        self.name_search_edit.clear()
        self.name_search_matches = set()
        self._set_name_search_count(0)
        self._refresh_search_highlights()
        self._log("NAMENSSUCHE Markierung gelöscht.")

    def _check_endblock_signature(self, frame, start_addr: int):
        # Viele 90er-Blöcke beginnen mit einer festen Signatur.
        # Beispiel aus bekannten Dumps: 5AA6 3232 3130 3235 3034 3735.
        expected = [22342, 12850, 12592, 12853, 12340, 14133]
        if len(frame.registers) < len(expected):
            return
        starts = {1001, 1091, 1181, 1271, 1361, 1451, 1541, 2001, 2091}
        if start_addr not in starts:
            return
        got = [int(r.raw_value) & 0xFFFF for r in frame.registers[:len(expected)]]
        if got == expected:
            return
        got_text = ", ".join(f"0x{v:04X}" for v in got)
        self._log(f"WARNUNG: Blocksignatur bei {start_addr}/0x{start_addr:04X} unerwartet: {got_text}")

    def _remember_display_read_request(self, frame) -> None:
        """Merkt passive Display/HMI-Read-Requests, damit die folgende Response
        einem Startregister zugeordnet werden kann. Das ist nur fuer Display-Modbus
        aktiv; Warmlink/Standard-Modbus bleiben unverändert.
        """
        if self.current_backend_key() != "display_modbus":
            return
        if frame.mode != "read-request" or not frame.crc_ok:
            return
        if int(frame.length_field) <= 0:
            return
        now = time.time()
        self.observed_display_read_requests = [
            r for r in self.observed_display_read_requests
            if now - float(r.get("time", now)) < 8.0
        ]
        self.observed_display_read_requests.append({
            "slave_addr": int(frame.slave_addr),
            "addr": int(frame.typ),
            "quantity": int(frame.length_field),
            "time": now,
        })

    def _apply_observed_display_read_response(self, frame) -> bool:
        """Ordnet passive Display/HMI-Read-Responses dem vorher gesehenen
        Read-Request gleicher Adresse/Laenge zu und dekodiert so die Register.
        """
        if self.current_backend_key() != "display_modbus":
            return False
        if frame.mode != "read-response" or not frame.crc_ok:
            return False
        now = time.time()
        self.observed_display_read_requests = [
            r for r in self.observed_display_read_requests
            if now - float(r.get("time", now)) < 8.0
        ]
        for req in list(self.observed_display_read_requests):
            if int(req["slave_addr"]) != int(frame.slave_addr):
                continue
            quantity = int(req["quantity"])
            if len(frame.payload) != quantity * 2:
                continue
            start_addr = int(req["addr"])
            frame.typ = start_addr
            frame.length_field = quantity
            # Label am Frame merken, damit Display-Backend gezielte Init-WP-Paketreads
            # anders behandeln kann als manuelle/DWIN-Diagnose-Reads.
            req_label = str(req.get("label", ""))
            try:
                frame.pending_read_label = req_label
            except Exception:
                pass
            # Im Display-Modbus-Modus getrennt dekodieren: DWIN-/Display-Adressen
            # bekommen Diagnose-Namen, ohne das normale Warmlink-Mapping zu veraendern.
            # Ausnahme: gezielte WP-Paketblock-Reads auf Display Unit 0x03 sollen mit dem
            # normalen Warmlink/WP-Mapping dekodiert und ins Hauptfenster übernommen werden.
            # Fix10: 0x03/1001ff..1541ff sind echte WP-Parameterpakete im
            # Display-Speicher. Auch wenn sie passiv vom Display-Bus kommen,
            # muessen sie mit dem normalen WP-/Warmlink-Mapping dekodiert werden,
            # sonst fehlen Value-Maps/Klartexte wie 1012: 0=WW, 1=Heizen, 2=Kuehlen.
            is_display_wp_param_packet = (
                int(frame.slave_addr) == 0x03
                and int(start_addr) in {1001, 1091, 1181, 1271, 1361, 1451, 1541}
            )
            force_wp_map = (
                "WP-Paketblock" in req_label
                or "Display Init Paketblock" in req_label
                or is_display_wp_param_packet
            )
            use_display_map = (
                self.current_backend_key() == "display_modbus"
                and not force_wp_map
                and (
                    "DWIN" in req_label
                    or "Display" in req_label
                    or int(frame.slave_addr) in {0x02, 0x03, 0x04, 0x05}
                    or int(start_addr) >= 3000
                    or 0x1200 <= int(start_addr) <= 0x1AFF
                )
            )
            decode_map = getattr(self, "display_regmap", self.regmap) if use_display_map else self.regmap
            if int(frame.slave_addr) == 1 and 2099 <= start_addr <= 2149 and self.current_backend_key() == "display_modbus":
                decode_map = self.unit1_regmap
            frame.registers = decode_read_response_registers(frame, start_addr, decode_map)
            self._check_endblock_signature(frame, start_addr)
            self.observed_display_read_requests.remove(req)
            self._log(
                f"DISPLAY-HMI passive Response zugeordnet: bus=0x{frame.slave_addr:02X}, "
                f"addr={start_addr} / 0x{start_addr:04X}, {quantity} Register"
            )
            if frame.registers:
                value_lines = []
                for reg in frame.registers[:8]:
                    name = f" {reg.name}" if reg.name else ""
                    value_lines.append(f"{reg.reg}={reg.raw_value}/0x{reg.raw_value:04X} ({reg.display_value}){name}")
                more = "" if len(frame.registers) <= 8 else f" ... (+{len(frame.registers) - 8})"
                self._log("DISPLAY-HMI passive Werte: " + "; ".join(value_lines) + more)
            return True
        return False

    def _display_hmi_log_block_diff(self, frame) -> None:
        """Display-/HMI-Diagnose: Rohwerte bestimmter Blöcke vergleichen.

        Ziel ist die Suche nach dem echten Ist-/Betriebsstatus, der am Display
        angezeigt wird, aber bisher nicht als normales Register 2012 im
        Display-Mitschnitt auftaucht. Die Ausgabe ist reine Diagnose und ändert
        keine Registerwerte in der Hauptliste.
        """
        if self.current_backend_key() != "display_modbus":
            return
        if not getattr(frame, "crc_ok", False) or not getattr(frame, "registers", None):
            return

        slave = int(frame.slave_addr)
        start = int(frame.typ)
        mode = str(frame.mode)

        tracked = False
        label = ""
        # Roh-/Statusblock der Hauptplatine: gesperrt, aber vollständig beobachten.
        if slave == 0x01 and start in {1999, 2001} and mode in {"word-frame", "write-request"}:
            tracked = True
            label = "0x01/1999ff Rohstatus"
        # Sauber zuordenbarer 2099ff-Block: Kandidaten fuer Iststatus/Icons/Zähler.
        elif slave == 0x01 and start == 2099 and mode == "read-response":
            tracked = True
            label = "0x01/2099ff Live-/Status"
        # DWIN-Anzeigeblock: kann Icons/Display-Seiten enthalten.
        elif slave in {0x02, 0x03} and start == 3001 and mode == "read-response":
            tracked = True
            label = f"0x{slave:02X}/3001ff DWIN-Anzeige"
        # HMI-Parameterpaket: hier sehen wir 1012 als Soll-/Auswahlmodus.
        elif slave == 0x03 and start in {1001, 1091, 1181, 1271, 1361, 1451, 1541} and mode in {"word-frame", "read-response", "write-request"}:
            tracked = True
            label = f"0x03/{start}ff Parameter"
        # 0x05 schreibt bisher meist Nullblöcke; trotzdem als Fremdblock beobachten.
        elif slave == 0x05 and start in {1001, 2000} and mode in {"word-frame", "read-response"}:
            tracked = True
            label = f"0x05/{start}ff Fremdblock"

        if not tracked:
            return

        words = [int(r.raw_value) & 0xFFFF for r in frame.registers]
        key = (slave, start, mode)
        old_words = self.display_hmi_block_snapshots.get(key)
        self.display_hmi_block_snapshots[key] = words
        self.display_hmi_block_snapshot_times[key] = time.monotonic()
        self._record_display_parameter_packet(frame)

        def reg_label(index: int) -> str:
            return f"{start + index}/W{index + 1}"

        def fmt_word(index: int, value: int) -> str:
            return f"{reg_label(index)}={value}/0x{value:04X}"

        if old_words is None:
            # Erste Sichtung: bei kleinen/unklaren Blöcken vollständig, bei langen
            # Blöcken Anfang + wichtige Verdachtswörter loggen.
            if len(words) <= 24:
                preview = ", ".join(fmt_word(i, v) for i, v in enumerate(words))
            else:
                head = [fmt_word(i, words[i]) for i in range(min(12, len(words)))]
                suspects = []
                for reg_no in (1012, 2012, 2105, 2108, 2110, 2115, 2116, 2118, 2120):
                    idx = reg_no - start
                    if 0 <= idx < len(words):
                        suspects.append(fmt_word(idx, words[idx]))
                tail = [fmt_word(len(words) - 1, words[-1])] if words else []
                preview = ", ".join(dict.fromkeys(head + suspects + tail))
            self._log(
                f"DISPLAY-HMI SNAPSHOT {label} ({len(words)} Wörter, mode={mode}): {preview}"
            )
            return

        changes = []
        max_len = max(len(old_words), len(words))
        for i in range(max_len):
            old = old_words[i] if i < len(old_words) else None
            new = words[i] if i < len(words) else None
            if old == new:
                continue
            if old is None:
                changes.append(f"{reg_label(i)}: -- -> {new}/0x{new:04X}")
            elif new is None:
                changes.append(f"{reg_label(i)}: {old}/0x{old:04X} -> --")
            else:
                changes.append(f"{reg_label(i)}: {old}/0x{old:04X} -> {new}/0x{new:04X}")

        if not changes:
            return

        # Bei Display-Diagnose nicht jeden Refresh überladen, aber genug zeigen,
        # um Kandidaten für den Istmodus zu finden.
        shown = changes[:18]
        more = "" if len(changes) <= len(shown) else f" ... (+{len(changes) - len(shown)} weitere)"
        self._log(f"DISPLAY-HMI DIFF {label}: " + "; ".join(shown) + more)

        # Zusatzhinweis, wenn sich in einem Block genau kleine 0..4-Werte ändern:
        # Das sind interessante Kandidaten für Betriebsmodus/Icon/Seitenstatus.
        candidates = []
        for i, (old, new) in enumerate(zip(old_words, words)):
            if old != new and 0 <= int(new) <= 4:
                candidates.append(f"{reg_label(i)}={new}")
        if candidates:
            self._log(
                "DISPLAY-HMI KANDIDAT Istmodus/Icon kleiner Code: "
                + ", ".join(candidates[:12])
                + (" ..." if len(candidates) > 12 else "")
            )

    def _display_hmi_log_safe_display_values(self, frame, matched_pending_read: bool = False) -> None:
        """Loggt sichere Display-Bus-Werte separat, ohne die Warmlink-Hauptliste zu ändern.

        Fix9: Fix8 war zu hart und hat auch die bekannten 10xx-Parameterpakete
        aus dem Display-Mitschnitt komplett "stumm" gemacht. Diese Werte sind für
        die Diagnose nützlich, dürfen aber nicht in latest_regs/last_values landen,
        weil sonst Warmlink-Register wie 2101ff überschrieben/verfälscht werden.
        """
        if self.current_backend_key() != "display_modbus":
            return
        if matched_pending_read:
            return
        if not getattr(frame, "crc_ok", False) or not getattr(frame, "registers", None):
            return

        slave = int(frame.slave_addr)
        start = int(frame.typ)
        mode = str(frame.mode)

        safe_param_starts = {1001, 1091, 1181, 1271, 1361, 1451, 1541}
        should_log = False
        label = ""

        # Von der Display-/DWIN-Unit 0x03 kommende Parameterpakete sind bekannte
        # 10xx/11xx/12xx... Einstellwerte. Wir loggen sie als DREG separat.
        if slave == 0x03 and start in safe_param_starts and mode in {"word-frame", "read-response"}:
            should_log = True
            label = f"Display-Parameterpaket 0x03/{start}ff"

        if not should_log:
            return

        changes = []
        for reg in frame.registers:
            reg_no = int(reg.reg)
            raw = int(reg.raw_value) & 0xFFFF
            old = self.display_last_values.get(reg_no)
            self.display_latest_regs[reg_no] = reg
            if old == raw:
                continue
            self.display_last_values[reg_no] = raw
            name = f" {reg.name}" if getattr(reg, "name", "") else ""
            changes.append(f"DREG {reg_no}{name}: {'--' if old is None else old} -> {raw} ({reg.display_value})")

        if changes:
            self._log(f"DISPLAY-HMI {label}: {len(changes)} getrennte Diagnosewerte geändert (nicht Hauptliste).")
            for line in changes[:80]:
                self._log(line)
            if len(changes) > 80:
                self._log(f"DISPLAY-HMI {label}: ... (+{len(changes) - 80} weitere DREG-Änderungen)")

    def _display_hmi_virtual_regs_0x01_2099(self, frame) -> list[DecodedRegister]:
        """Project complete Unit-1 telemetry into stable, read-only FoxAir IDs."""
        if (int(frame.slave_addr) != 1 or int(frame.typ) != 2099
                or frame.mode != "read-response" or not frame.crc_ok
                or len(frame.registers) != 51 or len(frame.payload) != 102):
            return []
        registers = []
        for index, original in enumerate(frame.registers):
            virtual = 91099 + index
            info = self.display_regmap.get(virtual)
            raw = int(original.raw_value) & 0xFFFF
            registers.append(DecodedRegister(
                slave_addr=1, reg=virtual, index=index, frame_type=91099,
                raw_value=raw, signed_value=s16(raw),
                display_value=format_value_by_type(raw, info.dtype, info.value_map, info.bit_map),
                name=info.name, dtype=info.dtype, timestamp=original.timestamp,
            ))
        return registers

    def _display_hmi_promote_0x01_2099_virtual(self, frame) -> bool:
        if self.current_backend_key() != "display_modbus":
            return False
        if int(getattr(frame, "slave_addr", -1)) != 0x01:
            return False
        if int(getattr(frame, "typ", -1)) != 2099:
            return False
        if str(getattr(frame, "mode", "")) != "read-response":
            return False
        if not getattr(frame, "registers", None):
            return False
        projected = self._display_hmi_virtual_regs_0x01_2099(frame)
        if not projected:
            return False
        frame.registers = projected
        frame.typ = 91099
        frame.length_field = len(frame.registers)
        return True

    def _display_hmi_is_extra_main_window_candidate(self, frame) -> bool:
        """PRIVATE fix12: zusätzliche Display-Bus-Werte ins Hauptfenster übernehmen.

        Ziel:
        - DWIN-/Display-Werte ab 3000 sichtbar machen, weil die WP diese Werte
          vom Display zyklisch abfragt (z. B. 3001ff / 3011 / 3021).
        - Fremdteilnehmer 0x04/0x05 nur dann übernehmen, wenn deren Register-
          nummern nicht mit bekannten WP-/Warmlink-Registern kollidieren.

        Warmlink RAW und Standard-Modbus rufen diese Logik nicht auf.
        """
        if self.current_backend_key() != "display_modbus":
            return False
        if not getattr(frame, "crc_ok", False) or not getattr(frame, "registers", None):
            return False
        mode = str(getattr(frame, "mode", ""))
        if mode not in {"read-response", "word-frame", "write-request"}:
            return False
        slave = int(getattr(frame, "slave_addr", 0) or 0)
        start = int(getattr(frame, "typ", 0) or 0)
        regs = list(getattr(frame, "registers", []) or [])

        # Unit 0x03: belegter DWIN-/Display-Speicher ab 3000.
        # Der optionale Kanal 0x02 darf bestehende Displaywerte nicht ersetzen.
        if slave == 0x03 and start >= 3000:
            return all(
                int(reg.reg) not in self.latest_regs
                or int(self.latest_regs[int(reg.reg)].slave_addr) == slave
                for reg in regs
            )

        # Unit 0x04/0x05: nur unbekannte/nicht belegte Registerbereiche in die
        # Hauptliste übernehmen. Bekannte WP-Register wie 1001ff/2000ff bleiben
        # Diagnose, damit Null-/Fremdblöcke keine echten WP-Werte überschreiben.
        if slave in {0x04, 0x05}:
            wp_known = getattr(self.regmap, "items", {})
            for reg in regs:
                reg_no = int(getattr(reg, "reg", 0) or 0)
                display_known = getattr(getattr(self, "display_regmap", None), "items", {})
                existing = self.latest_regs.get(reg_no)
                if reg_no in wp_known or reg_no in display_known or (existing is not None and existing.slave_addr != slave):
                    return False
            # Sicherheitsgurt: Niedrige unbekannte Bereiche nur dann aufnehmen,
            # wenn sie sicher außerhalb der bekannten WP-Paketzone liegen.
            if start >= 3000:
                return True
            if all((int(getattr(r, "reg", 0) or 0) < 1000 or int(getattr(r, "reg", 0) or 0) > 2300) for r in regs):
                return True

        return False

    def _display_hmi_should_apply_registers(self, frame, expected_slave: int, matched_pending_read: bool, matched_passive_read: bool) -> bool:
        """Entscheidet, welche Display/HMI-Register in die Hauptliste dürfen.

        Fix8: Display-/DWIN-Bus bleibt grundsaetzlich Diagnose. Die Hauptliste nutzt
        normalerweise das Warmlink/WP-Mapping und nur vertrauenswuerdige Quellen.
        V0.2.38 fix5: validierte aktive Display-Init-WP-Paketbloecke 0x03/10xx
        duerfen vorerst wieder ins Hauptfenster, bis ein besserer Init-Weg gefunden ist.
        """
        if not getattr(frame, "crc_ok", False):
            return False
        # Unit 1 must be projected before the generic matched-request branch.
        if int(frame.slave_addr) == 1 and int(frame.typ) == 2099:
            return self._display_hmi_promote_0x01_2099_virtual(frame)
        if matched_pending_read:
            pending_label = str(getattr(frame, "pending_read_label", ""))
            if (
                "WP-Paketblock" in pending_label
                and int(frame.slave_addr) == 0x03
                and int(frame.typ) in {1001, 1091, 1181, 1271, 1361, 1451, 1541, 2001, 2091}
            ):
                info = self._validated_packet_info_from_regs(int(frame.typ), frame.registers)
                if info:
                    self._log(
                        f"DISPLAY-HMI: aktiver WP-Paketblock 0x03/{frame.typ}ff validiert; "
                        "wird vorerst wieder in die Hauptliste uebernommen."
                    )
                    return True
                else:
                    self._log(
                        f"DISPLAY-HMI: aktiver WP-Paketblock 0x03/{frame.typ}ff ohne gültigen Paketkopf; "
                        "nicht übernommen."
                    )
                return False
            if self._display_hmi_is_extra_main_window_candidate(frame):
                self._log(
                    f"DISPLAY-HMI fix12: aktive/manuelle Display-Antwort Bus 0x{frame.slave_addr:02X} "
                    f"{frame.typ}/0x{frame.typ:04X} wird als zusätzlicher Display-Wert in die Hauptliste übernommen."
                )
                return True
            self._log(
                f"DISPLAY-HMI: manuelle Antwort addr {frame.typ}/0x{frame.typ:04X} "
                "nur im Popup/Log ausgewertet; nicht in Haupt-Registerliste übernommen."
            )
            return False

        # Hauptdaten vom Display-Bus: die WP schreibt diese Bloecke als
        # Broadcast auf den Bus. Das sind echte Warmlink/WP-Register und duerfen
        # daher wieder in die Hauptliste.
        if int(frame.slave_addr) == 0x00 and int(frame.typ) in {2001, 2091} and frame.mode in {"word-frame", "write-request"}:
            self._log(
                f"DISPLAY-HMI: Broadcast 0x00/{frame.typ}ff als echte WP-Livewerte "
                "in Hauptliste übernommen."
            )
            return True

        # 0x01 / 1999ff bzw. 2001ff erscheint auf dem Displaybus häufig als
        # FC16-ACK bzw. unklarer Statuspfad. Nur Diagnose, keine Hauptliste.
        if int(frame.slave_addr) == 0x01 and int(frame.typ) in {1999, 2001}:
            if frame.mode == "write-response":
                self._log(
                    f"DISPLAY-HMI DEBUG: Addr 0x01 / {frame.typ}ff FC16-ACK ohne Nutzdaten "
                    "gesehen; 1999/2001-Statusblock nicht übernommen."
                )
                return False
            if frame.mode in {"word-frame", "write-request"}:
                preview = ""
                if frame.registers:
                    pairs = [f"{r.reg}={r.raw_value}/0x{r.raw_value:04X}" for r in frame.registers[:8]]
                    preview = "; Wertevorschau: " + ", ".join(pairs)
                    if len(frame.registers) > 8:
                        preview += f", ... (+{len(frame.registers) - 8})"
                self._log(
                    f"DISPLAY-HMI DEBUG: Addr 0x01 / {frame.typ}ff {frame.mode} "
                    f"mit {len(frame.registers)} dekodierten Worten gesperrt; "
                    "20xx/2012 daraus aktuell nicht vertrauenswürdig" + preview
                )
                return False

        if int(frame.slave_addr) == 0x03 and int(frame.typ) in {1001, 1091, 1181, 1271, 1361, 1451, 1541}:
            self._log(
                f"DISPLAY-HMI: bekanntes 10xx/Parameterpaket 0x03/{frame.typ}ff "
                "wieder in Hauptliste übernommen."
            )
            return bool(self._validated_packet_info_from_regs(frame.typ, frame.registers))

        if self._display_hmi_is_extra_main_window_candidate(frame):
            self._log(
                f"DISPLAY-HMI fix12: Bus 0x{frame.slave_addr:02X} "
                f"{frame.typ}/0x{frame.typ:04X} mode={frame.mode} "
                "als zusätzlicher Display-/Fremdwert in die Hauptliste übernommen."
            )
            return True

        if frame.registers:
            self._log(
                f"DISPLAY-HMI: Registerwerte von Bus 0x{frame.slave_addr:02X}, "
                f"Quelle {frame.typ}/0x{frame.typ:04X}, mode={frame.mode} "
                "nicht in Hauptliste übernommen."
            )
        return False

    def _pending_read_timeout_s(self, req: dict[str, Any]) -> float:
        if req.get("scheduler"):
            return req.get("timeout_s", WARMLINK_READ_TIMEOUT_S)
        label = str(req.get("label", ""))
        if label.startswith("manuell") or label.startswith("manuelles Popup"):
            return 5.0
        return 15.0

    def has_pending_read_request(self, label: str, slave_addr: Optional[int] = None) -> bool:
        for req in list(getattr(self, "pending_read_requests", []) or []):
            if str(req.get("label", "")) != str(label):
                continue
            if slave_addr is not None and int(req.get("slave_addr", -1)) != int(slave_addr):
                continue
            return True
        return False

    def remove_pending_read_requests_by_label(self, labels: set[str], log_prefix: str = "READ") -> int:
        labels = {str(label) for label in labels}
        scheduler = getattr(self, "warmlink_read_scheduler", None)
        if scheduler:
            scheduler.cancel_labels(labels)
        removed = 0
        for req in list(getattr(self, "pending_read_requests", []) or []):
            if str(req.get("label", "")) not in labels or req.get("scheduler"):
                continue
            try:
                self.pending_read_requests.remove(req)
                removed += 1
            except ValueError:
                pass
        dlg = getattr(self, "dual_logger_dialog", None)
        display_pending = getattr(dlg, "display_pending_reads", None) if dlg is not None else None
        if isinstance(display_pending, list):
            keep = [req for req in display_pending if str(req.get("label", "")) not in labels]
            removed += len(display_pending) - len(keep)
            display_pending[:] = keep
        if removed:
            self._log(f"{log_prefix}: {removed} alte Pending-Read(s) entfernt: {', '.join(sorted(labels))}", force=True)
        return removed

    def _check_pending_read_timeouts(self) -> None:
        now = time.time()
        for req in list(getattr(self, "pending_read_requests", []) or []):
            if req.get("tcp_queued") and now - req.get("time", now) < 60:
                continue
            if req.get("scheduler") and not req.get("timeout_reported"):
                continue  # The scheduler owns the only transport-started deadline.
            timeout_s = self._pending_read_timeout_s(req)
            if now - float(req.get("time", now)) < timeout_s:
                continue
            try:
                self.pending_read_requests.remove(req)
            except ValueError:
                continue
            if packed_write := req.get("packed_write"):
                packed_write[-1]("Keine frische Antwort. Schreibauftrag abgebrochen.")
            scheduler = getattr(self, "warmlink_read_scheduler", None)
            if req.get("scheduler") and scheduler:
                scheduler.complete(req, timeout=True)
            addr = int(req.get("addr", req.get("wire_addr", 0)))
            qty = int(req.get("quantity", 1))
            label = f" ({req.get('label')})" if req.get("label") else ""
            qty_text = "" if qty == 1 else f", {qty} Register"
            rx_bytes_at_send = int(req.get("rx_count_at_send", 0))
            rx_bytes_now = rx_bytes_at_send
            restbuffer_present = bool(req.get("restbuffer_at_send", False))
            restbuffer_len = int(req.get("restbuffer_len_at_send", 0))
            worker = self._active_io_worker()
            if worker is not None:
                rx_bytes_now = int(getattr(worker, "total_rx_bytes", rx_bytes_at_send))
                restbuffer_len = len(getattr(worker, "buf", b"") or b"")
                restbuffer_present = restbuffer_present or restbuffer_len > 0
            rx_during_wait = rx_bytes_now > rx_bytes_at_send
            self._log(
                f"READ Timeout{label}: {addr}{qty_text}; "
                f"RX waehrend Wartezeit: {'ja' if rx_during_wait else 'nein'} "
                f"({max(0, rx_bytes_now - rx_bytes_at_send)} Byte); "
                f"Restbuffer vorhanden: {'ja' if restbuffer_present else 'nein'}"
                f"{f' ({restbuffer_len} Byte)' if restbuffer_present else ''}",
                force=True,
            )
            req_label = str(req.get("label", ""))
            if req_label == "Auto-Poll Start" and self.live_poll_timer.isActive():
                self.live_poll_next.start(250)
            if req_label.startswith("manuelles Popup") and self.manual_register_dialog is not None and self.manual_register_dialog.isVisible():
                try:
                    self.manual_register_dialog.show_read_timeout(addr, qty)
                except AttributeError:
                    pass
            if req_label.startswith("Popup Register"):
                key = (int(req.get("slave_addr", DEFAULT_BUS_ADDR)), int(req.get("addr", addr)))
                dialog = getattr(self, "register_write_dialogs", {}).get(key)
                if dialog is not None and dialog.isVisible():
                    try:
                        dialog.show_write_readback_timeout()
                    except AttributeError:
                        pass
            timer_labels = {
                getattr(OnOffTimerEditorDialog, "TIMER_READ_LABEL_SILENT", "Silentmodus Timer 1244-1249"),
                getattr(OnOffTimerEditorDialog, "TIMER_READ_LABEL_ONOFF", "WP Ein/Aus Timer 1256-1270"),
                OnOffTimerEditorDialog.TIMER_READ_LABEL_CIRCULATION,
            }
            if req_label in timer_labels:
                timer_dialog = getattr(self, "onoff_timer_dialog", None)
                if timer_dialog is not None and timer_dialog.isVisible():
                    timer_dialog.show_timer_read_timeout(req_label, addr, qty)
            if req_label == getattr(TimerEditorDialog, "TIMER_READ_LABEL", "Timer Bereich 1281-1325"):
                timer_dialog = getattr(self, "timer_dialog", None)
                if timer_dialog is not None and timer_dialog.isVisible():
                    timer_dialog.show_timer_read_timeout(req_label, addr, qty)
            if req_label == "Lastausgang 2019":
                load_dialog = getattr(self, "load_output_dialog", None)
                if load_dialog is not None and load_dialog.isVisible():
                    load_dialog.show_read_timeout()
            if req_label in SystemIOStatusDecoderDialog.READ_LABELS:
                system_io_dialog = getattr(self, "system_io_dialog", None)
                if system_io_dialog is not None and system_io_dialog.isVisible():
                    system_io_dialog.show_read_timeout(req_label)
            if req_label in {"Störung: Lastausgang 2019", "Störung: Fehlerregister 2081-2090"}:
                fault_dialog = getattr(self, "fault_dialog", None)
                if fault_dialog is not None and fault_dialog.isVisible():
                    fault_dialog.show_read_timeout()
            if str(req.get("label", "")) in (SGReadyEditorDialog.READ_LABEL_VALUES, SGReadyEditorDialog.READ_LABEL_STATUS, SGReadyEditorDialog.READ_LABEL_VIRTUAL):
                sg_dialog = getattr(self, "sg_dialog", None)
                if sg_dialog is not None and sg_dialog.isVisible():
                    if str(req.get("label", "")) == SGReadyEditorDialog.READ_LABEL_STATUS:
                        sg_dialog.show_sg_status_timeout()
                    elif str(req.get("label", "")) == SGReadyEditorDialog.READ_LABEL_VIRTUAL:
                        sg_dialog.status_label.setText("Virtueller SG-Modus 8801 Timeout / keine Antwort.")
                    else:
                        sg_dialog.status_label.setText("SG Ready Werte Timeout / keine Antwort.")
            if req_label.startswith("WP-Steuerung"):
                wp_dialog = getattr(self, "wp_control_dialog", None)
                if wp_dialog is not None and wp_dialog.isVisible():
                    wp_dialog.show_read_timeout()
            if req_label.startswith("AT-Kompensation"):
                at_dialog = getattr(self, "at_comp_dialog", None)
                if at_dialog is not None and at_dialog.isVisible():
                    at_dialog.show_read_timeout()

    def _apply_pending_read_response(self, frame) -> bool:
        if frame.mode != "read-response" or not frame.crc_ok:
            return False
        if self.pending_read_requests:
            logger_only = all(str(req.get("label", "")).startswith("CSV Logger ") for req in self.pending_read_requests)
            self._log(f"DEBUG Pending-Read-Pruefung: {len(self.pending_read_requests)} offen fuer RX read-response bus=0x{int(frame.slave_addr):02X}, bytes={len(frame.payload)}", level=7, force=not logger_only)
        self._check_pending_read_timeouts()
        requests = list(self.pending_read_requests)
        if self.current_backend_key() == "warmlink_raw" and getattr(self, "warmlink_read_scheduler", None):
            active = self.warmlink_read_scheduler.matching(int(frame.slave_addr), len(frame.payload))
            requests = [active] if active is not None else []
            if active is None:
                self.warmlink_read_scheduler.unmatched_response(int(frame.slave_addr), len(frame.payload))
        for req in requests:
            if getattr(frame, "transaction_id", None) is not None and frame.request_context is not req:
                continue
            if int(req["slave_addr"]) != int(frame.slave_addr):
                continue
            quantity = int(req["quantity"])
            if len(frame.payload) != quantity * 2:
                continue
            if req.get("packed_write") and not req.get("packed_sent"):
                continue
            start_addr = int(req["addr"])
            frame.typ = start_addr
            frame.length_field = quantity
            # Im Display-Modbus-Modus getrennt dekodieren: DWIN-/Display-Adressen
            # bekommen Diagnose-Namen, ohne das normale Warmlink-Mapping zu veraendern.
            req_label = str(req.get("label", ""))
            try:
                frame.pending_read_label = req_label
            except Exception:
                pass
            # Fix10: passive/aktive 0x03/1001ff..1541ff-Paketantworten sind
            # WP-Parameterpakete, keine DWIN-Diagnosewerte. Mit WP-Mapping bleiben
            # Klartexte/Value-Maps wie 1012=Heizen/Kuehlen/WW auch nach einem
            # Bedienwert-Write sichtbar.
            is_display_wp_param_packet = (
                int(frame.slave_addr) == 0x03
                and int(start_addr) in {1001, 1091, 1181, 1271, 1361, 1451, 1541}
            )
            force_wp_map = (
                "WP-Paketblock" in req_label
                or "Display Init Paketblock" in req_label
                or is_display_wp_param_packet
            )
            is_main_diagnostic = req_label in SystemIOStatusDecoderDialog.READ_LABELS
            use_display_map = (
                self.current_backend_key() == "display_modbus"
                and not force_wp_map
                and not is_main_diagnostic
                and (
                    "DWIN" in req_label
                    or "Display" in req_label
                    or int(frame.slave_addr) in {0x02, 0x03, 0x04, 0x05}
                    or int(start_addr) >= 3000
                    or 0x1200 <= int(start_addr) <= 0x1AFF
                )
            )
            decode_map = getattr(self, "display_regmap", self.regmap) if use_display_map else self.regmap
            if int(frame.slave_addr) == 1 and 2099 <= start_addr <= 2149 and self.current_backend_key() == "display_modbus":
                decode_map = self.unit1_regmap
            frame.registers = decode_read_response_registers(frame, start_addr, decode_map)
            # Falls mehrere Display-Reads doch einmal überlappen: WP-Paketkopf enthält
            # den echten internen Start im Wort 10. Dann nach internem Start neu dekodieren.
            if force_wp_map:
                info = self._validated_packet_info_from_regs(start_addr, frame.registers)
                if not info and len(getattr(frame, "registers", []) or []) >= 10:
                    internal_start = int(frame.registers[9].raw_value) & 0xFFFF
                    if internal_start in {1001, 1091, 1181, 1271, 1361, 1451, 1541, 2001, 2091}:
                        frame.typ = internal_start
                        start_addr = internal_start
                        frame.registers = decode_read_response_registers(frame, start_addr, self.regmap)
                        self._log(
                            f"DISPLAY-INIT: Antwort per internem Paketstart neu zugeordnet: "
                            f"{int(req.get('addr', start_addr))}/0x{int(req.get('addr', start_addr)):04X} -> "
                            f"{start_addr}/0x{start_addr:04X}"
                        )
            controller = getattr(self, "csv_logger_controller", None)
            if controller is not None and frame.crc_ok:
                controller.local_response(req, frame.registers, time.monotonic())
            self._check_endblock_signature(frame, start_addr)
            self.pending_read_requests.remove(req)
            if req_label == "Auto-Poll Start" and self.live_poll_timer.isActive():
                self.live_poll_next.start(250)
            if packed_write := req.get("packed_write"):
                position, byte, expected_context, report = packed_write
                requested_slave = req["requested_slave_addr"]
                if (expected_context != self.control_context()
                        or self._wire_slave_addr(requested_slave) != frame.slave_addr
                        or self._is_firmware_capture_mode()):
                    report("Verbindung oder Teilnehmer geändert. Schreiben abgebrochen.")
                else:
                    raw = frame.registers[0].raw_value
                    value = update_register_byte(self.regmap.get(start_addr), raw, position, byte)
                    if value == raw:
                        report("Bytefeld bereits auf dem gewünschten Wert.")
                    else:
                        self._send_validated_register_write(start_addr, value, requested_slave,
                                                            f"Popup Register {start_addr}", 0, packed=True)
                        report("Schreibauftrag gesendet.")
            if req.get("scheduler"):
                self.warmlink_read_scheduler.complete(req)
                self._warmlink_recovery_attempts = 0
            label = f" ({req.get('label')})" if req.get("label") else ""
            logger_level = 7 if req_label.startswith("CSV Logger ") else None
            self._log(f"READ/Response passt zu Anfrage{label}: {start_addr} / 0x{start_addr:04X}, {quantity} Register", level=logger_level)
            if frame.registers:
                value_lines = []
                for reg in frame.registers[:12]:
                    name = f" {reg.name}" if reg.name else ""
                    value_lines.append(f"{reg.reg}={reg.raw_value}/0x{reg.raw_value:04X} ({reg.display_value}){name}")
                more = "" if len(frame.registers) <= 12 else f" ... (+{len(frame.registers) - 12})"
                self._log("READ Werte: " + "; ".join(value_lines) + more, level=logger_level)
            if str(req.get("label", "")).startswith("manuelles Popup") and self.manual_register_dialog is not None and self.manual_register_dialog.isVisible():
                self.manual_register_dialog.show_read_response(start_addr, quantity, frame.registers)
            if req_label in {
                getattr(OnOffTimerEditorDialog, "TIMER_READ_LABEL_SILENT", "Silentmodus Timer 1244-1249"),
                getattr(OnOffTimerEditorDialog, "TIMER_READ_LABEL_ONOFF", "WP Ein/Aus Timer 1256-1270"),
                OnOffTimerEditorDialog.TIMER_READ_LABEL_CIRCULATION,
            }:
                timer_dialog = getattr(self, "onoff_timer_dialog", None)
                if timer_dialog is not None and timer_dialog.isVisible():
                    for reg in frame.registers:
                        timer_dialog.update_from_live_register(reg, force=True)
                    timer_dialog.on_timer_read_response(req_label, start_addr, quantity)
            if req_label == getattr(TimerEditorDialog, "TIMER_READ_LABEL", "Timer Bereich 1281-1325"):
                timer_dialog = getattr(self, "timer_dialog", None)
                if timer_dialog is not None and timer_dialog.isVisible():
                    for reg in frame.registers:
                        timer_dialog.update_from_live_register(reg, force=True)
                    timer_dialog.on_timer_read_response(req_label, start_addr, quantity)
            if req_label == "Lastausgang 2019":
                load_dialog = getattr(self, "load_output_dialog", None)
                if load_dialog is not None and load_dialog.isVisible():
                    for reg in frame.registers:
                        if int(reg.reg) == 2019:
                            load_dialog.set_value(int(reg.raw_value) & 0xFFFF, status_text="Lastausgänge erfolgreich gelesen.")
                            break
            if req_label in SystemIOStatusDecoderDialog.READ_LABELS:
                system_io_dialog = getattr(self, "system_io_dialog", None)
                if system_io_dialog is not None and system_io_dialog.isVisible():
                    system_io_dialog.show_read_response(req_label, frame.registers)
            if req_label in {"Störung: Lastausgang 2019", "Störung: Fehlerregister 2081-2090"}:
                fault_dialog = getattr(self, "fault_dialog", None)
                if fault_dialog is not None and fault_dialog.isVisible():
                    fault_dialog.show_read_success()
            if req_label == SGReadyEditorDialog.READ_LABEL_STATUS:
                sg_dialog = getattr(self, "sg_dialog", None)
                if sg_dialog is not None and sg_dialog.isVisible():
                    for reg in frame.registers:
                        if int(reg.reg) == 2133:
                            sg_dialog.update_from_live_register(reg, force=True)
                            break
            if req_label == SGReadyEditorDialog.READ_LABEL_VIRTUAL:
                sg_dialog = getattr(self, "sg_dialog", None)
                if sg_dialog is not None and sg_dialog.isVisible():
                    for reg in frame.registers:
                        if int(reg.reg) == 8801:
                            sg_dialog.update_from_live_register(reg, force=True)
                            sg_dialog.status_label.setText("Virtueller SG-Modus 8801 erfolgreich gelesen.")
                            break
            if req_label.startswith("WP-Steuerung"):
                wp_dialog = getattr(self, "wp_control_dialog", None)
                if wp_dialog is not None and wp_dialog.isVisible():
                    for reg in frame.registers:
                        wp_dialog.update_from_live_register(reg)
                    wp_dialog.show_read_success()
            if req_label.startswith("AT-Kompensation"):
                at_dialog = getattr(self, "at_comp_dialog", None)
                if at_dialog is not None and at_dialog.isVisible():
                    for reg in frame.registers:
                        at_dialog.update_from_live_register(reg)
                    at_dialog.show_read_success()
            if self.current_backend_key() != "display_modbus":
                for controller_name in ("warmlink_init_controller", "standard_modbus_init_controller"):
                    controller = getattr(self, controller_name, None)
                    if controller is not None and getattr(controller, "active", False):
                        try:
                            controller.notify_response(start_addr, quantity, int(frame.slave_addr))
                        except Exception:
                            pass
            return True
        return False

    def _active_io_worker(self):
        """Liefert den Worker, auf den manuell gelesen/geschrieben werden soll.

        Beim Display-Init übernimmt der ausgelagerte DisplayWorker den Bus. Die
        alte Hauptverbindung kann dann bereits EOF sein, obwohl Display-Mithören
        und aktives Senden über den DisplayWorker noch funktionieren. Manuelle
        Display-Reads/Writes müssen dann genau diesen Worker benutzen.
        """
        if self.current_backend_key() == "display_modbus":
            dlg = getattr(self, "dual_logger_dialog", None)
            aux_worker = getattr(dlg, "display_worker", None) if dlg is not None else None
            if aux_worker is not None:
                return aux_worker
        if self.connected and self.worker:
            return self.worker
        return None

    def send_read_from_fields(self):
        try:
            slave_addr = self._parse_int_text(self.write_bus_edit.text())
            addr = self._parse_int_text(self.write_addr_edit.text())
            quantity = int(self.read_count_spin.value())
            self.send_read_request(addr, quantity, slave_addr=slave_addr, label="manuell")
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Leseanforderung", str(exc))

    def _warmlink_queue_log(self, text):
        self._log(text, level=7, force="suspended" in text)

    def _send_warmlink_read(self, request):
        worker = self._active_io_worker()
        if worker is None or self._is_firmware_capture_mode():
            self.warmlink_read_scheduler.cancel()
            self.pending_read_requests = [r for r in self.pending_read_requests if not r.get("scheduler")]
            return
        # Stale legacy pending entries may not suppress or steal a scheduled read.
        self.pending_read_requests = [r for r in self.pending_read_requests if not (
            int(r.get("slave_addr", -1)) == request["slave_addr"]
            and int(r.get("wire_addr", r.get("addr", -1))) == request["wire_addr"]
            and int(r.get("quantity", -1)) == request["quantity"])]
        request.update(rx_count_at_send=int(getattr(worker, "total_rx_bytes", 0)),
                       restbuffer_at_send=bool(getattr(worker, "buf", None)),
                       restbuffer_len_at_send=len(getattr(worker, "buf", b"")))
        if request.get("expect_response", True):
            self.pending_read_requests.append(request)
        worker.enqueue_read(request["wire_addr"], request["quantity"],
            slave_addr=request["slave_addr"], post_delay_ms=request.get("delay_ms", 0))

    @Slot(int, int, int)
    def _on_warmlink_read_sent(self, addr, quantity, slave):
        for request in self.pending_read_requests:
            if (request.get("packed_write")
                    and (request["wire_addr"], request["quantity"], request["slave_addr"]) == (addr, quantity, slave)):
                request["packed_sent"] = True
                request["time"] = time.time()
                return
        scheduler = getattr(self, "warmlink_read_scheduler", None)
        if scheduler:
            scheduler.sent(addr, quantity, slave)

    @Slot(int, int, int, str)
    def _on_warmlink_read_failed(self, addr, quantity, slave, error):
        for request in self.pending_read_requests:
            if (request.get("packed_write")
                    and (request["wire_addr"], request["quantity"], request["slave_addr"]) == (addr, quantity, slave)):
                self.pending_read_requests.remove(request)
                request["packed_write"][-1]("Lesen fehlgeschlagen. Schreibauftrag abgebrochen.")
                return
        scheduler = getattr(self, "warmlink_read_scheduler", None)
        if scheduler and scheduler.active and scheduler.key(scheduler.active) == (slave, addr, quantity):
            self._warmlink_queue_log("WARMLINK READ send failed: " + error)
            request = scheduler.active
            self._warmlink_read_timeout(request)
            scheduler.complete(request, timeout=True)

    def _on_modbus_tcp_failed(self, request, error):
        if any(item is request for item in self.pending_read_requests):
            request["tcp_queued"] = False
            request["time"] = time.time() - self._pending_read_timeout_s(request) - 1
            self._check_pending_read_timeouts()
        else:
            self.pending_write_requests[:] = [item for item in self.pending_write_requests if item is not request]

    def _warmlink_read_timeout(self, request):
        request["timeout_reported"] = True
        request["time"] = time.time() - self._pending_read_timeout_s(request) - 0.01
        self._check_pending_read_timeouts()

    def send_read_request(self, addr: int, quantity: int = 1, slave_addr: int = DEFAULT_BUS_ADDR, label: str = "", delay_ms: int = 0, *, priority=None, start_delay_ms=0, expect_response=True):
        if is_virtual_register(addr):
            self._log("Virtuelle Unit-1-ID ist keine Modbus-Adresse; Quelle INV1:2099–2149 beobachten.")
            return None
        if self.current_backend_key() == "warmlink_raw" and addr <= USER_DIAG_END and addr + quantity > USER_DIAG_START:
            self._log("Diagnoseregister 6001–6090 sind über Modbus Standard erreichbar.")
            return None
        if getattr(self._active_io_worker(), "identity_service_active", False):
            return None
        # fix11: Popup-/Parameter-Aktualisierungen am Display-Bus nicht mehr als
        # normale FC03-Reads absetzen. Stattdessen den bewährten Reboot-Snapshot
        # anstoßen. Manuelle FC03-Reads bleiben absichtlich direkt möglich, damit
        # wir den gestern gefundenen Qty90-Direktlese-Pfad weiter testen können.
        if self._display_should_redirect_read_to_reboot_snapshot(addr, quantity, slave_addr, label):
            self._log(
                f"DISPLAY-SNAPSHOT fix12: Leseanforderung '{label or 'ohne Label'}' "
                f"{int(addr)}/0x{int(addr):04X}, qty={int(quantity)} wird nicht direkt gelesen, "
                "sondern über Display Reboot Fake aktualisiert."
            )
            self._start_display_reboot_snapshot(source_label=(label or f"Read {addr}/{quantity}"), force=False)
            return
        frame, wire_addr, wire_slave, note = self._build_read_frame_for_backend(addr, quantity, slave_addr)
        if any(req.get("packed_write") and req["slave_addr"] == wire_slave and req["quantity"] == quantity
               for req in self.pending_read_requests):
            self._log("Leseanfrage zurückgestellt, solange das Bytefeld-Register gelesen wird.")
            return None
        note_text = f", {note}" if note else ""
        if self.current_backend_key() == "display_modbus" and int(slave_addr) != int(wire_slave):
            note_text += f", Display-Unit aus Einstellungen verwendet: Eingabe 0x{int(slave_addr):02X} -> TX 0x{wire_slave:02X}"
        action = "READ angefordert" if self.current_backend_key() == "warmlink_raw" else "READ wird GESENDET"
        self._log(
            f"{action} [{self.current_backend_label()}]: bus=0x{wire_slave:02X}, "
            f"addr={addr}/0x{addr:04X} -> wire={wire_addr}/0x{wire_addr:04X}, "
            f"anzahl={quantity}, TX={hexdump(frame, -1)}{note_text}",
            level=7 if str(label).startswith("CSV Logger ") else None,
        )
        io_worker = self._active_io_worker()
        if io_worker is None:
            self._log("READ nicht gesendet: keine aktive Verbindung / kein aktiver Worker.")
            return

        if self.current_backend_key() == "warmlink_raw":
            if self._is_firmware_capture_mode():
                self._log("Firmware-Capture aktiv – Senden gesperrt.")
                return
            scheduler = getattr(self, "warmlink_read_scheduler", None)
            if scheduler is None:
                scheduler = self.warmlink_read_scheduler = WarmlinkRequestScheduler(self,
                    self._send_warmlink_read, self._warmlink_read_timeout, self._warmlink_queue_log, self._recover_warmlink_stream)
            return scheduler.submit({"slave_addr": wire_slave, "addr": addr, "wire_addr": wire_addr,
                "quantity": quantity, "label": label, "delay_ms": delay_ms, "expect_response": expect_response}, priority, start_delay_ms)

        # Wenn der DisplayWorker den Bus übernommen hat, landen die Antworten im
        # DualBusLoggerDialog und nicht mehr im normalen MainWindow-Framepfad.
        # Dann muss auch die Pending-Zuordnung dort eingetragen werden, sonst
        # erscheinen kurze Antworten wie 03 03 02 00 00 nur als "ohne bekannte Startadresse".
        routed_to_aux_display = False
        if self.current_backend_key() == "display_modbus":
            dlg = getattr(self, "dual_logger_dialog", None)
            aux_worker = getattr(dlg, "display_worker", None) if dlg is not None else None
            if aux_worker is not None and io_worker is aux_worker:
                routed_to_aux_display = True
                try:
                    map_key = "display" if (int(wire_addr) >= 3000 or int(wire_slave) in {0x02, 0x03, 0x05}) else "warmlink"
                    if any(
                        int(req.get("slave", -1)) == int(wire_slave)
                        and int(req.get("addr", -1)) == int(wire_addr)
                        and int(req.get("qty", -1)) == int(quantity)
                        for req in list(dlg.display_pending_reads)
                    ):
                        self._log(
                            f"DISPLAY READ nicht doppelt gestapelt: bus=0x{int(wire_slave):02X}, "
                            f"wire=0x{int(wire_addr):04X}, qty={int(quantity)}.",
                            level=6,
                            force=True,
                        )
                        return
                    dlg.display_pending_reads.append({
                        "slave": int(wire_slave),
                        "addr": int(wire_addr),
                        "qty": int(quantity),
                        "label": str(label or "manuell"),
                        "map": map_key,
                        "queued_at": time.monotonic(),
                    })
                    if len(dlg.display_pending_reads) > 220:
                        del dlg.display_pending_reads[:len(dlg.display_pending_reads) - 220]
                except Exception as exc:
                    self._log(f"DISPLAY WARN: Pending-Read im DisplayWorker konnte nicht eingetragen werden: {exc}")

        if not routed_to_aux_display:
            for req in list(getattr(self, "pending_read_requests", []) or []):
                if (
                    int(req.get("slave_addr", -1)) == int(wire_slave)
                    and int(req.get("wire_addr", -1)) == int(wire_addr)
                    and int(req.get("quantity", -1)) == int(quantity)
                ):
                    self._log(
                        f"READ nicht doppelt gestapelt: identischer Pending-Read bereits offen "
                        f"(bus=0x{int(wire_slave):02X}, addr={int(addr)}/0x{int(addr):04X}, qty={int(quantity)}, "
                        f"bestehend={req.get('label') or '-'}, neu={label or '-'}).",
                        level=6,
                        force=True,
                    )
                    return
            read_request = {
                "slave_addr": wire_slave,
                "addr": addr,
                "wire_addr": wire_addr,
                "quantity": quantity,
                "label": label,
                "time": time.time(),
                "rx_count_at_send": int(getattr(io_worker, "total_rx_bytes", 0)),
                "restbuffer_at_send": bool(getattr(io_worker, "buf", None)),
                "restbuffer_len_at_send": len(getattr(io_worker, "buf", b"") or b""),
            }
            self.pending_read_requests.append(read_request)
            self._log(
                f"DEBUG Pending-Read offen: bus=0x{int(wire_slave):02X}, "
                f"addr={int(addr)}/0x{int(addr):04X}, qty={int(quantity)}, label={label or '-'}",
                level=7, force=not str(label).startswith("CSV Logger "),
            )
            if getattr(io_worker, "buf", None):
                self._log(
                    f"DEBUG RX-Buffer vor neuem Send nicht leer: {len(io_worker.buf)} Byte; "
                    "wird durch den laufenden Reader/Parser verarbeitet.",
                    level=7, force=True,
                )
        tcp_read = getattr(io_worker, "transport", "") == MODBUS_TCP
        if tcp_read:
            read_request["tcp_queued"] = True
            queued = io_worker.enqueue_read(wire_addr, quantity, slave_addr=wire_slave,
                                            post_delay_ms=delay_ms, request_context=read_request)
            if queued is False:
                self.pending_read_requests.remove(read_request)
                return None
        else:
            io_worker.enqueue_read(wire_addr, quantity, slave_addr=wire_slave, post_delay_ms=delay_ms)
        return read_request if not routed_to_aux_display else None

    # V0.2.38: alter GUI-interner Display-Init-Pfad entfernt. Display-Init läuft nur noch über DisplayKnownReadController.

    def send_init_reads(self):
        if self._is_firmware_capture_mode():
            self._log("Firmware-Capture aktiv – Senden gesperrt.")
            return
        if not getattr(self, "connected", False):
            if self.is_cloud_connected():
                if self.warmlink_cloud_dialog is None:
                    self.warmlink_cloud_dialog = WarmLinkCloudDialog(self)
                    self.warmlink_cloud_dialog.finished.connect(
                        lambda _=None: setattr(self, "warmlink_cloud_dialog", None))
                self._log("Alle bekannten Register lesen: vollständiger Cloud-Scan angefordert.")
                self.warmlink_cloud_dialog.reload_all_values()
            else:
                self._log("Alle bekannten Register lesen: keine lokale oder gültige Cloud-Verbindung.")
            return
        try:
            slave_addr = self._parse_int_text(self.write_bus_edit.text())
        except Exception:
            slave_addr = DEFAULT_BUS_ADDR

        backend = self.current_backend_key()
        backend_label = self.current_backend_label()
        # Fix23: Erkennung bewusst doppelt absichern. In Fix22 konnte trotz sichtbarem
        # Label "Modbus Display" der alte Standard-Initpfad genutzt werden. Zusätzlich
        # darf hier NICHT die UI-Unit (oft 0x01) verwendet werden: die bislang erfolgreichen
        # aktiven Display-Paketreads antworten auf Unit 0x03.
        is_display_backend = (backend == "display_modbus") or ("display" in str(backend_label).lower())
        if is_display_backend:
            # fix11: Am Display-Bus ist der Reboot-Fake vorerst die stabilste
            # Snapshot-/Abfrage-Methode: das Display setzt 0BC3=8000 und der echte
            # Master lädt die Parameterpakete 1001/1091/... erneut in Unit 0x03.
            # Die alte aktive Qty90-Display-Read-Logik bleibt im Code/DualLogger
            # erhalten, ist aber NICHT mehr der Standard für diesen Button.
            self._log(
                "DISPLAY-SNAPSHOT fix12: 'Alle bekannten Register lesen' nutzt jetzt Display Reboot Fake "
                "statt aktiver Qty90-Reads. Warmlink/Standard-Modbus bleiben unverändert."
            )
            self._start_display_reboot_snapshot(source_label="Alle bekannten Register lesen", force=True)
            return

        # Fix33: Warmlink und Standard-Modbus sind nun getrennte Init-Controller.
        # Beide nutzen den bestehenden Haupt-Reader, aber Ablauf/Logging/Pending-Handling
        # liegen in getrennten Worker-Hilfsdateien.
        pause_ms = int(self.init_pause_spin.value()) if getattr(self, "init_pause_spin", None) is not None else 900
        if backend == "standard_modbus":
            self.standard_modbus_init_controller.start(slave_addr=slave_addr, pause_ms=pause_ms)
        else:
            self.warmlink_init_controller.start(slave_addr=DEFAULT_BUS_ADDR, pause_ms=pause_ms)
        return

    # V0.2.38: alter generischer Init-Timerpfad entfernt. Warmlink/Standard/Display nutzen eigene Controller.

    def _register_and_bus_from_table_row(self, row: int) -> Optional[tuple[int, int]]:
        reg_item = self.register_table.item(row, 0)
        if reg_item is None:
            return None
        try:
            reg_no = int(reg_item.text())
        except (TypeError, ValueError):
            return None
        try:
            bus_item = self.register_table.item(row, 9)
            bus_text = bus_item.text() if bus_item else self.write_bus_edit.text()
            slave_addr = self._parse_int_text(bus_text)
        except Exception:
            slave_addr = DEFAULT_BUS_ADDR
        return reg_no, slave_addr

    def open_manual_register_dialog_from_table_item(self, item):
        if item is None:
            return
        register_and_bus = self._register_and_bus_from_table_row(item.row())
        if register_and_bus is None:
            return
        reg_no, slave_addr = register_and_bus
        self._open_manual_register_dialog_for_register(reg_no, slave_addr)

    def open_register_quick_write_from_table_item(self, item):
        """Open the same quick-write path used by the register context menu."""
        if item is None:
            return
        register_and_bus = self._register_and_bus_from_table_row(item.row())
        if register_and_bus is None:
            return
        reg_no, slave_addr = register_and_bus
        self.open_register_quick_write(reg_no, slave_addr)

    def open_register_context_menu(self, pos):
        item = self.register_table.itemAt(pos)
        if item is None:
            return
        register_and_bus = self._register_and_bus_from_table_row(item.row())
        if register_and_bus is None:
            return
        reg_no, row_slave_addr = register_and_bus

        result = exec_register_context_menu(
            self, reg_no, self.register_table.viewport().mapToGlobal(pos), slave_addr=row_slave_addr
        )
        if result is None:
            return
        if result.action == RegisterContextAction.QUICK_WRITE:
            self.open_register_quick_write(reg_no, row_slave_addr)
        elif result.action == RegisterContextAction.CLOUD_WRITE:
            self.open_cloud_write_for_register(reg_no)
        elif result.action == RegisterContextAction.READ_ONE:
            self.send_read_request(reg_no, 1, slave_addr=row_slave_addr, label="Rechtsklick")
        elif result.action == RegisterContextAction.READ_TEN:
            self.send_read_request(reg_no, 10, slave_addr=row_slave_addr, label="Rechtsklick 10er")
        elif result.action == RegisterContextAction.USE_WRITE_ADDRESS:
            self._open_manual_register_dialog_for_register(reg_no, row_slave_addr)


    def set_cloud_ui_state(self, state, *, device_name=None, last_success_at=None):
        if getattr(self, "_cloud_manually_disconnected", False):
            state = "DISCONNECTING" if getattr(self, "_cloud_disconnect_pending", False) else "DISCONNECTED"
        self.cloud_ui_state = state
        if device_name is not None:
            self.cloud_ui_device_name = device_name
        if last_success_at is not None:
            self.cloud_last_success_at = last_success_at
        button = getattr(self, "cloud_quick_btn", None)
        if button is None:
            return
        button.setProperty("cloudState", state)
        button.setProperty("pollingActive", state == "POLLING")
        button.setPollingActive(state == "POLLING")
        styles = {
            "DISCONNECTED": "border-left: 4px solid #808080;",
            "CONNECTING": "border-left: 4px solid #d69b23;",
            "DISCONNECTING": "border-left: 4px solid #d69b23;",
            "CONNECTED": "border-left: 4px solid #38965b;",
            "POLLING": "border-left: 4px solid #38965b;",
            "ERROR": "border-left: 4px solid #c84b4b;",
        }
        button.setStyleSheet(styles.get(state, styles["DISCONNECTED"]))
        text = {"DISCONNECTED": "Nicht verbunden", "CONNECTING": "Verbindung wird aufgebaut / erneuert",
                "CONNECTED": "Verbunden · Polling gestoppt", "POLLING": "Verbunden · Polling aktiv", "ERROR": "Verbindung unterbrochen",
                "DISCONNECTING": "Cloud-Sitzung wird getrennt; laufende Anfragen werden beendet"}
        lines = ["WarmLink Cloud", text.get(state, state)]
        name = getattr(self, "cloud_ui_device_name", "")
        if name:
            lines.append("Gerät: " + name)
        last = getattr(self, "cloud_last_success_at", None)
        if last:
            lines.append("Letzter erfolgreicher Abruf: " + time.strftime("%H:%M:%S", time.localtime(last)))
        settings_button = getattr(self, "cloud_btn", None)
        if settings_button is not None:
            settings_button.setToolTip("WarmLink Cloud-Einstellungen öffnen\n" + "\n".join(lines[1:]))
        self._update_cloud_quick_button()
        tooltip = button.toolTip() + "\n" + "\n".join(lines[1:])
        button.setToolTip(tooltip)
        button.setAccessibleDescription(tooltip)

    def set_cloud_timing_state(self, state: CloudTimingState) -> None:
        """Render worker scheduling without initiating or rescheduling requests."""
        self.cloud_timing_state = state
        self._refresh_cloud_countdown()
        if state.deadline is not None and state.phase in ("POLL_WAIT", "RETRY"):
            self.cloud_countdown_timer.start()
        else:
            self.cloud_countdown_timer.stop()

    def _refresh_cloud_countdown(self) -> None:
        state = self.cloud_timing_state
        bar = self.cloud_progress_bar
        bar.setProperty("cloudPhase", state.phase)
        bar.setVisible(state.phase != "IDLE")
        if state.phase == "IDLE":
            return
        if state.phase in ("POLL_WAIT", "RETRY") and state.deadline is not None:
            remaining = max(0.0, state.deadline - time.monotonic())
            seconds = int(remaining) + (remaining > int(remaining))
            bar.setRange(0, max(1, round(state.duration * 1000)))
            bar.setValue(round(remaining * 1000))
            label = "Retry" if state.phase == "RETRY" else "nächster Poll"
            bar.setFormat(f"Cloud: {label} in {seconds // 60:02d}:{seconds % 60:02d}")
        else:
            labels = {"INITIAL_SCAN": "Initialscan", "STATIC_RELOAD": "Konfigurationswerte",
                      "POLL_RUNNING": "Livewerte", "DISCOVERY": "Geräte werden gesucht ...",
                      "CONNECTING": "Verbindung wird aufgebaut ...", "LOADING_TOKEN": "Token wird geladen ...",
                      "ERROR": "Verbindungsfehler"}
            bar.setRange(0, state.total if state.total else 0)
            bar.setValue(state.done)
            label = labels.get(state.phase, state.phase)
            bar.setFormat("Cloud: " + label + (f" {state.done}/{state.total}" if state.total else ""))

    def set_cloud_connection_state(self, authenticated: bool, device_code: str | None = None) -> None:
        """Record a proven session, independently of whether polling is active."""
        if authenticated and getattr(self, "_cloud_manually_disconnected", False):
            return
        previous_device = self.cloud_session_device_code
        self.cloud_session_authenticated = bool(authenticated)
        self.set_cloud_ui_state("CONNECTED" if authenticated else "DISCONNECTED")
        self.cloud_session_device_code = str(device_code or "").strip() if authenticated else ""
        username = getattr(self, "settings", {}).get("warmlink_cloud", {}).get("username", "")
        retained = getattr(self, "_retained_cloud_identity", None)
        if not authenticated and getattr(self, "_cloud_manually_disconnected", False):
            if previous_device:
                self._retained_cloud_identity = (username, previous_device)
            self._mark_cloud_values_stale()
        elif (previous_device and previous_device != self.cloud_session_device_code) or (
                retained and retained != (username, self.cloud_session_device_code)):
            self.clear_cloud_device_values()
        if authenticated:
            self._retained_cloud_identity = None
        if hasattr(self, "init_read_btn"):
            self._update_init_read_button_state()
        controller = getattr(self, "csv_logger_controller", None)
        if controller is not None:
            controller.source_changed()
        self._notify_control_connection_changed()
        self._update_cloud_quick_button()
        # Offene Schnellschreibdialoge sofort an den neuen Cloud-Status anpassen.
        # Sonst könnten Cloud-Aktionen nach Login/Logout bis zum nächsten lokalen
        # Register-Refresh sichtbar bzw. unsichtbar bleiben.
        for dialog in list(getattr(self, "register_write_dialogs", {}).values()):
            try:
                if dialog is not None and dialog.isVisible():
                    dialog.update_cloud_actions()
            except Exception:
                pass

    def is_cloud_connected(self) -> bool:
        return bool(self.cloud_session_authenticated and self.cloud_session_device_code)

    def cloud_code_for_register(self, reg_no: int, require_write_allowed: bool = False) -> str | None:
        return cloud_code_for_register(reg_no, require_write_allowed=require_write_allowed)

    def read_cloud_register(self, reg_no: int) -> str | None:
        """Start a direct single read; return an immediate validation error."""
        code = self.cloud_code_for_register(reg_no)
        if not self.is_cloud_connected():
            return "Keine gültige Cloud-Verbindung oder kein Gerät ausgewählt."
        if not code:
            return "Kein bestätigter Cloud-Code für dieses Register."
        if self.cloud_read_thread is not None:
            return "Es läuft bereits ein Cloud-Lesebefehl."
        user, pw, token, _saved_device = self._cloud_write_credentials()
        if not user:
            return "Cloud-Zugang fehlt."
        self.cloud_read_reg_no = int(reg_no)
        self.cloud_read_code = code
        self._cloud_read_username = user
        self._cloud_read_identity = (user, self.cloud_session_device_code)
        cfg = self.settings.get("warmlink_cloud", {})
        self.cloud_read_thread = QThread(self)
        self.cloud_read_worker = WarmLinkCloudReadWorker(
            username=user, password=pw or "", codes=[code],
            device_code=self.cloud_session_device_code, initial_token=token, load_credentials=True,
            use_saved_token=bool(self.settings.get("warmlink_cloud", {}).get("save_token", True)),
            preferred_login_method=str(cfg.get("login_method") or "md5"),
            login_fallbacks=bool(cfg.get("login_fallbacks", False)),
        )
        worker = self.cloud_read_worker
        thread = self.cloud_read_thread
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.data.connect(self._on_cloud_read_rows)
        worker.error.connect(self._on_cloud_read_error)
        worker.log.connect(self._log)
        worker.token_updated.connect(self._on_cloud_read_token)
        worker.login_method.connect(self._on_cloud_read_login_method)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._cloud_read_finished)
        for dialog in list(self.register_write_dialogs.values()):
            dialog.update_cloud_actions()
        thread.start()
        return None

    @Slot(list)
    def _on_cloud_read_rows(self, rows: list[dict[str, Any]]) -> None:
        self._on_cloud_read_data(self.cloud_read_code, rows)

    def _cloud_read_response_is_current(self):
        identity = getattr(self, "_cloud_read_identity", None)
        return identity is None or (self.is_cloud_connected() and identity == (
            self.settings.get("warmlink_cloud", {}).get("username", ""), self.cloud_session_device_code))

    def _on_cloud_read_data(self, code: str, rows: list[dict[str, Any]]) -> None:
        if getattr(self, "_cloud_manually_disconnected", False) or not self._cloud_read_response_is_current():
            return
        self.apply_cloud_rows_to_main(rows, show_cloud_only=True)
        if self.warmlink_cloud_dialog is not None:
            self.warmlink_cloud_dialog._on_data(rows)
        row = next((r for r in rows if r.get("code") == code and r.get("supported")
                    and r.get("value") not in (None, "")
                    and not any(r.get(flag) for flag in ("stale", "cached", "currentEmpty"))), None)
        error = "Cloud liefert keinen Wert für " + code if row is None else ""
        display = self.cloud_overlay_by_reg.get(self.cloud_read_reg_no, {}).get("value", "kein Wert")
        self._log(f"WarmLink Cloud Readback: {code}={display}", level=2)
        self._complete_cloud_read_dialogs(error)

    def _complete_cloud_read_dialogs(self, error: str = "") -> None:
        for dialog in list(self.register_write_dialogs.values()):
            if dialog.reg_no == self.cloud_read_reg_no:
                dialog.cloud_read_completed(error=error)

    @Slot(str)
    def _on_cloud_read_token(self, token: str) -> None:
        if getattr(self, "_cloud_manually_disconnected", False) or not self._cloud_read_response_is_current():
            return
        self._cloud_read_token = token
        self._cloud_read_token_username = self._cloud_read_username
        cache = getattr(self, "cloud_credentials_cache", {})
        cache.update(token=token, token_user=self._cloud_read_username, login_at=time.time())
        self.cloud_credentials_cache = cache
        dlg = self.warmlink_cloud_dialog
        if dlg is not None and dlg.username_edit.text().strip() == self._cloud_read_username:
            dlg._on_token_updated(token)
        elif self.settings.get("warmlink_cloud", {}).get("save_token", True):
            store = getattr(self, "_cloud_keyring_store", None)
            if store is None:
                store = self._cloud_keyring_store = AsyncKeyringStore(self)
            username = self._cloud_read_username
            store.submit(lambda: set_token(username, token))

    @Slot(str)
    def _on_cloud_read_login_method(self, method: str) -> None:
        if getattr(self, "_cloud_manually_disconnected", False) or not self._cloud_read_response_is_current():
            return
        self.settings.setdefault("warmlink_cloud", {})["login_method"] = method

    @Slot()
    def _cloud_read_finished(self) -> None:
        self.cloud_read_thread = None
        self.cloud_read_worker = None
        self.cloud_read_reg_no = None
        self.cloud_read_code = ""
        self._cloud_read_identity = None
        for dialog in list(self.register_write_dialogs.values()):
            dialog.update_cloud_actions()
            if getattr(dialog, "_cloud_read_pending", False):
                dialog.cloud_read_completed(error="Cloud-Abfrage ohne Ergebnis beendet.")
        if getattr(self, "_close_after_cloud_read", False):
            self._close_after_cloud_read = False
            self.close()

    @Slot(str)
    def _on_cloud_read_error(self, text: str) -> None:
        if getattr(self, "_cloud_manually_disconnected", False) or not self._cloud_read_response_is_current():
            return
        self._log("WarmLink Cloud lesen: " + str(text))
        self._complete_cloud_read_dialogs(str(text))
        lower = str(text).lower()
        if any(marker in lower for marker in ("401", "-100", "please login again", "login")):
            self.set_cloud_connection_state(False)
            self.set_cloud_ui_state("ERROR")

    def _cloud_write_credentials(self) -> tuple[str | None, str | None, str | None, str | None]:
        """Zugangsdaten fuer Cloud-Schreiben aus Dialog/Settings/Keyring holen."""
        cfg = self.settings.get("warmlink_cloud", {}) if isinstance(self.settings.get("warmlink_cloud", {}), dict) else {}
        cfg.setdefault("save_token", True)
        user = str(cfg.get("username", "")).strip()
        device_code = str(cfg.get("selected_device_code", "")).strip()
        use_token = bool(cfg.get("save_token", True))
        pw: str | None = None
        token: str | None = None
        credentials = getattr(self, "cloud_credentials_cache", {})
        if credentials.get("token_user") == user:
            token = credentials.get("token")
        if credentials.get("password_user") == user:
            pw = credentials.get("password")

        dlg = self.warmlink_cloud_dialog
        if dlg is not None:
            try:
                user = dlg.username_edit.text().strip() or user
                device_code = dlg._selected_device_code() or device_code
                use_token = bool(dlg.save_token_cb.isChecked())
                if getattr(dlg, "_cloud_token_username", "") == user:
                    token = getattr(dlg, "_cloud_token", None)
                pw = dlg._password()
            except Exception:
                pw = None

        if not user:
            return None, None, None, device_code or None
        if not token and getattr(self, "_cloud_read_token_username", "") == user:
            token = getattr(self, "_cloud_read_token", None)
        # OS access happens in the read/write workers; this GUI helper stays fast.
        return user, pw or "", token, device_code or None

    def _ask_cloud_value(self, reg_no: int, cloud_code: str) -> str | None:
        values = cloud_write_values_for_code(cloud_code)
        reg = self.latest_regs.get(int(reg_no))
        if self._is_cloud_only_register(reg_no):
            current_value = self.cloud_overlay_by_reg.get(int(reg_no), {}).get("engineering_value")
            current_raw = "" if current_value is None else str(current_value)
        elif reg is not None:
            current_raw = self._display_write_input_for_register(reg_no, reg.raw_value)
        else:
            current_raw = ""
        options, current_index = cloud_write_choice_options(values, current_raw)
        if options:
            labels = [label for _value, label in options]
            item, ok = QInputDialog.getItem(
                self,
                "Wert per Cloud schreiben",
                f"Register {reg_no} / Cloud-Code {cloud_code}:\nWert wählen:",
                labels,
                current_index,
                False,
            )
            if not ok:
                return None
            return cloud_write_value_from_label(options, item)

        unit = code_unit(cloud_code, self.cloud_overlay_by_reg.get(int(reg_no), {}).get("metadata"))
        prompt = f"Register {reg_no} / Cloud-Code {cloud_code}:\nCloud-Wert eingeben ({unit}):"
        if reg_no == 1050:
            note = self.register_defs.get(str(reg_no), {}).get("knowledge", "")
            if note:
                prompt = f"{prompt}\n{note}"
        text, ok = QInputDialog.getText(
            self,
            "Wert per Cloud schreiben",
            prompt,
            text=current_raw,
        )
        if not ok:
            return None
        text = str(text).strip()
        return text if text != "" else None

    def open_cloud_write_for_register(self, reg_no: int, user_value: str | None = None):
        input_context = (self.control_context(), self.cloud_session_device_code,
                         str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip())
        cloud_code = cloud_code_for_register(reg_no, require_write_allowed=True)
        if not cloud_code:
            QMessageBox.information(self, "WarmLink Cloud", f"Für Register {reg_no} ist kein freigegebener Cloud-Schreibcode gemappt.")
            return
        if user_value is None:
            value = self._ask_cloud_value(reg_no, cloud_code)
        else:
            from cloud.cloud_write_helpers import cloud_write_value_from_user_input
            info = self.regmap.get(int(reg_no))
            try:
                value = cloud_write_value_from_user_input(
                    cloud_code, user_value, info,
                    lambda text: self.parse_register_write_value(reg_no, text),
                )
            except ValueError as exc:
                QMessageBox.warning(self, "WarmLink Cloud", str(exc))
                return
        if value is None:
            return
        user, pw, token, device_code = self._cloud_write_credentials()
        if not user:
            QMessageBox.warning(
                self,
                "WarmLink Cloud",
                "Cloud-Zugang fehlt. Bitte im Fenster 'WarmLink Cloud / LTE' Benutzername eintragen und das Passwort speichern.",
            )
            return
        if input_context != (self.control_context(), self.cloud_session_device_code,
                             str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip()):
            QMessageBox.warning(self, "WarmLink Cloud", "Verbindung oder Cloud-Gerät während der Eingabe geändert; Schreiben abgebrochen.")
            return
        error = self.send_cloud_write(cloud_code, value, device_code=device_code or self.cloud_session_device_code, label=f"Register {reg_no}")
        if error:
            QMessageBox.warning(self, "WarmLink Cloud", error)

    def send_cloud_write(self, cloud_code: str, value: str, device_code: str | None = None, label: str = "", *, control_context=None, commands=None, mask_baselines=None, silent_enabled=None):
        origin_context = self.control_context()
        direct_cloud_action = control_context is None
        if direct_cloud_action:
            control_context = ControlContext("cloud",
                username=str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip(),
                device_code=self.cloud_session_device_code)
        if control_context.transport != "cloud" or not self.is_cloud_connected():
            return "Keine gültige Cloud-Steuerverbindung."
        from cloud.cloud_write_helpers import validate_cloud_commands
        try:
            if silent_enabled is None:
                validate_cloud_commands(commands or ((cloud_code, value),))
            elif direct_cloud_action or cloud_code != HAN_CONTROL_CODE or commands is not None or type(silent_enabled) is not bool:
                raise ValueError("Für hanControl steht nur die Silent-Steuerung zur Verfügung.")
        except ValueError as exc:
            return str(exc)
        if self._is_firmware_capture_mode():
            QMessageBox.warning(self, "Firmware-Capture", "Firmware-Capture aktiv – aktive Steuerbefehle sind gesperrt.")
            self._log("Firmware-Capture blockierte aktiven Cloud-Steuerbefehl.")
            return
        if self.cloud_write_thread is not None:
            QMessageBox.information(self, "WarmLink Cloud", "Es läuft bereits ein Cloud-Schreibbefehl.")
            return
        if control_context is not None:
            if (not direct_cloud_action and control_context != origin_context) or self._control_cloud_busy(write=True):
                return "Steuerverbindung geändert oder Cloudauftrag läuft; Schreiben abgebrochen."
        user, pw, token, saved_device_code = self._cloud_write_credentials()
        device_code = device_code or saved_device_code
        if control_context is not None and (user != control_context.username or device_code != control_context.device_code):
            return "Cloud-Gerät oder Account geändert; Schreiben abgebrochen."
        if not user:
            QMessageBox.warning(self, "WarmLink Cloud", "Cloud-Zugang fehlt oder Passwort ist nicht im Keyring gespeichert.")
            return
        dev = str(device_code or saved_device_code or "").strip()
        self._control_cloud_write_context = control_context
        self._control_cloud_write_origin_context = origin_context
        self._control_cloud_write_label = label
        dialog_name = "sg_dialog" if label.startswith("SG Ready") else "wp_control_dialog" if label.startswith("WP-Steuerung") else "at_comp_dialog" if label.startswith("AT-Kompensation") else "silent_timer_dialog" if label.startswith("Silentmodus Timer") else "onoff_timer_dialog" if label.startswith("WP Ein/Aus Timer") else "timer_dialog" if label.startswith("Betriebsart Timer") else ""
        self._control_cloud_write_dialog = getattr(self, dialog_name, None)
        write_guard = None
        if control_context is not None:
            import threading
            cancelled = self._control_cloud_write_cancelled = threading.Event()
            # Worker-side guard reads Python state only, never Qt widgets.
            write_guard = lambda: (not cancelled.is_set() and self.is_cloud_connected()
                and self.cloud_session_device_code == control_context.device_code
                and str(self.settings.get("warmlink_cloud", {}).get("username") or "").strip() == control_context.username)
        self._log(f"WarmLink Cloud schreiben: {cloud_code}={value} ({label or 'Hauptfenster'})")
        self.cloud_write_code = str(cloud_code)
        self.cloud_write_thread = QThread(self)
        self.cloud_write_worker = WarmLinkCloudCommandWorker(
            username=user,
            password=pw or "",
            device_code=dev,
            code=str(cloud_code),
            value=str(value),
            endpoint=ENDPOINT_AUTO_WRITE,
            dry_run=False,
            initial_token=token, load_credentials=True,
            use_saved_token=bool(self.settings.get("warmlink_cloud", {}).get("save_token", True)),
            write_guard=write_guard, commands=commands,
            **({"mask_baselines": mask_baselines} if mask_baselines is not None else {}),
            **({"silent_enabled": silent_enabled} if silent_enabled is not None else {}),
        )
        self.cloud_write_worker.moveToThread(self.cloud_write_thread)
        self.cloud_write_thread.started.connect(self.cloud_write_worker.run)
        self.cloud_write_worker.log.connect(self._log)
        self.cloud_write_worker.result.connect(self._on_cloud_write_result_current)
        self.cloud_write_worker.error.connect(self._on_cloud_write_error)
        self.cloud_write_worker.finished.connect(self.cloud_write_thread.quit)
        self.cloud_write_worker.finished.connect(self.cloud_write_worker.deleteLater)
        self.cloud_write_thread.finished.connect(self._cloud_write_finished)
        self.cloud_write_thread.start()
        self._notify_control_connection_changed()

    def _on_cloud_write_result_current(self, data: dict):
        if getattr(self, "_cloud_manually_disconnected", False):
            return
        dialog = getattr(self, "_control_cloud_write_dialog", None)
        if dialog is not None and not dialog.isVisible():
            self._control_cloud_write_cancelled.set()
            return
        context = getattr(self, "_control_cloud_write_context", None)
        if context is not None and (not self._cloud_write_context_is_current(context) or self._control_cloud_write_cancelled.is_set()):
            self._log("Cloud-Schreibantwort nach Verbindungs-/Gerätewechsel verworfen.")
            return
        code = data.get("command_code", self.cloud_write_code)
        self._on_cloud_write_result(code, data)
        if context is not None and data.get("readback_verified"):
            label = getattr(self, "_control_cloud_write_label", "")
            name = "sg_dialog" if label.startswith("SG Ready") else "wp_control_dialog" if label.startswith("WP-Steuerung") else "at_comp_dialog"
            dialog = getattr(self, "_control_cloud_write_dialog", None)
            confirmed = getattr(dialog, "write_readback_confirmed", None) if dialog is not None and dialog.isVisible() else None
            if confirmed is not None:
                detailed = getattr(dialog, "write_readback_result", None)
                if detailed is not None:
                    detailed(cloud_modbus_register(code), data)
                else:
                    confirmed(cloud_modbus_register(code))
        if context is not None:
            confirmed = ", ".join(data.get("confirmed_codes", [])) or "keine"
            text = data.get("validation_error")
            if data.get("unchanged"):
                text = "Silent-Anforderung bereits wie gewählt. Frischer Cloud-Wert bestätigt."
            elif not text:
                text = ("Cloud-Schreiben und Readback abgeschlossen: " if data.get("sequence_complete")
                        else "Cloud-Sequenz läuft; Readback bestätigt: ") + confirmed
                if not data.get("api_success"):
                    text += " · API-Antwort unklar/nicht bestätigt; Zustand durch Readback bestätigt."
            self._set_control_write_status(text)

    def _set_control_write_status(self, text):
        self.statusBar().showMessage(str(text), 15000)
        dialog = getattr(self, "_control_cloud_write_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.set_write_status(text)

    def _on_cloud_write_result(self, cloud_code: str, data: dict):
        if getattr(self, "_cloud_manually_disconnected", False):
            return
        ok = bool(data.get("readback_verified"))
        msg = translate_cloud_error_message(str(data.get("error_msg") or data.get("message") or ""))
        endpoint = str(data.get("endpoint") or "")
        readback = data.get("readback") if isinstance(data, dict) else None
        rb_txt = ""
        if (isinstance(readback, dict) and readback.get("supported") and
                not any(readback.get(flag) for flag in ("cached", "stale", "currentEmpty"))):
            readback = {**readback, "lastFetch": time.strftime("%Y-%m-%d %H:%M:%S"), "stale": False}
            self.apply_cloud_rows_to_main([readback])
            if self.warmlink_cloud_dialog is not None:
                self.warmlink_cloud_dialog._on_data([readback])
        if isinstance(readback, dict):
            rb_val = readback.get("value")
            rb_status = readback.get("status") or ("OK" if readback.get("supported") else "")
            if rb_val not in (None, ""):
                rb_txt = f"; Readback {cloud_code}: {rb_val} {rb_status}".rstrip()
        log_txt = json.dumps({"code": cloud_code, "sent": data.get("sent"), "api_success": data.get("api_success"), "readback_verified": ok, "endpoint": endpoint, "message": msg}, ensure_ascii=False)
        self._log("WarmLink Cloud Schreibantwort: " + log_txt)
        if data.get("validation_error"):
            self.statusBar().showMessage(data["validation_error"], 15000)
            self._log(data["validation_error"])
        elif ok and data.get("unchanged"):
            self._log(f"Cloud-Ausgangswert für {cloud_code} bestätigt. Kein Schreibrequest erforderlich.")
        elif ok:
            # V0.2.44 fix4: Erfolg/Readback nur noch im Log. Kein Erfolgs-Popup,
            # damit Rechtsklick-Schreiben nicht am Ende wie "keine Rueckmeldung" wirkt.
            self.statusBar().showMessage(f"Cloud-Readback bestätigt: {cloud_code}", 6000)
            self._log(f"WarmLink Cloud schreiben OK: {cloud_code} via {endpoint}; {msg or 'Success'}{rb_txt}")
        elif getattr(self, "_control_cloud_write_context", None) is None and not bool(
                data.get("api_success", data.get("isReusltSuc") or data.get("isResultSuc") or data.get("success"))):
            QMessageBox.warning(self, "WarmLink Cloud", f"Cloud-Schreiben nicht erfolgreich.\nEndpoint: {endpoint}\nMeldung: {msg or data.get('error_code') or 'unbekannt'}")
        else:
            self.statusBar().showMessage(f"Cloud: API bestätigt; Readback für {cloud_code} noch nicht bestätigt.", 15000)

    def _on_cloud_write_error(self, text: str):
        if getattr(self, "_cloud_manually_disconnected", False):
            return
        dialog = getattr(self, "_control_cloud_write_dialog", None)
        if dialog is not None and not dialog.isVisible():
            return
        self._log("WarmLink Cloud Schreibfehler: " + str(text))
        context = getattr(self, "_control_cloud_write_context", None)
        if context is not None and (not self._cloud_write_context_is_current(context) or self._control_cloud_write_cancelled.is_set()):
            self._set_control_write_status("Cloud-Schreiben nach Verbindungs-/Gerätewechsel abgebrochen.")
            return
        lower = str(text).lower()
        if any(marker in lower for marker in ("401", "-100", "please login again", "login")):
            self.set_cloud_connection_state(False)
            self.set_cloud_ui_state("ERROR")
        if getattr(self, "_control_cloud_write_context", None) is not None:
            self._set_control_write_status(translate_cloud_error_message(str(text)))
        else:
            QMessageBox.warning(self, "WarmLink Cloud", "Cloud-Schreiben fehlgeschlagen:\n" + translate_cloud_error_message(str(text)))

    def _cloud_write_finished(self):
        if self.cloud_write_thread is not None:
            self.cloud_write_thread.deleteLater()
        self.cloud_write_thread = None
        self.cloud_write_worker = None
        self.cloud_write_code = ""
        self._control_cloud_write_context = None
        self._control_cloud_write_origin_context = None
        self._control_cloud_write_dialog = None
        self._notify_control_connection_changed()
        if getattr(self, "_close_after_cloud_write", False):
            self._close_after_cloud_write = False
            self.close()

    def open_register_quick_write(self, reg_no: int, slave_addr: int = DEFAULT_BUS_ADDR):
        if is_virtual_register(reg_no):
            self._log("Unit-1-Telemetrie ist nur lesend; Details stehen im Tooltip der Wertspalte.")
            return
        if USER_DIAG_START <= reg_no <= USER_DIAG_END and self.current_backend_key() != "display_modbus":
            self._log("Diagnoseregister sind nur lesbar.")
            return
        # Display-Modbus: bekannte Parameterregister erst nach geladenem Paket öffnen,
        # damit aktueller Wert/Klartext nicht leer oder alt ist. Warmlink/Standard
        # bleiben unverändert.
        if self.current_backend_key() == "display_modbus":
            try:
                wire_slave = self._wire_slave_addr(slave_addr)
                if int(wire_slave) == 0x03:
                    _user_addr, block_start, _mask = self._display_user_variable_for_param_reg(int(reg_no))
                    cb = lambda rn=int(reg_no), sa=int(slave_addr): self.open_register_quick_write(rn, sa)
                    if not self._display_wait_for_param_blocks_before_popup(f"Schnellschreiben {int(reg_no)}", [int(block_start)], cb):
                        return
            except Exception:
                pass
        key = (int(slave_addr), int(reg_no))
        dialog = self.register_write_dialogs.get(key)
        if dialog is None or not dialog.isVisible():
            dialog = RegisterQuickWriteDialog(self, reg_no, slave_addr)
            self.register_write_dialogs[key] = dialog
            dialog.finished.connect(lambda _=None, k=key: self.register_write_dialogs.pop(k, None))
            dialog.show()
        else:
            dialog.refresh_from_live()
            dialog.raise_()
            dialog.activateWindow()

    def _display_param_mask_for_block_start(self, start_addr: int) -> int:
        masks = {
            1001: 0x0002,
            1091: 0x0004,
            1181: 0x0008,
            1271: 0x0010,
            1361: 0x0020,
            1451: 0x0040,
            1541: 0x0080,
        }
        if int(start_addr) not in masks:
            raise ValueError(f"Kein 0BC3-Maskenbit für Paketstart {start_addr}")
        return masks[int(start_addr)]

    def _display_param_block_start_for_reg(self, reg_no: int) -> int:
        reg_no = int(reg_no)
        for start in (1001, 1091, 1181, 1271, 1361, 1451, 1541):
            if start <= reg_no <= start + 89:
                return start
        raise ValueError("Display-Paketwert aktuell nur für Paketblöcke 1001..1630 unterstützt")

    def _display_user_variable_for_param_reg(self, reg_no: int) -> tuple[int, int, int]:
        """Mappt einen normalen Paket-/Kommunikationswert auf die DWIN-Benutzervariable.

        Beobachtung/ASM Four_Variable_Communication:
          03F3H/03F4H... = Kommunikationswerte im 1001er Paket
          23F3H/23F4H... = Benutzer-/Displaywerte
          33F3H...       = Benutzer-Cache
          13F3H...       = Kommunikations-Cache

        Für Bedien-Simulation schreiben wir deshalb NICHT den Cache und NICHT
        den kompletten 90er Block, sondern nur die 23xx-Benutzervariable und
        danach das passende 0BC3-Modified-Flag.
        """
        reg_no = int(reg_no)
        block_start = self._display_param_block_start_for_reg(reg_no)
        if reg_no < block_start + 10:
            raise ValueError(
                f"Register {reg_no} liegt im Paketkopf {block_start}-{block_start + 9}. "
                "Für Display-Bedienung bitte einen Nutzwert ab +10 wählen, z.B. 1012."
            )
        return reg_no + 0x2000, block_start, self._display_param_mask_for_block_start(block_start)

    def _display_param_block_words_loaded(self, block_start: int) -> bool:
        """V0.2.41 PRIVATE: Prüft, ob ein Display-Parameterpaket schon im Speicher ist.

        Am Displaybus sind Dialoge wie Timer, AT-Kompensation und Parameterwrite
        auf frische 10xx/12xx/13xx/14xx/15xx-Pakete angewiesen. Sonst schreiben
        wir schnell mit alten/fehlenden Partnerwerten. Als geladen gilt entweder
        ein echter 90er-Snapshot von Unit 0x03 oder sichtbare Hauptfensterwerte
        aus demselben Paket.
        """
        try:
            start = int(block_start)
            for mode in ("read-response", "word-frame"):
                words = self.display_hmi_block_snapshots.get((0x03, start, mode))
                if words and len(words) >= 20:
                    return True
            # Hauptfensterwerte reichen als Fallback; +10 überspringt den Paketkopf.
            for reg_no in range(start + 10, start + 90):
                if reg_no in self.latest_regs or reg_no in self.last_values:
                    return True
        except Exception:
            pass
        return False

    def _display_missing_param_blocks(self, required_blocks: Optional[list[int]] = None) -> list[int]:
        blocks = required_blocks or [1001, 1091, 1181, 1271, 1361, 1451, 1541]
        missing: list[int] = []
        for block in blocks:
            try:
                block_i = int(block)
            except Exception:
                continue
            if not self._display_param_block_words_loaded(block_i):
                missing.append(block_i)
        return missing

    def _ensure_display_param_blocks_loaded_once(
        self,
        context: str,
        required_blocks: Optional[list[int]] = None,
        *,
        block_write: bool = False,
    ) -> bool:
        """Sichert Display-Modbus-Dialoge gegen fehlenden 10xx/12xx..15xx-Cache ab.

        Rückgabe True = benötigte Blöcke sind vorhanden oder Backend ist nicht Display.
        Rückgabe False = es wurde einmalig ein Init/Snapshot gestartet; aktuellen
        Schreibvorgang nicht senden und nach dem Init erneut versuchen.
        """
        if self.current_backend_key() != "display_modbus":
            return True
        missing = self._display_missing_param_blocks(required_blocks)
        if not missing:
            return True
        context_key = str(context or "Display-Parameter")
        missing_txt = ", ".join(f"{m}ff" for m in missing)
        message = (
            f"DISPLAY-INIT V0.2.41 ({context_key}): benötigte Parameterpakete fehlen noch: {missing_txt}. "
            "Ich starte einmal automatisch 'Alle bekannten Register lesen'. "
            "Bitte den Schreibvorgang nach dem Einlesen noch einmal ausführen."
        )
        self._log(message)
        if context_key not in self.display_param_init_prompted_contexts:
            self.display_param_init_prompted_contexts.add(context_key)
            try:
                QMessageBox.information(
                    self,
                    "Display-Parameter erst einlesen",
                    "Für diesen Display-Modbus-Schreibpfad fehlen noch Parameterpakete.\n\n"
                    f"Fehlend: {missing_txt}\n\n"
                    "Ich starte jetzt einmal automatisch 'Alle bekannten Register lesen'.\n"
                    "Danach den Schreibvorgang bitte noch einmal starten."
                )
            except Exception:
                pass
        try:
            self.send_init_reads()
        except Exception as exc:
            self._log(f"DISPLAY-INIT V0.2.41 ({context_key}): automatischer Init-Start fehlgeschlagen: {exc}")
        return False


    def _display_close_wait_message(self, key: str) -> None:
        """V0.2.41 fix5: modelosen Ladehinweis fuer Display-Popups schliessen."""
        try:
            msg = self.display_pending_popup_wait_messages.pop(str(key), None)
            if msg is not None:
                msg.close()
                msg.deleteLater()
        except Exception:
            pass

    def _display_show_wait_message(self, key: str, missing_txt: str) -> None:
        """V0.2.41 fix5: sofort sichtbarer Hinweis statt scheinbar nichts tun."""
        if self.current_backend_key() != "display_modbus":
            return
        key = str(key or "Display-Popup")
        if key in self.display_pending_popup_wait_messages:
            try:
                msg = self.display_pending_popup_wait_messages[key]
                msg.raise_()
                msg.activateWindow()
            except Exception:
                pass
            return
        try:
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Information)
            msg.setWindowTitle("Lade Display-Werte")
            msg.setText(f"{key}: Lade Werte, bitte warten …")
            msg.setInformativeText(
                f"Fehlend: {missing_txt}\n\n"
                "Ich lese die benoetigten Display-Parameterpakete jetzt automatisch.\n"
                "Das Popup oeffnet sich danach selbst."
            )
            msg.setStandardButtons(QMessageBox.NoButton)
            msg.setWindowModality(Qt.NonModal)
            msg.show()
            self.display_pending_popup_wait_messages[key] = msg
        except Exception:
            pass

    def _display_wait_for_param_blocks_before_popup(
        self,
        context: str,
        required_blocks: list[int],
        retry_callback,
        *,
        timeout_s: float = 45.0,
        retry_ms: int = 1000,
    ) -> bool:
        """V0.2.41 fix5: Display-Popup erst nach geladenen Live-/Parameterwerten öffnen.

        Rückgabe True = Popup darf jetzt geöffnet werden.
        Rückgabe False = Snapshot läuft/weiter warten; retry_callback wird geplant.
        Nur im Backend "Modbus Display" aktiv. Warmlink/Standard-Modbus bleiben
        unverändert und öffnen Popups sofort.
        """
        if self.current_backend_key() != "display_modbus":
            return True
        key = str(context or "Display-Popup")
        missing = self._display_missing_param_blocks(required_blocks)
        snapshot_busy = bool(getattr(self, "display_fake_reboot_state", {}) and self.display_fake_reboot_state.get("active"))
        if not missing and not snapshot_busy:
            self.display_pending_popup_open_started.pop(key, None)
            self._display_close_wait_message(key)
            return True

        now = time.monotonic()
        started = float(self.display_pending_popup_open_started.get(key, 0.0) or 0.0)
        missing_txt = ", ".join(f"{m}ff" for m in missing)
        if snapshot_busy:
            if missing_txt:
                missing_txt += "; Snapshot/Displaybus noch beschaeftigt"
            else:
                missing_txt = "Snapshot/Displaybus noch beschaeftigt"

        # Sichtbarer Soforthinweis bei jedem Klick, falls noch kein Hinweis offen ist.
        # Damit wirkt der Button nicht mehr "tot", waehrend 1271ff/1181ff/... laden.
        # PRIVATE fix5: Auch wenn der benoetigte Block schon da ist, aber der
        # Reboot-Snapshot noch weitere Pakete liest, bleibt das Popup zu. Sonst
        # koennen direkte Writes in den laufenden Snapshot fallen und z.B. 0x24E8
        # ohne ACK verloren gehen.
        self._display_show_wait_message(key, missing_txt)

        if started <= 0.0:
            self.display_pending_popup_open_started[key] = now
            if missing:
                self._log(
                    f"DISPLAY-POPUP V0.2.41 fix5 ({key}): Werte fehlen noch ({missing_txt}). "
                    "Ich starte einmal den Snapshot und öffne das Popup automatisch, sobald die Werte da sind und der Displaybus frei ist."
                )
                try:
                    self.send_init_reads()
                except Exception as exc:
                    self._log(f"DISPLAY-POPUP V0.2.41 fix5 ({key}): automatischer Snapshot-Start fehlgeschlagen: {exc}")
            else:
                self._log(
                    f"DISPLAY-POPUP V0.2.41 fix5 ({key}): benötigte Werte sind da, "
                    "aber der Snapshot/Displaybus läuft noch. Popup öffnet automatisch, sobald der Bus frei ist."
                )
        elif now - started >= float(timeout_s):
            self.display_pending_popup_open_started.pop(key, None)
            self._display_close_wait_message(key)
            self._log(
                f"DISPLAY-POPUP V0.2.41 fix5 ({key}): Wartezeit abgelaufen ({missing_txt}). "
                "Popup wird trotzdem geöffnet; unbekannte Felder bleiben 0/--."
            )
            return True
        QTimer.singleShot(int(retry_ms), retry_callback)
        return False

    def _display_current_param_raw_value(self, reg_no: int) -> Optional[int]:
        """Liefert den aktuell bekannten Rohwert eines Display-Parameterregisters."""
        try:
            reg_i = int(reg_no)
            if reg_i in self.latest_regs:
                return int(getattr(self.latest_regs[reg_i], "raw_value", 0)) & 0xFFFF
            if reg_i in self.last_values:
                return int(self.last_values[reg_i]) & 0xFFFF
            block_start = self._display_param_block_start_for_reg(reg_i)
            offset = reg_i - block_start
            for mode in ("read-response", "word-frame"):
                words = self.display_hmi_block_snapshots.get((0x03, block_start, mode))
                if words and 0 <= offset < len(words):
                    return int(words[offset]) & 0xFFFF
        except Exception:
            return None
        return None

    def _display_user_write_variant(self) -> str:
        combo = getattr(self, "display_sim_variant_combo", None)
        if combo is None:
            return "A"
        try:
            variant = str(combo.currentData() or "A").strip().upper()
        except Exception:
            variant = "A"
        return variant if variant in {"A", "B", "C"} else "A"

    @staticmethod
    def _display_user_write_variant_text(variant: str) -> str:
        variant = str(variant or "A").strip().upper()
        if variant == "A":
            return "A: nur Benutzerwert (Register + 0x2000), Display soll 0BC3 selbst setzen"
        if variant == "C":
            return "C: Paketwert + Benutzerwert + 0BC3-Flag"
        return "B: Benutzerwert + 0BC3-Flag"

    def _display_user_write_plan(
        self,
        variant: str,
        target_reg: int,
        user_addr: int,
        target_value: int,
        block_start: int,
        mask: int,
    ) -> list[dict[str, Any]]:
        """Erzeugt die PRIVATE-Testvarianten für simulierte Display-Bedienung.

        A: nur 23xx-Benutzervariable schreiben. Damit testen wir, ob die echte
           Display-Logik das Modified-Flag selbst setzt.
        B: 23xx-Benutzervariable + 0BC3-Maske. Nur noch Fallback, falls
           das Display das Modified-Flag nicht selbst setzt.
        C: zusätzlich den 03xx/Paket-Kommunikationswert schreiben. Damit testen
           wir, ob der Master beim 1001-Read nur diesen Wert ausliest.
        """
        variant = str(variant or "A").strip().upper()
        target_reg = int(target_reg)
        user_addr = int(user_addr)
        target_value = int(target_value) & 0xFFFF
        block_start = int(block_start)
        mask = int(mask) & 0xFFFF
        steps: list[dict[str, Any]] = []
        if variant == "C":
            steps.append({
                "addr": target_reg,
                "value": target_value,
                "delay": 500,
                "label": f"Variante C Paketwert: Reg {target_reg}=0x{target_value:04X}",
            })
        steps.append({
            "addr": user_addr,
            "value": target_value,
            "delay": 700 if variant in {"B", "C"} else 0,
            "label": f"Variante {variant} Benutzerwert: User 0x{user_addr:04X}=0x{target_value:04X}",
        })
        if variant in {"B", "C"}:
            steps.append({
                "addr": 0x0BC3,
                "value": mask,
                "delay": 0,
                "label": f"Variante {variant} Änderungsflag Paket {block_start}: 0BC3=0x{mask:04X}",
            })
        return steps

    def _display_cached_param_block_words(self, start_addr: int, quantity: int = 90) -> tuple[Optional[list[int]], str]:
        start_addr = int(start_addr)
        quantity = int(quantity)

        # Beste Quelle: Roh-Snapshots direkt vom Display-Bus Unit 0x03. Diese wurden
        # beim echten Display-Reboot bzw. bei Display-Bedienung beobachtet.
        for mode in ("read-response", "word-frame"):
            words = self.display_hmi_block_snapshots.get((0x03, start_addr, mode))
            if words and len(words) >= quantity:
                return [int(v) & 0xFFFF for v in words[:quantity]], f"Display-Snapshot Unit 0x03/{start_addr}ff ({mode})"

        # Fallback: Hauptliste, falls die bekannten 10xx-Pakete bereits übernommen wurden.
        missing = []
        vals = []
        for reg_no in range(start_addr, start_addr + quantity):
            reg = self.latest_regs.get(reg_no)
            if reg is None:
                missing.append(reg_no)
                continue
            vals.append(int(reg.raw_value) & 0xFFFF)
        if not missing and len(vals) == quantity:
            return vals, f"Hauptliste {start_addr}-{start_addr + quantity - 1}"

        # Zweiter Fallback: getrennte Display-Diagnosewerte.
        missing = []
        vals = []
        for reg_no in range(start_addr, start_addr + quantity):
            reg = self.display_latest_regs.get(reg_no)
            if reg is None:
                missing.append(reg_no)
                continue
            vals.append(int(reg.raw_value) & 0xFFFF)
        if not missing and len(vals) == quantity:
            return vals, f"DREG/Display-Diagnose {start_addr}-{start_addr + quantity - 1}"

        return None, (
            f"Kein vollständiger Display-Paketblock {start_addr}-{start_addr + quantity - 1} im Cache. "
            "Erst warten, bis der Block durch Display-Reboot/Display-Bedienung/Display Reboot Fake gesehen wurde."
        )

    def _display_block_header_warning(self, start_addr: int, words: list[int]) -> str:
        if len(words) < 10:
            return "Block ist kürzer als 10 Wörter."
        warnings = []
        signature = decode_wifi_id(words[:6])
        if signature is None:
            warnings.append("Blockkennung ist nicht exakt zwölfstelliges druckbares ASCII")
        elif not re.fullmatch(r"WF\d{10}", signature):
            warnings.append("Blockkennung entspricht nicht dem bekannten Format WF + zehn Ziffern")
        if (words[8] & 0xFFFF) != 0x0210:
            warnings.append(f"Marker-Länge W9 ist 0x{words[8] & 0xFFFF:04X}, erwartet 0x0210")
        if (words[9] & 0xFFFF) != int(start_addr):
            warnings.append(f"interner Start W10 ist {words[9] & 0xFFFF}, erwartet {start_addr}")
        return "; ".join(warnings)

    def _enqueue_display_write_block(self, start_addr: int, words: list[int], label: str = "", post_delay_ms: int = 0) -> bool:
        io_worker = self._active_io_worker()
        if io_worker is None:
            self._log("DISPLAY-BlockWRITE nicht gesendet: keine aktive Verbindung / kein aktiver Worker.")
            return False
        start_addr = int(start_addr)
        vals = [int(v) & 0xFFFF for v in words]
        frame = build_write_registers_frame(start_addr, vals, slave_addr=0x03)
        extra = f" ({label})" if label else ""
        preview = "; ".join(f"{start_addr + i}={v}/0x{v:04X}" for i, v in enumerate(vals[:12]))
        more = "" if len(vals) <= 12 else f" ... (+{len(vals) - 12})"
        self._log(
            f"DISPLAY-BlockWRITE wird GESENDET{extra}: Unit 0x03, start={start_addr}/0x{start_addr:04X}, "
            f"qty={len(vals)}, TX={hexdump(frame, -1)}; {preview}{more}"
        )
        io_worker.enqueue_write_block(start_addr, vals, slave_addr=0x03, post_delay_ms=post_delay_ms)
        return True

    def _enqueue_display_fc16_single(self, addr: int, value: int, label: str = "", post_delay_ms: int = 0) -> bool:
        io_worker = self._active_io_worker()
        if io_worker is None:
            self._log("DISPLAY-FC16 nicht gesendet: keine aktive Verbindung / kein aktiver Worker.")
            return False
        addr = int(addr)
        value = int(value) & 0xFFFF
        frame = build_write_frame(addr, value, slave_addr=0x03)
        extra = f" ({label})" if label else ""
        self._log(
            f"DISPLAY-FC16 wird GESENDET{extra}: Unit 0x03, addr={addr}/0x{addr:04X}, "
            f"value={value}/0x{value:04X}, TX={hexdump(frame, -1)}"
        )
        io_worker.enqueue_write(addr, value, slave_addr=0x03, post_delay_ms=post_delay_ms, write_single=False)
        return True

    def _apply_pending_write_ack(self, frame) -> bool:
        if getattr(frame, "mode", "") != "write-response":
            return False
        for req in list(getattr(self, "pending_write_requests", []) or []):
            if getattr(frame, "transaction_id", None) is not None and frame.request_context is not req:
                continue
            if int(req.get("slave_addr", -1)) != int(getattr(frame, "slave_addr", -2)):
                continue
            if int(req.get("wire_addr", -1)) != int(getattr(frame, "typ", -2)):
                continue
            qty = int(getattr(frame, "length_field", 1) or 1)
            if qty != int(req.get("quantity", 1)):
                continue
            if req.get("packed") and (frame.func != 6 or get_write_value(frame.payload) != req["value"]):
                continue
            try:
                self.pending_write_requests.remove(req)
            except ValueError:
                pass
            label = str(req.get("label", ""))
            self._log(
                f"WRITE/ACK passt zu Anfrage ({label or 'ohne Label'}): "
                f"addr={int(req.get('addr', frame.typ))} / 0x{int(req.get('addr', frame.typ)):04X}, "
                f"wire=0x{int(req.get('wire_addr', frame.typ)):04X}"
            )
            if label.startswith("Popup Register"):
                key = (int(req.get("requested_slave_addr", req.get("slave_addr", DEFAULT_BUS_ADDR))), int(req.get("addr", -1)))
                dialog = getattr(self, "register_write_dialogs", {}).get(key)
                if dialog is not None and dialog.isVisible():
                    dialog.show_write_ack(int(req.get("wire_addr", frame.typ)), int(req.get("value", 0)))
            elif label.startswith("WP-Steuerung"):
                dialog = getattr(self, "wp_control_dialog", None)
                if dialog is not None and dialog.isVisible():
                    dialog.set_write_status("WP-Steuerung bestätigt.")
            elif label.startswith("AT-Kompensation"):
                dialog = getattr(self, "at_comp_dialog", None)
                if dialog is not None and dialog.isVisible():
                    dialog.set_write_status("AT-Kompensation bestätigt.")
            return True
        return False

    def _remember_display_write_ack(self, frame) -> None:
        """Merkt FC16-ACKs fuer die Display-PRIVATE-Tests.

        Die bisherigen Logs zeigen: gesendet reicht nicht. Der Wert wirkt erst
        zuverlaessig, wenn Unit 0x03 den FC16-Write als write-response quittiert.
        """
        try:
            if self.current_backend_key() != "display_modbus":
                return
            if getattr(frame, "mode", "") != "write-response":
                return
            slave = int(getattr(frame, "slave_addr", -1))
            addr = int(getattr(frame, "typ", -1))
            qty = int(getattr(frame, "length_field", 0) or 0)
            if slave < 0 or addr < 0 or qty <= 0:
                return
            now = time.monotonic()
            self.display_write_ack_times[(slave, addr, qty)] = now
            # Fuer Single-Register FC16 zusaetzlich normalisieren, falls ein Parser
            # die Menge anders liefert. Unsere Tests schreiben immer qty=1.
            if qty == 1:
                self.display_write_ack_times[(slave, addr, 1)] = now
        except Exception:
            return

    def _display_write_ack_time(self, addr: int, qty: int = 1, slave: int = 0x03) -> float:
        return float(self.display_write_ack_times.get((int(slave), int(addr), int(qty)), 0.0) or 0.0)

    def _display_write_ack_seen_since(self, addr: int, since: float, qty: int = 1, slave: int = 0x03) -> bool:
        return self._display_write_ack_time(addr, qty=qty, slave=slave) >= float(since or 0.0)

    def _display_snapshot_time(self, slave: int, start: int, mode: str) -> float:
        return float(self.display_hmi_block_snapshot_times.get((int(slave), int(start), str(mode)), 0.0) or 0.0)

    def _display_0bc3_value_from_3001(self) -> Optional[int]:
        for slave in (0x03,):
            words = self.display_hmi_block_snapshots.get((slave, 3001, "read-response"))
            if words and len(words) >= 11:
                return int(words[10]) & 0xFFFF  # 3001 + 10 = 3011 / 0BC3
        return None

    def _validated_packet_info_from_regs(self, start: int, registers):
        return validate_parameter_packet(int(start), [int(reg.raw_value) & 0xFFFF for reg in registers])

    def _record_display_parameter_packet(self, frame):
        complete_payload = (
            (frame.mode == "read-response" and len(frame.payload) == 180)
            or (frame.mode in {"word-frame", "write-request"}
                and len(frame.payload) == 181 and int(frame.length_field) == 90)
        )
        if (not frame.crc_ok or int(frame.slave_addr) != 3
                or int(frame.typ) not in REQUIRED_PARAMETER_PACKETS + OPTIONAL_PARAMETER_PACKETS
                or frame.mode not in {"word-frame", "read-response", "write-request"}
                or not complete_payload
                or not self._validated_packet_info_from_regs(frame.typ, frame.registers)):
            return False
        self.display_valid_param_packet_times[int(frame.typ)] = time.monotonic()
        state = self.display_fake_reboot_state
        if state.get("active"):
            fresh = self._display_reboot_fresh_param_blocks(float(state.get("packets_since", state["started"])))
            received = [start for start in REQUIRED_PARAMETER_PACKETS if start in fresh]
            missing = [str(start) for start in REQUIRED_PARAMETER_PACKETS if start not in fresh]
            text = f"Display: {len(received)}/{len(REQUIRED_PARAMETER_PACKETS)} Pflichtpakete"
            if missing:
                text += "; fehlen: " + ", ".join(missing)
            self._display_reboot_progress(text, done=len(received), total=len(REQUIRED_PARAMETER_PACKETS))
        return True

    def _display_reboot_fresh_param_blocks(self, since: float) -> list[int]:
        times = getattr(self, "display_valid_param_packet_times", {})
        return [start for start in REQUIRED_PARAMETER_PACKETS + OPTIONAL_PARAMETER_PACKETS
                if times.get(start, 0) > 0 and times[start] >= since]

    def _display_sync_block_reason(self):
        if self._is_firmware_capture_mode():
            return "Firmware-Capture aktiv"
        if getattr(self, "display_user_value_state", {}).get("active") or getattr(self, "display_user_value_queue", []):
            return "Parametrierung/Restore läuft oder ist vorgemerkt"
        if any(time.time() - float(req.get("time", 0)) < 15 for req in self.pending_write_requests):
            return "Schreibantwort steht noch aus"
        worker = self._active_io_worker()
        if worker is not None:
            if getattr(worker, "identity_service_active", False) or getattr(worker, "_normal_tx_busy", False):
                return "Kommunikation ist belegt"
            pending = getattr(worker, "write_queue", None)
            if pending is not None and hasattr(pending, "mutex"):
                with pending.mutex:
                    if any(entry[0] != "read" for entry in pending.queue):
                        return "Schreibvorgänge in der Sendewarteschlange"
        return ""

    def send_display_fake_reboot(self, _checked: bool = False):
        """PRIVATE/Debug-Button: Reboot-Fake mit Bestätigung.

        fix12: Der sichtbare Testbereich ist ausgeblendet. Die gleiche Logik wird
        ohne Bestätigung über _start_display_reboot_snapshot() als Display-Standard
        für 'Alle bekannten Register lesen' und Popup-Aktualisierungen benutzt.
        """
        self._start_display_fake_reboot(prompt=True, source_label="Display Reboot Fake", force=True)

    def _start_display_reboot_snapshot(self, source_label: str = "Display Snapshot", force: bool = False) -> bool:
        """Startet den Reboot-Fake ohne Dialog als Display-Snapshot-Abfrage.

        Nur Backend 'Modbus Display'. Warmlink/Standard-Modbus werden nie berührt.
        force=True wird z.B. vom Button 'Alle bekannten Register lesen' verwendet.
        Popup-Leseanforderungen nutzen force=False und werden per Cooldown entprellt.
        """
        return self._start_display_fake_reboot(prompt=False, source_label=source_label, force=force)

    def _start_display_fake_reboot(self, prompt: bool = False, source_label: str = "Display Reboot Fake", force: bool = False) -> bool:
        if self.current_backend_key() != "display_modbus":
            if prompt:
                QMessageBox.warning(self, "Nur Modbus Display", "Display Reboot Fake ist nur im Backend 'Modbus Display' sinnvoll.")
            else:
                self._log(f"DISPLAY Reboot Fake fix11 ({source_label}): nicht gestartet, Backend ist nicht Modbus Display.")
            return False
        if self.display_fake_reboot_state.get("active"):
            self._display_reboot_progress("Display: läuft bereits ...", busy=True)
            msg = f"DISPLAY Reboot Fake fix11 ({source_label}): läuft bereits, Anfrage wird zusammengefasst."
            if prompt:
                QMessageBox.information(self, "Display Reboot Fake", "Ein Display-Reboot-Fake läuft bereits.")
            self._log(msg)
            return False
        reason = self._display_sync_block_reason()
        if reason:
            self._log("Display-Parametersynchronisation nicht gestartet: " + reason)
            return False
        io_worker = self._active_io_worker()
        if io_worker is None:
            # Normaler Display-Startpfad fuer Snapshot-Abfragen: falls die alte
            # Hauptverbindung nicht aktiv ist, den bewaehrten ausgelagerten
            # DisplayWorker starten und danach denselben Reboot-Fake ausloesen.
            if self.dual_logger_dialog is None:
                self.dual_logger_dialog = DualBusLoggerDialog(self)
                self.dual_logger_dialog.finished.connect(lambda _=None: setattr(self, "dual_logger_dialog", None))
            self.display_aux_takeover_active = True
            self.connected = True
            self.connect_btn.setEnabled(False)
            self.disconnect_btn.setEnabled(True)
            self._log(
                f"DISPLAY Reboot Fake fix11 ({source_label}): kein aktiver Display-Worker, "
                "starte DisplayWorker und sende danach automatisch."
            )
            try:
                self.dual_logger_dialog.start(display_only=True)
            except Exception as exc:
                self._log(f"DISPLAY Reboot Fake fix11 ({source_label}): DisplayWorker-Start fehlgeschlagen: {exc}")
                return False
            QTimer.singleShot(1400, lambda: self._start_display_fake_reboot(prompt=False, source_label=source_label, force=force))
            return True

        now = time.monotonic()
        if not force and self.display_fake_reboot_last_success_time > 0:
            age = now - float(self.display_fake_reboot_last_success_time)
            if age < 8.0:
                self._log(
                    f"DISPLAY-SNAPSHOT fix12 ({source_label}): letzter erfolgreicher Reboot-Snapshot "
                    f"ist erst {age:.1f}s alt ({self.display_fake_reboot_last_source or '-'}), kein neuer Start."
                )
                return False
        if prompt:
            frame_5112 = build_write_frame(0x5112, 0x0000, slave_addr=0x03)
            frame_0bc3 = build_write_frame(0x0BC3, 0x8000, slave_addr=0x03)
            question = (
                "Display Reboot Fake senden?\n\n"
                "fix11/fix8 ist ACK-gesteuert:\n"
                "1) 5112H = 0000H senden und auf ACK warten\n"
                "2) erst danach 0BC3H = 8000H senden und auf ACK/3001-Poll warten\n"
                "3) wenn 0BC3 nicht sichtbar wird, wird gezielt nur 0BC3 erneut gesendet\n"
                "4) danach warten bis frische 1001/1091/1181/1271/1361/1451-Blöcke kommen\n\n"
                f"TX 5112H: {hexdump(frame_5112, -1)}\n"
                f"TX 0BC3H: {hexdump(frame_0bc3, -1)}"
            )
            if not ask_yes_no(self, "Display Reboot Fake?", question, default_yes=False):
                self._log("Display Reboot Fake abgebrochen: nicht gesendet.")
                return False
        self._display_reboot_progress("Display: Reboot-Fake startet ...", busy=True)
        self.display_fake_reboot_state = {
            "active": True,
            "attempt": 0,
            "max_attempts": 3,
            "started": time.monotonic(),
            "attempt_started": 0.0,
            "phase": "idle",
            "5112_retries": 0,
            "flag_retries": 0,
            "last_send_addr": None,
            "last_send_time": 0.0,
            "source_label": str(source_label or "Display Reboot Fake"),
        }
        self._log(f"DISPLAY Reboot Fake fix11 ({source_label}): gestartet.")
        self._display_fake_reboot_attempt()
        return True

    def _display_fake_reboot_attempt(self):
        state = self.display_fake_reboot_state
        if not state.get("active"):
            return
        attempt = int(state.get("attempt", 0)) + 1
        state["attempt"] = attempt
        state["attempt_started"] = time.monotonic()
        state["5112_retries"] = 0
        state["flag_retries"] = 0
        max_attempts = int(state.get('max_attempts', 3) or 3)
        self._display_reboot_progress(f"Display: Versuch {attempt}/{max_attempts}", done=attempt - 1, total=max_attempts)
        self._log(f"DISPLAY Reboot Fake fix11: Versuch {attempt}/{state.get('max_attempts', 3)} gestartet.")
        self._display_fake_reboot_send_5112()

    def _display_fake_reboot_send_5112(self):
        state = self.display_fake_reboot_state
        if not state.get("active"):
            return
        reason = self._display_sync_block_reason()
        if reason or self.current_backend_key() != "display_modbus":
            self._display_reboot_finish("Display: Synchronisation abgebrochen; " + (reason or "Backend gewechselt"), failed=True)
            self.display_fake_reboot_state = {}
            return
        state["phase"] = "wait_5112_ack"
        state["last_send_addr"] = 0x5112
        state["last_send_time"] = time.monotonic()
        retry = int(state.get("5112_retries", 0)) + 1
        state["5112_retries"] = retry
        self._display_reboot_progress("Display: Trigger vorbereiten ...", busy=True)
        self._enqueue_display_fc16_single(0x5112, 0x0000, f"Display Reboot Fake fix12: 5112H=0 ACK-Test {retry}")
        QTimer.singleShot(1600, self._display_fake_reboot_check_5112_ack)

    def _display_fake_reboot_check_5112_ack(self):
        state = self.display_fake_reboot_state
        if not state.get("active") or state.get("phase") != "wait_5112_ack":
            return
        sent_at = float(state.get("last_send_time", 0.0) or 0.0)
        if self._display_write_ack_seen_since(0x5112, sent_at):
            self._display_reboot_progress("Display: 0BC3=0x8000 setzen ...", busy=True)
            self._log("DISPLAY Reboot Fake fix11: ACK für 5112H gesehen, sende jetzt 0BC3H=8000H.")
            QTimer.singleShot(350, self._display_fake_reboot_send_flag)
            return
        if int(state.get("5112_retries", 0)) < 3:
            self._log("DISPLAY Reboot Fake fix11: kein ACK für 5112H, sende 5112H erneut.")
            self._display_fake_reboot_send_5112()
            return
        self._log("DISPLAY Reboot Fake fix11: kein ACK für 5112H nach 3 Versuchen; starte kompletten Versuch neu.")
        self._display_fake_reboot_retry_or_fail()

    def _display_fake_reboot_send_flag(self):
        state = self.display_fake_reboot_state
        if not state.get("active"):
            return
        reason = self._display_sync_block_reason()
        if reason or self.current_backend_key() != "display_modbus":
            self._display_reboot_finish("Display: Synchronisation abgebrochen; " + (reason or "Backend gewechselt"), failed=True)
            self.display_fake_reboot_state = {}
            return
        state.setdefault("packets_since", time.monotonic())
        state["phase"] = "wait_flag_ack"
        state["last_send_addr"] = 0x0BC3
        state["last_send_time"] = time.monotonic()
        retry = int(state.get("flag_retries", 0)) + 1
        state["flag_retries"] = retry
        self._display_reboot_progress("Display: 0BC3=0x8000 setzen ...", busy=True)
        self._enqueue_display_fc16_single(0x0BC3, 0x8000, f"Display Reboot Fake fix12: 0BC3H=8000H ACK-Test {retry}")
        QTimer.singleShot(1700, self._display_fake_reboot_check_flag_ack)

    def _display_fake_reboot_check_flag_ack(self):
        state = self.display_fake_reboot_state
        if not state.get("active") or state.get("phase") != "wait_flag_ack":
            return
        sent_at = float(state.get("last_send_time", 0.0) or 0.0)
        flag = self._display_0bc3_value_from_3001()
        if self._display_write_ack_seen_since(0x0BC3, sent_at) or flag == 0x8000:
            self._display_reboot_progress("Display: Trigger gesendet", busy=True)
            self._log(
                "DISPLAY Reboot Fake fix11: 0BC3H-ACK/Flag gesehen, warte auf 3001-Poll und Parameterblöcke."
            )
            self._display_reboot_progress("Display: warte auf Parameterpakete ...", busy=True)
            state["phase"] = "wait_upload"
            state["upload_wait_started"] = time.monotonic()
            QTimer.singleShot(900, self._display_fake_reboot_check_upload)
            return
        if int(state.get("flag_retries", 0)) < 4:
            self._log("DISPLAY Reboot Fake fix11: kein ACK für 0BC3H, sende nur 0BC3H erneut.")
            self._display_fake_reboot_send_flag()
            return
        self._log("DISPLAY Reboot Fake fix11: kein ACK für 0BC3H nach mehreren Versuchen; starte kompletten Versuch neu.")
        self._display_fake_reboot_retry_or_fail()

    def _display_fake_reboot_check_upload(self):
        state = self.display_fake_reboot_state
        if not state.get("active") or state.get("phase") != "wait_upload":
            return
        since = float(state.get("packets_since", state.get("started", 0.0)) or 0.0)
        wait_started = float(state.get("upload_wait_started", since) or since)
        flag = self._display_0bc3_value_from_3001()
        fresh = self._display_reboot_fresh_param_blocks(since)
        received = [start for start in REQUIRED_PARAMETER_PACKETS if start in fresh]
        missing = [start for start in REQUIRED_PARAMETER_PACKETS if start not in fresh]
        optional = [start for start in OPTIONAL_PARAMETER_PACKETS if start in fresh]
        if not missing:
            source = str(state.get("source_label") or "Display-Parametersynchronisation")
            self.display_fake_reboot_last_success_time = time.monotonic()
            self.display_fake_reboot_last_source = source
            text = f"Display: vollständig synchronisiert ({len(received)}/{len(REQUIRED_PARAMETER_PACKETS)})"
            text += "; optional 1541: " + ("empfangen" if optional else "nicht empfangen")
            self._log(text + f"; Quelle={source}.")
            self._display_reboot_finish(text)
            self.display_fake_reboot_state = {}
            self._update_init_read_button_state()
            return
        self._display_reboot_progress(
            f"Display: {len(received)}/{len(REQUIRED_PARAMETER_PACKETS)} Pflichtpakete; fehlen: " + ", ".join(map(str, missing)),
            done=len(received), total=len(REQUIRED_PARAMETER_PACKETS))
        age = time.monotonic() - wait_started
        if flag == 0x8000:
            if age < 14.0:
                self._log(
                    "DISPLAY Reboot Fake fix11: 0BC3=0x8000 sichtbar, warte weiter auf Parameterblöcke "
                    f"(bisher {fresh or '-'})."
                )
                QTimer.singleShot(1200, self._display_fake_reboot_check_upload)
                return
        else:
            # Sobald der nächste 3001-Poll 0 statt 8000 zeigt, brauchen wir nicht 14s warten.
            # Dann ist das Flag nicht angekommen/übernommen: gezielt nur 0BC3 nachsetzen.
            if age >= 3.0 and int(state.get("flag_retries", 0)) < 5:
                self._log(
                    "DISPLAY Reboot Fake fix11: 3001-Poll zeigt 0BC3 nicht als 0x8000 "
                    f"({('--' if flag is None else '0x%04X' % flag)}), setze nur 0BC3 erneut."
                )
                self._display_fake_reboot_send_flag()
                return
            if age < 8.0:
                QTimer.singleShot(1000, self._display_fake_reboot_check_upload)
                return
        self._log(
            "DISPLAY Reboot Fake fix11: noch kein vollständiger Upload; "
            f"0BC3={('--' if flag is None else '0x%04X' % flag)}, frische Blöcke={fresh or '-'}"
        )
        self._display_fake_reboot_retry_or_fail()

    def _display_fake_reboot_retry_or_fail(self):
        state = self.display_fake_reboot_state
        if not state.get("active"):
            return
        attempt = int(state.get("attempt", 1))
        max_attempts = int(state.get("max_attempts", 3))
        if attempt < max_attempts:
            QTimer.singleShot(700, self._display_fake_reboot_attempt)
        else:
            fresh = self._display_reboot_fresh_param_blocks(float(state.get("packets_since", state.get("started", time.monotonic()))))
            received = [start for start in REQUIRED_PARAMETER_PACKETS if start in fresh]
            missing = [str(start) for start in REQUIRED_PARAMETER_PACKETS if start not in fresh]
            outcome = "teilweise synchronisiert" if received else "Timeout"
            text = f"Display: {outcome} ({len(received)}/{len(REQUIRED_PARAMETER_PACKETS)}); fehlen: " + ", ".join(missing)
            self._display_reboot_finish(text, failed=True)
            self._log("DISPLAY Reboot Fake fix11 FEHLGESCHLAGEN: nach 3 Versuchen kein sicherer Parameter-Upload gesehen.")
            self.display_fake_reboot_state = {}
            self._update_init_read_button_state()

    def _display_read_range_intersects_param_packet(self, addr: int, quantity: int) -> bool:
        try:
            start = int(addr)
            end = start + max(1, int(quantity)) - 1
        except Exception:
            return False
        # Bekannte Display/WP-Parameterpakete. Header-Wörter zaehlen hier mit,
        # weil z.B. Backup/Parameterfenster bewusst komplette Bloecke anfordern.
        for block_start in (1001, 1091, 1181, 1271, 1361, 1451, 1541):
            block_end = block_start + 89
            if start <= block_end and end >= block_start:
                return True
        return False

    def _display_should_redirect_read_to_reboot_snapshot(
        self,
        addr: int,
        quantity: int,
        slave_addr: int,
        label: str = "",
    ) -> bool:
        """Entscheidet, ob ein Display-FC03-Read durch Reboot-Snapshot ersetzt wird.

        fix11: Nur normale UI-/Popup-Aktualisierungen. Manuelle FC03-Reads und
        die alte aktive Qty90-Forschung bleiben direkt möglich.
        """
        if self.current_backend_key() != "display_modbus":
            return False
        if not self._display_read_range_intersects_param_packet(addr, quantity):
            return False
        text = str(label or "").strip().lower()
        # Manuell/Direkt/Diagnose soll direkt lesbar bleiben, damit wir den
        # Qty90-Pfad weiter untersuchen koennen.
        direct_markers = (
            "manuell", "rechtsklick", "auto-poll", "offline", "display wp-paketblock",
            "display-init", "display pakettest", "direkt", "direct", "scan",
        )
        if any(marker in text for marker in direct_markers):
            return False
        # Diese Labels kommen aus normalen Popups/Arbeitsabläufen, die nur einen
        # aktuellen Parameter-Snapshot brauchen.
        popup_markers = (
            "popup register", "timer", "parameter", "backup", "restore", "sg ready",
            "silentmodus", "wp ein/aus", "wp steuerung", "at-komp", "kompensation",
        )
        if any(marker in text for marker in popup_markers):
            return True
        return False

    def _display_param_user_write_candidate(self, addr: int, slave_addr: int) -> Optional[tuple[int, int, int]]:
        """Erkennt normale Display-Parameterwerte, die per 23xx-Bedienpfad geschrieben werden sollen.

        fix9: Bei Backend "Modbus Display" sollen Rechtsklick/Popups die echten
        Parameterpakete nicht direkt beschreiben. Statt z.B. 1012=2 schreiben wir
        23F4=2. Die Display-Logik setzt danach 0BC3 selbst; nur falls das nicht
        passiert, setzt die ACK-State-Machine das Flag als Fallback.
        """
        if self.current_backend_key() != "display_modbus":
            return None
        info = self.regmap.get(int(addr))
        if not info or not str(getattr(info, "name", "") or "").strip():
            return None
        try:
            wire_slave = self._wire_slave_addr(slave_addr)
        except Exception:
            wire_slave = self.current_unit_id()
        # Der gefundene Bedienpfad gilt fuer das echte DWIN/HMI-Display Unit 0x03.
        if int(wire_slave) != 0x03:
            return None
        try:
            return self._display_user_variable_for_param_reg(int(addr))
        except Exception:
            return None

    def _display_user_value_make_job(
        self,
        target_reg: int,
        target_value: int,
        user_addr: int,
        block_start: int,
        mask: int,
        *,
        source_label: str = "",
        preferred_variant: str = "A",
        fallback_variants: Optional[list[str]] = None,
        delay_ms_after: int = 0,
        final_check_mode: str = "strict",
    ) -> dict[str, Any]:
        variant = str(preferred_variant or "A").strip().upper()
        if variant not in {"A", "B", "C"}:
            variant = "A"
        if fallback_variants is None:
            # Normalfall: echte Bedienung. A reicht inzwischen nachweislich; B/C nur Rettungsanker.
            fallback_variants = ["B", "C"] if variant == "A" else (["C"] if variant == "B" else [])
        fallback_variants = [str(v).strip().upper() for v in fallback_variants if str(v).strip().upper() in {"A", "B", "C"}]
        return {
            "active": True,
            "target_reg": int(target_reg),
            "user_addr": int(user_addr),
            "target_value": int(target_value) & 0xFFFF,
            "block_start": int(block_start),
            "mask": int(mask) & 0xFFFF,
            "requested_variant": variant,
            "variant": variant,
            "fallback_variants": fallback_variants,
            "fallback_used": False,
            "sequence_no": 0,
            "source_label": str(source_label or ""),
            "delay_ms_after": int(delay_ms_after or 0),
            "final_check_mode": str(final_check_mode or "strict").strip().lower(),
        }

    def _display_user_value_start_job(self, job: dict[str, Any]):
        self.display_user_value_state = dict(job)
        source = str(job.get("source_label") or "")
        suffix = f" ({source})" if source else ""
        self._log(
            "DISPLAY Parameterwrite fix9" + suffix + ": starte Bedienwertpfad "
            f"Reg {int(job['target_reg'])} -> User 0x{int(job['user_addr']):04X}, "
            f"Wert=0x{int(job['target_value']) & 0xFFFF:04X}, "
            f"Paket {int(job['block_start'])}, Maske 0x{int(job['mask']) & 0xFFFF:04X}."
        )
        self._display_user_value_start_sequence(str(job.get("variant") or "A"))

    def _display_user_value_start_next_queued(self):
        if self.display_user_value_state.get("active"):
            return
        if not self.display_user_value_queue:
            return
        job = self.display_user_value_queue.pop(0)
        self._display_user_value_start_job(job)

    def _display_user_value_complete_current(self, success: bool):
        state = dict(self.display_user_value_state or {})
        delay_ms = max(0, int(state.get("delay_ms_after", 0) or 0))
        queued = len(self.display_user_value_queue)
        source = str(state.get("source_label") or "")
        if queued:
            self._log(
                f"DISPLAY Parameterwrite fix9: {'erfolgreich' if success else 'fehlgeschlagen'}, "
                f"starte naechsten queued Write in {max(delay_ms, 150)} ms "
                f"({queued} verbleibend)."
            )
        self.display_user_value_state = {}
        if queued:
            QTimer.singleShot(max(delay_ms, 150), self._display_user_value_start_next_queued)
        elif source:
            # Kurzer Abschluss nur fuer normale Popups/Rechtsklicks; Experimente loggen ohnehin detailliert.
            self._log(f"DISPLAY Parameterwrite fix9 ({source}): {'fertig' if success else 'ohne sicheren Erfolg beendet'}.")

    def _queue_display_param_user_write_from_normal(
        self,
        addr: int,
        value: int,
        slave_addr: int,
        label: str = "",
        delay_ms: int = 0,
    ) -> bool:
        if self.current_backend_key() == "display_modbus" and getattr(self, "display_fake_reboot_state", {}).get("active"):
            self._log("Parameterwrite nicht gesendet: Display-Synchronisation läuft.")
            return True
        candidate = self._display_param_user_write_candidate(addr, slave_addr)
        if candidate is None:
            return False
        user_addr, block_start, mask = candidate
        if not self._ensure_display_param_blocks_loaded_once(label or f"Write {addr}", [int(block_start)], block_write=False):
            # Wichtig: True zurückgeben, damit der normale Direktwrite am Displaybus
            # NICHT versehentlich trotzdem ausgeführt wird.
            self._log(
                f"DISPLAY Parameterwrite V0.2.41 ({label or addr}): Write noch nicht gesendet, "
                "erst Parameterpaket einlesen und danach erneut starten."
            )
            return True
        job = self._display_user_value_make_job(
            int(addr),
            int(value) & 0xFFFF,
            int(user_addr),
            int(block_start),
            int(mask),
            source_label=(label or f"normaler Write {addr}"),
            preferred_variant="B",
            fallback_variants=[],
            delay_ms_after=int(delay_ms or 0),
            final_check_mode="passive",
        )
        self.display_user_value_queue.append(job)
        qpos = len(self.display_user_value_queue)
        extra = f" ({label})" if label else ""
        self._log(
            f"DISPLAY Parameterwrite fix4{extra}: normaler Write Reg {addr}=0x{int(value) & 0xFFFF:04X} "
            f"wird als Bedienwert User 0x{int(user_addr):04X} ausgefuehrt; "
            f"B (Benutzerwert + 0BC3) ohne blockierenden Abschlusscheck; Ergebnis nur passiv im Log; Queue-Position {qpos}."
        )
        self._display_user_value_start_next_queued()
        return True

    def send_display_simulated_mode(self, mode_value: int):
        self.display_sim_reg_edit.setText("1012")
        self.display_sim_value_edit.setText(str(int(mode_value)))
        self.send_display_simulated_user_value_from_fields()

    def send_display_simulated_user_value_from_fields(self):
        if self.current_backend_key() != "display_modbus":
            QMessageBox.warning(self, "Nur Modbus Display", "Display-Wert simulieren ist nur im Backend 'Modbus Display' sinnvoll.")
            return
        if self.display_user_value_state.get("active"):
            QMessageBox.information(self, "Display-Wert-Test", "Ein Display-Wert-Test läuft bereits.")
            return
        try:
            target_reg = self._parse_int_text(self.display_sim_reg_edit.text())
            target_value = self._parse_int_text(self.display_sim_value_edit.text()) & 0xFFFF
            user_addr, block_start, mask = self._display_user_variable_for_param_reg(target_reg)
        except Exception as exc:
            QMessageBox.warning(self, "Ungültiger Display-Wert", str(exc))
            return

        variant = self._display_user_write_variant()
        plan = self._display_user_write_plan(variant, target_reg, user_addr, target_value, block_start, mask)

        old_value_text = "--"
        words, source = self._display_cached_param_block_words(block_start, 90)
        if words and 0 <= (target_reg - block_start) < len(words):
            old_value = int(words[target_reg - block_start]) & 0xFFFF
            old_value_text = f"{old_value}/0x{old_value:04X} aus {source}"

        reg_info = self.regmap.get(target_reg)
        reg_name = f" - {reg_info.name}" if reg_info and reg_info.name else ""
        step_lines = []
        for step in plan:
            addr = int(step["addr"])
            value = int(step["value"]) & 0xFFFF
            frame = build_write_frame(addr, value, slave_addr=0x03)
            step_lines.append(
                f"- 0x{addr:04X} / {addr} = 0x{value:04X}  TX: {hexdump(frame, -1)}"
            )
        fallback_variants = ["B", "C"] if variant == "A" else (["C"] if variant == "B" else [])
        question = (
            "Display-Wert-Test senden?\n\n"
            "fix9 sendet ACK-gesteuert. Default A schreibt nur den 23xx-Benutzerwert; "
            "wenn das Display 0BC3 nicht selbst setzt, folgt automatisch Fallback B/C.\n\n"
            f"Variante: {self._display_user_write_variant_text(variant)}\n"
            f"Auto-Fallback: {(' -> '.join([variant] + fallback_variants)) if fallback_variants else 'aus'}\n"
            f"Ziel: Register {target_reg}{reg_name}\n"
            f"Alter Paketwert: {old_value_text}\n"
            f"Neuer Wert: {target_value}/0x{target_value:04X}\n"
            f"Benutzervariable: 0x{user_addr:04X} / {user_addr} = Register + 0x2000\n"
            f"Modified-Flag für Paket {block_start}: 0BC3H = {mask:04X}H\n\n"
            "Geplante Writes fuer die Startvariante:\n" + "\n".join(step_lines)
        )
        if not ask_yes_no(self, "Display-Wert-Test?", question, default_yes=False):
            self._log("Display-Wert-Test abgebrochen: nicht gesendet.")
            return

        job = self._display_user_value_make_job(
            target_reg, target_value, user_addr, block_start, mask,
            source_label="Display-Wert-Test",
            preferred_variant=variant,
            fallback_variants=fallback_variants,
        )
        self._display_user_value_start_job(job)

    def _display_user_value_start_sequence(self, variant: str):
        state = self.display_user_value_state
        if not state.get("active"):
            return
        variant = str(variant or "A").strip().upper()
        target_reg = int(state.get("target_reg", 0) or 0)
        user_addr = int(state.get("user_addr", 0) or 0)
        target_value = int(state.get("target_value", 0) or 0) & 0xFFFF
        block_start = int(state.get("block_start", 0) or 0)
        mask = int(state.get("mask", 0) or 0) & 0xFFFF
        plan = self._display_user_write_plan(variant, target_reg, user_addr, target_value, block_start, mask)
        seq = int(state.get("sequence_no", 0)) + 1
        state.update({
            "variant": variant,
            "plan": plan,
            "step_index": 0,
            "step_retries": 0,
            "flag_resends": 0,
            "sequence_no": seq,
            "sequence_started": time.monotonic(),
            "phase": "write_steps",
        })
        fallback_txt = " (Fallback)" if state.get("fallback_used") else ""
        self._log(
            f"DISPLAY Bedienwert fix9{fallback_txt}: starte Variante {variant} für Reg {target_reg}=0x{target_value:04X} "
            f"(User 0x{user_addr:04X}, Paket {block_start}, Maske 0x{mask:04X})."
        )
        self._display_user_value_send_current_step()

    def _display_user_value_send_current_step(self):
        state = self.display_user_value_state
        if not state.get("active"):
            return
        plan = list(state.get("plan") or [])
        idx = int(state.get("step_index", 0) or 0)
        if idx >= len(plan):
            state["phase"] = "wait_result"
            state["result_wait_started"] = time.monotonic()
            if str(state.get("final_check_mode") or "strict").lower() in {"log", "passive", "background"}:
                # V0.2.44 fix4: normale Rechtsklick-/Popup-Writes sollen nach dem
                # eigentlichen Senden/ACK nicht mehr auf Readback/Master-Read blockieren.
                # Der Abschlusscheck laeuft nur noch passiv ins Log.
                passive_state = dict(state)
                self._log(
                    "DISPLAY Bedienwert fix4: alle Writes quittiert/abgesetzt; "
                    "abschliessender 3001-/Readback-Check laeuft nur noch passiv im Log."
                )
                self._display_user_value_complete_current(True)
                QTimer.singleShot(2500, lambda st=passive_state: self._display_user_value_passive_check(st, 1))
                return
            self._log("DISPLAY Bedienwert fix9: alle Writes quittiert/abgesetzt, warte auf 3001-Flag und Master-Read.")
            QTimer.singleShot(900, self._display_user_value_check)
            return
        step = dict(plan[idx])
        retry = int(state.get("step_retries", 0) or 0) + 1
        state["step_retries"] = retry
        state["current_step_addr"] = int(step["addr"])
        state["current_step_value"] = int(step["value"]) & 0xFFFF
        state["current_step_label"] = str(step.get("label") or "")
        state["current_step_delay"] = int(step.get("delay") or 0)
        state["current_step_sent_at"] = time.monotonic()
        self._enqueue_display_fc16_single(
            int(step["addr"]),
            int(step["value"]),
            f"fix9 ACK Schritt {idx + 1}/{len(plan)} Versuch {retry}: {step.get('label') or ''}",
            post_delay_ms=0,
        )
        QTimer.singleShot(1500, self._display_user_value_check_step_ack)

    def _display_user_value_check_step_ack(self):
        state = self.display_user_value_state
        if not state.get("active") or state.get("phase") != "write_steps":
            return
        addr = int(state.get("current_step_addr", 0) or 0)
        sent_at = float(state.get("current_step_sent_at", 0.0) or 0.0)
        idx = int(state.get("step_index", 0) or 0)
        plan = list(state.get("plan") or [])
        if self._display_write_ack_seen_since(addr, sent_at):
            self._log(
                f"DISPLAY Bedienwert fix9: ACK für Schritt {idx + 1}/{len(plan)} "
                f"Addr 0x{addr:04X} gesehen."
            )
            state["step_index"] = idx + 1
            state["step_retries"] = 0
            delay = max(150, int(state.get("current_step_delay", 0) or 0))
            QTimer.singleShot(delay, self._display_user_value_send_current_step)
            return
        retry = int(state.get("step_retries", 0) or 0)
        max_retry = 4 if addr == 0x0BC3 else 3
        if retry < max_retry:
            self._log(
                f"DISPLAY Bedienwert fix9: kein ACK für Addr 0x{addr:04X}, wiederhole Schritt {idx + 1}."
            )
            self._display_user_value_send_current_step()
            return
        # Wenn nur das Flag-ACK fehlt, kann es trotzdem beim nächsten 3001-Poll sichtbar sein.
        if addr == 0x0BC3 and self._display_0bc3_value_from_3001() == int(state.get("mask", 0)):
            self._log("DISPLAY Bedienwert fix9: kein ACK für 0BC3, aber Flag ist sichtbar; warte auf Master-Read.")
            state["step_index"] = idx + 1
            state["step_retries"] = 0
            QTimer.singleShot(200, self._display_user_value_send_current_step)
            return
        self._log(f"DISPLAY Bedienwert fix9: Schritt {idx + 1} Addr 0x{addr:04X} ohne ACK fehlgeschlagen.")
        self._display_user_value_fail_or_fallback()

    def _display_user_value_passive_check(self, state_snapshot: dict[str, Any], attempt: int = 1):
        """Nur loggender Abschlusscheck fuer normale Display-Rechtsklick-/Popup-Writes."""
        try:
            block_start = int(state_snapshot.get("block_start", 0) or 0)
            target_reg = int(state_snapshot.get("target_reg", 0) or 0)
            target_value = int(state_snapshot.get("target_value", 0) or 0) & 0xFFFF
            mask = int(state_snapshot.get("mask", 0) or 0) & 0xFFFF
            sequence_started = float(state_snapshot.get("sequence_started", 0.0) or 0.0)
            flag = self._display_0bc3_value_from_3001()
            fresh_time = max(
                self._display_snapshot_time(0x03, block_start, "read-response"),
                self._display_snapshot_time(0x03, block_start, "word-frame"),
            )
            if fresh_time >= sequence_started:
                words = None
                for mode in ("read-response", "word-frame"):
                    candidate = self.display_hmi_block_snapshots.get((0x03, block_start, mode))
                    if candidate and self._display_snapshot_time(0x03, block_start, mode) >= sequence_started:
                        words = candidate
                        break
                read_value = None
                if words and 0 <= (target_reg - block_start) < len(words):
                    read_value = int(words[target_reg - block_start]) & 0xFFFF
                if read_value == target_value:
                    self._log(
                        f"DISPLAY Bedienwert fix4 PASSIV OK: Paket {block_start} frisch gesehen, "
                        f"{target_reg}=0x{read_value:04X}; 0BC3={('--' if flag is None else '0x%04X' % flag)}."
                    )
                else:
                    self._log(
                        f"DISPLAY Bedienwert fix4 PASSIV HINWEIS: Paket {block_start} frisch gesehen, "
                        f"{target_reg}={('--' if read_value is None else '0x%04X' % read_value)} statt 0x{target_value:04X}; "
                        f"0BC3={('--' if flag is None else '0x%04X' % flag)}."
                    )
                return
            if attempt < 3:
                QTimer.singleShot(3500, lambda st=dict(state_snapshot), a=attempt + 1: self._display_user_value_passive_check(st, a))
                return
            self._log(
                f"DISPLAY Bedienwert fix4 PASSIV: kein frischer Paketblock {block_start} gesehen; "
                f"0BC3={('--' if flag is None else '0x%04X' % flag)}, erwartet Maske 0x{mask:04X}."
            )
        except Exception as exc:
            self._log(f"DISPLAY Bedienwert fix4 PASSIV: Abschlusscheck uebersprungen: {exc}")

    def _display_user_value_check(self):
        state = self.display_user_value_state
        if not state.get("active"):
            return
        sequence_started = float(state.get("sequence_started", 0.0) or 0.0)
        wait_started = float(state.get("result_wait_started", sequence_started) or sequence_started)
        block_start = int(state.get("block_start", 0) or 0)
        target_reg = int(state.get("target_reg", 0) or 0)
        target_value = int(state.get("target_value", 0) or 0) & 0xFFFF
        mask = int(state.get("mask", 0) or 0) & 0xFFFF
        flag = self._display_0bc3_value_from_3001()
        fresh_time = max(
            self._display_snapshot_time(0x03, block_start, "read-response"),
            self._display_snapshot_time(0x03, block_start, "word-frame"),
        )
        if fresh_time >= sequence_started:
            words = None
            for mode in ("read-response", "word-frame"):
                candidate = self.display_hmi_block_snapshots.get((0x03, block_start, mode))
                if candidate and self._display_snapshot_time(0x03, block_start, mode) >= sequence_started:
                    words = candidate
                    break
            read_value = None
            if words and 0 <= (target_reg - block_start) < len(words):
                read_value = int(words[target_reg - block_start]) & 0xFFFF
            if read_value == target_value:
                self._log(
                    f"DISPLAY Bedienwert fix9 ERFOLG: Master/Bus hat Paket {block_start} frisch gesehen, "
                    f"{target_reg}=0x{read_value:04X}; 0BC3 aktuell {('--' if flag is None else '0x%04X' % flag)}."
                )
                self._display_user_value_complete_current(True)
                return
            self._log(
                f"DISPLAY Bedienwert fix9: Paket {block_start} wurde frisch gesehen, aber {target_reg}="
                f"{('--' if read_value is None else '0x%04X' % read_value)} statt 0x{target_value:04X}; "
                f"0BC3={('--' if flag is None else '0x%04X' % flag)}."
            )
            self._display_user_value_fail_or_fallback()
            return

        age = time.monotonic() - wait_started
        if flag == mask:
            if age < 15.0:
                self._log(
                    f"DISPLAY Bedienwert fix9: 0BC3=0x{flag:04X} sichtbar, warte auf Master-Read/Paket {block_start}."
                )
                QTimer.singleShot(1200, self._display_user_value_check)
                return
        else:
            # Wenn der naechste 3001-Poll weiterhin 0 zeigt, ist das Flag nicht angekommen.
            # Dann nicht 14s warten, sondern nur 0BC3 erneut setzen.
            # Variante A darf erst einmal abwarten: Das echte Display setzt 0BC3 oft erst
            # beim naechsten 3001-Zyklus selbst. Erst danach setzen wir das Flag als Fallback.
            resend_after = 5.5 if str(state.get("variant", "A")).upper() == "A" and int(state.get("flag_resends", 0) or 0) == 0 else 3.0
            if age >= resend_after and int(state.get("flag_resends", 0) or 0) < 4:
                state["flag_resends"] = int(state.get("flag_resends", 0) or 0) + 1
                state["phase"] = "write_steps"
                plan = [{
                    "addr": 0x0BC3,
                    "value": mask,
                    "delay": 0,
                    "label": f"fix9 Nachsetzen 0BC3=0x{mask:04X}",
                }]
                state["plan"] = plan
                state["step_index"] = 0
                state["step_retries"] = 0
                self._log(
                    f"DISPLAY Bedienwert fix9: 3001 zeigt 0BC3 nicht als 0x{mask:04X} "
                    f"({('--' if flag is None else '0x%04X' % flag)}), setze nur 0BC3 erneut."
                )
                self._display_user_value_send_current_step()
                return
            if age < 7.0:
                QTimer.singleShot(1000, self._display_user_value_check)
                return

        self._log(
            "DISPLAY Bedienwert fix9: kein frischer Paketblock gesehen. "
            f"0BC3={('--' if flag is None else '0x%04X' % flag)}."
        )
        self._display_user_value_fail_or_fallback()

    def _display_user_value_fail_or_fallback(self):
        state = self.display_user_value_state
        if not state.get("active"):
            return
        variant = str(state.get("variant", "A")).upper()
        fallbacks = list(state.get("fallback_variants") or [])
        if fallbacks:
            next_variant = str(fallbacks.pop(0)).upper()
            state["fallback_variants"] = fallbacks
            state["fallback_used"] = True
            self._log(
                f"DISPLAY Bedienwert fix9: Variante {variant} hat nicht sicher gegriffen, "
                f"starte automatisch Fallback Variante {next_variant}."
            )
            QTimer.singleShot(700, lambda v=next_variant: self._display_user_value_start_sequence(v))
            return
        self._log("DISPLAY Bedienwert fix9 FEHLGESCHLAGEN: kein sicherer Master-Read/keine Zielwert-Übernahme gesehen.")
        self._display_user_value_complete_current(False)

    def write_packed_register_field(self, addr, position, byte, slave_addr, report):
        info = self.regmap.get(addr)
        validate_byte_field(info, position, byte)
        context = self.control_context()
        if self._is_firmware_capture_mode():
            raise ValueError("Firmware-Capture aktiv. Schreiben ist gesperrt.")
        if context.transport not in (info.metadata or {}).get("write_backends", ()) or not context.local_worker:
            raise ValueError("Bytefeld nur über verbundenes Standard-Modbus schreibbar.")
        wire_slave = self._wire_slave_addr(slave_addr)
        if not 1 <= wire_slave <= 247:
            raise ValueError("Für Bytefelder muss ein einzelner Modbus-Teilnehmer ausgewählt sein.")
        if any(req["slave_addr"] == wire_slave and req["quantity"] == 1 for req in self.pending_read_requests):
            raise ValueError("Lesen für diesen Teilnehmer läuft bereits. Bitte erneut versuchen.")
        for req in list(self.pending_write_requests):
            if req.get("packed") and req["slave_addr"] == wire_slave and req["addr"] == addr:
                if time.time() - req["time"] < 15:
                    raise ValueError("Für dieses Register läuft bereits ein Schreibauftrag.")
                self.pending_write_requests.remove(req)
        request = self.send_read_request(addr, 1, slave_addr, label=f"Bytefeld Register {addr}")
        if request is None:
            raise ValueError("Aktueller Registerwert konnte nicht angefordert werden.")
        request["requested_slave_addr"] = slave_addr
        request["packed_write"] = position, byte, context, report
        report("Lese aktuelles Registerwort …")

    def send_register_write(self, addr: int, value: int, slave_addr: int = DEFAULT_BUS_ADDR, label: str = "", delay_ms: int = 0):
        if self.current_backend_key() == "display_modbus" and getattr(self, "display_fake_reboot_state", {}).get("active"):
            self._log("WRITE nicht gesendet: Display-Synchronisation läuft.")
            return False
        if is_virtual_register(addr):
            self._log("Virtuelle Unit-1-IDs dürfen nicht per Modbus beschrieben werden.")
            return
        # Zentrale letzte Sicherheitsgrenze fuer alle normalen Register-Writes.
        # Aufrufer wie Restore und das manuelle Popup liefern bewusst RAW-Werte
        # und umgehen deshalb teilweise parse_register_write_value().
        addr = int(addr)
        if USER_DIAG_START <= addr <= USER_DIAG_END and self.current_backend_key() != "display_modbus":
            raise ValueError("Diagnoseregister sind nur lesbar.")
        info = self.regmap.get(addr)
        backends = (info.metadata or {}).get("write_backends")
        if backends and self.current_backend_key() not in backends:
            raise ValueError(f"Register {addr} ist nur über Standard-Modbus schreibbar.")
        value = validate_register_write_value(int(value), info) & 0xFFFF
        return self._send_validated_register_write(addr, value, slave_addr, label, delay_ms)

    def _send_validated_register_write(self, addr, value, slave_addr, label, delay_ms, *, packed=False):
        # fix9: Im Display-Backend werden bekannte Parameterpaket-Nutzwerte wie echte
        # Display-Bedienung geschrieben: Reg 1012 -> 23F4, ACK-gesteuert, ohne Extra-Dialog.
        if self._queue_display_param_user_write_from_normal(addr, value, slave_addr, label=label, delay_ms=delay_ms):
            return
        frame, wire_addr, wire_slave, note, fc_text = self._build_write_frame_for_backend(addr, value, slave_addr)
        info = self.regmap.get(addr)
        known = f" | {info.name} [{info.dtype}]" if info and info.name else ""
        extra = f" ({label})" if label else ""
        note_text = f" | {note}" if note else ""
        self._log(
            f"WRITE wird GESENDET{extra} [{self.current_backend_label()} / {fc_text}]: bus=0x{wire_slave:02X}, "
            f"addr={addr}/0x{addr:04X} -> wire={wire_addr}/0x{wire_addr:04X}, "
            f"value={value}/0x{value:04X}, signed={s16(value)}, /10={s16(value)/10.0:.1f}, "
            f"TX={hexdump(frame, -1)}{known}{note_text}"
        )
        io_worker = self._active_io_worker()
        if io_worker is None:
            self._log("WRITE nicht gesendet: keine aktive Verbindung / kein aktiver Worker.")
            return
        request = None
        if label:
            request = {
                "slave_addr": int(wire_slave),
                "requested_slave_addr": int(slave_addr),
                "addr": int(addr),
                "wire_addr": int(wire_addr),
                "quantity": 1,
                "value": int(value) & 0xFFFF,
                "label": str(label),
                "time": time.time(),
                "packed": packed,
            }
            self.pending_write_requests.append(request)
            if len(self.pending_write_requests) > 100:
                del self.pending_write_requests[:len(self.pending_write_requests) - 100]
        io_worker.enqueue_write(wire_addr, value, slave_addr=wire_slave, post_delay_ms=delay_ms,
                                write_single=self._write_single_for_backend(),
                                **({"request_context": request} if getattr(io_worker, "transport", "") == MODBUS_TCP else {}))

    def show_write_frame(self):
        try:
            slave_addr = self._parse_int_text(self.write_bus_edit.text())
            addr = self._parse_int_text(self.write_addr_edit.text())
            value = self._parse_int_text(self.write_value_edit.text())
            frame, wire_addr, wire_slave, note, fc_text = self._build_write_frame_for_backend(addr, value, slave_addr)
            info = self.regmap.get(addr)
            known = f"\nRegister: {info.name} [{info.dtype}]" if info.name else ""
            note_text = f" | {note}" if note else ""
            self._log(
                f"WRITE Dry-Run [{self.current_backend_label()} / {fc_text}]: bus=0x{wire_slave:02X}, "
                f"addr={addr}/0x{addr:04X} -> wire={wire_addr}/0x{wire_addr:04X}, "
                f"value={value}/0x{value:04X}, signed={s16(value)}, /10={s16(value)/10.0:.1f}, "
                f"TX={hexdump(frame, -1)}{known}{note_text}"
            )
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Eingabe", str(exc))

    def send_write_frame(self):
        try:
            slave_addr = self._parse_int_text(self.write_bus_edit.text())
            addr = self._parse_int_text(self.write_addr_edit.text())
            value = self._parse_int_text(self.write_value_edit.text())
            frame, wire_addr, wire_slave, note, fc_text = self._build_write_frame_for_backend(addr, value, slave_addr)
            info = self.regmap.get(addr)
            known = f"\nRegister: {info.name} [{info.dtype}]" if info.name else ""
            note_text = f"\n{note}" if note else ""

            question = (
                f"Backend: {self.current_backend_label()} / {fc_text}\n"
                f"Bus 0x{wire_slave:02X}, Register {addr} / 0x{addr:04X} wirklich schreiben?\n"
                f"Wire-Adresse: {wire_addr} / 0x{wire_addr:04X}{note_text}\n\n"
                f"Wert: {value} / 0x{value:04X} / signed={s16(value)} / /10={s16(value)/10.0:.1f}\n"
                f"Frame: {hexdump(frame, -1)}"
                f"{known}"
            )

            if not ask_yes_no(self, "ECHTEN Write senden?", question, default_yes=False):
                self._log("WRITE abgebrochen: nicht gesendet.")
                return

            self.send_register_write(addr, value, slave_addr=slave_addr, label="Direktfeld")
        except Exception as exc:
            QMessageBox.warning(self, "Ungültige Eingabe", str(exc))

    def open_timer_editor(self):
        # V0.2.41 fix5: Timer-Popup am Displaybus erst öffnen, wenn 1271ff
        # wirklich geladen ist. Sonst waren die Felder beim Öffnen noch 0 bzw.
        # ältere Defaults und Mehrfachwrites konnten falsche Partnerwerte nutzen.
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("Timer 1-6", [1271], self.open_timer_editor):
            return
        if self.timer_dialog is None or not self.timer_dialog.isVisible():
            self.timer_dialog = TimerEditorDialog(self)
            self.timer_dialog.finished.connect(lambda _=None: setattr(self, "timer_dialog", None))
            self.timer_dialog.show()
        else:
            self.timer_dialog.load_from_live_values(preserve_edits=True)
            self.timer_dialog.raise_()
            self.timer_dialog.activateWindow()

    def open_onoff_timer_editor(self):
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("WP Ein/Aus Timer", [1181], self.open_onoff_timer_editor):
            return
        if self.onoff_timer_dialog is None or not self.onoff_timer_dialog.isVisible():
            self.onoff_timer_dialog = OnOffTimerEditorDialog(self)
            self.onoff_timer_dialog.finished.connect(lambda _=None: setattr(self, "onoff_timer_dialog", None))
            self.onoff_timer_dialog.show()
        else:
            self.onoff_timer_dialog.load_from_live_values(preserve_edits=True)
            self.onoff_timer_dialog.raise_()
            self.onoff_timer_dialog.activateWindow()

    def open_silent_timer_editor(self):
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("Silentmodus Timer", [1181], self.open_silent_timer_editor):
            return
        if self.silent_timer_dialog is None or not self.silent_timer_dialog.isVisible():
            self.silent_timer_dialog = SilentTimerDialog(self)
            self.silent_timer_dialog.finished.connect(lambda _=None: setattr(self, "silent_timer_dialog", None))
            self.silent_timer_dialog.show()
        else:
            self.silent_timer_dialog.load_from_live_values()
            self.silent_timer_dialog.raise_()
            self.silent_timer_dialog.activateWindow()

    def open_sg_editor(self):
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("SG Ready", [1271], self.open_sg_editor):
            return
        if self.sg_dialog is None or not self.sg_dialog.isVisible():
            self.sg_dialog = SGReadyEditorDialog(self)
            self.sg_dialog.finished.connect(lambda _=None: setattr(self, "sg_dialog", None))
            self.sg_dialog.show()
        else:
            self.sg_dialog.load_from_live_values()
            self.sg_dialog.raise_()
            self.sg_dialog.activateWindow()


    def open_wp_control(self):
        # WP-Steuerung nutzt im Display-Modus u.a. 1011/1012/1016 und 1157-1159.
        # Deshalb warten wir dort auf Paket 1001ff und 1091ff; andere Backends öffnen sofort.
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("WP-Steuerung", [1001, 1091], self.open_wp_control):
            return
        if self.wp_control_dialog is None or not self.wp_control_dialog.isVisible():
            self.wp_control_dialog = WPControlDialog(self)
            self.wp_control_dialog.finished.connect(lambda _=None: setattr(self, "wp_control_dialog", None))
            self.wp_control_dialog.show()
        else:
            self.wp_control_dialog.refresh_from_live()
            self.wp_control_dialog.raise_()
            self.wp_control_dialog.activateWindow()

    def open_at_compensation(self):
        # AT-Kompensation liegt im Paket 1181ff (1234-1236).
        if self.control_transport() in LOCAL_TRANSPORTS and not self._display_wait_for_param_blocks_before_popup("AT-Kompensation", [1181], self.open_at_compensation):
            return
        if self.at_comp_dialog is None or not self.at_comp_dialog.isVisible():
            self.at_comp_dialog = ATCompensationDialog(self)
            self.at_comp_dialog.finished.connect(lambda _=None: setattr(self, "at_comp_dialog", None))
            self.at_comp_dialog.show()
        else:
            self.at_comp_dialog.refresh_from_live()
            self.at_comp_dialog.raise_()
            self.at_comp_dialog.activateWindow()

    def open_parameter_settings(self):
        # Parameteransicht kann alle Paketbereiche betreffen.
        if self.connected and not self._display_wait_for_param_blocks_before_popup("Parameter Einstellungen", [1001, 1091, 1181, 1271, 1361, 1451, 1541], self.open_parameter_settings):
            return
        if self.parameter_dialog is None or not self.parameter_dialog.isVisible():
            self.parameter_dialog = ParameterSettingsDialog(self)
            self.parameter_dialog.finished.connect(lambda _=None: setattr(self, "parameter_dialog", None))
            self.parameter_dialog.show()
        else:
            self.parameter_dialog.refresh_table()
            self.parameter_dialog.raise_()
            self.parameter_dialog.activateWindow()

    def _display_timer_batch_plan(self, values: list[tuple[int, int, str]], slave_addr: int) -> Optional[list[dict[str, Any]]]:
        """V0.2.41 PRIVATE: Mehrfachwrites von Timer/SG/Popup-Pfaden im Displaybus planen.

        Der alte Pfad schrieb direkt 1281..1287/1323 per FC06/FC16 auf Unit 0x03.
        Am Displaybus muessen normale Parameter-/Bedienwerte jedoch als DWIN-
        Benutzervariable (Register + 0x2000) geschrieben werden. Anschliessend
        wird fuer den betroffenen 90er-Paketblock 0BC3 mit der passenden Maske
        gesetzt, damit der echte Master das Paket uebernimmt.
        """
        if self.current_backend_key() != "display_modbus":
            return None
        try:
            wire_slave = self._wire_slave_addr(slave_addr)
        except Exception:
            wire_slave = self.current_unit_id()
        if int(wire_slave) != 0x03:
            return None

        required_blocks: list[int] = []
        for addr, _value, _label in values:
            try:
                block_start = self._display_param_block_start_for_reg(int(addr))
            except Exception:
                return None
            if block_start not in required_blocks:
                required_blocks.append(block_start)
        # V0.2.41 fix5: Timer-/Popup-Schreiben nicht hart blockieren, wenn der
        # Paket-Cache noch fehlt. Die Werte kommen aus dem geöffneten Dialog. Wir
        # starten den Snapshot weiterhin als Hilfe, lassen den aktuellen Write aber
        # weiterlaufen. In V0.2.41 blieb der eigentliche Timer-Write sonst an der
        # vorgeschalteten 1271ff-Prüfung hängen.
        cache_missing = bool(self._display_missing_param_blocks(required_blocks))
        if cache_missing:
            self._log(
                "DISPLAY-INIT V0.2.41 fix5 (Timer/Popup schreiben): benötigte Parameterpakete "
                + ", ".join(f"{b}ff" for b in self._display_missing_param_blocks(required_blocks))
                + " fehlen noch. Ich starte den Snapshot einmal im Hintergrund, sende den aktuellen Dialog-Write aber trotzdem."
            )
            try:
                self.send_init_reads()
            except Exception as exc:
                self._log(f"DISPLAY-INIT V0.2.41 fix5 (Timer/Popup schreiben): automatischer Init-Start fehlgeschlagen: {exc}")

        plan: list[dict[str, Any]] = []
        skipped_unchanged_bitregs: list[str] = []
        skipped_unchanged_regs: list[str] = []
        for addr, value, label in values:
            try:
                addr_i = int(addr)
                value_i = int(value) & 0xFFFF
                user_addr, block_start, mask = self._display_user_variable_for_param_reg(addr_i)
            except Exception:
                return None

            # V0.2.41 fix5: nur noch wirklich geänderte Werte senden.
            # In V0.2.41 wurde bei Timer 1 der komplette Block 0x2501..0x2507
            # geschrieben; der Displaybus quittierte diesen Block gar nicht. Für
            # eine reine Leistungsänderung reicht z.B. 0x2507 als Einzelwert.
            cur = self._display_current_param_raw_value(addr_i)
            if cur is not None and int(cur) == value_i:
                if addr_i in (1268, 1269, 1270, 1323, 1324, 1325):
                    skipped_unchanged_bitregs.append(f"{addr_i}=0x{value_i:04X}")
                else:
                    skipped_unchanged_regs.append(f"{addr_i}=0x{value_i:04X}")
                continue

            plan.append({
                "addr": addr_i,
                "value": value_i,
                "label": str(label or f"Reg {addr}"),
                "user_addr": int(user_addr),
                "block_start": int(block_start),
                "mask": int(mask) & 0xFFFF,
                # Display-ACKs kommen auf diesem Bus nicht zuverlässig. Deshalb
                # nach Retries weiter zum 0BC3-Trigger statt hart abbrechen.
                "optional_ack": True,
            })
        if skipped_unchanged_regs:
            self._log(
                "DISPLAY Timer V0.2.41 fix5: unveränderte Timer-/Popupwerte nicht gesendet: "
                + ", ".join(skipped_unchanged_regs)
            )
        if skipped_unchanged_bitregs:
            self._log(
                "DISPLAY Timer V0.2.41 fix5: unveränderte Aktiv/Tage-Paarregister nicht gesendet: "
                + ", ".join(skipped_unchanged_bitregs)
            )
        return plan

    def _timer_write_preview_lines(self, values: list[tuple[int, int, str]], slave_addr: int) -> list[str]:
        plan = self._display_timer_batch_plan(values, slave_addr)
        if plan is not None:
            if not plan:
                return ["Display-Modbus: kein Direktwrite geplant (fehlende Paketdaten/Init läuft oder keine geänderten Werte übrig)."]
            lines = []
            seen_blocks: list[tuple[int, int]] = []
            for step in plan:
                lines.append(
                    f"{step['label']}: Reg {step['addr']}/0x{step['addr']:04X} "
                    f"-> User {step['user_addr']}/0x{step['user_addr']:04X} "
                    f"= {step['value']}/0x{step['value']:04X} FC16 "
                    f"(Display-Bedienwertpfad, Paket {step['block_start']}, 0BC3=0x{step['mask']:04X})"
                )
                bm = (int(step['block_start']), int(step['mask']))
                if bm not in seen_blocks:
                    seen_blocks.append(bm)
            for block_start, mask in seen_blocks:
                lines.append(f"Display-Flag: 0BC3/0x0BC3 = 0x{mask:04X} fuer Paket {block_start} FC16")
            return lines

        lines = []
        for addr, value, label in values:
            frame, wire_addr, wire_slave, note, fc_text = self._build_write_frame_for_backend(addr, value, slave_addr)
            note_text = f" ({note})" if note else ""
            lines.append(f"{label}: Reg {addr}/0x{addr:04X} -> wire {wire_addr}/0x{wire_addr:04X} = {value}/0x{value:04X} {fc_text} TX={hexdump(frame, -1)}{note_text}")
        return lines

    def _display_timer_compact_steps(self, plan: list[dict[str, Any]], title: str) -> list[dict[str, Any]]:
        """V0.2.41 fix5: mehrere Display-Timerwerte einzeln committen.

        fix1 schrieb zwar nur geänderte User-Adressen, setzte 0BC3 aber erst
        nach allen Werten. Im Log wurden bei Mehrfachänderung dadurch nicht alle
        Werte übernommen (z.B. 1283 und 1287 ja, 1284 nein). Deshalb wird jetzt
        jeder Wert als eigener Mini-Zyklus behandelt:

            Userwert schreiben -> 0BC3 fuer Paket setzen -> kurze Commit-Pause

        So bekommt der echte Display-Master jeden geänderten Wert einzeln zu
        sehen, bevor der nächste Userwert geschrieben wird.
        """
        by_block: dict[int, list[dict[str, Any]]] = {}
        block_order: list[int] = []
        for step in plan:
            block = int(step["block_start"])
            if block not in by_block:
                by_block[block] = []
                block_order.append(block)
            by_block[block].append(step)

        out: list[dict[str, Any]] = []
        for block in block_order:
            steps = sorted(by_block[block], key=lambda item: int(item["user_addr"]))
            if not steps:
                continue
            mask = int(steps[0]["mask"]) & 0xFFFF
            for item in steps:
                is_1181_block = int(block) == 1181
                out.append({
                    "kind": "single",
                    "addr": int(item["user_addr"]),
                    "qty": 1,
                    "value": int(item["value"]) & 0xFFFF,
                    "label": f"{title}: {item.get('label') or 'Timerwert'} Reg {int(item['addr'])} -> User 0x{int(item['user_addr']):04X}",
                    "block_start": int(block),
                    "mask": int(mask),
                    # PRIVATE fix5: 1181ff/KG-/WP-Ein-Aus-Timer bestaetigt
                    # 24E8..24F6 im Log nicht per ACK, obwohl die Adresse laut ASM
                    # korrekt ist. Deshalb ist der Userwert bei diesem Block weich:
                    # nach Retries folgt ein 04E8..04F6-Kommunikationswert-Fallback
                    # und erst danach 0BC3=0x0008. Fuer 1271ff bleibt der
                    # erfolgreiche striktere Userwertpfad unveraendert.
                    "optional_ack": bool(is_1181_block),
                    "post_pause_ms": 420 if is_1181_block else 260,
                    "note_no_ack": "1181ff-Useradresse ohne ACK; weiter mit Kommunikationswert-Fallback",
                })
                if is_1181_block:
                    out.append({
                        "kind": "single",
                        "addr": int(item["addr"]),
                        "qty": 1,
                        "value": int(item["value"]) & 0xFFFF,
                        "label": f"{title}: 1181ff-Fallback Kommunikationswert Reg {int(item['addr'])}=0x{int(item['value']) & 0xFFFF:04X}",
                        "block_start": int(block),
                        "mask": int(mask),
                        "optional_ack": True,
                        "is_comm_fallback": True,
                        # Ohne 0BC3 kann Four_Variable_Communication den neuen
                        # Kommunikationswert erst in den User-/Cachewert spiegeln.
                        # Danach wird 0BC3=0x0008 gesetzt, damit der Master 1181ff liest.
                        "post_pause_ms": 1700,
                        "note_no_ack": "1181ff-Kommunikationswert ohne ACK; setze trotzdem 0BC3 als weichen Trigger",
                    })
                out.append({
                    "kind": "single",
                    "addr": 0x0BC3,
                    "qty": 1,
                    "value": mask,
                    "label": f"{title}: Commit fuer {item.get('label') or 'Timerwert'} via 0BC3 Paket {block} = 0x{mask:04X}",
                    "block_start": int(block),
                    "mask": int(mask),
                    "optional_ack": True,
                    "is_trigger": True,
                    # Der Master braucht sichtbar Zeit, bis das passende Paket
                    # nach 0BC3 neu gelesen ist. 1181ff ist im Log besonders traege.
                    "post_pause_ms": 5200 if is_1181_block else 3200,
                })
        return out

    def _send_display_timer_batch(self, plan: list[dict[str, Any]], delay_ms: int, title: str) -> bool:
        if not plan:
            return False
        if self.display_timer_batch_state.get("active"):
            self._log(f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): es läuft bereits ein Display-Timer-Write; neuer Auftrag ignoriert.")
            return True
        steps = self._display_timer_compact_steps(plan, title)
        if not steps:
            self._log(f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): keine geänderten Display-Werte zum Schreiben übrig.")
            return True
        timeout_ms = max(900, min(3500, int(delay_ms or 1200) + 500))
        # PRIVATE fix5: 1181ff / WP-Ein-Aus-/Silent-Timer reagiert traeger als
        # der Betriebsart-Timer 1271ff. Etwas mehr ACK-Zeit verhindert unnoetige
        # Fehlversuche auf 0x24E8/0x24E9/...
        if any(int(item.get("block_start", 0) or 0) == 1181 for item in plan):
            timeout_ms = max(timeout_ms, 2600)
        pause_ms = 220
        self.display_timer_batch_state = {
            "active": True,
            "title": str(title),
            "steps": steps,
            "step_index": 0,
            "step_retries": 0,
            "timeout_ms": timeout_ms,
            "pause_ms": pause_ms,
            "started": time.monotonic(),
        }
        self._log(
            f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): schreibe {len(plan)} Werte ACK-gesteuert "
            f"als {len(steps)} einzelne FC16-Schritte (Timeout {timeout_ms} ms, Retry max. 3). "
            "Direkte 12xx/13xx-Fallback-Writes werden nur fuer 1181ff genutzt, wenn 24E8..24F6 kein ACK liefern. "
            "Es werden nur geänderte Userwerte plus weicher 0BC3-Trigger gesendet."
        )
        self._display_timer_batch_send_current_step()
        return True

    def _notify_dialog_status(self, dialogs, text: str) -> None:
        seen: set[int] = set()
        for dialog in dialogs:
            if dialog is None or id(dialog) in seen:
                continue
            seen.add(id(dialog))
            try:
                if not dialog.isVisible():
                    continue
            except Exception:
                continue
            try:
                if hasattr(dialog, "set_write_status"):
                    dialog.set_write_status(str(text))
                    continue
                label = getattr(dialog, "status_label", None)
                if label is not None:
                    label.setText(str(text))
            except Exception:
                pass

    def _notify_timer_sg_write_status(self, title: str, text: str) -> None:
        title_text = str(title or "")
        targets = []
        if "SG Ready" in title_text:
            targets.append(getattr(self, "sg_dialog", None))
        elif "Silentmodus" in title_text:
            targets.extend([getattr(self, "silent_timer_dialog", None), getattr(self, "onoff_timer_dialog", None)])
        elif "WP Ein/Aus" in title_text or "Ein/Aus" in title_text:
            targets.append(getattr(self, "onoff_timer_dialog", None))
        elif "Betriebsart" in title_text or "Timer" in title_text:
            targets.append(getattr(self, "timer_dialog", None))
        else:
            targets.extend([
                getattr(self, "timer_dialog", None),
                getattr(self, "onoff_timer_dialog", None),
                getattr(self, "silent_timer_dialog", None),
                getattr(self, "sg_dialog", None),
            ])
        self._notify_dialog_status(targets, text)

    def _display_timer_batch_send_current_step(self) -> None:
        state = self.display_timer_batch_state
        if not state.get("active"):
            return
        steps = list(state.get("steps") or [])
        idx = int(state.get("step_index", 0) or 0)
        if idx >= len(steps):
            title = str(state.get("title") or "Timer")
            self._log(
                f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): alle FC16-Schritte quittiert/abgesetzt. "
                "0BC3-Trigger wurde weich abgesetzt. Bitte frisches passendes Parameterpaket zur Bestätigung prüfen."
            )
            self._notify_timer_sg_write_status(title, f"{title} erfolgreich geschrieben / Trigger gesendet. Frisches Paket zur Bestätigung prüfen.")
            self.display_timer_batch_state = {}
            return
        step = dict(steps[idx])
        retry = int(state.get("step_retries", 0) or 0) + 1
        state["step_retries"] = retry
        state["current_step"] = step
        state["current_sent_at"] = time.monotonic()
        kind = str(step.get("kind") or "single")
        label = f"V0.2.41 fix5 ACK Schritt {idx + 1}/{len(steps)} Versuch {retry}: {step.get('label') or ''}"
        self._notify_timer_sg_write_status(title, f"{title}: schreibe Schritt {idx + 1}/{len(steps)} ...")
        if kind == "block":
            self._enqueue_display_write_block(int(step["addr"]), list(step.get("values") or []), label=label, post_delay_ms=0)
        else:
            self._enqueue_display_fc16_single(int(step["addr"]), int(step.get("value", 0)) & 0xFFFF, label=label, post_delay_ms=0)
        QTimer.singleShot(int(state.get("timeout_ms", 1700) or 1700), self._display_timer_batch_check_step_ack)

    def _display_timer_batch_check_step_ack(self) -> None:
        state = self.display_timer_batch_state
        if not state.get("active"):
            return
        step = dict(state.get("current_step") or {})
        addr = int(step.get("addr", 0) or 0)
        qty = int(step.get("qty", 1) or 1)
        sent_at = float(state.get("current_sent_at", 0.0) or 0.0)
        idx = int(state.get("step_index", 0) or 0)
        steps = list(state.get("steps") or [])
        title = str(state.get("title") or "Timer")
        if self._display_write_ack_seen_since(addr, sent_at, qty=qty, slave=0x03):
            self._log(
                f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): ACK für Schritt {idx + 1}/{len(steps)} "
                f"Addr 0x{addr:04X} qty={qty} gesehen."
            )
            self._notify_timer_sg_write_status(title, f"{title}: Schritt {idx + 1}/{len(steps)} bestätigt.")
            state["step_index"] = idx + 1
            state["step_retries"] = 0
            next_pause = int(step.get("post_pause_ms", state.get("pause_ms", 220)) or state.get("pause_ms", 220) or 220)
            QTimer.singleShot(next_pause, self._display_timer_batch_send_current_step)
            return
        # 0BC3 kann manchmal im 3001-Poll sichtbar sein, bevor/ohne dass der ACK sauber geloggt wurde.
        if addr == 0x0BC3:
            mask = int(step.get("mask", 0) or 0) & 0xFFFF
            flag = self._display_0bc3_value_from_3001()
            if flag == mask:
                self._log(
                    f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): kein ACK für 0BC3, aber 3001 zeigt Flag 0x{mask:04X}; weiter."
                )
                self._notify_timer_sg_write_status(title, f"{title}: 0BC3-Trigger über 3001 bestätigt.")
                state["step_index"] = idx + 1
                state["step_retries"] = 0
                next_pause = int(step.get("post_pause_ms", state.get("pause_ms", 220)) or state.get("pause_ms", 220) or 220)
                QTimer.singleShot(next_pause, self._display_timer_batch_send_current_step)
                return
        retry = int(state.get("step_retries", 0) or 0)
        max_retry = 4 if addr == 0x0BC3 else 3
        if retry < max_retry:
            self._log(
                f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): kein ACK für Schritt {idx + 1}/{len(steps)} "
                f"Addr 0x{addr:04X} qty={qty}, wiederhole."
            )
            self._display_timer_batch_send_current_step()
            return
        if bool(step.get("optional_ack")):
            extra_note = str(step.get("note_no_ack") or "Ich setze trotzdem mit 0BC3/den Folgeschritten fort")
            self._log(
                f"DISPLAY Timer/Popup V0.2.41 fix5 WARNUNG ({title}): optionaler Schritt {idx + 1}/{len(steps)} "
                f"Addr 0x{addr:04X} qty={qty} ohne ACK nach {max_retry} Versuchen. "
                f"{extra_note}; Übernahme bitte im frischen Paket prüfen."
            )
            self._notify_timer_sg_write_status(title, f"{title}: optionaler Schritt {idx + 1}/{len(steps)} ohne ACK, fahre fort.")
            state["step_index"] = idx + 1
            state["step_retries"] = 0
            next_pause = int(step.get("post_pause_ms", state.get("pause_ms", 220)) or state.get("pause_ms", 220) or 220)
            QTimer.singleShot(next_pause, self._display_timer_batch_send_current_step)
            return
        self._log(
            f"DISPLAY Timer/Popup V0.2.41 fix5 FEHLER ({title}): Schritt {idx + 1}/{len(steps)} "
            f"Addr 0x{addr:04X} qty={qty} ohne ACK nach {max_retry} Versuchen. Abbruch."
        )
        self._notify_timer_sg_write_status(title, f"{title}: Schreiben fehlgeschlagen, Schritt {idx + 1}/{len(steps)} ohne ACK.")
        self.display_timer_batch_state = {}

    def send_timer_values(self, slave_addr: int, values: list[tuple[int, int, str]], delay_ms: int = 1200, title: str = "Timer"):
        """Keep local I/O sequences; report whether the operator accepted writes."""
        if not self.connected or self._active_io_worker() is None:
            self._log("TIMER nicht gesendet: keine aktive Verbindung / kein aktiver Worker.")
            return False

        values = [
            (int(addr), validate_register_write_value(int(value), self.regmap.get(int(addr))) & 0xFFFF, label)
            for addr, value, label in values
        ]
        display_plan = self._display_timer_batch_plan(values, slave_addr)
        if display_plan is not None and not display_plan:
            self._log(f"DISPLAY Timer/Popup V0.2.41 fix5 ({title}): Write nicht gesendet (Init/Snapshot gestartet oder keine geänderten Werte übrig).")
            return False

        lines = self._timer_write_preview_lines(values, slave_addr)

        if not ask_yes_no(self, f"{title} schreiben?", f"Diese {title}-Register schreiben?\n\n" + "\n".join(lines), default_yes=False):
            self._log("TIMER Write abgebrochen: nicht gesendet.")
            return False

        self._log(f"TIMER wird GESENDET ({title}):\n" + "\n".join(lines))
        self._notify_timer_sg_write_status(title, f"{title}: Schreibe ...")
        if display_plan is not None:
            self._send_display_timer_batch(display_plan, delay_ms, title)
            return True

        for addr, value, label in values:
            self.send_register_write(addr, value, slave_addr=slave_addr, label=label, delay_ms=delay_ms)
        self._notify_timer_sg_write_status(title, f"{title}: Schreiben gesendet.")
        QTimer.singleShot(6500, lambda t=title: self._notify_timer_sg_write_status(t, "Bereit."))
        return True

    def rebuild_table_filter(self):
        self.table_rows = {}
        self.register_table.setRowCount(0)
        for reg_no in sorted(self.latest_regs):
            reg = self.latest_regs[reg_no]
            if self.known_only_cb.isChecked() and not reg.name:
                continue
            self._upsert_register_row(reg, changed=False)
        self._log("Tabellenfilter geändert. Tabelle aus gespeicherten Live-Werten neu aufgebaut.")

    def closeEvent(self, event):
        from dialogs.device_identity_dialog import DeviceIdentityDialog
        for dialog in self.findChildren(DeviceIdentityDialog):
            if dialog.service.busy or dialog.service.wait_seconds:
                dialog.show()
                dialog.raise_()
                dialog._can_close()
                event.ignore()
                return
        self._warmlink_closing = True
        if self._warmlink_recovery is not None:
            self.disconnect_from_device()
        self.csv_logger_controller.stop()
        if self.cloud_write_thread is not None:
            self._close_after_cloud_write = True
            cancelled = getattr(self, "_control_cloud_write_cancelled", None)
            if cancelled is not None:
                cancelled.set()
            event.ignore()
            return
        # SIM jobs share the single-read slot and its cleanup callback. Let
        # that owner resume closing, rather than connecting the same job twice.
        if self.cloud_read_thread is not None:
            self._close_after_cloud_read = True
            event.ignore()
            return
        # Closed Cloud dialogs remain QObject children until their workers finish.
        # Wait for debug/SIM jobs too, including dialogs no longer in the active slot.
        for dialog in self.findChildren(QDialog):
            for name in ("debug_thread", "sim_thread"):
                job = getattr(dialog, name, None)
                if job is not None and job.isRunning():
                    if not job.property("_close_main_when_finished"):
                        job.setProperty("_close_main_when_finished", True)
                        job.finished.connect(self.close)
                    event.ignore()
                    return
        cloud_dialog = self.warmlink_cloud_dialog
        if cloud_dialog is not None and cloud_dialog.cloud_thread is not None:
            self._close_after_cloud_poll = True
            cloud_dialog.stop_worker()
            event.ignore()
            return
        self._update_main_window_settings()
        self.main_table_columns.stop_pending_save()
        self._save_settings()
        self.cloud_quick_btn.setPollingActive(False)
        if self.warmlink_cloud_dialog is not None:
            try:
                setattr(self.warmlink_cloud_dialog, "_force_close", True)
                self.warmlink_cloud_dialog.stop_worker()
            except Exception:
                pass
        if hasattr(self, "live_poll_timer"):
            self.live_poll_timer.stop()
        self.disconnect_from_device()
        self._stop_warmlink_capture("App wird beendet")
        if self.thread is not None:
            self._close_after_reader = True
            event.ignore()
            return
        event.accept()


def main():
    set_windows_app_id()
    app = QApplication(sys.argv)
    apply_app_theme(app, "system")
    icon = app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    holder: dict[str, Any] = {}
    splash = StartupSplash()

    def show_main_window():
        if holder.get("shown"):
            return
        holder["shown"] = True
        if splash.isVisible():
            splash.close()
        window = MainWindow()
        holder["window"] = window
        window.show()

    splash.clicked.connect(show_main_window)
    splash.show()
    QTimer.singleShot(8000, show_main_window)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
