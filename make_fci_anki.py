import argparse
import csv
import html
import os
import random
import re
from pathlib import Path
from typing import Dict, List, Tuple

import requests
import genanki


EN_CSV_URL = "https://raw.githubusercontent.com/paiv/fci-breeds/refs/heads/main/fci-breeds.csv"
FR_CSV_URL = "https://raw.githubusercontent.com/paiv/fci-breeds/refs/heads/main/fci-breeds-fr.csv"


def download_text(url: str, timeout: int = 60) -> str:
    r = requests.get(url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.text


def parse_csv_text(csv_text: str) -> List[Dict[str, str]]:
    csv_text = csv_text.replace("\r\n", "\n").replace("\r", "\n")
    reader = csv.DictReader(csv_text.splitlines())
    return list(reader)


def index_by_id(rows: List[Dict[str, str]]) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    for row in rows:
        rid = (row.get("id") or "").strip()
        if rid:
            out[rid] = row
    return out


def safe_filename(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE)
    name = re.sub(r"_+", "_", name).strip("_")
    return name or "image"


def guess_ext_from_url(url: str) -> str:
    m = re.search(r"\.(jpg|jpeg|png|webp|gif)(?:\?|$)", url, flags=re.IGNORECASE)
    if m:
        return "." + m.group(1).lower().replace("jpeg", "jpg")
    return ".jpg"


def download_file(url: str, dest: Path, timeout: int = 60) -> bool:
    try:
        r = requests.get(url, stream=True, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 64):
                if chunk:
                    f.write(chunk)
        tmp.replace(dest)
        return True
    except Exception as e:
        print(f"[WARN] Failed to download {url} -> {dest.name}: {e}")
        return False


def expected_image_filename(rid: str, en_name: str, img_url: str) -> str:
    base = safe_filename(f"{rid}_{en_name}")
    ext = guess_ext_from_url(img_url) if img_url else ".jpg"
    return base + ext


def write_missing_no_url_report(
    out_path: Path,
    rows: List[Dict[str, str]],
    fr_by_id: Dict[str, Dict[str, str]],
) -> int:
    """
    Breeds that have no image URL in EN CSV (so nothing to download).
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "name_en", "name_fr", "group_fr", "country_fr"])
        for r in rows:
            rid = (r.get("id") or "").strip()
            if not rid:
                continue
            img_url = (r.get("image") or "").strip()
            if img_url:
                continue
            en_name = (r.get("name") or "").strip()
            fr = fr_by_id.get(rid, {})
            w.writerow([
                rid,
                en_name,
                (fr.get("name") or "").strip(),
                (fr.get("group") or "").strip(),
                (fr.get("country") or "").strip(),
            ])
            count += 1
    return count


def write_manifest(
    out_path: Path,
    en_rows: List[Dict[str, str]],
    fr_by_id: Dict[str, Dict[str, str]],
) -> int:
    """
    Manifest for manual image placement: shows expected filename for each breed.
    If EN has image URL, expected filename uses the URL extension.
    If EN has no image URL, extension defaults to .jpg.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "name_en", "name_fr", "image_url_en", "expected_filename"])
        for r in en_rows:
            rid = (r.get("id") or "").strip()
            if not rid:
                continue
            en_name = (r.get("name") or "").strip()
            img_url = (r.get("image") or "").strip()
            fr = fr_by_id.get(rid, {})
            fn = expected_image_filename(rid, en_name, img_url)
            w.writerow([rid, en_name, (fr.get("name") or "").strip(), img_url, fn])
            count += 1
    return count


def download_images(
    en_rows: List[Dict[str, str]],
    media_dir: Path,
    redownload: bool,
    min_bytes: int,
) -> Tuple[int, int, int]:
    """
    Returns: (downloaded_count, reused_count, failed_count)
    """
    media_dir.mkdir(parents=True, exist_ok=True)

    downloaded = 0
    reused = 0
    failed = 0

    for r in en_rows:
        rid = (r.get("id") or "").strip()
        if not rid:
            continue

        en_name = (r.get("name") or "").strip()
        img_url = (r.get("image") or "").strip()
        if not img_url:
            continue  # nothing to download (reported separately)

        fn = expected_image_filename(rid, en_name, img_url)
        img_path = media_dir / fn

        needs_download = redownload or (not img_path.exists()) or (img_path.stat().st_size < min_bytes)

        if not needs_download:
            reused += 1
            continue

        ok = download_file(img_url, img_path)
        if ok and img_path.exists() and img_path.stat().st_size >= min_bytes:
            downloaded += 1
        else:
            failed += 1

    return downloaded, reused, failed


def build_anki(
    en_rows: List[Dict[str, str]],
    fr_by_id: Dict[str, Dict[str, str]],
    media_dir: Path,
    out_apkg: Path,
    deck_name: str,
    min_bytes: int,
) -> Tuple[int, int]:
    """
    Builds deck using images found in media_dir with the expected filenames.
    Cards are created only when the image file exists (and is >= min_bytes).
    Returns: (made, skipped)
    """
    model_id = random.randrange(1 << 30, 1 << 31)
    deck_id = random.randrange(1 << 30, 1 << 31)

    model = genanki.Model(
        model_id,
        "FCI Image → FR/EN + Groupe/Pays (FR)",
        fields=[{"name": "Front"}, {"name": "Back"}],
        templates=[
            {"name": "Card 1", "qfmt": "{{Front}}", "afmt": "{{Front}}<hr id='answer'>{{Back}}"}
        ],
        css="""
.card { font-family: arial; font-size: 20px; text-align: center; color: black; background-color: white; }
img { max-width: 100%; height: auto; border-radius: 10px; }
.back { text-align: left; font-size: 18px; line-height: 1.35; }
.small { font-size: 14px; opacity: 0.85; }
""",
    )

    deck = genanki.Deck(deck_id, deck_name)
    media_files: List[str] = []

    made = 0
    skipped = 0

    for en in en_rows:
        rid = (en.get("id") or "").strip()
        if not rid:
            continue

        en_name = (en.get("name") or "").strip()
        img_url = (en.get("image") or "").strip()
        fn = expected_image_filename(rid, en_name, img_url)

        img_path = media_dir / fn
        if (not img_path.exists()) or (img_path.stat().st_size < min_bytes):
            skipped += 1
            continue

        fr = fr_by_id.get(rid, {})
        fr_name = (fr.get("name") or "").strip() or "(nom FR manquant)"
        fr_group = (fr.get("group") or "").strip() or "(groupe FR manquant)"
        fr_country = (fr.get("country") or "").strip() or "(pays FR manquant)"

        media_files.append(str(img_path))

        front_html = f"<img src='{html.escape(fn)}'>"
        back_html = (
            "<div class='back'>"
            f"<div><b>FR</b> : {html.escape(fr_name)}</div>"
            f"<div><b>EN</b> : {html.escape(en_name)}</div>"
            "<br>"
            f"<div><b>Groupe (FR)</b> : {html.escape(fr_group)}</div>"
            f"<div><b>Pays (FR)</b> : {html.escape(fr_country)}</div>"
            f"<div class='small'>FCI id: {html.escape(rid)}</div>"
            "</div>"
        )

        deck.add_note(genanki.Note(model=model, fields=[front_html, back_html]))
        made += 1

    pkg = genanki.Package(deck)
    pkg.media_files = media_files
    out_apkg.parent.mkdir(parents=True, exist_ok=True)
    pkg.write_to_file(str(out_apkg))

    return made, skipped


def main() -> int:
    p = argparse.ArgumentParser(description="Build Anki flashcards from paiv/fci-breeds CSVs.")
    p.add_argument("--out", default="out", help="Output folder (default: out)")
    p.add_argument("--deck-name", default="FCI Breeds (Image → FR/EN)", help="Anki deck name")

    # Mode flags
    p.add_argument("--download-images", action="store_true", help="Only download/cache images (no Anki deck).")
    p.add_argument("--build-deck", action="store_true", help="Only build Anki deck (no downloads).")

    # Download behavior
    p.add_argument("--redownload", action="store_true", help="Force re-download images even if present.")
    p.add_argument("--min-bytes", type=int, default=5000, help="Treat smaller files as broken and re-download/skip.")

    args = p.parse_args()

    out_dir = Path(args.out)
    media_dir = out_dir / "media"
    out_apkg = out_dir / "fci_breeds_flashcards.apkg"

    # Default behavior: do both if user didn’t pick a mode explicitly
    do_download = args.download_images
    do_build = args.build_deck
    if not do_download and not do_build:
        do_download = True
        do_build = True

    print("[INFO] Downloading CSVs...")
    en_text = download_text(EN_CSV_URL)
    fr_text = download_text(FR_CSV_URL)

    print("[INFO] Parsing CSVs...")
    en_rows = parse_csv_text(en_text)
    fr_rows = parse_csv_text(fr_text)
    fr_by_id = index_by_id(fr_rows)

    if not en_rows:
        print("[ERROR] English CSV parsed as empty. Aborting.")
        return 2

    # Reports (always generated)
    missing_no_url_path = out_dir / "reports" / "breeds_missing_image_url.csv"
    manifest_path = out_dir / "reports" / "image_manifest.csv"

    missing_count = write_missing_no_url_report(missing_no_url_path, en_rows, fr_by_id)
    manifest_count = write_manifest(manifest_path, en_rows, fr_by_id)

    print(f"[INFO] Wrote report (no image URL): {missing_no_url_path} ({missing_count} breeds)")
    print(f"[INFO] Wrote manifest: {manifest_path} ({manifest_count} rows)")

    if do_download:
        print("[INFO] Downloading/caching images (from EN CSV)...")
        downloaded, reused, failed = download_images(
            en_rows=en_rows,
            media_dir=media_dir,
            redownload=args.redownload,
            min_bytes=args.min_bytes,
        )
        print(f"[INFO] Images downloaded: {downloaded} | reused: {reused} | failed: {failed}")
        print(f"[INFO] Media folder: {media_dir.resolve()}")

    if do_build:
        print("[INFO] Building Anki deck from cached/manual images...")
        made, skipped = build_anki(
            en_rows=en_rows,
            fr_by_id=fr_by_id,
            media_dir=media_dir,
            out_apkg=out_apkg,
            deck_name=args.deck_name,
            min_bytes=args.min_bytes,
        )
        print(f"[DONE] Cards created: {made} | skipped (missing/broken image): {skipped}")
        print(f"[DONE] Anki package: {out_apkg.resolve()}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
