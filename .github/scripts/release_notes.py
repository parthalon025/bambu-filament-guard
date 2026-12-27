"""The text of a GitHub release: python .github/scripts/release_notes.py <zip>  ->  stdout

The version's section of CHANGELOG.md, how to install and update, the zip's SHA-256, what the zip holds and what the
build was run on. Stops, with the reason, on a changelog that would give the wrong notes.
--pull-request: the notes of a pull request's build, which publishes nothing. Entries under [Unreleased] are what a
feature branch adds, so they are named on stderr there rather than stopping the build; the run that publishes keeps
the rule."""
import os, re, sys, hashlib, platform
here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, here)
import filament_guard as fg

def section(log, version, pull_request=False):
    """The lines under '## [version]', up to the next '## ' heading, without the link definitions a changelog ends with."""
    heads = [(m.start(), m.end(), m.group(1)) for m in re.finditer(r'^## \[([^\]]+)\][^\n]*\n', log, re.M)]
    mine = [i for i, h in enumerate(heads) if h[2] == version]
    if len(mine) != 1: sys.exit(f'CHANGELOG.md has {len(mine)} sections for {version}: there must be one')
    def body(i):
        text = log[heads[i][1]:heads[i + 1][0] if i + 1 < len(heads) else len(log)]
        lines = text.rstrip().split('\n')
        while lines and re.match(r'\[[^\]]+\]: \S+$|\s*$', lines[-1]): lines.pop()     # the links at the foot of the file, where this is its last section
        return '\n'.join(lines).strip()
    waiting = [body(i) for i, h in enumerate(heads) if h[2].lower() == 'unreleased']
    if any(waiting) and pull_request: print('CHANGELOG.md has entries under [Unreleased]: a release must move them under its version first', file=sys.stderr)
    elif any(waiting): sys.exit(f'CHANGELOG.md still has entries under [Unreleased]: they belong under [{version}], or the version is not this one')
    if not body(mine[0]): sys.exit(f'CHANGELOG.md has nothing under {version}')
    return body(mine[0])

def bundle():
    """'paho-mqtt 2.2.0, ...': what requirements-bundle.txt pins, which is what build.py put into the zip."""
    lines = [l.split()[0] for l in open(os.path.join(here, 'requirements-bundle.txt'), encoding='utf-8') if l.strip() and not l.startswith('#')]
    return ', '.join(l.replace('==', ' ') for l in lines)

if __name__ == '__main__':
    pull_request = '--pull-request' in sys.argv[1:]
    args = [a for a in sys.argv[1:] if a != '--pull-request']
    changes = re.sub(r'^### ', '## ', section(open(os.path.join(here, 'CHANGELOG.md'), encoding='utf-8').read(), fg.VERSION, pull_request), flags=re.M)
    name = os.path.basename(args[0])
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    print(f"""{changes}

The changes of every version are in [CHANGELOG.md](https://github.com/parthalon025/bambu-filament-guard/blob/v{fg.VERSION}/CHANGELOG.md).

## Install, without Python

1. Download `{name}` below and unzip it into a folder of your own where it can stay, inside your user folder: the guard runs from that folder and is started from it each time you log on.
2. Open `Install.cmd`. From then on the guard opens and closes with Bambu Studio; `Uninstall.cmd` removes it.

Windows may ask twice at the first start. "Windows protected your PC": the file came from the internet and is not signed; choose "More info", then "Run anyway". Windows Firewall, about "Python": allow it on private networks; the guard listens there for your printer announcing its address, and its one internet connection is to GitHub, for new versions of itself.

## Updating

From 1.5.0 the guard installs new versions by itself, while Bambu Studio is closed; Settings, "Install updates automatically" in its icon's menu, turns that off. From 1.4.0 and earlier, or by hand:

1. Quit the old guard from its icon's menu, or leave it running: the new `Install.cmd` stops it. Do not run the old `Uninstall.cmd`.
2. Unzip the new version into a new folder inside your user folder and open its `Install.cmd`.
3. Delete the old folder.

The amounts you entered by hand and what was learned are kept. So are your settings: from 1.5.0 they are in `%LOCALAPPDATA%\\BambuFilamentGuard\\config.json`, and `Install.cmd` brings them over from the old folder, which it finds through the old copy's start with Windows. If the old `Uninstall.cmd` was run first and the old copy is 1.4.0 or earlier, copy `config.json` from the old folder's `app\\` into `%LOCALAPPDATA%\\BambuFilamentGuard` before you open `Install.cmd`.

SHA-256 of `{name}`:
`{hashlib.sha256(open(args[0], 'rb').read()).hexdigest()}`

The zip holds Python {platform.python_version()} with Tcl/Tk, and {bundle()}. It was built by this repository's release workflow on {platform.system()} {platform.release()}, after the tests passed there and the guard, started from the unzipped folder, opened its window there. This build was not run against a printer before release. Licence: MIT; the bundled parts keep their own licences, which are in the zip (`README.txt` says where).""")
