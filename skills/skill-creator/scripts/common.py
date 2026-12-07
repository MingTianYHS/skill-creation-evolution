from pathlib import Path
import hashlib, json, re, datetime

def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()

def sha256_file(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def iter_skill_files(root, *, exclude_git_metadata=True, exclude_runtime_data=False, reject_symlinks=True, exclude_dirs=()):
    """Yield regular Skill files in stable order under an explicit traversal policy."""
    import os
    import stat
    root = Path(root)
    if root.is_symlink():
        raise ValueError(f"Symlink root is not allowed: {root}")
    if not root.is_dir():
        raise ValueError(f"File traversal root is not a directory: {root}")
    git_names = {".git"} if exclude_git_metadata else set()
    runtime_dirs = {"workspace", "runtime", "logs", "cache", "tmp", "temp", "__pycache__", ".pytest_cache", ".venv", "venv", "secrets", "credentials", ".ssh"} if exclude_runtime_data else set()
    runtime_dirs.update(exclude_dirs)
    runtime_files = {".DS_Store", "Thumbs.db", ".env", "id_rsa", "id_ed25519", "known_hosts", "authorized_keys"} if exclude_runtime_data else set()
    def raise_walk_error(error):
        raise error
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=raise_walk_error):
        current_path = Path(current)
        kept_dirs = []
        for name in sorted(dirs):
            item = current_path / name
            if name in git_names:
                if current_path != root:
                    raise ValueError(f"Nested Git metadata is not allowed in Skill content: {item}")
                continue
            if name in runtime_dirs:
                continue
            if item.is_symlink():
                if reject_symlinks:
                    raise ValueError(f"Symlink is not allowed in Skill tree: {item}")
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in sorted(files):
            if name in git_names:
                if current_path != root:
                    raise ValueError(f"Nested Git metadata is not allowed in Skill content: {current_path / name}")
                continue
            if name in runtime_files or (exclude_runtime_data and (
                name.endswith((".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx", ".token"))
                or (name.startswith(".env.") and name != ".env.example")
            )):
                continue
            item = current_path / name
            try:
                info = item.lstat()
            except OSError as exc:
                raise ValueError(f"Unable to inspect Skill file {item}: {exc}") from exc
            if stat.S_ISLNK(info.st_mode):
                if reject_symlinks:
                    raise ValueError(f"Symlink is not allowed in Skill tree: {item}")
                continue
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"Non-regular file is not allowed in Skill tree: {item}")
            yield item



def sensitive_skill_files(root):
    """Return credential-like paths that must never enter source Git commits."""
    forbidden_names = {".env", "id_rsa", "id_ed25519", "known_hosts", "authorized_keys", "credentials.json", "secrets.json"}
    forbidden_suffixes = (".pem", ".key", ".p12", ".pfx", ".token")
    findings = []
    for item in iter_skill_files(
        root, exclude_runtime_data=False,
        exclude_dirs={"workspace", "runtime", "logs", "cache", "tmp", "temp",
                      "__pycache__", ".pytest_cache", ".venv", "venv"},
    ):
        relative = item.relative_to(Path(root)).as_posix()
        parts = Path(relative).parts
        if parts and parts[0] in {"workspace", "runtime", "logs", "cache", "tmp", "temp",
                                  "__pycache__", ".pytest_cache", ".venv", "venv"}:
            continue
        if item.name in forbidden_names or item.name.endswith(forbidden_suffixes):
            findings.append(relative)
        elif item.name.startswith(".env.") and item.name != ".env.example":
            findings.append(relative)
        elif any(part in {"secrets", "credentials", ".ssh"} for part in parts):
            findings.append(relative)
    return findings


RUNTIME_DIR_NAMES = {
    "workspace", "runtime", "logs", "cache", "tmp", "temp", "__pycache__",
    ".pytest_cache", ".venv", "venv", "secrets", "credentials", ".ssh",
}
RUNTIME_FILE_NAMES = {
    ".ds_store", "thumbs.db", ".env", "id_rsa", "id_ed25519",
    "known_hosts", "authorized_keys",
}


def is_runtime_data_path(relative):
    """Return whether a Skill-relative path is protected runtime or credential data."""
    parts = Path(str(relative).replace("\\", "/")).parts
    if any(part.casefold() in RUNTIME_DIR_NAMES for part in parts):
        return True
    name = parts[-1].casefold() if parts else ""
    if name in RUNTIME_FILE_NAMES:
        return True
    if name.endswith((".pyc", ".pyo", ".pem", ".key", ".p12", ".pfx", ".token")):
        return True
    return name.startswith(".env.") and name != ".env.example"


def file_manifest(root, *, exclude_runtime_data=True):
    """Return a stable whole-file manifest without executing or decoding file contents."""
    import stat

    root = Path(root).expanduser()
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Manifest root must be a real directory: {root}")
    root = root.resolve()
    entries = []
    for item in iter_skill_files(root, exclude_runtime_data=exclude_runtime_data):
        relative = item.relative_to(root).as_posix()
        sample = item.open("rb")
        try:
            prefix = sample.read(8192)
        finally:
            sample.close()
        is_text = b"\x00" not in prefix
        if is_text:
            try:
                prefix.decode("utf-8")
            except UnicodeDecodeError:
                is_text = False
        info = item.stat()
        entries.append({
            "path": relative,
            "size": info.st_size,
            "sha256": sha256_file(item),
            "mode": format(stat.S_IMODE(info.st_mode), "04o"),
            "content_kind": "text" if is_text else "binary",
        })
    return sorted(entries, key=lambda entry: entry["path"].casefold())


def sha256_tree(root, *, exclude_git_metadata=True, exclude_runtime_data=False):
    """Hash every regular file in a Skill tree; never silently omit large files."""
    raw_root = Path(root).expanduser()
    if raw_root.is_symlink():
        raise ValueError(f"Symlink root is not allowed: {raw_root}")
    root = raw_root.resolve()
    h = hashlib.sha256()
    for item in iter_skill_files(root, exclude_git_metadata=exclude_git_metadata,
                                 exclude_runtime_data=exclude_runtime_data, reject_symlinks=True):
        rel = item.relative_to(root).as_posix()
        h.update(rel.encode("utf-8")); h.update(bytes([0]))
        h.update(sha256_file(item).encode("ascii"))
    return h.hexdigest()

def safe_id(value):
    value=re.sub(r"[^a-zA-Z0-9._-]+","-",str(value).strip().lower()).strip("-")
    return value[:64] or "unnamed-skill"

def write_json(path,data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    tmp.replace(path)

def append_jsonl(path,data):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a",encoding="utf-8") as f:
        f.write(json.dumps(data,ensure_ascii=False)+"\n")

def parse_frontmatter(text):
    if not text.startswith("---\n") and not text.startswith("---\r\n"): return {}
    lines=text.splitlines()
    try: end=lines[1:].index("---")+1
    except ValueError: return {}
    result={}
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line: continue
        k,v=line.split(":",1); result[k.strip()]=v.strip().strip('"').strip("'")
    return result

def is_within(path,root):
    try: Path(path).resolve().relative_to(Path(root).resolve()); return True
    except ValueError: return False


def has_symlink_component(path):
    """Return True when an existing component of a path is a symlink."""
    p = Path(path).expanduser()
    try:
        absolute = p.absolute()
    except Exception:
        absolute = p
    for candidate in (absolute, *absolute.parents):
        try:
            if candidate.exists() and candidate.is_symlink():
                return True
        except OSError:
            return True
    return False

def safe_component(value, label="identifier"):
    """Validate a single filesystem path component without silently rewriting it."""
    value = str(value)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value) or value in {".", ".."}:
        raise ValueError(f"Invalid {label}: use 1-80 letters, digits, dots, underscores, or hyphens")
    return value


_JSON_SCHEMA_SUPPORTED_KEYWORDS = {
    "$schema", "title", "description", "type", "required", "properties",
    "enum", "const", "minLength", "maxLength", "pattern", "minItems",
    "items", "additionalProperties", "format",
}


def validate_json_schema(instance, schema_path):
    """Validate the supported, deliberately small JSON Schema subset used by Factory records.

    Unsupported keywords/formats fail closed. This keeps record contracts data-driven without
    requiring a third-party dependency or maintaining a second hard-coded field contract.
    """
    schema_path = Path(schema_path)
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Unable to load JSON Schema {schema_path}: {exc}") from exc

    type_map = {
        "object": lambda value: isinstance(value, dict),
        "array": lambda value: isinstance(value, list),
        "string": lambda value: isinstance(value, str),
        "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
        "number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
        "boolean": lambda value: isinstance(value, bool),
        "null": lambda value: value is None,
    }

    def check(value, rule, location="$"):
        if not isinstance(rule, dict):
            raise ValueError(f"{schema_path}: schema rule at {location} must be an object")
        unsupported = set(rule) - _JSON_SCHEMA_SUPPORTED_KEYWORDS
        if unsupported:
            raise ValueError(
                f"{schema_path}: unsupported JSON Schema keywords at {location}: "
                + ", ".join(sorted(unsupported))
            )
        if "const" in rule and value != rule["const"]:
            raise ValueError(f"{location}: value must equal the schema const")
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"{location}: value is not in the schema enum")
        expected = rule.get("type")
        if expected is not None:
            choices = expected if isinstance(expected, list) else [expected]
            if not any(kind in type_map and type_map[kind](value) for kind in choices):
                raise ValueError(f"{location}: expected JSON type {expected!r}")
        if isinstance(value, str):
            if len(value) < rule.get("minLength", 0):
                raise ValueError(f"{location}: string is shorter than minLength")
            if "maxLength" in rule and len(value) > rule["maxLength"]:
                raise ValueError(f"{location}: string exceeds maxLength")
            if "pattern" in rule and re.search(rule["pattern"], value) is None:
                raise ValueError(f"{location}: string does not match the schema pattern")
            if "format" in rule:
                if rule["format"] != "date-time":
                    raise ValueError(f"{schema_path}: unsupported string format {rule['format']!r}")
                try:
                    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError as exc:
                    raise ValueError(f"{location}: invalid date-time value") from exc
                if parsed.tzinfo is None:
                    raise ValueError(f"{location}: date-time must include a timezone")
        if isinstance(value, dict):
            for key in rule.get("required", []):
                if key not in value:
                    raise ValueError(f"{location}: missing required property {key!r}")
            properties = rule.get("properties", {})
            for key, child in value.items():
                if key in properties:
                    check(child, properties[key], f"{location}.{key}")
                elif rule.get("additionalProperties", True) is False:
                    raise ValueError(f"{location}: unexpected property {key!r}")
                elif isinstance(rule.get("additionalProperties"), dict):
                    check(child, rule["additionalProperties"], f"{location}.{key}")
        if isinstance(value, list):
            if len(value) < rule.get("minItems", 0):
                raise ValueError(f"{location}: array has fewer than minItems")
            if "items" in rule:
                for index, child in enumerate(value):
                    check(child, rule["items"], f"{location}[{index}]")

    check(instance, schema)
    return True
