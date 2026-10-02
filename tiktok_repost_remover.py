
import subprocess
import time
import re
import random
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

ADB_PATH = "adb"  # remplace par le chemin complet si adb n'est pas dans le PATH
PACKAGE = "com.zhiliaoapp.musically"
REMOTE_DUMP = "/sdcard/window_dump.xml"
LOCAL_DUMP = Path("dump.xml")
DEBUG_DIR = Path("debug_dumps")
SHARE_BUTTON_RESOURCE_ID = f"{PACKAGE}:id/g65"

# Coordonnées de swipe (vers le haut = vidéo suivante), calées sur une
# résolution 720x1600. Si ton écran a une résolution différente, ajuste
# ces valeurs en proportion (ou vérifie avec `adb shell wm size`).
SWIPE_X = 300
SWIPE_Y_START = 1200
SWIPE_Y_END = 350
SWIPE_DURATION_MS = 300

# Position pour mettre la vidéo en pause (tap au centre, hors des icônes
# de droite et de la légende) — évite l'erreur uiautomator "could not get
# idle state" causée par une vidéo qui tourne en boucle.
PAUSE_X = 300
PAUSE_Y = 700

DELAY_AFTER_TAP_VIDEO = (0.4, 0.6)
DELAY_AFTER_PAUSE = (0.1, 0.2)
DELAY_AFTER_TAP_SHARE = (0.15, 0.3)
DELAY_AFTER_DELETE = (0.15, 0.3)
DELAY_AFTER_SWIPE = (0.4, 0.6)

# --- Mode --fast : coordonnées figées, utilisées SANS dump pendant la
# boucle. À n'utiliser que si tu as déjà confirmé que ces positions sont
# fiables pour ton compte (vu sur plusieurs runs en mode normal). Fonctionne
# uniquement pour des posts vidéo classiques (un post photo/carrousel avec
# une mise en page différente ferait taper au mauvais endroit).
FAST_SHARE_X, FAST_SHARE_Y = 656, 1286
FAST_DELETE_X, FAST_DELETE_Y = 82, 1268
FAST_DELAY_AFTER_TAP_VIDEO = 0.5
FAST_DELAY_AFTER_PAUSE = 0.15
FAST_DELAY_AFTER_TAP_SHARE = 0.25
FAST_DELAY_AFTER_DELETE = 0.25
FAST_DELAY_AFTER_SWIPE = 0.5


def run_adb(*args, check=True, timeout=15):
    try:
        result = subprocess.run(
            [ADB_PATH, *args], capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"Commande adb bloquée plus de {timeout}s: {args}\n"
            "-> Vérifie que l'écran du téléphone est allumé/déverrouillé, "
            "et que le câble USB est bien branché."
        )
    if check and result.returncode != 0:
        raise RuntimeError(f"Commande adb échouée: {args}\n{result.stderr}")
    return result


def check_device_connected():
    result = run_adb("devices")
    lines = [l for l in result.stdout.splitlines()[1:] if l.strip()]
    connected = [l for l in lines if l.endswith("device")]
    if not connected:
        raise RuntimeError(
            "Aucun appareil connecté (ou 'unauthorized'). "
            "Vérifie `adb devices` et autorise le débogage USB sur le téléphone."
        )


def get_ui_tree():
    dump_result = run_adb("shell", "uiautomator", "dump", REMOTE_DUMP)
    if dump_result.stderr.strip() or "ERROR" in dump_result.stdout:
        print(f"  (avertissement uiautomator: {dump_result.stdout.strip()} {dump_result.stderr.strip()})")
    run_adb("pull", REMOTE_DUMP, str(LOCAL_DUMP))
    return ET.parse(LOCAL_DUMP).getroot()


def bounds_center(bounds_str):
    x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", bounds_str))
    return (x1 + x2) // 2, (y1 + y2) // 2


def find_first(root, **attrs):
    for node in root.iter("node"):
        if all(node.get(k) == v for k, v in attrs.items()):
            return node
    return None


def find_first_by_content_desc_prefix(root, prefix):
    for node in root.iter("node"):
        if node.get("content-desc", "").startswith(prefix):
            return node
    return None


def find_all(root, **attrs):
    return [n for n in root.iter("node") if all(n.get(k) == v for k, v in attrs.items())]


def screen_width(root):
    max_x = 0
    for n in root.iter("node"):
        b = n.get("bounds")
        if not b:
            continue
        _, _, x2, _ = map(int, re.findall(r"-?\d+", b))
        max_x = max(max_x, x2)
    return max_x


def find_repost_grid_items(root):
    """Repère les vignettes de la grille de reposts par leur STRUCTURE
    (élément cliquable d'environ 1/3 de la largeur d'écran, dans une
    grille à 3 colonnes) plutôt que par un resource-id précis -- ça
    survit aux changements d'identifiants internes d'une mise à jour de
    TikTok à l'autre."""
    width = screen_width(root)
    if width == 0:
        return []
    expected_w = width / 3
    items = []
    for n in root.iter("node"):
        if n.get("class") != "android.widget.FrameLayout":
            continue
        if n.get("clickable") != "true" or n.get("long-clickable") != "true":
            continue
        b = n.get("bounds")
        if not b:
            continue
        x1, y1, x2, y2 = map(int, re.findall(r"-?\d+", b))
        if abs((x2 - x1) - expected_w) < 20:
            items.append(n)
    return items


def tap(x, y, dry_run):
    print(f"  tap({x}, {y})")
    if not dry_run:
        run_adb("shell", "input", "tap", str(x), str(y))


def swipe_up(dry_run):
    print(f"  swipe({SWIPE_X},{SWIPE_Y_START}) -> ({SWIPE_X},{SWIPE_Y_END})")
    if not dry_run:
        run_adb(
            "shell", "input", "swipe",
            str(SWIPE_X), str(SWIPE_Y_START), str(SWIPE_X), str(SWIPE_Y_END),
            str(SWIPE_DURATION_MS),
        )


def pause_video(dry_run):
    """Tap au centre de l'écran pour mettre la vidéo en pause -- évite
    l'erreur uiautomator 'could not get idle state' due à l'autoplay."""
    tap(PAUSE_X, PAUSE_Y, dry_run)


def wait(delay_range):
    time.sleep(random.uniform(*delay_range))


def save_debug_dump(label):
    DEBUG_DIR.mkdir(exist_ok=True)
    dest = DEBUG_DIR / f"{label}_{int(time.time())}.xml"
    dest.write_bytes(LOCAL_DUMP.read_bytes())
    print(f"  (dump sauvegardé dans {dest} — envoie ce fichier si le problème persiste)")


def find_first_by_content_desc_any_prefix(root, prefixes):
    for node in root.iter("node"):
        cd = node.get("content-desc", "")
        if any(cd.startswith(p) for p in prefixes):
            return node
    return None


def is_on_video_screen(root):
    """Vrai si l'écran actuel semble être l'écran plein écran d'une vidéo
    (et pas encore/à nouveau la page profil)."""
    back_btn = find_first(root, **{"content-desc": "Back"})
    if back_btn is None:
        back_btn = find_first(root, **{"resource-id": f"{PACKAGE}:id/bry"})
    return back_btn is not None


def wait_for_video_screen(dry_run, attempts=3, delay=0.6):
    """Attend jusqu'à ce que l'écran vidéo soit bien affiché (utile car le
    chargement peut prendre plus de temps que le délai fixe)."""
    if dry_run:
        return get_ui_tree()
    for i in range(attempts):
        root = get_ui_tree()
        if is_on_video_screen(root):
            return root
        print(f"  (écran vidéo pas encore chargé, nouvel essai {i + 1}/{attempts}...)")
        time.sleep(delay)
    return root  # dernier essai, quitte à échouer plus loin avec un message clair


def video_fingerprint(root):
    """Identifiant approximatif de la vidéo actuellement affichée, pour
    détecter si un swipe a réellement changé de vidéo."""
    desc = find_first(root, **{"resource-id": f"{PACKAGE}:id/desc"})
    title = find_first(root, **{"resource-id": f"{PACKAGE}:id/title"})
    parts = []
    if desc is not None:
        parts.append(desc.get("text", ""))
    if title is not None:
        parts.append(title.get("text", ""))
    return "|".join(parts)


def open_first_repost(dry_run):
    root = get_ui_tree()
    items = find_repost_grid_items(root)
    if not items:
        return False
    # Trie par position (haut-gauche d'abord) pour toujours prendre la
    # première vignette de la grille, peu importe l'ordre du dump.
    items.sort(key=lambda n: bounds_center(n.get("bounds"))[::-1])
    x, y = bounds_center(items[0].get("bounds"))
    print("Ouverture de la première vidéo repostée...")
    tap(x, y, dry_run)
    wait(DELAY_AFTER_TAP_VIDEO)
    pause_video(dry_run)
    wait(DELAY_AFTER_PAUSE)
    return True


def delete_current_repost(dry_run, root=None):
    """Depuis l'écran vidéo courant : Partager -> Delete repost.
    Si `root` est fourni (dump déjà fait par l'appelant), on essaie de le
    réutiliser au lieu de refaire un dump inutile."""
    if root is None or (not dry_run and not is_on_video_screen(root)):
        root = wait_for_video_screen(dry_run)
    if not dry_run and not is_on_video_screen(root):
        print("  ! La vidéo ne s'est pas ouverte (toujours sur la page profil).")
        save_debug_dump("video_not_opened")
        return False

    # essai 1 : content-desc précis (évite de matcher le bouton "Share"
    # du profil lui-même, qui a un content-desc trop générique)
    share_btn = find_first_by_content_desc_any_prefix(
        root, ["Share video", "Share photo", "Share post"]
    )
    # essai 2 : resource-id en dernier recours seulement
    if share_btn is None:
        share_btn = find_first(root, **{"resource-id": SHARE_BUTTON_RESOURCE_ID})
    if share_btn is None:
        print("  ! Bouton 'Partager' introuvable.")
        save_debug_dump("share_not_found")
        return False
    x, y = bounds_center(share_btn.get("bounds"))
    print("Ouverture du panneau de partage...")
    tap(x, y, dry_run)
    wait(DELAY_AFTER_TAP_SHARE)

    root = get_ui_tree()
    delete_btn = find_first(root, **{"content-desc": "Delete repost"})
    if delete_btn is None:
        print("  ! Bouton 'Delete repost' introuvable (vidéo peut-être déjà non-repostée).")
        save_debug_dump("delete_not_found")
        return False
    x, y = bounds_center(delete_btn.get("bounds"))
    print("Suppression du repost...")
    tap(x, y, dry_run)
    wait(DELAY_AFTER_DELETE)
    return True


def run_fast_loop(max_count):
    """Boucle sans aucun dump : tape sur des coordonnées fixes. Plus rapide,
    mais aveugle -- aucune vérification, s'arrête seulement à `max_count`."""
    count = 0
    while count < max_count:
        print(f"[fast] Partager -> Delete repost (repost {count + 1}/{max_count})")
        tap(FAST_SHARE_X, FAST_SHARE_Y, dry_run=False)
        time.sleep(FAST_DELAY_AFTER_TAP_SHARE)
        tap(FAST_DELETE_X, FAST_DELETE_Y, dry_run=False)
        time.sleep(FAST_DELAY_AFTER_DELETE)
        count += 1

        if count >= max_count:
            break

        swipe_up(dry_run=False)
        time.sleep(FAST_DELAY_AFTER_SWIPE)
        pause_video(dry_run=False)
        time.sleep(FAST_DELAY_AFTER_PAUSE)

    print(f"[fast] Fini. Total supprimé : {count}")


def main():
    parser = argparse.ArgumentParser(description="Supprime les reposts TikTok un par un via ADB.")
    parser.add_argument("--max", type=int, default=None, help="Nombre max de reposts à supprimer")
    parser.add_argument("--dry-run", action="store_true", help="Simule sans taper sur le téléphone")
    parser.add_argument(
        "--fast", action="store_true",
        help="Mode aveugle sans dump (coordonnées fixes) -- nécessite --max, pas de détection de fin de liste",
    )
    args = parser.parse_args()

    if args.fast and args.max is None:
        parser.error("--fast nécessite --max (impossible de détecter la fin de liste sans dump)")

    check_device_connected()

    if args.fast:
        print("Ouverture de la première vidéo repostée (mode rapide)...")
        if not open_first_repost(args.dry_run):
            print("Aucun repost trouvé dans la grille. Rien à faire.")
            return
        run_fast_loop(args.max)
        return

    if not open_first_repost(args.dry_run):
        print("Aucun repost trouvé dans la grille. Rien à faire.")
        return

    count = 0
    previous_fingerprint = None
    pending_root = None  # dump déjà fait (post-swipe), à réutiliser si possible

    while args.max is None or count < args.max:
        deleted = delete_current_repost(args.dry_run, root=pending_root)
        if not deleted:
            print("Impossible de supprimer cette vidéo, arrêt.")
            break

        count += 1
        print(f"--- Reposts supprimés : {count} ---\n")

        # Swipe vers la vidéo repostée suivante
        swipe_up(args.dry_run)
        wait(DELAY_AFTER_SWIPE)
        pause_video(args.dry_run)
        wait(DELAY_AFTER_PAUSE)

        root = get_ui_tree()
        pending_root = root  # réutilisé au prochain tour, évite un dump en double
        new_fingerprint = video_fingerprint(root)

        if args.dry_run:
            # en dry-run rien ne bouge réellement à l'écran, on ne peut
            # pas se fier au fingerprint pour s'arrêter
            continue

        if new_fingerprint == previous_fingerprint or new_fingerprint == "":
            print("Le swipe n'a pas changé de vidéo -> fin de la liste des reposts.")
            break

        previous_fingerprint = new_fingerprint

    print(f"Fini. Total supprimé : {count}")


if __name__ == "__main__":
    main()