"""
Úklid staticfiles po aktualizaci: collectstatic staré verze stylů a skriptů nemaže (mají v názvu
otisk obsahu), takže se s každou aktualizací hromadí. Smaže se jen to, co dnešní manifest nezná.
"""

from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.storage import staticfiles_storage
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Smaže ze STATIC_ROOT staré verze souborů, které dnešní verze aplikace nepoužívá."

    def handle(self, *args, **options):
        known = getattr(staticfiles_storage, "hashed_files", None)
        root = Path(settings.STATIC_ROOT)
        if not known or not root.is_dir():
            self.stdout.write("Statické soubory nemají manifest, není co uklízet.")
            return
        keep = {name for pair in known.items() for name in pair}
        keep.add(staticfiles_storage.manifest_name)
        removed = size = 0
        for path in list(root.rglob("*")):
            name = path.relative_to(root).as_posix()
            if not path.is_file() or name in keep or (
                    path.suffix in (".gz", ".br") and name[:-3] in keep):
                continue
            size += path.stat().st_size
            path.unlink()
            removed += 1
        if removed:
            self.stdout.write(f"Smazáno starých statických souborů: {removed} "
                              f"({size / 1_000_000:.1f} MB).")
