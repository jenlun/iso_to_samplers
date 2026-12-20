"""Read a product's files in place: a folder, a .zip or a .7z.

Archives are read member by member, never unpacked to disk (the Emulator X
archives come to 39 GB unpacked). A solid 7z has to be decompressed from the
start for every member, so it is read whole into memory once instead (the
only one in the library is Proteus 2000, 57 MB)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

ARCHIVES = (".zip", ".7z")


def _skip(name: str) -> bool:
    parts = name.split("/")
    return parts[0] == "__MACOSX" or any(p.startswith(".") for p in parts)


class Store:
    """Files by their path inside the product, '/'-separated. Lookups ignore
    case, as the Emulator X did on Windows."""

    def __init__(self, sizes: dict[str, int]):
        self.sizes = sizes
        self._fold = {n.casefold(): n for n in sizes}

    @property
    def names(self) -> list[str]:
        return list(self.sizes)

    def find(self, name: str) -> str | None:
        return self._fold.get(name.casefold())

    def size(self, name: str) -> int:
        return self.sizes[self.find(name)]

    def read(self, name: str) -> bytes:
        raise NotImplementedError

    def head(self, name: str, n: int) -> bytes:
        """The first n bytes of a file; cheaper than read() where the format allows."""
        return self.read(name)[:n]


class DirStore(Store):
    def __init__(self, root: Path):
        self.root = root
        super().__init__({p.relative_to(root).as_posix(): p.stat().st_size
                          for p in root.rglob("*")
                          if p.is_file() and not _skip(p.relative_to(root).as_posix())})

    def read(self, name: str) -> bytes:
        return (self.root / self.find(name)).read_bytes()

    def head(self, name: str, n: int) -> bytes:
        with (self.root / self.find(name)).open("rb") as f:
            return f.read(n)


class ZipStore(Store):
    def __init__(self, path: Path):
        import zipfile
        self.zf = zipfile.ZipFile(path)
        super().__init__({i.filename: i.file_size for i in self.zf.infolist()
                          if not i.is_dir() and not _skip(i.filename)})

    def read(self, name: str) -> bytes:
        return self.zf.read(self.find(name))

    def head(self, name: str, n: int) -> bytes:
        with self.zf.open(self.find(name)) as f:
            return f.read(n)


class SevenZStore(Store):
    def __init__(self, path: Path):
        try:
            import py7zr
        except ImportError as ex:
            raise RuntimeError(f"{path.name}: reading .7z needs py7zr") from ex
        self.z = py7zr.SevenZipFile(path)
        super().__init__({i.filename: i.uncompressed for i in self.z.list()
                          if not i.is_directory and not _skip(i.filename)})
        self.whole = self._extract(self.names) if self.z.archiveinfo().solid else None

    def _extract(self, names: list[str]) -> dict[str, bytes]:
        from py7zr.io import BytesIOFactory
        self.z.reset()
        f = BytesIOFactory(2 ** 31)
        self.z.extract(targets=names, factory=f)
        out = {}
        for n in names:
            p = f.products[n]
            p.seek(0)
            out[n] = p.read()
        return out

    def read(self, name: str) -> bytes:
        n = self.find(name)
        if self.whole is not None:
            return self.whole[n]
        return self._extract([n])[n]


@lru_cache(maxsize=4)
def open_store(path: str) -> Store:
    p = Path(path)
    if p.suffix.lower() == ".zip":
        return ZipStore(p)
    if p.suffix.lower() == ".7z":
        return SevenZStore(p)
    return DirStore(p)
