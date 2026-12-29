import os
import shutil
from pathlib import Path

LEGACY_REMOVED_PATHS = ("scripts", "references/scripts.md", ".jmai-manifest.json")


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if callable(isjunction) and isjunction(path):
        return True
    try:
        return bool(getattr(os.lstat(path), "st_reparse_tag", 0))
    except OSError:
        return False


class SkillManager:
    PLATFORM_RELATIVE_DIRS = {
        "claude": (".claude", "skills"),
        "codex": (".agents", "skills"),
        "gemini": (".gemini", "skills"),
    }

    def __init__(self):
        # Locate the directory where this package's built-in skills are stored
        # Assumption: this file is at src/jmcomic_ai/skills/manager.py
        # and resources are at src/jmcomic_ai/skills/jmcomic/
        self.skills_source_dir = Path(__file__).parent / "jmcomic"
        self.skill_name: str = self.skills_source_dir.name

    @classmethod
    def get_platform_target_dirs(cls, platform: str, home_dir: Path | None = None) -> dict[str, Path]:
        """Resolve one platform, or all supported platforms, to user-level skill directories."""
        normalized_platform = platform.lower()
        if normalized_platform == "all":
            platforms = cls.PLATFORM_RELATIVE_DIRS
        elif normalized_platform in cls.PLATFORM_RELATIVE_DIRS:
            platforms = {normalized_platform: cls.PLATFORM_RELATIVE_DIRS[normalized_platform]}
        else:
            supported = ", ".join((*cls.PLATFORM_RELATIVE_DIRS, "all"))
            raise ValueError(f"Unsupported platform '{platform}'. Choose from: {supported}")

        resolved_home = home_dir or Path.home()
        return {
            platform_name: resolved_home.joinpath(*relative_parts)
            for platform_name, relative_parts in platforms.items()
        }

    def _get_skill_target_dir(self, target_dir: Path) -> Path:
        return target_dir / self.skill_name

    def _iter_relative_paths(self) -> list[Path]:
        """Iterate through all valid file paths relative to skills_source_dir"""
        results = []
        for root, _, files in os.walk(self.skills_source_dir):
            rel_root = Path(root).relative_to(self.skills_source_dir)
            for file in files:
                if file.startswith("__") or file.endswith(".pyc"):
                    continue
                results.append(rel_root / file)
        return results

    def _list_relative_files(self, base_dir: Path) -> list[str]:
        """List all files in base_dir relative to its parent"""
        parent_name = base_dir.name
        return sorted([str(Path(parent_name) / rel_path) for rel_path in self._iter_relative_paths()])

    def _remove_legacy_paths(self, skill_target_dir: Path) -> None:
        for legacy in LEGACY_REMOVED_PATHS:
            target = skill_target_dir / legacy
            if _is_link_or_junction(target) or target.is_file():
                target.unlink()
            elif target.is_dir():
                shutil.rmtree(target)

    def get_install_preview(self, target_dir: Path) -> dict:
        """Return preview info for installation"""
        return {
            "target_dir": target_dir,
            "skill_target_dir": self._get_skill_target_dir(target_dir),
            "files": self._list_relative_files(self.skills_source_dir),
        }

    def get_uninstall_preview(self, target_dir: Path) -> dict:
        """Return preview info for uninstallation"""
        skill_target_dir = self._get_skill_target_dir(target_dir)
        is_link = _is_link_or_junction(skill_target_dir)
        exists = is_link or skill_target_dir.exists()
        link_target = None
        if skill_target_dir.is_symlink():
            try:
                link_target = skill_target_dir.readlink()
            except OSError:
                link_target = None
        return {
            "target_dir": target_dir,
            "skill_target_dir": skill_target_dir,
            "exists": exists,
            "is_symlink": is_link,
            "link_target": link_target,
            "files": self._list_removable_files(skill_target_dir) if exists and not is_link else [],
        }

    def _list_removable_files(self, skill_target_dir: Path) -> list[str]:
        """List files in skill_target_dir tracked by current source or legacy layout."""
        parent_name = skill_target_dir.name
        results: set[str] = set()
        for rel_path in self._iter_relative_paths():
            if (skill_target_dir / rel_path).exists():
                results.add(str(Path(parent_name) / rel_path))
        for legacy in LEGACY_REMOVED_PATHS:
            legacy_path = skill_target_dir / legacy
            if legacy_path.is_file():
                results.add(str(Path(parent_name) / legacy))
            elif legacy_path.is_dir() and not _is_link_or_junction(legacy_path):
                for sub in legacy_path.rglob("*"):
                    if sub.is_file() and not sub.name.endswith(".pyc"):
                        results.add(str(Path(parent_name) / sub.relative_to(skill_target_dir)))
        return sorted(results)

    def has_conflicts(self, target_dir: Path) -> bool:
        """Check if any files in source exist in target"""
        skill_target_dir = self._get_skill_target_dir(target_dir)
        if not skill_target_dir.exists():
            return False

        for rel_path in self._iter_relative_paths():
            if (skill_target_dir / rel_path).exists():
                return True
        return False

    def install(self, target_dir: Path, overwrite: bool = False):
        """Install skills to target directory"""
        if not self.skills_source_dir.exists():
            raise FileNotFoundError(f"Source skills directory not found: {self.skills_source_dir}")

        skill_target_dir = self._get_skill_target_dir(target_dir)
        if _is_link_or_junction(skill_target_dir):
            print(f"Skipped externally managed skill symlink: {skill_target_dir}. Remove it manually if intended.")
            return

        if not skill_target_dir.exists():
            skill_target_dir.mkdir(parents=True, exist_ok=True)

        current_rel_paths = self._iter_relative_paths()
        if overwrite:
            # Clean up removed legacy files (e.g. v0.1.x scripts/ & references/scripts.md)
            self._remove_legacy_paths(skill_target_dir)

        for rel_path in current_rel_paths:
            src_file = self.skills_source_dir / rel_path
            dst_file = skill_target_dir / rel_path
            dst_file.parent.mkdir(parents=True, exist_ok=True)

            if dst_file.exists() and not overwrite:
                print(f"Skipping {dst_file} (exists)")
                continue

            shutil.copy2(src_file, dst_file)

    def uninstall(self, target_dir: Path) -> bool:
        """Uninstall skills from target directory. Returns True if subdirectory was found and processed."""
        skill_target_dir = self._get_skill_target_dir(target_dir)
        if _is_link_or_junction(skill_target_dir):
            print(f"Skipped externally managed skill symlink: {skill_target_dir}. Remove it manually if intended.")
            return False

        if not skill_target_dir.exists():
            return False

        # Clean up removed legacy directories/files from older versions first.
        self._remove_legacy_paths(skill_target_dir)

        for rel_path in sorted(self._iter_relative_paths(), reverse=True):
            dst_file = skill_target_dir / rel_path
            if dst_file.is_file():
                os.remove(dst_file)
                print(f"Removed: {dst_file}")

        # Remove now-empty subdirectories bottom-up.
        for root, _, _ in os.walk(skill_target_dir, topdown=False):
            current = Path(root)
            if current.exists() and not any(current.iterdir()):
                try:
                    current.rmdir()
                    print(f"Removed empty dir: {current}")
                except OSError:
                    pass

        return True
