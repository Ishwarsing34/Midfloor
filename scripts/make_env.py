"""Create .env from .env.example, filling in the three internal secrets."""
import base64, os, pathlib, secrets

root = pathlib.Path(__file__).resolve().parent.parent
target = root / ".env"
text = (target if target.exists() else root / ".env.example").read_text(encoding="utf-8")
values = {
    "SESSION_SECRET": secrets.token_urlsafe(32),
    "AGENT_SERVICE_TOKEN": secrets.token_urlsafe(32),
    "KEY_ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(),
}
lines = []
for line in text.splitlines():
    name, sep, value = line.partition("=")
    if sep and name in values and not value.strip():
        line = f"{name}={values[name]}"
    lines.append(line)
target.write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"wrote {target}")
