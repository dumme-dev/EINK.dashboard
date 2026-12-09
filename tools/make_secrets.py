"""Lager tilfeldige verdier for PATH_TOKEN og IMAGE_KEY.

    .venv\\Scripts\\python tools\\make_secrets.py

Legg verdiene inn som GitHub-secrets (Settings → Secrets and variables → Actions)
og i firmware/include/secrets.h. Skriv dem ikke inn noe annet sted.
"""

import secrets

token = secrets.token_urlsafe(32)
key = secrets.token_hex(32)
print(f"PATH_TOKEN = {token}")
print(f"IMAGE_KEY  = {key}")
print()
print("Til firmware/include/secrets.h:")
print(f'#define IMAGE_BASE_URL "https://<brukernavn>.github.io/<repo>/{token}/"')
print(f'#define IMAGE_KEY_HEX  "{key}"')
