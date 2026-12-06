# Backup_hermes — Hermes Agent + OpenViking + `skills_bot_ai` Migration Kit

Backup konfigurasi dan skrip migrasi sekali jalan (*one-shot*) untuk memindahkan seluruh setup **Hermes Quant Agent + OpenViking + `skills_bot_ai` + Systemd Services** ke VPS Ubuntu baru.

## Keamanan (Penting!)
- **Repo Git ini 100% bebas secret**: `.env`, API key NanoGPT/OpenAI/NVIDIA/Alpaca, token bot Telegram, `ov.conf`, `ovcli.conf*`, dan ID numerik Telegram pribadi **tidak pernah** masuk Git (dijaga oleh `.gitignore` dan `./scripts/check-no-secrets.sh`).
- **Disarankan menjadikan repo GitHub `Zakz-beep/Backup_hermes` sebagai Private** demi keamanan ekstra.
- Kredensial sensitif + memori OpenViking dikemas terpisah dalam arsip terenkripsi **AES-256-CBC + PBKDF2** via `./scripts/secrets-bundle.sh` untuk dipindah lewat `scp`.

## Isi Repository
- `hermes/`: template `config.yaml.tmpl`, `SOUL.md`, `memories/{MEMORY.md,USER.md}`, `cron/jobs.json.tmpl`, `event_engine_rules.json`, `plugins/install-metadata.json`, `scripts/` (`skills_repo_diff.py`, watcher cron), `guardian/`, dan custom local skills (`quant/*` termasuk `realtime-event-engine`, `skills-repo-maintenance`, `openviking-memory-maintenance`, `svg-dashboard-rendering`, `repo-onboarding`).
- `hermes-event-engine/`: real-time event-driven engine (`engine/*`, `event_engine_mcp.py`, `event_engine_cli.py`, `tests/test_event_engine.py`) yang terhubung ke Hermes Native Webhook (`127.0.0.1:8644`, HMAC-SHA256 V2 via `WEBHOOK_*`) dan quick command `/events`.
- `overlay/skills_bot_ai/`: file modifikasi & custom tools/references/scripts lokal di `~/skills_bot_ai` (`credit_spread_cli.py`, `ticker_level_map.py`, `iv_levels.py`, `level_alert.py`, `second_order_greeks.py`, dll.).
- `templates/`: template `.env` (termasuk `WEBHOOK_*`) & config OpenViking + unit systemd user (`hermes-gateway.service`, `hermes-event-engine.service`, `openviking.service`, `aruna-guardian.{service,timer}`).
- `backup.sh`, `restore.sh`, `verify.sh`, dan `scripts/{check-no-secrets.sh,secrets-bundle.sh}`.

---

## 1. Update Backup di VPS Lama (Berkala)

```bash
cd ~/Backup_hermes
./backup.sh
./scripts/secrets-bundle.sh pack   # simpan bundle terenkripsi di ~/.hermes/backups/ (jangan di-commit)
git add .
git commit -m "chore: update hermes quant backup"
git push -u origin main
```

---

## 2. Migrasi Sekali Jalan di VPS Ubuntu Baru

### Langkah A — Copy encrypted secrets bundle ke VPS baru (dari mesin lokal / VPS lama):
```bash
scp ~/.hermes/backups/hermes-secrets-bundle-*.tar.gz.enc user@VPS_BARU:~/
```

### Langkah B — Clone repo ini dan jalankan `restore.sh`:
```bash
git clone https://github.com/Zakz-beep/Backup_hermes.git ~/Backup_hermes
cd ~/Backup_hermes
./restore.sh --secrets-bundle ~/hermes-secrets-bundle-*.tar.gz.enc
```

> Jika migrasi **tanpa** secrets bundle, jalankan `./restore.sh` saja — skrip akan membuat file `.env` / `ov.conf` / `ovcli.conf` dari template, lalu kamu isi key-nya dan nyalakan service systemd sesuai instruksi yang dicetak.

### Langkah C — Verifikasi manual kapan saja:
```bash
~/Backup_hermes/verify.sh
```

---

## 3. Setup Push ke GitHub (Jika Belum Login di VPS)

- **Opsi SSH Key (disarankan)**:
  ```bash
  ssh-keygen -t ed25519 -C "zakz-beep@vps"
  cat ~/.ssh/id_ed25519.pub   # tambahkan ke GitHub -> Settings -> SSH and GPG keys
  git -C ~/Backup_hermes remote set-url origin git@github.com:Zakz-beep/Backup_hermes.git
  git -C ~/Backup_hermes push -u origin main
  ```
- **Opsi HTTPS + Fine-Grained PAT**:
  Buat PAT dengan izin *Contents: Read and write* khusus repo `Backup_hermes`, lalu:
  ```bash
  git -C ~/Backup_hermes push -u origin main
  ```
