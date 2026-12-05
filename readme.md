## Now it's broken because of a TikTok update, but I'm leaving it there

# TikTok Repost Remover

Automatically removes all your TikTok reposts, one by one.

## Requirements

* **ADB** installed and added to your **PATH**
  (included with Android Studio in `platform-tools/`, or available as a standalone download from the Android website)
* Phone connected via USB, with **USB debugging** enabled in **Developer Options** and authorized

## Before Running

On your phone: open TikTok → your profile → the reposts tab (⇄ icon), and leave the repost grid displayed on screen.

## Usage

```bash
python tiktok_repost_remover.py              # removes all reposts
python tiktok_repost_remover.py --max 5      # limits the number of removals to 5
python tiktok_repost_remover.py --dry-run    # simulates the process without interacting with the phone

python tiktok_repost_remover.py --fast --max 5
```
