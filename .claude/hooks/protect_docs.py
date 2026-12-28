"""PreToolUse-хук: запрещает перезаписывать проектные документы целиком (Write).

Точечные правки (Edit) не затрагиваются. Код выхода 2 блокирует вызов инструмента.
"""
import json
import os
import sys

PROTECTED = {"01_brd.md", "02_srs.md", "03_architecture_adr.md"}


def block(message: str) -> None:
    sys.stderr.buffer.write(message.encode("utf-8"))
    sys.exit(2)


try:
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    path = data["tool_input"]["file_path"]
except (ValueError, KeyError, TypeError):
    block("Хук protect_docs не смог разобрать вызов, запись отклонена.")

parts = path.replace("\\", "/").lower().split("/")
if len(parts) >= 2 and parts[-2] == "docs" and parts[-1] in PROTECTED and os.path.exists(path):
    block(f"Перезапись {parts[-1]} целиком запрещена. Используй Edit для точечной правки.")
