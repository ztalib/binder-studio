"""Bundle public resources at build time; keep one source copy in the checkout."""

from pathlib import Path
from shutil import copytree
from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithResources(build_py):
    def run(self):
        super().run()
        root = Path(__file__).parent
        destination = Path(self.build_lib) / "binder_studio" / "_resources"
        for name in ("config", "examples", "notebooks"):
            copytree(root / name, destination / name, dirs_exist_ok=True)


setup(cmdclass={"build_py": BuildWithResources})
