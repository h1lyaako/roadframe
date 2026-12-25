"""Standalone desktop batch utility for Roadframe: scans a folder, exports MP4 clips and a report."""
import argparse
import json
import re
import shutil
import time
from pathlib import Path

from analysis import analyze, video_info
from archive_scan import scan_archive
from server import transcode

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".avi"}


def natural_key(path: Path):
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", str(path))]


def clip_bounds(moment: float, duration: float, before: float, after: float) -> tuple[float, float]:
    end = min(duration, moment + after)
    start = min(max(0.0, moment - before), max(0.0, end - 1.0))
    return round(start, 3), round(end, 3)


def merged_review_seconds(duration: float, events: list[dict], before: float, after: float) -> float:
    if not events:
        return 0.0
    intervals = []
    for ev in sorted(events, key=lambda item: item["time"]):
        start, end = clip_bounds(ev["time"], duration, before, after)
        if intervals and start <= intervals[-1][1]:
            intervals[-1] = (intervals[-1][0], max(intervals[-1][1], end))
        else:
            intervals.append((start, end))
    return round(sum(end - start for start, end in intervals), 2)


def format_clock(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def scan_folder(
    source_dir: Path,
    out_dir: Path | None = None,
    before: float = 3.0,
    after: float = 4.0,
    export_clips: bool = True,
) -> dict:
    source_dir = source_dir.resolve()
    files = sorted(
        (p for p in source_dir.rglob("*") if p.is_file() and p.suffix.lower() in VIDEO_EXTS),
        key=lambda p: natural_key(p.relative_to(source_dir)),
    )
    if not files:
        raise ValueError(f"В папке {source_dir} не найдено поддерживаемых видеофайлов.")

    clips_dir = None
    if out_dir is not None:
        out_dir = out_dir.resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        if export_clips:
            clips_dir = out_dir / "clips"
            clips_dir.mkdir(exist_ok=True)

    started = time.monotonic()
    records = []
    skipped = []
    total_duration = 0.0
    total_review = 0.0
    exported_count = 0

    for idx, path in enumerate(files, 1):
        rel = path.relative_to(source_dir).as_posix()
        try:
            info = video_info(path)
            duration = info.duration
            large = duration >= 120 or path.stat().st_size >= 100 * 1024**2
            t0 = time.monotonic()
            scan_meta = None
            if large:
                events, scan_meta = scan_archive(path, duration, lambda _p, _v: None)
            else:
                events = analyze(path, duration)
            proc_s = round(time.monotonic() - t0, 2)
            total_duration += duration
            total_review += merged_review_seconds(duration, events, before, after)

            item_events = []
            for ev_i, ev in enumerate(events, 1):
                start, end = clip_bounds(ev["time"], duration, before, after)
                entry = {
                    "time": ev["time"],
                    "signal": ev["signal"],
                    "clip_start": start,
                    "clip_end": end,
                }
                if clips_dir is not None:
                    safe_stem = re.sub(r"[^A-Za-z0-9А-Яа-яЁё_-]+", "_", path.stem)
                    clip_name = f"{idx:02d}-{safe_stem}-{ev_i:02d}-{ev['time']:.2f}s.mp4"
                    clip_path = clips_dir / clip_name
                    transcode(path, clip_path, (start, end))
                    entry["clip_file"] = f"clips/{clip_name}"
                    exported_count += 1
                item_events.append(entry)

            records.append(
                {
                    "file": rel,
                    "duration": round(duration, 2),
                    "mode": "indexed" if large else "detailed",
                    "processing_seconds": proc_s,
                    "events": item_events,
                    **({"scan": scan_meta} if scan_meta else {}),
                }
            )
            print(f"[{idx}/{len(files)}] {rel} ({format_clock(duration)}) -> отметок: {len(item_events)} ({proc_s:.1f} с)")
        except Exception as exc:
            skipped.append({"file": rel, "error": str(exc)})
            print(f"[{idx}/{len(files)}] {rel} -> пропущен ({exc})")

    total_events = sum(len(r["events"]) for r in records)
    saved_pct = round((1.0 - total_review / total_duration) * 100, 1) if total_events else None
    summary = {
        "source": str(source_dir),
        "files_processed": len(records),
        "files_skipped": len(skipped),
        "total_duration_seconds": round(total_duration, 2),
        "review_duration_seconds": round(total_review, 2),
        "saved_viewing_percent": saved_pct,
        "events_found": total_events,
        "clips_exported": exported_count,
        "elapsed_seconds": round(time.monotonic() - started, 2),
        "records": records,
        "skipped": skipped,
    }

    if out_dir is not None:
        (out_dir / "report.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = [
            "Дорожный кадр — отчёт пакетного анализа архива",
            "=" * 54,
            f"Папка:              {source_dir}",
            f"Обработано файлов:  {len(records)} (пропущено: {len(skipped)})",
            f"Длительность видео: {format_clock(total_duration)} ({total_duration:.1f} с)",
            f"Найдено эпизодов:   {total_events}",
            f"Длина отрывков:     {format_clock(total_review)} ({total_review:.1f} с)",
            f"Время анализа:      {summary['elapsed_seconds']:.1f} с",
            "",
            "Найденные эпизоды:",
        ]
        if total_events == 0:
            lines.append("  Отметок нет. Это не исключает ДТП. Проверьте оригиналы вручную."
                         if records else "  Не удалось проверить ни одной записи.")
        else:
            for r in records:
                for ev in r["events"]:
                    clip_note = f" -> {ev['clip_file']}" if "clip_file" in ev else ""
                    lines.append(
                        f"  • {r['file']} | {format_clock(ev['time'])} ({ev['time']:.2f} с) | {ev['signal']}{clip_note}"
                    )
        if skipped:
            lines.append("")
            lines.append("Пропущенные файлы:")
            for item in skipped:
                lines.append(f"  • {item['file']}: {item['error']}")
        (out_dir / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    return summary


def main():
    parser = argparse.ArgumentParser(
        description="Дорожный кадр — настольная утилита пакетного поиска ДТП в папке с видеорегистратора"
    )
    parser.add_argument("folder", type=Path, help="Папка с записями видеорегистратора")
    parser.add_argument("--out", type=Path, default=Path("roadframe-output"), help="Папка для отчёта и отрывков MP4")
    parser.add_argument("--before", type=float, default=3.0, help="Секунд до отметки (по умолчанию 3)")
    parser.add_argument("--after", type=float, default=4.0, help="Секунд после отметки (по умолчанию 4)")
    parser.add_argument("--no-export", action="store_true", help="Только отчёт без нарезки MP4")
    args = parser.parse_args()

    if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise SystemExit("Добавьте FFmpeg и FFprobe в PATH.")

    summary = scan_folder(
        args.folder,
        out_dir=args.out,
        before=max(0.0, args.before),
        after=max(1.0, args.after),
        export_clips=not args.no_export,
    )
    print(
        f"\nГотово: найдено {summary['events_found']} эпизод(ов), "
        f"пропущено файлов: {summary['files_skipped']}. "
        f"Отчёт сохранён в {args.out.resolve()}"
    )


if __name__ == "__main__":
    main()
