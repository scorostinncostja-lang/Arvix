#!/usr/bin/env python3
"""Launch the installed PWA using a one-use pairing link fetched over SSH."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvix.remote import run_remote


def main():
    output = run_remote('arvix_cli.py', ['app-link'], '', timeout=25) or ''
    links = [line.strip() for line in output.splitlines() if line.strip().startswith('https://')]
    browser = shutil.which('chromium') or shutil.which('google-chrome')
    if not links or not browser:
        if shutil.which('notify-send'):
            subprocess.run(['notify-send', 'Arvix', 'Не удалось открыть приложение: проверь интернет и наличие Chromium.'], check=False)
        raise SystemExit(1)
    os.execv(browser, [browser, '--app=' + links[-1]])


if __name__ == '__main__':
    main()
