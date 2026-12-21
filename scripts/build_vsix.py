"""Package vscode-junior/ into a .vsix (a zip with a manifest) without needing Node's vsce, then optionally install
it into VS Code.   Run:  .venv\\Scripts\\python scripts\\build_vsix.py [--install]"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "vscode-junior"
OUT = ROOT / "data" / "vscode-junior.vsix"

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension=".json" ContentType="application/json"/>
<Default Extension=".js" ContentType="application/javascript"/>
<Default Extension=".md" ContentType="text/markdown"/>
<Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""


def manifest(pkg: dict) -> str:
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{pkg['name']}" Version="{pkg['version']}" Publisher="{pkg['publisher']}" />
    <DisplayName>{pkg['displayName']}</DisplayName>
    <Description xml:space="preserve">{pkg['description']}</Description>
    <Tags></Tags>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{pkg['engines']['vscode']}" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
      <Property Id="Microsoft.VisualStudio.Code.ExtensionKind" Value="{','.join(pkg.get('extensionKind', ['workspace']))}" />
      <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def build() -> Path:
    pkg = json.loads((SRC / "package.json").read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("extension.vsixmanifest", manifest(pkg))
        for f in sorted(SRC.rglob("*")):
            if f.is_file():
                z.write(f, "extension/" + f.relative_to(SRC).as_posix())
    return OUT


def code_cli() -> str | None:
    return shutil.which("code") or shutil.which("code.cmd")


def install(vsix: Path) -> tuple[bool, str]:
    cli = code_cli()
    if not cli:
        return False, "VS Code's `code` command isn't on PATH"
    r = subprocess.run([cli, "--install-extension", str(vsix), "--force"], capture_output=True, text=True,
                       timeout=120, shell=cli.lower().endswith(".cmd"))
    return r.returncode == 0, (r.stdout + r.stderr).strip()


if __name__ == "__main__":
    path = build()
    print("built", path, path.stat().st_size, "bytes")
    if "--install" in sys.argv:
        ok, out = install(path)
        print("installed" if ok else "install FAILED", "-", out[-400:])
        sys.exit(0 if ok else 1)
