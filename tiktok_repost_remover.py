import subprocess
import time
import re
import random
import argparse
import xml.etree.ElementTree as ET
from pathlib import Path

ADB_PATH = "adb"  # replace with the full path if adb is not in PATH
PACKAGE = "com.zhiliaoapp.musically"
REMOTE_DUMP = "/sdcard/window_dump.xml"
LOCAL_DUMP = Path("dump.xml")
DEBUG_DIR = Path("debug_dumps")
SHARE_BUTTON_RESOURCE_ID = f"{PACKAGE}:id/g65"

# Swipe coordinates (upwards = next video), calibrated for a
# 720x1600 resolution. If your screen has a different resolution,
# adjust these values proportionally (or check with `adb shell wm size`).
SWIPE_X = 300
SWIPE_Y_START = 1200
SWIPE_Y_END = 350
SWIPE_DURATION_MS = 300

# Position used to pause the video (tap in the center, away from the
# right-side icons and caption) — prevents the uiautomator
# "could not get idle state" error caused by a looping video.
PAUSE_X = 300
PAUSE_Y = 700

DELAY_AFTER_TAP_VIDEO = (0.6, 0.9)
DELAY_AFTER_PAUSE = (0.4, 0.6)
DELAY_AFTER_TAP_SHARE = (0.6, 1.0)
DELAY_AFTER_DELETE = (0.7, 1.1)
DELAY_AFTER_SWIPE = (0.6, 0.9)


def run_adb(*args, check=True, timeout=15):
    try:
        result = subprocess.run(
            [ADB_PATH, *args], capture_output=True, text=True, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            f"ADB command blocked for more than {timeout}s: {args}\n"
            "-> Make sure the phone screen is on/unlocked, "
            "and that the USB cable is properly connected."
        )
    if check and result.returncode != 0:
        raise RuntimeError(f"ADB command failed: {args}\n{result.stderr}")
    return result


def check_device_connected():
    result = run_adb("devices")
    lines = [l for l in result.stdout.splitlines()[1:] if l.strip()]
    connected = [l for l in lines if l.endswith("device")]
    if not connected:
        raise RuntimeError(
            "No device connected (or device is 'unauthorized'). "
            "Check `adb devices` and authorize USB debugging on your phone."
        )


def get_ui_tree():
    dump_result = run_adb("shell", "uiautomator", "dump", REMOTE_DUMP)
    if dump_result.stderr.strip() or "ERROR" in dump_result.stdout:
        print(
            f"  (uiautomator warning: "
            f"{dump_result.stdout.strip()} {dump_result.stderr.strip()})"
        )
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
    return [
        n for n in root.iter("node")
        if all(n.get(k) == v for k, v in attrs.items())
    ]


def tap(x, y, dry_run):
    print(f"  tap({x}, {y})")
    if not dry_run:
        run_adb("shell", "input", "tap", str(x), str(y))


def swipe_up(dry_run):
    print(
        f"  swipe({SWIPE_X},{SWIPE_Y_START}) "
        f"-> ({SWIPE_X},{SWIPE_Y_END})"
    )
    if not dry_run:
        run_adb(
            "shell", "input", "swipe",
            str(SWIPE_X),
            str(SWIPE_Y_START),
            str(SWIPE_X),
            str(SWIPE_Y_END),
            str(SWIPE_DURATION_MS),
        )


def pause_video(dry_run):
    """Tap the center of the screen to pause the video —
    prevents the uiautomator 'could not get idle state'
    error caused by autoplay."""
    tap(PAUSE_X, PAUSE_Y, dry_run)


def wait(delay_range):
    time.sleep(random.uniform(*delay_range))


def save_debug_dump(label):
    DEBUG_DIR.mkdir(exist_ok=True)
    dest = DEBUG_DIR / f"{label}_{int(time.time())}.xml"
    dest.write_bytes(LOCAL_DUMP.read_bytes())
    print(
        f"  (dump saved to {dest} — send this file if the problem persists)"
    )


def find_first_by_content_desc_any_prefix(root, prefixes):
    for node in root.iter("node"):
        cd = node.get("content-desc", "")
        if any(cd.startswith(p) for p in prefixes):
            return node
    return None


def is_on_video_screen(root):
    """Returns True if the current screen appears to be the
    full-screen video view (rather than the profile page)."""
    back_btn = find_first(
        root,
        **{"resource-id": f"{PACKAGE}:id/bry"}
    )
    return back_btn is not None


def wait_for_video_screen(dry_run, attempts=3, delay=0.6):
    """Wait until the video screen is properly displayed.
    Useful because loading can take longer than the fixed delay."""
    if dry_run:
        return get_ui_tree()

    for i in range(attempts):
        root = get_ui_tree()

        if is_on_video_screen(root):
            return root

        print(
            f"  (video screen not loaded yet, "
            f"retrying {i + 1}/{attempts}...)"
        )
        time.sleep(delay)

    return root  # last attempt, even if it fails later with a clear message


def video_fingerprint(root):
    """Approximate identifier of the currently displayed video,
    used to detect whether a swipe actually changed the video."""
    desc = find_first(
        root,
        **{"resource-id": f"{PACKAGE}:id/desc"}
    )
    title = find_first(
        root,
        **{"resource-id": f"{PACKAGE}:id/title"}
    )

    parts = []

    if desc is not None:
        parts.append(desc.get("text", ""))

    if title is not None:
        parts.append(title.get("text", ""))

    return "|".join(parts)


def open_first_repost(dry_run):
    root = get_ui_tree()

    items = find_all(
        root,
        **{"resource-id": f"{PACKAGE}:id/f0t"}
    )

    if not items:
        return False

    x, y = bounds_center(items[0].get("bounds"))

    print("Opening the first reposted video...")
    tap(x, y, dry_run)

    wait(DELAY_AFTER_TAP_VIDEO)
    pause_video(dry_run)
    wait(DELAY_AFTER_PAUSE)

    return True


def delete_current_repost(dry_run):
    """From the current video screen:
    Share -> Delete repost."""
    root = wait_for_video_screen(dry_run)

    if not dry_run and not is_on_video_screen(root):
        print(
            "  ! The video did not open "
            "(still on the profile page)."
        )
        save_debug_dump("video_not_opened")
        return False

    # Attempt 1: precise content-desc matching
    # (avoids matching the profile's "Share" button,
    # which has a generic content-desc)
    share_btn = find_first_by_content_desc_any_prefix(
        root,
        ["Share video", "Share photo", "Share post"]
    )

    # Attempt 2: resource-id as a last resort
    if share_btn is None:
        share_btn = find_first(
            root,
            **{"resource-id": SHARE_BUTTON_RESOURCE_ID}
        )

    if share_btn is None:
        print("  ! 'Share' button not found.")
        save_debug_dump("share_not_found")
        return False

    x, y = bounds_center(share_btn.get("bounds"))

    print("Opening the share panel...")
    tap(x, y, dry_run)
    wait(DELAY_AFTER_TAP_SHARE)

    root = get_ui_tree()

    delete_btn = find_first(
        root,
        **{"content-desc": "Delete repost"}
    )

    if delete_btn is None:
        print(
            "  ! 'Delete repost' button not found "
            "(the video may already have been unreposted)."
        )
        save_debug_dump("delete_not_found")
        return False

    x, y = bounds_center(delete_btn.get("bounds"))

    print("Deleting repost...")
    tap(x, y, dry_run)
    wait(DELAY_AFTER_DELETE)

    return True


def main():
    parser = argparse.ArgumentParser(
        description="Remove TikTok reposts one by one via ADB."
    )

    parser.add_argument(
        "--max",
        type=int,
        default=None,
        help="Maximum number of reposts to remove"
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the process without interacting with the phone"
    )

    args = parser.parse_args()

    check_device_connected()

    if not open_first_repost(args.dry_run):
        print("No reposts found in the grid. Nothing to do.")
        return

    count = 0
    previous_fingerprint = None

    while args.max is None or count < args.max:
        deleted = delete_current_repost(args.dry_run)

        if not deleted:
            print("Unable to delete this video. Stopping.")
            break

        count += 1
        print(f"--- Reposts removed: {count} ---\n")

        # Swipe to the next reposted video
        swipe_up(args.dry_run)
        wait(DELAY_AFTER_SWIPE)

        pause_video(args.dry_run)
        wait(DELAY_AFTER_PAUSE)

        root = get_ui_tree()
        new_fingerprint = video_fingerprint(root)

        if args.dry_run:
            # In dry-run mode, nothing actually changes on screen,
            # so we cannot rely on the fingerprint to stop the process.
            continue

        if (
            new_fingerprint == previous_fingerprint
            or new_fingerprint == ""
        ):
            print(
                "The swipe did not change the video "
                "-> reached the end of the repost list."
            )
            break

        previous_fingerprint = new_fingerprint

    print(f"Done. Total reposts removed: {count}")


if __name__ == "__main__":
    main()