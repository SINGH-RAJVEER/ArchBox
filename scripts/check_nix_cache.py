"""Check Nix cache invalidation against real package derivations without compiling."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib

from version import release_version, set_version


def evaluate(root, sources):
	# Evaluate all variants together so Nix loads the flake and nixpkgs once.
	expression = """packages: let
		root = %s;
		snapshot = name: _: let
			package = packages.nixbox-cli-nightly.override { source = root + "/" + name; };
		in {
			build = package.drvPath;
			dependencies = package.cargoArtifacts.drvPath;
			tests = package.tests.unit.drvPath;
		};
		terminal = packages.nixbox-tui-nightly.override { source = root + "/application"; };
	in {
		cli = builtins.mapAttrs snapshot (builtins.readDir root);
		tuiDependencies = terminal.cargoArtifacts.drvPath;
	}""" % json.dumps(str(sources))
	return json.loads(subprocess.check_output([
		"nix", "eval", "--accept-flake-config", "--impure", "--json",
		".#packages.x86_64-linux", "--apply", expression,
	], cwd=root, text=True))


def main():
	root = Path(__file__).resolve().parent.parent
	with tempfile.TemporaryDirectory(prefix="nixbox-cache-check-") as directory:
		sources = Path(directory)
		source = sources / "baseline"
		source.mkdir()
		for name in ("Cargo.toml", "Cargo.lock", "crates", "assets"):
			original = root / name
			if original.is_dir():
				shutil.copytree(original, source / name)
			else:
				shutil.copy2(original, source / name)

		# Each edit builds on the previous snapshot, leaving earlier inputs intact.
		source = shutil.copytree(source, sources / "docs")
		(source / "README.md").write_text("Documentation edit\n")
		source = shutil.copytree(source, sources / "gui")
		with (source / "crates/nixbox/src/ui/build.rs").open("a") as file:
			file.write("\n// GUI-only edit\n")
		source = shutil.copytree(source, sources / "fixture")
		with (source / "crates/nixbox-core/tests/fixtures/nix-log.jsonl").open("a") as file:
			file.write("\n")
		source = shutil.copytree(source, sources / "application")
		with (source / "crates/nixbox-core/src/engine.rs").open("a") as file:
			file.write("\n// Application edit\n")
		source = shutil.copytree(source, sources / "bumped")
		version = tomllib.loads((source / "Cargo.toml").read_text())["workspace"]["package"]["version"]
		stamp = "20000101T000001Z" if "-nightly.20000101T000000Z" in version else "20000101T000000Z"
		set_version(source, release_version(version, nightly=True, stamp=stamp))
		source = shutil.copytree(source, sources / "features")
		manifest = source / "Cargo.toml"
		manifest.write_text(manifest.read_text().replace(
			'features = ["derive"]', 'features = ["derive", "rc"]', 1,
		))
		result = evaluate(root, sources)

	cli = result["cli"]
	baseline = cli["baseline"]
	assert cli["docs"] == baseline, "Documentation invalidated compiled outputs"
	assert cli["gui"] == baseline, "GUI implementation invalidated the CLI"
	fixture = cli["fixture"]
	assert fixture["build"] == baseline["build"], "Test fixture invalidated the installation"
	assert fixture["tests"] != baseline["tests"], "Test fixture did not invalidate its check"
	application = cli["application"]
	assert application["build"] != fixture["build"], "Application edit did not invalidate the binary"
	assert application["dependencies"] == fixture["dependencies"], "Application edit invalidated compiled dependencies"
	assert result["tuiDependencies"] == application["dependencies"], "Terminal interfaces did not share compiled dependencies"
	bumped = cli["bumped"]
	assert bumped["build"] != application["build"], "Version bump did not invalidate the binary"
	assert bumped["dependencies"] == application["dependencies"], "Version bump invalidated compiled dependencies"
	assert cli["features"]["dependencies"] != bumped["dependencies"], "Dependency feature change did not invalidate dependencies"
	print("Nix cache invalidation checks passed")


if __name__ == "__main__":
	main()
