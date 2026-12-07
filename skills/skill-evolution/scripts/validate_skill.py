#!/usr/bin/env python3
"""Structural and heuristic static checks. Does not execute Skill scripts."""
import argparse,json,re,sys
from pathlib import Path
sys.dont_write_bytecode=True  # keep the installed package free of __pycache__
from common import parse_frontmatter
RISK=[("shell execution",r"\bos\.system\b|\bsubprocess\b"),("network access",r"\brequests(?:\.\w+)?\b|\burllib\.(?:request|robotparser)\b|\burllib3\b|\bcurl\b|\bwget\b"),("dynamic execution",r"\beval\s*\(|\bexec\s*\(")]
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--skill",required=True); a=ap.parse_args()
    p=Path(a.skill); sf=p/"SKILL.md" if p.is_dir() else p
    if not sf.is_file(): raise SystemExit("SKILL.md not found")
    text=sf.read_text(encoding="utf-8"); meta=parse_frontmatter(text); issues=[]
    if not meta.get("name"): issues.append({"severity":"error","message":"Missing frontmatter name"})
    elif not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",meta["name"]): issues.append({"severity":"error","message":"name should be kebab-case"})
    if not meta.get("description"): issues.append({"severity":"error","message":"Missing frontmatter description"})
    if len(text)>50000: issues.append({"severity":"warning","message":"SKILL.md is large; consider moving detail to references"})
    files=[sf] if p.is_file() else [x for x in p.rglob("*") if x.is_file() and not x.is_symlink()
                                      and "workspace" not in x.relative_to(p).parts
                                      and "tests" not in x.relative_to(p).parts
                                      and ".git" not in x.relative_to(p).parts]
    for f in files:
        if f.suffix.lower() not in {".py",".sh",".js",".ts",".ps1"}: continue
        try: body=f.read_text(encoding="utf-8",errors="replace")
        except OSError: continue
        for label,pattern in RISK:
            if re.search(pattern,body): issues.append({"severity":"review","file":str(f),"message":f"Heuristic signal: {label}"})
    result={"skill_path":str(p.resolve()),"status":"needs_review" if issues else "passed","issues":issues,
            "note":"Heuristic static checks only; no code was executed and this is not a security certification."}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if any(x["severity"]=="error" for x in issues): raise SystemExit(2)
if __name__=="__main__": main()
