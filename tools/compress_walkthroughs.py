"""Compress silent CFR desktop recordings offline, preserving screen timing."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def run(*args, cwd=None):
    return subprocess.run(args, check=True, cwd=cwd, capture_output=True,
                          encoding='utf-8', errors='replace')


def probe(path):
    result = run('ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path))
    data = json.loads(result.stdout)
    streams = data['streams']
    if len(streams) != 1 or streams[0]['codec_type'] != 'video':
        raise ValueError(f'Expected one silent video stream in {path}')
    video = streams[0]
    video.setdefault('duration', data['format']['duration'])
    return video


def compress(source, folder, *, filename=None, subtitles=None):
    source, folder = Path(source).resolve(), Path(folder).resolve()
    filename = filename or source.with_suffix('.mp4').name
    if Path(filename).name != filename or not filename.lower().endswith('.mp4'):
        raise ValueError('Use a single MP4 file name.')
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / filename
    if dest.exists():
        raise FileExistsError(dest)
    meta = probe(source)
    fps = Fraction(meta['r_frame_rate'])
    if fps != Fraction(meta['avg_frame_rate']) or float(meta.get('start_time', '0')) != 0:
        raise ValueError(f'Use the original constant-rate recording for {source}')
    total = int(meta.get('nb_frames', round(Fraction(meta['duration']) * fps)))
    if total < 1 or fps <= 0:
        raise ValueError('Empty recording or invalid frame rate.')
    # Paint captions before duplicate detection so a change on a static page is retained.
    height = meta['height'] + (80 if subtitles else 0)
    prefix = f'pad=iw:{height}:0:0:color=0x181b1b,ass=captions.ass,' if subtitles else ''
    # Keep at least one frame per second, and reject even small local changes
    # such as a moving pointer or a line of new text as duplicates.
    threshold = f'mpdecimate=hi=448:lo=160:frac=0.03:max={max(1, int(fps)-1)}'
    with tempfile.TemporaryDirectory(dir=folder) as name:
        if subtitles:
            shutil.copyfile(subtitles, Path(name) / 'captions.ass')
        log = run('ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-threads', '2',
                  '-i', str(source), '-vf', prefix + threshold + ',showinfo', '-f', 'null', '-',
                  cwd=name).stderr
    pts = re.findall(r'Parsed_showinfo[^\n]*?\bn:\s*\d+\s+pts:\s*(-?\d+)', log)
    if not pts:
        raise RuntimeError(f'No frame timestamps detected in {source}')
    indices = {round(int(ts) * Fraction(meta['time_base']) * fps) for ts in pts}
    # Force the original last timestamp even when the end screen is static.
    indices.update((0, total - 1))
    if min(indices) != 0 or max(indices) != total - 1:
        raise ValueError(f'Unexpected timestamps in {source}')
    with tempfile.TemporaryDirectory(dir=folder) as name:
        if subtitles:
            shutil.copyfile(subtitles, Path(name) / 'captions.ass')
        filt = Path(name) / 'frames.txt'
        filt.write_text(prefix + "select='" + '+'.join(f'eq(n,{i})' for i in sorted(indices)) + "'",
                        encoding='ascii')
        tmp = Path(name) / 'video.mp4'
        run('ffmpeg', '-nostdin', '-v', 'error', '-threads', '2', '-i', str(source),
            '-/filter:v', str(filt), '-fps_mode', 'vfr', '-c:v', 'libx264', '-threads', '3',
            '-preset', 'slow', '-crf', '24', '-bf', '0', '-pix_fmt', 'yuv420p',
            '-movflags', '+faststart', str(tmp), cwd=name)
        new = probe(tmp)
        if (new['width'] != meta['width'] or new['height'] != height
                or abs(float(new['duration']) - float(meta['duration'])) > .001
                or int(new['nb_frames']) != len(indices)):
            raise ValueError(f'Frame, duration or dimension mismatch for {source}: {new["duration"]}, {new["nb_frames"]}, {len(indices)}')
        run('ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2',
            '-i', str(tmp), '-f', 'null', '-')
        if (not subtitles and source.suffix.lower() == '.mp4'
                and tmp.stat().st_size >= source.stat().st_size):
            print(f'Keep original {source.name} (no size benefit)', flush=True)
            return
        tmp.rename(dest)
    print(f'{source.name} {total} -> {len(indices)} frames, '
          f'{source.stat().st_size} -> {dest.stat().st_size} bytes', flush=True)
    return dest


@contextmanager
def record_page(browser, output, *, size, subtitles=None):
    """Record one Playwright page. Publish only the checked, compressed MP4 on success."""
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    if output.suffix.lower() != '.mp4':
        raise ValueError('Recording output must be an MP4.')
    with tempfile.TemporaryDirectory(prefix='shiye-capture-') as raw:
        ctx = browser.new_context(viewport=size, locale='zh-CN', record_video_dir=raw,
                                  record_video_size=size)
        try:
            page = ctx.new_page()
            capture = page.video
            yield page
        finally:
            ctx.close()
        compress(capture.path(), output.parent, filename=output.name, subtitles=subtitles)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources', nargs='+', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=3, choices=range(1, 9))
    args = parser.parse_args()
    if len({p.stem.casefold() for p in args.sources}) != len(args.sources):
        parser.error('Input file names must be unique.')
    args.output.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(lambda p: compress(p, args.output), args.sources))


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.stderr[-800:]) from exc
