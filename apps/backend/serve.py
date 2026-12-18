"""Локальный запуск с ключом из отдельного серверного файла."""

import argparse
import os
from pathlib import Path

from dotenv import dotenv_values
import uvicorn


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--limit", type=int, choices=range(1, 21),
                        help="Дополнительный лимит обращений за весь запуск")
    args = parser.parse_args()
    key = dotenv_values(args.key_file, interpolate=False, encoding="utf-8-sig").get("GIGACHAT4_API_KEY")
    if not key or not key.isascii() or any(c.isspace() for c in key):
        parser.error("Нужен GIGACHAT4_API_KEY без префикса Bearer")
    os.environ["GIGACHAT4_API_KEY"] = key
    if args.limit:
        os.environ["AI_RUN_LIMIT"] = str(args.limit)
    uvicorn.run("apps.backend.main:app", host="127.0.0.1", port=8031)
