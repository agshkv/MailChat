from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from server.mail_transport import compose, parse

with TemporaryDirectory() as tmp:
    path = Path(tmp) / 'letter'
    a, b = 'test-a@mail.ru', 'test-b@ya.ru'
    path.write_bytes(compose(a, b, 'Привет 🌊\nHello').as_bytes())
    subprocess.run(['./native-check', str(path)], check=True)
    raw = path.read_bytes()
    assert parse(raw, a).body == 'Ответ 🌊\nOK'
    assert parse(raw, b, outgoing=True).recipient == a
