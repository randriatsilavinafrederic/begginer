import io
import json
import re
import random
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from PIL import Image

X_LIKE = 655
Y_COMMENT = 920
DENSITY_DPI = 280
Y_LIKE = round(Y_COMMENT - DENSITY_DPI / 2.54)
SWIPE_DURATION_MS = "100"
TAP_WAIT_SECONDS = 0.15
ALREADY_LIKED_WAIT_SECONDS = 0.15
NOT_LIKED_WAIT_SECONDS = 0.25
UNCERTAIN_WAIT_SECONDS = 0.25
VIDEO_LIKE_X = 206
VIDEO_LIKE_Y = 885
VIDEO_CARD_SCROLL_DURATION_MS = "180"
VIDEO_LIST_SCROLL_START_Y = 1200
VIDEO_LIST_SCROLL_FALLBACK_DISTANCE = 300
LIKES_COUNT_FILE = "likes_count.json"
SHORTS_REFRESH_AFTER_LIKED = 10
SHORTS_LIKE_WAIT_MIN = 0.4
SHORTS_LIKE_WAIT_MAX = 0.5
SECTION_TWO_LIKE_WAIT_MIN = 0.4
SECTION_TWO_LIKE_WAIT_MAX = 0.6
SECTION_ONE_CHECK_WAIT_MIN = 0.5
SECTION_ONE_CHECK_WAIT_MAX = 1.0
REFERENCE_SCREEN_WIDTH = 720
REFERENCE_SCREEN_HEIGHT = 1600
DEVICE_SCREEN_SIZES = {}

def get_device_screen_size(device):
    if device not in DEVICE_SCREEN_SIZES:
        DEVICE_SCREEN_SIZES[device] = get_screenshot(device).size
    return DEVICE_SCREEN_SIZES[device]

def scale_point(device, x, y):
    width, height = get_device_screen_size(device)
    return round(x * width / REFERENCE_SCREEN_WIDTH), round(y * height / REFERENCE_SCREEN_HEIGHT)

def scale_point_for_image(img, x, y):
    return round(x * img.width / REFERENCE_SCREEN_WIDTH), round(y * img.height / REFERENCE_SCREEN_HEIGHT)

def scaled_swipe(device, x1, y1, x2, y2, duration):
    start_x, start_y = scale_point(device, x1, y1)
    end_x, end_y = scale_point(device, x2, y2)
    return ["adb", "-s", device, "shell", "input", "swipe",
            str(start_x), str(start_y), str(end_x), str(end_y), str(duration)]

def record_short_like():
    try:
        with open(LIKES_COUNT_FILE, "r", encoding="utf-8") as file:
            saved = json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        saved = {}
    saved["shorts_likes"] = int(saved.get("shorts_likes", 0)) + 1
    with open(LIKES_COUNT_FILE, "w", encoding="utf-8") as file:
        json.dump(saved, file, indent=2)
    print(f"J'aime Shorts enregistrés : {saved['shorts_likes']}")

def get_action_mode():
    if len(sys.argv) > 1:
        mode = sys.argv[1].strip()
        if mode in ("1", "2"):
            return mode
        raise RuntimeError("Mode invalide. Utilisez 1 pour Short ou 2 pour Video.")

    while True:
        mode = input("Choisissez l'action (1 = Short, 2 = Video): ").strip()
        if mode in ("1", "2"):
            return mode
        print("Choix invalide. Tapez 1 ou 2.")

def get_requested_mode():
    if len(sys.argv) > 1 and sys.argv[-1] in ("1", "2"):
        sys.argv = [sys.argv[0], sys.argv[-1]]
    return get_action_mode()

def open_video_section(device):
    root = get_ui_nodes(device)
    video_labels = ("videos", "video", "vidéo", "vidéos")
    for node in root.iter("node"):
        text = node.attrib.get("text", "").strip().lower()
        content = node.attrib.get("content-desc", "").strip().lower()
        if text not in video_labels and content not in video_labels:
            continue
        left, top, right, bottom = parse_bounds(node)
        x = (left + right) // 2
        y = (top + bottom) // 2
        print(f"Clic sur le menu Videos en ({x}, {y})...")
        subprocess.run(
            ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
            check=True,
        )
        time.sleep(0.5)
        return
    raise RuntimeError("Menu Videos introuvable. Affichez Shorts | Videos | Channels.")

def open_shorts_section(device):
    root = get_ui_nodes(device)
    for node in root.iter("node"):
        text = node.attrib.get("text", "").strip().lower()
        content = node.attrib.get("content-desc", "").strip().lower()
        if text != "shorts" and content != "shorts":
            continue
        left, top, right, bottom = parse_bounds(node)
        x = (left + right) // 2
        y = (top + bottom) // 2
        print(f"Clic sur le menu Shorts en ({x}, {y})...")
        subprocess.run(
            ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
            check=True,
        )
        time.sleep(0.5)
        return
    raise RuntimeError("Menu Shorts introuvable. Affichez Shorts | Videos | Channels.")

def refresh_shorts_feed(device):
    root = get_ui_nodes(device)
    refresh_labels = ("actualiser", "rafraîchir", "refresh", "reload", "réessayer", "reessayer")
    for node in root.iter("node"):
        text = node.attrib.get("text", "").strip().lower()
        content = node.attrib.get("content-desc", "").strip().lower()
        if not any(label in text or label in content for label in refresh_labels):
            continue
        left, top, right, bottom = parse_bounds(node)
        if right <= left or bottom <= top:
            continue
        x = (left + right) // 2
        y = (top + bottom) // 2
        print(f"10 Shorts déjà aimés à la suite : clic sur Actualiser en ({x}, {y})...")
        subprocess.run(
            ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
            check=True,
        )
        time.sleep(1)
        return True
    print("10 Shorts déjà aimés à la suite, mais le bouton Actualiser est introuvable à l’écran.")
    return False

def follow_creator_if_active(device):
    root = get_ui_nodes(device)
    owner = None
    for node in root.iter("node"):
        label = (node.attrib.get("content-desc") or node.attrib.get("text") or "").strip()
        if node.attrib.get("clickable") == "true" and label.startswith("@"):
            owner = label
            left, top, right, bottom = parse_bounds(node)
            x, y = (left + right) // 2, (top + bottom) // 2
            break
    if owner is None:
        print("Profil du créateur introuvable sur ce Short.")
        return

    print(f"Ouverture du profil {owner}...")
    subprocess.run(["adb", "-s", device, "shell", "input", "tap", str(x), str(y)], check=True)
    owner_name = owner.lstrip("@").lower()
    profile_ready = False
    for _ in range(20):
        root = get_ui_nodes(device)
        labels = [
            (node.attrib.get("text", "") + " " + node.attrib.get("content-desc", "")).strip().lower()
            for node in root.iter("node")
        ]
        has_shorts_tab = any("shorts" in label for label in labels)
        has_profile_identity = any(owner_name in label for label in labels)
        has_profile_controls = any(
            any(token in label for token in ("followers", "following", "follow", "abonné", "suivre"))
            for label in labels
        )
        if has_shorts_tab and (has_profile_identity or has_profile_controls):
            profile_ready = True
            break
        time.sleep(random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX))
    if not profile_ready:
        print("Le profil du créateur n’a pas chargé.")
        subprocess.run(["adb", "-s", device, "shell", "input", "keyevent", "4"], check=True)
        return

    # L’onglet Shorts du profil affiche les vidéos sous forme de cartes.
    # Parcourir la grille et mettre J’aime sur chaque Short qui ne l’est pas.
    short_ids = set()
    stalled_scrolls = 0
    processed_ids = set()
    while stalled_scrolls < 2:
        candidates = get_video_candidates(device)
        previous_count = len(short_ids)
        short_ids.update(identity for _, identity in candidates)
        for (x, y), identity in candidates:
            if identity in processed_ids:
                continue
            processed_ids.add(identity)
            try:
                subprocess.run(
                    ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
                    check=True,
                )
                time.sleep(random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX))
                like_state, like_button = get_open_short_like_button(device)
                if like_state == "unliked" and like_button is not None:
                    tap_short_like_and_confirm(
                        device, like_button, SHORTS_LIKE_WAIT_MIN, SHORTS_LIKE_WAIT_MAX
                    )
                elif like_state == "liked":
                    print("Short du profil déjà aimé.")
                else:
                    print("État du J’aime incertain sur ce Short ; aucun clic pour éviter de retirer un J’aime.")
            except (subprocess.CalledProcessError, RuntimeError) as error:
                print(f"Impossible de traiter un Short du profil : {error}")
            finally:
                # Revenir à la grille même si le traitement de ce Short échoue.
                try:
                    subprocess.run(
                        ["adb", "-s", device, "shell", "input", "keyevent", "4"],
                        check=True,
                    )
                    time.sleep(0.25)
                except subprocess.CalledProcessError as error:
                    print(f"Retour à la grille impossible : {error}")
                    break
        if not candidates:
            break
        subprocess.run(scaled_swipe(device, 360, 1300, 360, 800, 250), check=True)
        time.sleep(random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX))
        if len(short_ids) == previous_count:
            stalled_scrolls += 1
        else:
            stalled_scrolls = 0

    short_count = len(short_ids)
    print(f"Shorts trouvés sur le profil {owner} : {short_count} (seuil : plus de 8).")

    # Revenir en haut du profil pour que le bouton Suivre soit visible.
    follow_node = None
    already_following = False
    if short_count > 8:
        for _ in range(10):
            root = get_ui_nodes(device)
            for node in root.iter("node"):
                label = (node.attrib.get("content-desc") or node.attrib.get("text") or "").strip().lower()
                if node.attrib.get("clickable") == "true" and label in (
                    "abonné", "abonnée", "abonné(e)", "suivi", "following",
                    "ne plus suivre", "se désabonner", "unfollow",
                ):
                    already_following = True
                if node.attrib.get("clickable") == "true" and label in ("suivre", "follow"):
                    try:
                        left, top, right, bottom = parse_bounds(node)
                    except RuntimeError:
                        continue
                    if top >= 0 and bottom <= get_device_screen_size(device)[1] * 0.95:
                        follow_node = (node, (left + right) // 2, (top + bottom) // 2)
                        break
            if follow_node or already_following:
                break
            subprocess.run(scaled_swipe(device, 360, 500, 360, 1300, 250), check=True)
            time.sleep(random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX))

    if short_count > 8 and already_following:
        print(f"{owner} est déjà suivi : aucun clic.")
    elif short_count > 8 and follow_node:
        _, x, y = follow_node
        print(f"Plus de 8 Shorts : abonnement à {owner}.")
        subprocess.run(["adb", "-s", device, "shell", "input", "tap", str(x), str(y)], check=True)
        time.sleep(random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX))
        root = get_ui_nodes(device)
        follow_confirmed = any(
            node.attrib.get("clickable") == "true" and
            (node.attrib.get("content-desc") or node.attrib.get("text") or "").strip().lower()
            in ("abonné", "abonnée", "abonné(e)", "suivi", "following", "ne plus suivre", "se désabonner", "unfollow")
            for node in root.iter("node")
        )
        if follow_confirmed:
            print(f"Abonnement confirmé pour {owner}.")
        else:
            print(f"Vérification de l’abonnement non confirmée pour {owner}.")
    elif short_count > 8:
        print(f"Plus de 8 Shorts, mais le bouton Suivre est introuvable pour {owner}.")
    else:
        print(f"Moins de 9 Shorts : pas d’abonnement à {owner}.")

    subprocess.run(["adb", "-s", device, "shell", "input", "keyevent", "4"], check=True)
    time.sleep(0.25)

def parse_bounds(node):
    bounds = node.attrib.get("bounds", "")
    match = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
    if match is None:
        raise RuntimeError(f"Position UI invalide: {bounds}")
    return tuple(int(value) for value in match.groups())

def get_ui_nodes(device):
    subprocess.run(
        ["adb", "-s", device, "shell", "uiautomator", "dump", "--compressed", "/sdcard/window_dump.xml"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    xml = subprocess.check_output(
        ["adb", "-s", device, "shell", "cat", "/sdcard/window_dump.xml"],
        text=True,
    )
    return ET.fromstring(xml)

def find_ui_text(device, keywords):
    root = get_ui_nodes(device)
    for node in root.iter("node"):
        text = node.attrib.get("text", "").strip().lower()
        content = node.attrib.get("content-desc", "").strip().lower()
        if any(keyword in text or keyword in content for keyword in keywords):
            try:
                left, top, right, bottom = parse_bounds(node)
                if right > left and bottom > top:
                    return node
            except RuntimeError:
                continue
    return None

def get_video_candidates(device):
    root = get_ui_nodes(device)
    screenshot = get_screenshot(device)
    candidates = []
    seen = set()
    for node in root.iter("node"):
        if node.attrib.get("clickable") != "true":
            continue
        try:
            left, top, right, bottom = parse_bounds(node)
        except RuntimeError:
            continue
        width = right - left
        height = bottom - top
        if width < screenshot.width * 0.28 or height < screenshot.height * 0.16:
            continue
        center = ((left + right) // 2, (top + bottom) // 2)
        if center not in seen:
            seen.add(center)
            sample = screenshot.crop((left, top, right, bottom)).convert("RGB").resize((16, 16))
            fingerprint = bytes(
                channel // 16
                for pixel in sample.getdata()
                for channel in pixel
            )
            labels = []
            for label_node in root.iter("node"):
                text = label_node.attrib.get("text", "").strip()
                content = label_node.attrib.get("content-desc", "").strip()
                if not text and not content:
                    continue
                try:
                    _, label_top, _, _ = parse_bounds(label_node)
                except RuntimeError:
                    continue
                if bottom <= label_top < bottom + screenshot.height * 0.09:
                    labels.append((text, content))
            identity = (fingerprint, tuple(labels))
            candidates.append((top, left, center, identity))
    candidates.sort()
    return [(center, identity) for _, _, center, identity in candidates]

def get_video_page_signature(device):
    root = get_ui_nodes(device)
    labels = []
    for node in root.iter("node"):
        text = node.attrib.get("text", "").strip()
        content = node.attrib.get("content-desc", "").strip()
        if not text and not content:
            continue
        try:
            _, top, _, _ = parse_bounds(node)
        except RuntimeError:
            continue
        if get_device_screen_size(device)[1] * 0.06 <= top < get_device_screen_size(device)[1] * 0.85:
            labels.append((top, text, content))
    return tuple(labels)

def like_opened_video(device):
    img = get_screenshot(device)
    detected_state, like_position = get_open_video_like_button(device, img)
    if like_position is None:
        like_x, like_y = scale_point_for_image(img, VIDEO_LIKE_X, VIDEO_LIKE_Y)
        like_state = get_like_state(img, like_x, like_y)
    else:
        like_x, like_y = like_position
        like_state = True if detected_state == "liked" else (
            False if detected_state == "unliked" else None
        )
    if like_state is True:
        print("Cette Video est deja aimee.")
    elif like_state is False:
        print(f"Cette Video n'est pas aimee -> tap en ({like_x}, {like_y}).")
        subprocess.run(
            ["adb", "-s", device, "shell", "input", "tap", str(like_x), str(like_y)],
            check=True,
        )
        time.sleep(TAP_WAIT_SECONDS)
    else:
        print("Etat du J'aime incertain -> aucun tap.")

def open_next_video(device, candidates, visited):
    for (x, y), identity in candidates:
        if identity not in visited:
            visited.add(identity)
            print(f"Ouverture de la prochaine Video en ({x}, {y})...")
            subprocess.run(
                ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
                check=True,
            )
            time.sleep(0.5)
            return True
    return False

def scroll_video_list(device, candidates):
    # Les cartes visibles servent d'échelle : on avance de 70 % de
    # l'espacement entre deux rangées pour conserver un chevauchement.
    row_centers = sorted({center[1] for center, _ in candidates})
    row_gaps = [b - a for a, b in zip(row_centers, row_centers[1:]) if b > a]
    if row_gaps:
        distance = max(1, int(min(row_gaps) * 0.7))
    else:
        distance = VIDEO_LIST_SCROLL_FALLBACK_DISTANCE
    screen_width, screen_height = get_device_screen_size(device)
    scale_y = screen_height / REFERENCE_SCREEN_HEIGHT
    start_y = round(VIDEO_LIST_SCROLL_START_Y * scale_y)
    distance = round(distance * scale_y)
    end_y = max(round(100 * scale_y), start_y - distance)
    print(f"Défilement de {start_y - end_y} px avec chevauchement...")
    subprocess.run(
        ["adb", "-s", device, "shell", "input", "swipe",
         str(screen_width // 2), str(start_y), str(screen_width // 2), str(end_y),
         VIDEO_CARD_SCROLL_DURATION_MS],
        check=True,
    )
    time.sleep(0.5)

def get_device_serial():
    result = subprocess.run(
        ["adb", "devices"],
        check=True,
        capture_output=True,
        text=True,
    )

    devices = [
        line.split()[:2]
        for line in result.stdout.splitlines()[1:]
        if len(line.split()) >= 2
    ]
    connected = [serial for serial, state in devices if state == "device"]
    unauthorized = [serial for serial, state in devices if state == "unauthorized"]

    if len(connected) == 1:
        return connected[0]
    if len(connected) > 1:
        raise RuntimeError("Plusieurs appareils ADB sont connectés; gardez-en un seul.")
    if unauthorized:
        raise RuntimeError(
            "Appareil détecté mais non autorisé. Déverrouillez le téléphone "
            "et acceptez la demande « Autoriser le débogage USB »."
        )
    raise RuntimeError(
        "Aucun appareil ADB connecté. Vérifiez le câble USB et le débogage USB, "
        "puis relancez `adb devices`."
    )

def pair_wireless_device(host, pairing_port, pairing_code, connect_port):
    """Pair an Android 11+ device, then connect its separate ADB port."""
    pairing_address = f"{host}:{pairing_port}"
    connect_address = f"{host}:{connect_port}"
    paired = subprocess.run(
        ["adb", "pair", pairing_address],
        input=pairing_code + "\n",
        capture_output=True,
        text=True,
    )
    pair_response = (paired.stdout + paired.stderr).lower()
    if paired.returncode != 0 or "paired" not in pair_response:
        detail = (paired.stderr or paired.stdout).strip()
        raise RuntimeError(f"Échec de l'association ADB ({pairing_address}): {detail}")
    connected = subprocess.run(
        ["adb", "connect", connect_address],
        capture_output=True,
        text=True,
    )
    response = (connected.stdout + connected.stderr).lower()
    if connected.returncode != 0 or not any(word in response for word in ("connected", "already connected")):
        detail = (connected.stderr or connected.stdout).strip()
        raise RuntimeError(f"Échec de connexion ADB ({connect_address}): {detail}")
    return connect_address

def get_screenshot(device):
    raw = subprocess.check_output(
        ["adb", "-s", device, "exec-out", "screencap", "-p"]
    )
    return Image.open(io.BytesIO(raw)).convert("RGB")

def get_like_state(img, x, y):
    left = max(0, x - 21)
    top = max(0, y - 21)
    right = min(img.width, x + 21)
    bottom = min(img.height, y + 21)
    pixels = img.crop((left, top, right, bottom)).getdata()
    orange_pixels = sum(r > 200 and 70 < g < 190 and b < 80 for r, g, b in pixels)
    white_pixels = sum(r > 180 and g > 180 and b > 180 for r, g, b in pixels)

    if orange_pixels >= 20:
        return True
    if white_pixels >= 5 and orange_pixels == 0:
        return False
    return None

def get_short_like_state(img, x, y):
    """Read the Shorts like state from the button background, away from the heart glyph."""
    radius = max(8, round(img.width * 0.025))
    offsets = (
        (radius, 0), (-radius, 0), (0, radius), (0, -radius),
        (round(radius * 0.7), round(radius * 0.7)),
        (-round(radius * 0.7), round(radius * 0.7)),
        (round(radius * 0.7), -round(radius * 0.7)),
        (-round(radius * 0.7), -round(radius * 0.7)),
    )
    orange_samples = 0
    valid_samples = 0
    for dx, dy in offsets:
        px, py = x + dx, y + dy
        if not (0 <= px < img.width and 0 <= py < img.height):
            continue
        red, green, blue = img.getpixel((px, py))
        valid_samples += 1
        if red > 220 and 80 < green < 175 and blue < 80:
            orange_samples += 1
    if valid_samples < 6:
        return None
    if orange_samples >= 5:
        return True
    if orange_samples <= 1:
        return False
    return None

def get_open_short_like_button(device, screenshot=None):
    """Repère le cœur et son compteur dans l’arbre UI du lecteur Shorts."""
    try:
        root = get_ui_nodes(device)
    except subprocess.CalledProcessError:
        time.sleep(0.25)
        try:
            root = get_ui_nodes(device)
        except subprocess.CalledProcessError:
            return "unknown", None
    try:
        _, _, screen_right, _ = parse_bounds(root)
    except RuntimeError:
        screen_right = 720
    candidates = []
    for node in root.iter("node"):
        if node.attrib.get("clickable") != "true":
            continue
        label = (node.attrib.get("content-desc") or node.attrib.get("text") or "").strip().lower()
        normalized = label.replace("’", "'")
        if normalized.startswith(("unlike", "ne plus aimer", "retirer le j'aime", "retirer j'aime")):
            try:
                left, top, right, bottom = parse_bounds(node)
            except RuntimeError:
                continue
            return "liked", ((left + right) // 2, (top + bottom) // 2)
        if normalized.startswith(("like", "j'aime", "jaime")):
            try:
                left, top, right, bottom = parse_bounds(node)
            except RuntimeError:
                continue
            x, y = (left + right) // 2, (top + bottom) // 2
            img = screenshot if screenshot is not None else get_screenshot(device)
            state = get_short_like_state(img, x, y)
            return ("liked" if state is True else "unliked" if state is False else "unknown"), (x, y)
        try:
            left, top, right, bottom = parse_bounds(node)
        except RuntimeError:
            continue
        if left < screen_right * 0.75 or right < screen_right * 0.9:
            continue
        has_count = any(
            re.fullmatch(r"\d+(?:[.,]\d+)?\s*[kmb]?", (child.attrib.get("text") or "").strip().lower())
            for child in node.iter("node")
        )
        if not has_count:
            continue
        icon = next(
            (child for child in node.iter("node") if child is not node and
             (child.attrib.get("text") or child.attrib.get("content-desc") or "").strip()),
            None,
        )
        if icon is not None:
            try:
                icon_left, icon_top, icon_right, icon_bottom = parse_bounds(icon)
                x, y = (icon_left + icon_right) // 2, (icon_top + icon_bottom) // 2
            except RuntimeError:
                x, y = (left + right) // 2, (top + bottom) // 2
        else:
            x, y = (left + right) // 2, (top + bottom) // 2
        candidates.append((top, x, y))
    if not candidates:
        return "unknown", None
    _, x, y = min(candidates)
    img = screenshot if screenshot is not None else get_screenshot(device)
    state = get_short_like_state(img, x, y)
    if state is True:
        return "liked", (x, y)
    if state is False:
        return "unliked", (x, y)
    return "unknown", (x, y)

def tap_short_like_and_confirm(device, position, wait_min, wait_max):
    """Refresh the state, tap only once if inactive, then verify without toggling again."""
    if position is None:
        print("Bouton J’aime introuvable; aucun clic envoyé.")
        return False
    state, fresh_position = get_open_short_like_button(device)
    if state == "liked":
        print("Le cœur est maintenant orange; aucun clic envoyé.")
        return False
    if state != "unliked" or fresh_position is None:
        print("État du cœur incertain juste avant le clic; aucun clic envoyé.")
        return False
    x, y = fresh_position
    subprocess.run(
        ["adb", "-s", device, "shell", "input", "tap", str(x), str(y)],
        check=True,
    )
    time.sleep(random.uniform(wait_min, wait_max))
    state, _ = get_open_short_like_button(device)
    if state == "liked":
        record_short_like()
        return True
    if state == "unliked":
        print("Le J’aime n’a pas été confirmé; aucun second clic pour éviter de le retirer.")
        return False
    print("Vérification du J’aime incertaine; aucun second clic envoyé.")
    return False

def get_open_video_like_button(device, screenshot=None):
    """Find the like action in a video detail screen using its count and bounds."""
    root = get_ui_nodes(device)
    try:
        _, _, screen_right, _ = parse_bounds(root)
    except RuntimeError:
        screen_right = 720
    candidates = []
    for node in root.iter("node"):
        if node.attrib.get("clickable") != "true":
            continue
        try:
            left, top, right, bottom = parse_bounds(node)
        except RuntimeError:
            continue
        if right - left > screen_right * 0.35:
            continue
        counts = [
            (child.attrib.get("text") or "").strip().lower()
            for child in node.iter("node") if child is not node
        ]
        if not any(re.fullmatch(r"\d+(?:[.,]\d+)?\s*[kmb]?", text) for text in counts):
            continue
        icon = next(
            (child for child in node.iter("node") if child is not node and
             (child.attrib.get("text") or child.attrib.get("content-desc") or "").strip()),
            None,
        )
        if icon is not None:
            try:
                icon_left, icon_top, icon_right, icon_bottom = parse_bounds(icon)
                x, y = (icon_left + icon_right) // 2, (icon_top + icon_bottom) // 2
            except RuntimeError:
                x, y = (left + right) // 2, (top + bottom) // 2
        else:
            x, y = (left + right) // 2, (top + bottom) // 2
        candidates.append((left, top, x, y))
    if not candidates:
        return "unknown", None
    right_rail = [item for item in candidates if item[0] >= screen_right * 0.75]
    if right_rail:
        _, _, x, y = min(right_rail, key=lambda item: item[1])
    else:
        _, _, x, y = min(candidates, key=lambda item: item[0])
    img = screenshot if screenshot is not None else get_screenshot(device)
    state = get_like_state(img, x, y)
    if state is True:
        return "liked", (x, y)
    if state is False:
        return "unliked", (x, y)
    return "unknown", (x, y)

def main():
    try:
        shorts_action = "both"
        if "--short-action" in sys.argv:
            action_index = sys.argv.index("--short-action")
            if action_index + 1 >= len(sys.argv):
                raise RuntimeError("Action Shorts manquante.")
            shorts_action = sys.argv[action_index + 1].strip().lower()
            if shorts_action not in ("profile", "like"):
                raise RuntimeError("Action Shorts invalide.")

        wireless_args = None
        if len(sys.argv) >= 7 and sys.argv[1] == "--wireless":
            _, _, host, pairing_port, pairing_code, connect_port, *_ = sys.argv
            wireless_args = (host, pairing_port, pairing_code, connect_port)
        if wireless_args:
            host, pairing_port, pairing_code, connect_port = wireless_args
            if not host.strip() or not pairing_code.strip():
                raise RuntimeError("Adresse IP et code d'association obligatoires.")
            device = pair_wireless_device(
                host.strip(), pairing_port.strip(), pairing_code.strip(), connect_port.strip()
            )
            print(f"Téléphone associé et connecté : {device}")
        elif len(sys.argv) >= 4 and sys.argv[1] == "--device":
            device = sys.argv[2]
        else:
            device = get_device_serial()
        action_mode = get_requested_mode()
    except FileNotFoundError:
        print("Erreur ADB: `adb` est introuvable. Installez Android Platform Tools.", file=sys.stderr)
        return 1
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Erreur ADB: {error}", file=sys.stderr)
        return 1

    mode_label = "Short" if action_mode == "1" else "Video"
    try:
        screen_width, screen_height = get_device_screen_size(device)
        print(f"Écran détecté pour {device} : {screen_width}x{screen_height}.")
        print(f"Démarrage {mode_label} sur {device} (Ctrl+C pour arrêter)...")
        if action_mode == "2":
            open_video_section(device)
            seen_pages = set()
            visited_videos = set()
            while True:
                page_signature = get_video_page_signature(device)
                if page_signature in seen_pages:
                    print("La liste n'avance plus. Fin des vidéos disponibles.")
                    break
                seen_pages.add(page_signature)
                candidates = get_video_candidates(device)
                if not candidates:
                    print("Aucune vidéo visible dans la liste.")
                    break

                while open_next_video(device, candidates, visited_videos):
                    like_opened_video(device)
                    subprocess.run(
                        ["adb", "-s", device, "shell", "input", "keyevent", "4"],
                        check=True,
                    )
                    time.sleep(0.5)

                scroll_video_list(device, candidates)

        elif action_mode == "1":
            open_shorts_section(device)

        already_liked_streak = 0
        while action_mode == "1":
            swipe_duration = SWIPE_DURATION_MS
            detected_state, like_position = get_open_short_like_button(device)
            if like_position is None:
                img = get_screenshot(device)
                like_x, like_y = scale_point_for_image(img, X_LIKE, Y_LIKE)
                like_state = None
                like_position = (like_x, like_y)
            else:
                like_x, like_y = like_position
                like_state = True if detected_state == "liked" else (
                    False if detected_state == "unliked" else None
                )
            if like_state is True:
                print(f"Déjà aimé en ({like_x}, {like_y}) -> on ne tape pas.")
                already_liked_streak += 1
                if shorts_action in ("profile", "both"):
                    follow_creator_if_active(device)
                    scroll_wait = random.uniform(SECTION_ONE_CHECK_WAIT_MIN, SECTION_ONE_CHECK_WAIT_MAX)
                else:
                    print("Section 2 : aucun profil ouvert pour un Short déjà aimé.")
                    scroll_wait = 0.3
                    swipe_duration = "50"
            elif like_state is False:
                already_liked_streak = 0
                if shorts_action in ("profile", "like", "both"):
                    print(f"Pas encore aimé -> tap en ({like_x}, {like_y}).")
                    wait_min, wait_max = (
                        (SECTION_TWO_LIKE_WAIT_MIN, SECTION_TWO_LIKE_WAIT_MAX)
                        if shorts_action == "like"
                        else (SHORTS_LIKE_WAIT_MIN, SHORTS_LIKE_WAIT_MAX)
                    )
                    tap_short_like_and_confirm(device, like_position, wait_min, wait_max)
                    scroll_wait = 0
                else:
                    print("Section 1 : Short non aimé, aucun J’aime ajouté.")
                    scroll_wait = random.uniform(0.3, 0.5)
            else:
                print("État du J’aime incertain -> pas de tap pour éviter de l’enlever.")
                already_liked_streak = 0
                if shorts_action == "like":
                    scroll_wait = random.uniform(SECTION_TWO_LIKE_WAIT_MIN, SECTION_TWO_LIKE_WAIT_MAX)
                else:
                    scroll_wait = random.uniform(0.3, 0.5)

            if shorts_action in ("profile", "both") and already_liked_streak >= SHORTS_REFRESH_AFTER_LIKED:
                if refresh_shorts_feed(device):
                    already_liked_streak = 0
                    continue
                already_liked_streak = 0

            subprocess.run(
                scaled_swipe(device, 360, 1150, 360, 350, swipe_duration),
                check=True,
            )
            time.sleep(scroll_wait)
    except KeyboardInterrupt:
        print("\nArrêt demandé.")
    except subprocess.CalledProcessError as error:
        print(f"Erreur ADB pendant l’exécution: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
