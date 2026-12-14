import sys
import json
import os
import random
import struct
import runpy
import shutil
import string
import subprocess
import time
from pathlib import Path

from PyQt5.QtCore import QProcess, QProcessEnvironment, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget,
)
import qrcode


def find_adb_service(service_type, timeout, instance_contains=None, required_host=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["adb", "mdns", "services"], capture_output=True, text=True, timeout=8,
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            if detail:
                raise RuntimeError(f"ADB ne peut pas rechercher les téléphones sur le réseau : {detail}")
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) < 3 or service_type not in fields[1]:
                continue
            instance, address = fields[0], fields[-1]
            if instance_contains and instance_contains not in instance:
                continue
            if ":" not in address:
                continue
            host, port = address.rsplit(":", 1)
            if required_host and host != required_host:
                continue
            if port.isdigit():
                return {"host": host, "port": int(port)}
        time.sleep(1)
    return None


class QRPairWorker(QThread):
    paired = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, service_name, password):
        super().__init__()
        self.service_name = service_name
        self.password = password

    def run(self):
        try:
            pairing = find_adb_service(
                "_adb-tls-pairing._tcp",
                120,
                instance_contains=self.service_name,
            )
            if not pairing:
                raise RuntimeError(
                    "Aucun téléphone détecté après le scan. Vérifie que le Wi-Fi est activé sur les deux appareils, "
                    "qu'ils sont sur le même réseau et que le routeur ne bloque pas la découverte locale (mDNS). "
                    "Rescane ensuite le QR."
                )
            paired = subprocess.run(
                ["adb", "pair", f"{pairing['host']}:{pairing['port']}", self.password],
                capture_output=True, text=True, timeout=30,
            )
            response = (paired.stdout + paired.stderr).strip()
            if paired.returncode != 0 or "success" not in response.lower():
                raise RuntimeError(response or "ADB n'a pas confirmé l'association.")
            connected = find_adb_service(
                "_adb-tls-connect._tcp",
                30,
                required_host=pairing["host"],
            )
            if not connected:
                raise RuntimeError("Téléphone associé, mais port de connexion introuvable via mDNS.")
            address = f"{connected['host']}:{connected['port']}"
            result = subprocess.run(
                ["adb", "connect", address], capture_output=True, text=True, timeout=20,
            )
            response = (result.stdout + result.stderr).strip()
            if result.returncode != 0 or "connected" not in response.lower():
                raise RuntimeError(response or "Connexion ADB impossible.")
            self.paired.emit(address)
        except Exception as error:
            self.failed.emit(str(error))


class AfreeSmartWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Afree Smart")
        self.resize(900, 850)
        self.process = None
        self.processes = []

        heading = QLabel("Afree Smart")
        heading.setObjectName("heading")
        subtitle = QLabel("Choisissez l'action à lancer sur votre appareil Android.")
        self.ip_field = QLineEdit()
        self.ip_field.setPlaceholderText("Exemple : 192.168.1.25 (laisser vide pour USB/déjà connecté)")
        self.pair_port_field = QLineEdit()
        self.pair_port_field.setPlaceholderText("Port affiché dans ‘Associer avec un code’")
        self.code_field = QLineEdit()
        self.code_field.setPlaceholderText("Code affiché sur le téléphone")
        self.code_field.setEchoMode(QLineEdit.Password)
        self.connect_port_field = QLineEdit()
        self.connect_port_field.setPlaceholderText("Port principal affiché dans Débogage sans fil")
        self.device_controls_layout = QVBoxLayout()
        self.device_controls_layout.addWidget(QLabel("Arrêt par téléphone :"))
        self.device_stop_buttons = {}
        self.device_control_rows = {}
        wireless_form = QFormLayout()
        wireless_form.addRow("IP du téléphone", self.ip_field)
        wireless_form.addRow("Port d'association", self.pair_port_field)
        wireless_form.addRow("Code de confirmation", self.code_field)
        wireless_form.addRow("Port de connexion", self.connect_port_field)
        self.device_combo = QComboBox()
        self.refresh_devices()
        wireless_form.addRow("Téléphone connecté", self.device_combo)
        self.qr_button = QPushButton("Associer un téléphone avec un QR code")
        self.qr_button.clicked.connect(self.start_qr_pairing)
        self.selected_device = None
        self.short_button = QPushButton("Option 1 — Shorts")
        self.short_button.clicked.connect(self.choose_short_action)
        self.video_button = QPushButton("Option 2 — Vidéos")
        self.video_button.clicked.connect(lambda: self.start_script("2"))
        self.follow_button = QPushButton("Option 3 — J’aime et suivre")
        self.follow_button.setToolTip(
            "Si le Short est déjà aimé, ouvrir le profil du créateur et le suivre. Sinon, mettre J’aime au Short."
        )
        self.follow_button.clicked.connect(lambda: self.start_script("3"))
        self.stop_button = QPushButton("Arrêter toutes les tâches")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_script)
        self.status_label = QLabel("Prêt — connectez votre appareil Android.")
        self.likes_label = QLabel()
        self.refresh_likes_count()
        self.speed_label = QLabel("Vitesse par téléphone : en attente")
        self.speed_label.setWordWrap(True)
        self.preview_button = QPushButton("Voir l’écran")
        self.preview_button.clicked.connect(self.toggle_screen_preview)
        self.preview_process = None
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Les messages du script apparaîtront ici.")

        choices = QHBoxLayout()
        choices.addWidget(self.short_button)
        choices.addWidget(self.video_button)
        choices.addWidget(self.follow_button)
        layout = QVBoxLayout()
        layout.addWidget(heading)
        layout.addWidget(subtitle)
        layout.addLayout(wireless_form)
        layout.addWidget(self.qr_button)
        layout.addLayout(choices)
        layout.addLayout(self.device_controls_layout)
        layout.addWidget(self.likes_label)
        layout.addWidget(self.speed_label)
        layout.addWidget(self.preview_button)
        layout.addWidget(self.stop_button)
        layout.addWidget(self.status_label)
        layout.addWidget(self.log_view, 1)
        container = QWidget()
        container.setLayout(layout)
        self.setCentralWidget(container)
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #f5f7fb; color: #172033; }
            QLabel#heading { font-size: 24px; font-weight: 700; }
            QPushButton { background: #f36f21; color: white; border: 0;
                border-radius: 8px; padding: 12px 18px; font-weight: 600; }
            QPushButton:disabled { background: #c8cbd2; color: #626978; }
            QPlainTextEdit { background: white; border: 1px solid #dce1e9;
                border-radius: 8px; padding: 8px; font-family: monospace; }
        """)
        self.stop_timer = QTimer(self)
        self.stop_timer.setSingleShot(True)
        self.stop_timer.timeout.connect(self.kill_script)
        self.device_monitor_timer = QTimer(self)
        self.device_monitor_timer.timeout.connect(self.monitor_devices)
        self.device_monitor_timer.start(3000)
        self.missing_device_polls = {}
        self.last_task = None
        self.processed_shorts_by_device = {}
        self.device_speed_started_at = {}
        self.speed_timer = QTimer(self)
        self.speed_timer.timeout.connect(self.update_speed_label)
        self.speed_timer.start(1000)
        self.known_devices = {
            self.device_combo.itemData(index)
            for index in range(1, self.device_combo.count())
        }
        self.update_device_stop_buttons(self.known_devices)

    def choose_short_action(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Option 1 — Choisir une section")
        dialog.setModal(True)
        layout = QVBoxLayout(dialog)
        title = QLabel("Choisis l’action à lancer sur les Shorts :")
        title.setWordWrap(True)
        section_one = QPushButton("Section 1 — J’aime et vérification du profil")
        section_one.setToolTip(
            "Si le Short n’est pas aimé, mettre J’aime. S’il est déjà aimé, vérifier le profil et suivre le créateur "
            "seulement s’il a plus de 8 Shorts et si tu ne le suis pas déjà."
        )
        section_two = QPushButton("Section 2 — J’aime seulement")
        section_two.setToolTip(
            "Mode rapide : réutiliser la position du bouton, détecter l’état sur les captures d’écran et relire l’interface complète seulement si l’état est incertain."
        )
        details_one = QLabel(section_one.toolTip())
        details_one.setWordWrap(True)
        details_two = QLabel(section_two.toolTip())
        details_two.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(section_one)
        layout.addWidget(details_one)
        layout.addWidget(section_two)
        layout.addWidget(details_two)

        def select_section(action):
            dialog.accept()
            self.start_script("1", shorts_action=action)

        section_one.clicked.connect(lambda: select_section("profile"))
        section_two.clicked.connect(lambda: select_section("like"))
        dialog.exec_()

    def start_script(self, mode, shorts_action=None, devices_override=None):
        script = Path(__file__).with_name("afree_smart.py")
        if not script.is_file():
            self.append_log(f"Erreur : script introuvable — {script}")
            return
        if not self.processes:
            self.log_view.clear()
            self.processed_shorts_by_device.clear()
            self.device_speed_started_at.clear()
            self.update_speed_label()
        self.status_label.setText("Démarrage de l'option " + mode + "...")
        self.stop_button.setEnabled(True)
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONUNBUFFERED", "1")
        wireless_values = [
            self.ip_field.text().strip(), self.pair_port_field.text().strip(),
            self.code_field.text().strip(), self.connect_port_field.text().strip(),
        ]
        if any(wireless_values) and not all(wireless_values):
            self.append_log("Pour le Wi-Fi, remplissez l'IP, les deux ports et le code d'association.", True)
            if not self.processes:
                self.set_idle()
            else:
                self.stop_button.setEnabled(True)
            return
        self.last_task = (mode, shorts_action)
        device_args = ["--wireless", *wireless_values] if all(wireless_values) else []
        selected_device = self.device_combo.currentData()
        action_args = ["--short-action", shorts_action] if shorts_action else []
        devices = list(devices_override) if devices_override is not None else (
            [selected_device] if selected_device and not device_args else []
        )
        if devices_override is None and not device_args and not selected_device:
            try:
                result = subprocess.run(
                    ["adb", "devices"], capture_output=True, text=True, timeout=8,
                )
                devices = [
                    fields[0] for line in result.stdout.splitlines()[1:]
                    if len(fields := line.split()) >= 2 and fields[1] == "device"
                ]
            except (FileNotFoundError, subprocess.TimeoutExpired):
                devices = []
        if not devices:
            devices = [None]

        active_devices = {getattr(proc, "device_serial", None) for proc in self.processes}
        started_count = 0
        for device in devices:
            if device in active_devices:
                self.append_log(f"Une tâche tourne déjà sur {device or 'l’appareil automatique'} ; elle continue.")
                continue
            per_device_args = (
                ["--device", device] if device and devices_override is not None
                else device_args or (["--device", device] if device else [])
            )
            if device:
                self.append_log(f"Démarrage sur {device}...")
            process = QProcess(self)
            process.setProcessEnvironment(environment)
            process.setWorkingDirectory(str(script.parent))
            process.readyReadStandardOutput.connect(
                lambda proc=process, serial=device: self.read_process_stdout(proc, serial)
            )
            process.readyReadStandardError.connect(
                lambda proc=process, serial=device: self.read_process_stderr(proc, serial)
            )
            process.finished.connect(
                lambda code, status, proc=process, serial=device: self.process_finished_for_device(
                    proc, serial, code, status
                )
            )
            process.errorOccurred.connect(
                lambda error, proc=process, serial=device: self.process_error_for_device(
                    proc, serial, error
                )
            )
            self.processes.append(process)
            process.device_serial = device
            active_devices.add(device)
            started_count += 1
            if self.process is None:
                self.process = process
            if getattr(sys, "frozen", False):
                args = ["--worker", *per_device_args, *action_args, mode]
            else:
                args = ["-u", str(script), *per_device_args, *action_args, mode]
            process.start(sys.executable, args)
        if started_count:
            self.status_label.setText(
                f"{started_count} nouvelle(s) tâche(s) démarrée(s); "
                f"{len(self.processes)} téléphone(s) actif(s)."
            )
        elif not self.processes:
            self.set_idle()
        else:
            self.status_label.setText(f"Les {len(self.processes)} tâche(s) déjà lancée(s) continuent.")
        self.update_device_stop_buttons(self.known_devices)

    def start_qr_pairing(self):
        self.short_button.setEnabled(False)
        self.video_button.setEnabled(False)
        self.follow_button.setEnabled(False)
        self.qr_button.setEnabled(False)
        self.ip_field.clear()
        self.pair_port_field.clear()
        self.code_field.clear()
        self.connect_port_field.clear()
        service_name = "studio-" + "".join(random.choices(string.ascii_letters + string.digits, k=10))
        password = "".join(random.choices(string.ascii_letters + string.digits, k=10))
        payload = f"WIFI:T:ADB;S:{service_name};P:{password};;"
        qr_image = qrcode.make(payload)
        buffer = __import__("io").BytesIO()
        qr_image.save(buffer, format="PNG")

        dialog = QDialog(self)
        dialog.setWindowTitle("Associer Android par QR")
        dialog.setModal(True)
        contents = QVBoxLayout(dialog)
        instructions = QLabel("Sur le téléphone, ouvre Débogage sans fil > Associer avec un code QR, puis scanne ce code.")
        instructions.setWordWrap(True)
        qr_label = QLabel()
        from PyQt5.QtGui import QPixmap
        pixmap = QPixmap()
        pixmap.loadFromData(buffer.getvalue())
        qr_label.setPixmap(pixmap.scaled(320, 320))
        status = QLabel("En attente du téléphone sur le réseau Wi-Fi…")
        contents.addWidget(instructions)
        contents.addWidget(qr_label)
        contents.addWidget(status)
        self.qr_dialog = dialog
        self.qr_worker = QRPairWorker(service_name, password)
        self.qr_worker.paired.connect(self.qr_pairing_succeeded)
        self.qr_worker.failed.connect(self.qr_pairing_failed)
        self.qr_worker.start()
        dialog.show()

    def qr_pairing_succeeded(self, address):
        self.selected_device = address
        self.refresh_devices(preferred=address)
        self.qr_dialog.accept()
        self.status_label.setText(f"Téléphone associé : {address}. Choisis Shorts ou Vidéos.")
        self.short_button.setEnabled(True)
        self.video_button.setEnabled(True)
        self.follow_button.setEnabled(True)
        self.qr_button.setEnabled(True)

    def qr_pairing_failed(self, message):
        self.qr_dialog.reject()
        QMessageBox.warning(self, "Association QR impossible", message)
        self.short_button.setEnabled(True)
        self.video_button.setEnabled(True)
        self.follow_button.setEnabled(True)
        self.qr_button.setEnabled(True)

    def refresh_devices(self, preferred=None):
        selected = preferred if preferred is not None else self.device_combo.currentData()
        try:
            result = subprocess.run(
                ["adb", "devices"], capture_output=True, text=True, timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        devices = [
            fields[0] for line in result.stdout.splitlines()[1:]
            if len(fields := line.split()) >= 2 and fields[1] == "device"
        ]
        current_devices = [
            self.device_combo.itemData(index)
            for index in range(1, self.device_combo.count())
        ]
        if devices == current_devices:
            self.update_device_stop_buttons(devices)
            return set(devices)
        self.device_combo.clear()
        self.device_combo.addItem("Tous les téléphones connectés (en parallèle)", None)
        for device in devices:
            self.device_combo.addItem(device, device)
        if selected in devices:
            self.device_combo.setCurrentIndex(devices.index(selected) + 1)
        self.update_device_stop_buttons(devices)
        return set(devices)

    def update_device_stop_buttons(self, devices):
        devices = set(devices)
        for serial in list(self.device_control_rows):
            if serial not in devices:
                row = self.device_control_rows.pop(serial)
                self.device_stop_buttons.pop(serial, None)
                row.setParent(None)
                row.deleteLater()
        active_devices = {
            getattr(process, "device_serial", None): process
            for process in self.processes
            if getattr(process, "device_serial", None)
        }
        for serial in sorted(devices):
            if serial not in self.device_control_rows:
                row = QWidget(self)
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.addWidget(QLabel(serial))
                button = QPushButton(f"Arrêter {serial}")
                button.clicked.connect(lambda _checked=False, device=serial: self.stop_device(device))
                row_layout.addWidget(button)
                self.device_controls_layout.addWidget(row)
                self.device_control_rows[serial] = row
                self.device_stop_buttons[serial] = button
            process = active_devices.get(serial)
            self.device_stop_buttons[serial].setEnabled(
                process is not None and process.state() != QProcess.NotRunning
            )

    def stop_device(self, serial):
        process = next(
            (item for item in self.processes if getattr(item, "device_serial", None) == serial),
            None,
        )
        if process is None or process.state() == QProcess.NotRunning:
            return
        button = self.device_stop_buttons.get(serial)
        if button:
            button.setEnabled(False)
        self.append_log(f"Arrêt de la tâche sur {serial}...")
        process.terminate()
        QTimer.singleShot(
            2000,
            lambda target=process: target.kill() if target.state() != QProcess.NotRunning else None,
        )

    def monitor_devices(self):
        connected = self.refresh_devices()
        if connected is None:
            return
        removed = self.known_devices - connected
        added = connected - self.known_devices
        self.known_devices = connected
        for serial in sorted(removed):
            self.append_log(f"Téléphone {serial} déconnecté. Reconnecte-le pour reprendre sa tâche.", True)
        for process in list(self.processes):
            serial = getattr(process, "device_serial", None)
            if not serial:
                continue
            if serial in connected:
                self.missing_device_polls.pop(serial, None)
                continue
            self.missing_device_polls[serial] = self.missing_device_polls.get(serial, 0) + 1
            if self.missing_device_polls[serial] < 2:
                continue
            if process.state() != QProcess.NotRunning:
                self.append_log(f"Arrêt de la tâche sur {serial} uniquement; les autres téléphones continuent.", True)
                process.device_disconnected = True
                process.terminate()
            self.missing_device_polls.pop(serial, None)
        for serial in sorted(added):
            self.append_log(f"Téléphone {serial} détecté.")
            screen_size = self.probe_screen_size(serial)
            if screen_size:
                self.append_log(f"Écran détecté pour {serial} : {screen_size[0]}x{screen_size[1]}.")
            else:
                self.append_log(f"Taille d’écran de {serial} momentanément indisponible; nouvelle lecture au démarrage.", True)
            if self.last_task is not None:
                mode, shorts_action = self.last_task
                self.append_log(f"Lancement automatique de l’option {mode} sur {serial}.")
                self.start_script(mode, shorts_action, devices_override=[serial])
            else:
                suffix = f" ({screen_size[0]}x{screen_size[1]})" if screen_size else ""
                self.status_label.setText(f"Téléphone {serial} connecté{suffix}; choisis une option.")

    @staticmethod
    def probe_screen_size(serial):
        try:
            result = subprocess.run(
                ["adb", "-s", serial, "exec-out", "screencap", "-p"],
                capture_output=True, timeout=5,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0 or len(result.stdout) < 24 or result.stdout[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        return struct.unpack(">II", result.stdout[16:24])

    def stop_script(self):
        running = [proc for proc in self.processes if proc.state() != QProcess.NotRunning]
        if not running:
            return
        self.status_label.setText("Arrêt en cours...")
        self.stop_button.setEnabled(False)
        for process in running:
            process.terminate()
        self.stop_timer.start(2000)

    def kill_script(self):
        for process in self.processes:
            if process.state() != QProcess.NotRunning:
                process.kill()

    def read_stdout(self):
        if self.process:
            self.read_process_stdout(self.process, None)

    def read_stderr(self):
        if self.process:
            self.read_process_stderr(self.process, None)

    def read_process_stdout(self, process, serial):
        prefix = f"[{serial}] " if serial else ""
        self.append_output(process.readAllStandardOutput().data(), prefix=prefix)

    def read_process_stderr(self, process, serial):
        prefix = f"[{serial}] " if serial else ""
        self.append_output(process.readAllStandardError().data(), True, prefix)

    def append_output(self, data, is_error=False, prefix=""):
        for line in bytes(data).decode("utf-8", errors="replace").splitlines():
            self.append_log(prefix + line, is_error)

    def append_log(self, text, is_error=False):
        self.log_view.appendPlainText(("ERREUR: " if is_error else "") + text)
        prefix = "J'aime Shorts enregistrés :"
        has_device_prefix = text.startswith("[") and "] " in text
        message = text.split("] ", 1)[1] if has_device_prefix else text
        if message.startswith(prefix):
            self.refresh_likes_count()
        if self.last_task and (
            self.last_task == ("1", "like") or self.last_task[0] == "3"
        ) and message.startswith((
            "Déjà aimé en (", "Pas encore aimé -> tap en (", "État du J’aime incertain ->",
        )):
            device = text[1:text.index("]")] if has_device_prefix else "appareil"
            self.processed_shorts_by_device[device] = self.processed_shorts_by_device.get(device, 0) + 1
            self.device_speed_started_at.setdefault(device, time.monotonic())
            self.update_speed_label()
        elif self.last_task and self.last_task[0] == "2" and message.startswith((
            "Cette Video est deja aimee.", "Cette Video n'est pas aimee -> tap en (",
            "Etat du J'aime incertain -> aucun tap.",
        )):
            device = text[1:text.index("]")] if has_device_prefix else "appareil"
            self.processed_shorts_by_device[device] = self.processed_shorts_by_device.get(device, 0) + 1
            self.device_speed_started_at.setdefault(device, time.monotonic())
            self.update_speed_label()

    def update_speed_label(self):
        if not self.processed_shorts_by_device:
            self.speed_label.setText("Vitesse par téléphone : en attente")
            return
        now = time.monotonic()
        content_name = "Vidéos" if self.last_task and self.last_task[0] == "2" else "Shorts"
        rows = [f"Vitesse par téléphone ({content_name}) :"]
        for device, processed in sorted(self.processed_shorts_by_device.items()):
            started_at = self.device_speed_started_at.get(device, now)
            elapsed = max(now - started_at, 1)
            rate = round(processed * 3600 / elapsed)
            formatted_rate = f"{rate:,}".replace(",", " ")
            rows.append(f"{device} : {processed} {content_name} | {formatted_rate} {content_name}/h")
        self.speed_label.setText("\n".join(rows))

    def process_error(self, error):
        if error == QProcess.FailedToStart:
            self.append_log("Impossible de lancer Python. Vérifiez son installation.")
            self.process_finished_for_device(self.process, None, 1, None)

    def process_error_for_device(self, process, serial, error):
        if error == QProcess.FailedToStart:
            label = f" sur {serial}" if serial else ""
            self.append_log(f"Impossible de lancer Python{label}. Vérifiez son installation.", True)
            self.process_finished_for_device(process, serial, 1, None)

    def process_finished(self, exit_code, _exit_status):
        self.process_finished_for_device(self.process, None, exit_code, _exit_status)

    def process_finished_for_device(self, process, serial, exit_code, _exit_status):
        if process in self.processes:
            self.processes.remove(process)
        label = f" [{serial}]" if serial else ""
        disconnected = getattr(process, "device_disconnected", False)
        if not disconnected:
            self.append_log(f"Tâche{label} terminée avec le code {exit_code}.", exit_code != 0)
        if serial:
            self.missing_device_polls.pop(serial, None)
        if process is self.process:
            self.process = self.processes[0] if self.processes else None
        if self.processes:
            self.status_label.setText(f"En cours sur {len(self.processes)} autre(s) téléphone(s).")
            self.stop_button.setEnabled(True)
            self.update_device_stop_buttons(self.known_devices)
            return
        self.stop_timer.stop()
        self.refresh_likes_count()
        self.set_idle()
        self.update_device_stop_buttons(self.known_devices)
        if disconnected:
            self.status_label.setText(f"{serial} déconnecté; sa tâche a été arrêtée.")
        else:
            self.status_label.setText("Terminé." if exit_code == 0 else f"Arrêté (code {exit_code}).")

    def toggle_screen_preview(self):
        if self.preview_process is not None and self.preview_process.state() != QProcess.NotRunning:
            self.stop_screen_preview()
            return
        scrcpy_path = shutil.which("scrcpy")
        if scrcpy_path is None:
            QMessageBox.warning(
                self,
                "Scrcpy introuvable",
                "Installe scrcpy et vérifie qu’il est accessible dans le PATH pour afficher l’écran.",
            )
            return
        device = self.device_combo.currentData()
        if device is None:
            device = next((
                self.device_combo.itemData(index)
                for index in range(1, self.device_combo.count())
                if self.device_combo.itemData(index)
            ), None)
        if not device:
            QMessageBox.information(self, "Aperçu écran", "Aucun téléphone connecté.")
            return
        process = QProcess(self)
        process.finished.connect(self.screen_preview_finished)
        process.errorOccurred.connect(self.screen_preview_error)
        process.start(scrcpy_path, [
            "--serial", device,
            "--max-size=1280",
            "--max-fps=30",
            "--no-audio",
            f"--window-title=Afree Smart — {device}",
        ])
        self.preview_process = process
        self.preview_button.setText("Fermer l’écran")

    def stop_screen_preview(self):
        process = self.preview_process
        if process is not None and process.state() != QProcess.NotRunning:
            process.terminate()
            if not process.waitForFinished(2000):
                process.kill()
                process.waitForFinished(1000)
        self.preview_process = None
        self.preview_button.setText("Voir l’écran")

    def screen_preview_finished(self, *_args):
        self.preview_process = None
        self.preview_button.setText("Voir l’écran")

    def screen_preview_error(self, error):
        if error == QProcess.FailedToStart:
            self.preview_process = None
            self.preview_button.setText("Voir l’écran")
            QMessageBox.warning(self, "Scrcpy", "Impossible de démarrer scrcpy.")

    def closeEvent(self, event):
        if self.preview_process is not None:
            self.stop_screen_preview()
        super().closeEvent(event)

    def set_idle(self):
        self.short_button.setEnabled(True)
        self.video_button.setEnabled(True)
        self.follow_button.setEnabled(True)
        self.qr_button.setEnabled(True)
        self.stop_button.setEnabled(False)

    def refresh_likes_count(self):
        count_path = Path(__file__).with_name("likes_count.json")
        try:
            with count_path.open("r", encoding="utf-8") as file:
                count = int(json.load(file).get("shorts_likes", 0))
        except (FileNotFoundError, json.JSONDecodeError, ValueError):
            count = 0
        self.likes_label.setText(f"J'aime Shorts enregistrés : {count}")


def main():
    app = QApplication(sys.argv)
    window = AfreeSmartWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        worker = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "afree_smart.py"
        sys.argv = [str(worker)] + sys.argv[2:]
        runpy.run_path(str(worker), run_name="__main__")
        raise SystemExit(0)
    raise SystemExit(main())
