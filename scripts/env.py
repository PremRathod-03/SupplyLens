from pathlib import Path
from secrets import token_hex
from os import open as os_open, O_WRONLY, O_CREAT, O_EXCL, fdopen

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text()
for key in ("POSTGRES_PASSWORD", "NEO4J_PASSWORD"):
    template = template.replace(key + "=\n", key + "=" + token_hex(24) + "\n")
try:
    descriptor = os_open(root / ".env", O_WRONLY | O_CREAT | O_EXCL, 0o600)
except FileExistsError:
    pass
else:
    with fdopen(descriptor, "w") as stream:
        stream.write(template)
