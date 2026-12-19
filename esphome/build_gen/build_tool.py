"""Tiny cross-platform build steps invoked from the generated ninja file.

Plain script (not ``python -m``): it runs from ninja with whatever Python
started esphome and must not depend on the package being importable.

Subcommands:
    ar <ar-binary> <archive> <rspfile>   remove stale archive, then ``ar rcs``
    copy <src> <dst>                     copy a file
    link_word_data <auto|dram> <map> -- <link command...>
                                         PROTOTYPE (ESP8266): link with the word data
                                         in IRAM, relink with it in DRAM on overflow

The ar rspfile carries one object path per line (the generating rule must
use ``$in_newline``, never ``$in``).
"""

from pathlib import Path
import re
import shutil
import subprocess
import sys


def _read_rspfile(rspfile: str) -> list[str]:
    r"""The object paths listed in ``rspfile``, unquoted.

    GNU ar treats backslashes in response files as escapes (corrupts
    Windows paths), so the caller expands the list into argv; strip the
    simple surrounding quote ninja adds to special paths, then undo
    ninja's POSIX escape for an embedded quote ('a'\\''b.o' -> a'b.o).
    """
    return [
        line[1:-1].replace("'\\''", "'")
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "'\""
        else line
        for line in Path(rspfile).read_text(encoding="utf-8").splitlines()
        if line
    ]


def _run_ar(ar: str, archive: str, rspfile: str) -> int:
    # Remove first: ``ar rcs`` replaces members but never drops ones whose
    # source was removed from the build, which would leak stale objects.
    Path(archive).unlink(missing_ok=True)
    objects = _read_rspfile(rspfile)
    if not objects:
        # An empty archive would "succeed" here and fail far away at link
        print(f"ar: no objects listed in {rspfile} for {archive}", file=sys.stderr)
        return 1
    # Batch by argv length: expanding the rspfile gives back the Windows
    # 32767-char command-line limit it existed to avoid. "rcs" creates,
    # "qs" appends; the s keeps the symbol index explicit on every ar.
    op = "rcs"
    ok = False
    try:
        while objects:
            batch = [objects.pop(0)]
            batch_len = len(batch[0])
            while objects and batch_len + len(objects[0]) < 25000:
                batch_len += len(objects[0]) + 1
                batch.append(objects.pop(0))
            rc = subprocess.run(
                [ar, op, archive, *batch], check=False, close_fds=False
            ).returncode
            if rc != 0:
                return rc
            op = "qs"
        ok = True
        return 0
    finally:
        if not ok:
            # Any failure (bad exit, missing ar binary, interrupt) must not
            # leave a truncated archive behind
            Path(archive).unlink(missing_ok=True)


def _run_copy(src: str, dst: str) -> int:
    try:
        shutil.copyfile(src, dst)
    except OSError as err:
        # Never leave a partially written output (e.g. a firmware image);
        # SameFileError means dst IS src, where unlinking destroys the input
        if not isinstance(err, shutil.SameFileError):
            Path(dst).unlink(missing_ok=True)
        print(f"copy: {src} -> {dst} failed: {err}", file=sys.stderr)
        return 1
    return 0


_IRAM_REGION = "iram1_0_seg"
_USAGE_RE = re.compile(
    r"^\s*(\w+_seg):\s+(\d+) ([KMG]?B)\s+(\d+) ([KMG]?B)\s+[\d.]+%$", re.MULTILINE
)
_UNITS = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3}
_WORD_DATA_MAP_RE = re.compile(
    r"^ \.iram\.word_data\s*\n?\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)", re.MULTILINE
)


def _run_link_word_data(mode: str, map_file: str, cmd: list[str]) -> int:
    def link(kind: str) -> tuple[int, str]:
        argv = [cmd[0], f"-Lld/word_{kind}", "-Wl,--print-memory-usage", *cmd[1:]]
        proc = subprocess.run(
            argv, capture_output=True, text=True, errors="replace", check=False
        )
        return proc.returncode, proc.stdout + proc.stderr

    kind = "dram" if mode == "dram" else "iram"
    rc, out = link(kind)
    overflow = rc != 0 and kind == "iram" and _IRAM_REGION in out
    if overflow:
        kind = "dram"
        rc, out = link(kind)
    usage = {
        m.group(1): (
            int(m.group(2)) * _UNITS[m.group(3)],
            int(m.group(4)) * _UNITS[m.group(5)],
        )
        for m in _USAGE_RE.finditer(out)
    }
    # Keep ld's other output; drop the memory-usage table it was asked for
    for line in out.splitlines():
        if not (_USAGE_RE.match(line) or line.startswith("Memory region")):
            print(line)
    if rc != 0:
        return rc
    try:
        map_text = Path(map_file).read_text(encoding="utf-8", errors="replace")
    except OSError:
        map_text = ""
    size = sum(int(m.group(2), 16) for m in _WORD_DATA_MAP_RE.finditer(map_text))
    used, total = usage.get(_IRAM_REGION, (0, 0))
    if kind == "iram":
        print(f"ESP8266 word data: moved {size} B to IRAM (IRAM {used}/{total})")
    else:
        why = "IRAM overflowed" if overflow else "DRAM forced"
        print(f"ESP8266 word data: kept {size} B in DRAM ({why}, IRAM {used}/{total})")
    return 0


# mode -> (handler, expected operand count); surplus argv means a
# mis-specified ninja rule and must error, not silently drop operands
_MODES = {"ar": (_run_ar, 3), "copy": (_run_copy, 2)}


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "link_word_data":
        args = sys.argv[2:]
        if len(args) < 4 or args[2] != "--":
            print("build_tool link_word_data: bad arguments", file=sys.stderr)
            return 1
        return _run_link_word_data(args[0], args[1], args[3:])
    if entry := _MODES.get(mode):
        handler, argc = entry
        args = sys.argv[2:]
        if len(args) != argc:
            print(
                f"build_tool {mode}: expected {argc} arguments, got {len(args)}",
                file=sys.stderr,
            )
            return 1
        return handler(*args)
    print(f"unknown build_tool mode: {mode}", file=sys.stderr)
    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
