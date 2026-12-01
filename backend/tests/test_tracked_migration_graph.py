import shutil
import subprocess
import tempfile
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


ROOT = Path(__file__).parents[2]


def revision_from_filename(filename: str) -> str:
    # Migration files are named "<revision>_<slug>.py", where the revision is "YYYYMMDD_NNNN".
    return "_".join(Path(filename).stem.split("_")[:2])


def test_tracked_migrations_form_one_resolvable_history_without_untracked_revisions():
    tracked = subprocess.run(
        [
            "git", "-c", f"safe.directory={ROOT}", "ls-files",
            "--", "backend/alembic/versions/*.py",
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    with tempfile.TemporaryDirectory(prefix="amira-tracked-alembic-") as temp_dir:
        versions = Path(temp_dir) / "versions"
        versions.mkdir()
        for relative_path in tracked:
            shutil.copy2(ROOT / relative_path, versions / Path(relative_path).name)

        config = Config()
        config.set_main_option("script_location", temp_dir)
        scripts = ScriptDirectory.from_config(config)

        assert scripts.get_heads() == ["20261201_0004"]
        assert scripts.get_revision("20261201_0004").down_revision == "20261201_0003"
        assert scripts.get_revision("20261201_0003").down_revision == "20261201_0002"
        assert scripts.get_revision("20261201_0002").down_revision == "20261201_0001"
        assert scripts.get_revision("20261201_0001").down_revision == "20261130_0005"
        assert scripts.get_revision("20261130_0005").down_revision == "20261130_0004"
        assert scripts.get_revision("20261130_0004").down_revision == "20261130_0003"
        assert scripts.get_revision("20261130_0003").down_revision == "20261130_0002"
        history = list(scripts.walk_revisions())
        tracked_revision_names = [revision_from_filename(Path(path).name) for path in tracked]
        tracked_revisions = set(tracked_revision_names)
        assert len(tracked_revision_names) == len(tracked_revisions), "Migration filenames reuse a revision"
        assert {revision.revision for revision in history} == tracked_revisions

        for parent, child in zip(
            ("20261124_0001", "20261125_0001", "20261125_0002", "20261125_0003", "20261125_0004", "20261125_0005", "20261127_0001"),
            ("20261125_0001", "20261125_0002", "20261125_0003", "20261125_0004", "20261125_0005", "20261127_0001", "20261129_0001"),
            strict=True,
        ):
            assert scripts.get_revision(child).down_revision == parent
