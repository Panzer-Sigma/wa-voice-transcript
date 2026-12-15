"""Vocabulary respelling for Parakeet output (no hotword support in the model)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "wavt_parakeet", Path(__file__).resolve().parent.parent / "parakeet_engine.py"
)
pe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pe)

VOCAB = [t.strip() for t in (
    "iMessage, WhatsApp, Instagram, Telegram, iPhone, Android, Google, "
    "YouTube, Spotify, Netflix, Uber, ChatGPT, Claude, Hermes, email, link, app").split(",")]


def fix(s):
    return pe.apply_vocabulary(s, VOCAB)


# Real Parakeet output for a pt-BR clip.
assert fix("Oi, me manda isso pelo e-message ou pelo Vhatsap, e depois posta no Instagram, beleza?") == \
    "Oi, me manda isso pelo iMessage ou pelo WhatsApp, e depois posta no Instagram, beleza?"
assert fix("manda no whats app") == "manda no WhatsApp"
assert fix("vi no you tube e no spotfy") == "vi no YouTube e no Spotify"
assert fix("meu iphone quebrou") == "meu iPhone quebrou"
# Plain Portuguese must survive untouched.
for s in ["claro que sim, mesmo assim", "a linha caiu", "o apartamento é longe",
          "vou ao mercado amanhã", "ele é muito legal", "ufa, que alívio", "googoo"]:
    assert fix(s) == s, (s, fix(s))
print("PASS  test_vocabulary")
