#!/usr/bin/env python3
"""Verify and install Skill Creator directly from source or a generated ZIP package."""
import argparse, hashlib, json, shutil
from pathlib import Path

RUNTIME_DIRS={"__pycache__","workspace","logs","cache","tmp","temp",".pytest_cache",".mypy_cache",".ruff_cache",".venv","venv"}

def _is_runtime_artifact(path,root):
    rel=path.relative_to(root)
    return any(part in RUNTIME_DIRS for part in rel.parts) or path.suffix.lower() in {".pyc",".pyo"}

def _package_files(root):
    return [p for p in root.rglob("*") if p.is_file() and p.name!="PACKAGE-MANIFEST.json" and not _is_runtime_artifact(p,root)]

def _ignore_runtime_artifacts(directory,names):
    return [name for name in names if name in RUNTIME_DIRS or name.endswith((".pyc",".pyo"))]

SENSITIVE_DIRS={"secrets","credentials",".ssh"}
SENSITIVE_NAMES={".env","id_rsa","id_ed25519","known_hosts","authorized_keys","credentials.json","secrets.json"}
SENSITIVE_SUFFIXES={".pem",".key",".p12",".pfx",".token"}

def _sensitive_files(root):
    findings=[]
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel=path.relative_to(root)
        parts={part.lower() for part in rel.parts}
        name=path.name.lower()
        suffix=path.suffix.lower()
        if parts & SENSITIVE_DIRS or name in SENSITIVE_NAMES or suffix in SENSITIVE_SUFFIXES:
            findings.append(rel.as_posix())
        elif name.startswith(".env.") and name != ".env.example":
            findings.append(rel.as_posix())
    return sorted(set(findings))

def digest(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def _source_manifest(root):
    files=[]
    for path in sorted(root.rglob("*")):
        if path.is_symlink(): raise ValueError("Skill source contains a symlink: "+str(path))
    for path in sorted(_package_files(root)):
        if path.is_file():
            files.append({"path":path.relative_to(root).as_posix(),"sha256":digest(path)})
    return {"schema_version":"1.0","package_id":"skill-creator","package_version":"source-tree","entrypoint":"SKILL.md","files":files}

def verify_package(source):
    raw=Path(source).expanduser()
    if any(p.is_symlink() for p in [raw,*raw.parents]): raise ValueError("Package source path contains a symlink")
    root=raw.resolve(strict=True)
    if not root.is_dir() or root.is_symlink(): raise ValueError("Package source is not a safe directory")
    for p in root.rglob("*"):
        if p.is_symlink(): raise ValueError("Skill source contains a symlink: "+str(p))
    sensitive = _sensitive_files(root)
    if sensitive:
        raise ValueError("Credential-like files are prohibited in a Skill package: " + ", ".join(sensitive))
    mp=root/"PACKAGE-MANIFEST.json"
    if mp.exists():
        if mp.is_symlink() or not mp.is_file(): raise ValueError("Package manifest is unsafe")
        manifest=json.loads(mp.read_text(encoding="utf-8"))
    else: manifest=_source_manifest(root)
    if manifest.get("schema_version")!="1.0" or manifest.get("package_id")!="skill-creator":
        raise ValueError("Unsupported Skill Creator package manifest")
    expected={}
    for item in manifest.get("files",[]):
        rel=item.get("path")
        if not isinstance(rel,str) or not rel or "\\" in rel or ":" in rel or Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ValueError("Invalid manifest path")
        p=root/rel
        if p.is_symlink() or not p.is_file() or digest(p)!=item.get("sha256"):
            raise ValueError("Missing, unsafe, or hash-mismatched Skill file: "+rel)
        expected[Path(rel).as_posix()]=True
    actual={p.relative_to(root).as_posix() for p in _package_files(root)}
    required=["SKILL.md","references/skill-architecture-standard.md","schemas/skill-handoff.schema.json","scripts/common.py","scripts/install_skill_creator.py","scripts/validate_handoff.py","scripts/validate_references.py","scripts/validate_skill.py","scripts/validate_structure.py","templates/delivery-note.md"]
    missing_from_manifest=sorted(actual-set(expected))
    missing_from_disk=sorted(set(expected)-actual)
    missing_required=[x for x in required if not (root/x).is_file()]
    if missing_from_manifest or missing_from_disk or missing_required:
        raise ValueError(
            "Skill Creator package inventory mismatch: "
            f"unlisted_files={missing_from_manifest}; missing_files={missing_from_disk}; "
            f"missing_required={missing_required}; package_root={root}"
        )
    return root,manifest

def install_package(source,skills_root):
    package,manifest=verify_package(source)
    root=Path(skills_root).expanduser().absolute()
    if any(p.is_symlink() for p in [root,*root.parents]): raise ValueError("Skills root contains a symlink")
    dest=root/"skill-creator"
    if dest.exists() or dest.is_symlink(): raise ValueError("Destination already exists or is unsafe; refusing to overwrite")
    root.mkdir(parents=True,exist_ok=True)
    try:
        shutil.copytree(package,dest,ignore=_ignore_runtime_artifacts)
        if not (dest/"PACKAGE-MANIFEST.json").exists():
            (dest/"PACKAGE-MANIFEST.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        verify_package(dest)
    except Exception:
        shutil.rmtree(dest,ignore_errors=True); raise
    return {"installed":str(dest),"package_id":"skill-creator"}

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",required=True,help="Canonical Skill source or extracted package directory")
    parser.add_argument("--skills-root",default=str(Path.home()/".agents"/"skills"))
    args=parser.parse_args(argv)
    try: print(json.dumps(install_package(args.source,args.skills_root),indent=2))
    except (ValueError,OSError,json.JSONDecodeError) as exc: parser.error(str(exc))

if __name__=="__main__": main()
