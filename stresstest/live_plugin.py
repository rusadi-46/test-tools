"""Dimuat bersama locustfile kustom (-f live_plugin.py,file.py) agar statistiknya tampil live di UI."""
from stresstest import livestats

livestats.install()
