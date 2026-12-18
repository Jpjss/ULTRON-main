"""Isolated, read-only Windows console probe. Only the percentage leaves this process."""
import re
import sys


def percentage(rows):
    for row in reversed(rows):
        line = row.strip()
        if not line:
            continue
        match = re.fullmatch(r"(?:verificação|verification)\s+(100|[0-9]{1,2})\s*%\s*(?:concluída|complete)\.?", line, re.I)
        return int(match[1]) if match else None
    return None


def probe(pid):
    import win32console as console
    try:
        console.FreeConsole()
    except console.error:
        pass
    console.AttachConsole(pid)
    screen = console.GetStdHandle(console.STD_OUTPUT_HANDLE)
    info = screen.GetConsoleScreenBufferInfo()
    y = info["CursorPosition"].Y
    width = info["Size"].X
    return percentage([screen.ReadConsoleOutputCharacter(width, console.PyCOORDType(0, i))
                       for i in range(max(0, y - 2), y + 1)])


if __name__ == "__main__":
    try:
        value = probe(int(sys.argv[1]))
    except Exception:
        value = None
    sys.exit(101 if value is None else value)
