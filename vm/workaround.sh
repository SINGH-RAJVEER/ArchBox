# Exercise real Nix builds offline, with a small stand-in for Mission Center.
set -euo pipefail
work=$(mktemp -d)
export NIXBOX_CONFIG_DIR="$work/config" NIXBOX_VM_BUILD="$work/result"
export XDG_CONFIG_HOME="$work/settings" NIXBOX_NO_TELEMETRY=1
mkdir -p "$NIXBOX_CONFIG_DIR"
cd "$NIXBOX_CONFIG_DIR"
cat >configuration.nix <<'CONFIG'
{ pkgs, ... }:
{
	environment.systemPackages = with pkgs; [
		mission-center # keep this comment
	];
}
CONFIG
cat >flake.nix <<'FLAKE'
{
	inputs.nixpkgs.url = "flake:nixpkgs";
	outputs = { self, nixpkgs }:
	let
		system = "@system@";
		tools = nixpkgs.legacyPackages.${system};
		pkgs.mission-center = {
			version = "1.2.0";
			overrideAttrs = f: f { postPatch = "previous=yes"; };
		};
		package = builtins.head (import ./configuration.nix { inherit pkgs; }).environment.systemPackages;
	in {
		nixosConfigurations.nixos.config.system.build.vm = builtins.derivation {
			inherit system;
			name = "mission-center-1.2.0";
			builder = "${tools.bash}/bin/bash";
			PATH = tools.lib.makeBinPath [ tools.coreutils tools.gnugrep tools.gnused ];
			args = [ "-ec" ''
				mkdir -p subprojects/magpie/platform-linux
				file=subprojects/magpie/platform-linux/build.rs
				echo 'out_dir.push_str("/../../native");' > "$file"
				cargo() { echo 'cargo 1.100.0'; }
				substituteInPlace() {
					test "$2" = --replace-fail
					sed -i "s|$3|$4|" "$1"
				}
				${package.postPatch or ""}
				if [ "${package.version or "patched"}" = "1.2.0" ]; then
					echo 'cargo-1.100.0 magpie/platform-linux/build.rs'
					echo 'Cloning into nvtop-src'
					echo 'Could not resolve host'
					exit 1
				fi
				${if package ? postPatch then ''
					test "$previous" = yes
					grep -F 'out_dir.push_str("/../../../native");' "$file"
				'' else ""}
				cp "$file" "$out"
			'' ];
		};
	};
}
FLAKE
sed -i "s/@system@/$(uname -m)-linux/" flake.nix
cli() {
	nixbox-cli --target nixos "$@" 2>&1
}
if cli apply --yes; then exit 1; fi
cp configuration.nix "$work/original"
cli resume --recovery | grep -F 'Apply temporary Mission Center'
cli resume --recovery 1 --yes
grep -F '/../../../native' "$NIXBOX_VM_BUILD"
sed -i 's/version = "1.2.0"/version = "1.2.1"/' flake.nix
cli resume --recovery | grep -F 'Remove temporary Mission Center'
cli resume --recovery 1 --yes
cmp "$work/original" configuration.nix
grep -F '/../../native' "$NIXBOX_VM_BUILD"
cli resume --recovery | grep -F 'No recovery actions'
