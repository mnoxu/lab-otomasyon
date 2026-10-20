# Sürüm kontrolü: bu klasördeki kod GitHub'daki en son halle aynı mı? (git ile; ek paket yok)
# Programı ve dosyaları DEĞİŞTİRMEZ: sadece 'git fetch' (GitHub'daki son hali indirip bakar, kodu güncellemez).
# Güncellemek kullanıcının işi: GIT_GUNCELLE.bat.

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(*args, timeout=20):
    """git komutu; konsol penceresi açmaz, şifre / giriş penceresi açmaz (sormak gerekirse hata verir)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=timeout, env=env,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0)
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"git {args[0]} hata verdi")
    return result.stdout.strip()


def local_version():
    """{'commit': 'a1b2c3d', 'date': '20.10.2026 14:05', 'dirty': kaydedilmemiş değişiklik var mı}; git yoksa None."""
    try:
        commit = git("rev-parse", "--short", "HEAD")
        date = git("log", "-1", "--format=%cd", "--date=format:%d.%m.%Y %H:%M")
        dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
        return {"commit": commit, "date": date, "dirty": dirty}
    except Exception:
        return None


def check(fetch=True):
    """(seviye, kısa metin, ayrıntı). seviye: 'ok' güncel, 'old' GitHub'da yeni sürüm var, 'warn' kontrol edilemedi."""
    local = local_version()
    if local is None:
        return "warn", "Sürüm: bilinmiyor", ("Bu klasör git ile indirilmemiş (ör. ZIP) ya da git kurulu değil; "
                                             "güncellik kontrol edilemez. Kurulum: git clone (README).")
    here = f"{local['commit']} ({local['date']})" + (" + kaydedilmemiş değişiklik" if local["dirty"] else "")
    try:
        if fetch:
            git("fetch", "--quiet", "origin", timeout=30)
        behind = int(git("rev-list", "--count", "HEAD..@{u}"))
        ahead = int(git("rev-list", "--count", "@{u}..HEAD"))
        new = git("log", "HEAD..@{u}", "--format=• %s (%an, %cd)", "--date=format:%d.%m %H:%M", "-10")
    except Exception as error:
        return "warn", f"Sürüm {local['commit']}", (f"Bu sürüm: {here}\nGitHub'a bakılamadı (internet / GitHub "
                                                    f"girişi?): {error}")
    detail = f"Bu sürüm: {here}"
    if ahead:
        detail += f"\nGitHub'a gönderilmemiş {ahead} commit var (GIT_GONDER.bat)."
    if behind:
        return "old", f"⬆ Güncelleme var ({behind} yeni değişiklik)", (
            detail + f"\n\nGitHub'da {behind} yeni değişiklik var:\n{new}\n\n"
            "Güncellemek için: programı kapat → GIT_GUNCELLE.bat → programı yeniden aç.")
    return "ok", f"Sürüm {local['commit']} — güncel ✓", detail + "\nGitHub'daki en son halle aynı."


if __name__ == "__main__":
    level, text, detail = check()
    print(level, "|", text)
    print(detail)
