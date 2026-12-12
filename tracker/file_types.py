"""Shared file/IDE metadata used by the duration and filesystem watchers.

The lists in this module are deliberately generous.  WorkSense's job is to
show related development work in the Work/Development views; missing a real
source/config file because an editor or AI coding agent uses a newer file
type (``.mdc`` rules, ``.code-workspace``, ``.env.local`` ...) is worse than
recording one extra config change.  Generated dependency/build trees are
still ignored by directory name in :data:`DEFAULT_IGNORED_DIRS`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable, Optional

TRACKED_EXTENSIONS = {
    # Mainstream source languages
    ".py", ".pyi", ".pyx", ".pxd", ".pxi", ".js", ".mjs", ".cjs", ".mts",
    ".cts", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".hpp",
    ".cc", ".hh", ".cxx", ".hxx", ".cs", ".go", ".rb", ".php", ".rs",
    ".swift", ".kt", ".kts", ".scala", ".sc", ".dart", ".lua", ".pl", ".pm",
    ".r", ".jl", ".ex", ".exs", ".erl", ".hrl", ".clj", ".cljs", ".cljc",
    ".edn", ".ml", ".mli", ".fs", ".fsx", ".fsi", ".vb", ".hs", ".lhs",
    ".elm", ".gleam", ".zig", ".nim", ".nims", ".v", ".sv", ".svh", ".asm",
    ".s", ".m", ".mm", ".sol", ".move", ".cairo", ".wgsl", ".glsl", ".hlsl",
    ".shader", ".compute", ".cu", ".cuh", ".metal",
    # Web / UI
    ".vue", ".svelte", ".astro", ".html", ".htm", ".xhtml", ".css", ".scss",
    ".sass", ".less", ".styl", ".pcss", ".postcss", ".ejs", ".hbs",
    ".mustache", ".njk", ".liquid", ".twig", ".erb", ".haml", ".slim",
    ".pug", ".razor", ".cshtml", ".xaml", ".axaml", ".plist", ".storyboard",
    ".xib",
    # Data / config / docs
    ".json", ".jsonc", ".json5", ".yaml", ".yml", ".toml", ".xml", ".md",
    ".mdx", ".mdc", ".rst", ".txt", ".sql", ".graphql", ".gql", ".proto",
    ".prisma", ".ipynb", ".gradle", ".properties", ".ini", ".cfg", ".conf",
    ".config", ".reg", ".inf", ".manifest", ".desktop", ".service",
    ".socket", ".timer", ".tf", ".hcl", ".tfvars", ".dockerfile",
    ".code-workspace", ".sln", ".csproj", ".fsproj", ".vbproj", ".vcxproj",
    ".props", ".targets", ".podspec", ".gemspec", ".rockspec", ".cabal",
    ".lock",
    # Shell / automation
    ".sh", ".bash", ".zsh", ".fish", ".ps1", ".psm1", ".bat", ".cmd", ".awk",
    ".sed", ".vim", ".el", ".lisp", ".cl", ".rkt", ".scm",
}

# Files without a normal extension (or dotfiles whose "extension" is really
# the whole name) that are still source/config files.
TRACKED_FILENAMES = {
    "dockerfile", "containerfile", "makefile", "justfile", "procfile",
    "gemfile", "rakefile", "guardfile", "capfile", "thorfile", "dangerfile",
    "fastfile", "appfile", "matchfile", "pluginfile", "podfile", "brewfile",
    "vagrantfile", "jenkinsfile", "earthfile", "license", "licence",
    "readme", "changelog", "contributing", "codeowners", "authors",
    "notice", "copying", "install", "news", "todo",
    # Lockfiles are related work even though generic ``.lock`` files are not.
    "cargo.lock", "yarn.lock", "gemfile.lock", "pipfile.lock",
    "poetry.lock", "composer.lock", "flake.lock", "bun.lock", "bun.lockb",
    "deno.lock", "uv.lock", "pdm.lock",
    # Dotfiles / editor and AI-agent config.
    ".gitignore", ".gitattributes", ".gitmodules", ".gitkeep",
    ".dockerignore", ".editorconfig", ".env", ".npmrc", ".yarnrc",
    ".nvmrc", ".node-version", ".python-version", ".ruby-version",
    ".tool-versions", ".envrc", ".babelrc", ".eslintrc", ".prettierrc",
    ".stylelintrc", ".browserslistrc", ".flake8", ".pylintrc",
    ".coveragerc", ".cursorrules", ".windsurfrules", ".traerules",
    ".kiroignore", ".cursorignore", ".aiderignore", ".continueignore",
    ".rooignore", ".clineignore", ".geminiignore", ".claudeignore",
    "agents.md", "claude.md", "gemini.md", "codex.md", "opencode.md",
}

# Prefixes for files such as Dockerfile.dev, Makefile.local, .env.production.
TRACKED_FILENAME_PREFIXES = (
    "dockerfile.", "containerfile.", "makefile.", ".env.",
)

EXT_LANG_MAP = {
    ".py": "Python", ".pyi": "Python", ".pyx": "Cython",
    ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".mts": "TypeScript", ".cts": "TypeScript",
    ".tsx": "TypeScript/React", ".jsx": "JavaScript/React",
    ".java": "Java", ".c": "C", ".h": "C/C++ Header", ".cpp": "C++",
    ".hpp": "C++", ".cc": "C++", ".cs": "C#", ".go": "Go", ".rb": "Ruby",
    ".php": "PHP", ".rs": "Rust", ".swift": "Swift", ".kt": "Kotlin",
    ".kts": "Kotlin", ".scala": "Scala", ".dart": "Dart", ".lua": "Lua",
    ".ex": "Elixir", ".exs": "Elixir", ".erl": "Erlang",
    ".clj": "Clojure", ".cljs": "ClojureScript", ".ml": "OCaml",
    ".fs": "F#", ".hs": "Haskell", ".elm": "Elm", ".gleam": "Gleam",
    ".zig": "Zig", ".nim": "Nim", ".sol": "Solidity", ".vue": "Vue",
    ".svelte": "Svelte", ".astro": "Astro", ".html": "HTML",
    ".htm": "HTML", ".css": "CSS", ".scss": "SCSS", ".sass": "Sass",
    ".less": "Less", ".sql": "SQL", ".graphql": "GraphQL",
    ".gql": "GraphQL", ".proto": "Protocol Buffers", ".prisma": "Prisma",
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".fish": "Shell",
    ".ps1": "PowerShell", ".bat": "Batch", ".cmd": "Batch",
    ".md": "Markdown", ".mdx": "MDX", ".mdc": "Cursor Rules",
    ".json": "JSON", ".jsonc": "JSON", ".json5": "JSON5", ".yaml": "YAML",
    ".yml": "YAML", ".toml": "TOML", ".tf": "Terraform", ".hcl": "HCL",
    ".ipynb": "Jupyter Notebook", ".gradle": "Gradle", ".xml": "XML",
    ".rst": "reStructuredText", ".env": "Environment", ".ini": "INI",
    ".cfg": "Config", ".conf": "Config", ".code-workspace": "VS Code Workspace",
    ".lock": "Lockfile", ".wgsl": "WGSL", ".glsl": "GLSL",
    ".hlsl": "HLSL", ".cu": "CUDA", ".metal": "Metal",
}

IDE_PROCESS_MAP = {
    # VS Code family.  ``code`` is exact-only in detect_ide(); the longer
    # aliases are safe for title matching.
    "code": "VS Code", "code.exe": "VS Code",
    "visual studio code": "VS Code", "vs code": "VS Code",
    "code - insiders": "VS Code Insiders", "code-insiders": "VS Code Insiders",
    "code-insiders.exe": "VS Code Insiders",
    "vscodium": "VSCodium", "vscodium.exe": "VSCodium",
    "code-oss": "Code - OSS", "code - oss": "Code - OSS",
    # AI-first editors / coding agents.  OpenCode was missing here, which is
    # why its focused-window file edits never reached Development.
    "cursor": "Cursor", "cursor.exe": "Cursor",
    "antigravity": "Antigravity IDE", "antigravity.exe": "Antigravity IDE",
    "antigravity ide": "Antigravity IDE",
    "antigravity ide.exe": "Antigravity IDE",
    "opencode": "OpenCode", "opencode.exe": "OpenCode",
    "open code": "OpenCode",
    "windsurf": "Windsurf", "windsurf.exe": "Windsurf",
    "trae": "Trae", "trae.exe": "Trae",
    "kiro": "Kiro", "kiro.exe": "Kiro",
    "void": "Void", "void.exe": "Void",
    "positron": "Positron", "positron.exe": "Positron",
    "lapce": "Lapce", "lapce.exe": "Lapce",
    "zed": "Zed", "zed.exe": "Zed",
    "fleet": "Fleet", "fleet.exe": "Fleet",
    "helix": "Helix", "hx": "Helix", "hx.exe": "Helix",
    "neovide": "Neovide", "neovide.exe": "Neovide",
    # JetBrains / Microsoft / Apple IDEs
    "pycharm": "PyCharm", "pycharm.exe": "PyCharm", "pycharm64.exe": "PyCharm",
    "idea": "IntelliJ IDEA", "idea.exe": "IntelliJ IDEA", "idea64.exe": "IntelliJ IDEA",
    "webstorm": "WebStorm", "webstorm.exe": "WebStorm", "webstorm64.exe": "WebStorm",
    "rider": "Rider", "rider.exe": "Rider", "rider64.exe": "Rider",
    "clion": "CLion", "clion.exe": "CLion", "clion64.exe": "CLion",
    "goland": "GoLand", "goland.exe": "GoLand", "goland64.exe": "GoLand",
    "rubymine": "RubyMine", "rubymine.exe": "RubyMine", "rubymine64.exe": "RubyMine",
    "phpstorm": "PhpStorm", "phpstorm.exe": "PhpStorm", "phpstorm64.exe": "PhpStorm",
    "devenv": "Visual Studio", "devenv.exe": "Visual Studio",
    "studio64": "Android Studio", "studio64.exe": "Android Studio",
    "android studio": "Android Studio", "xcode": "Xcode",
    # Editors
    "sublime_text": "Sublime Text", "sublime_text.exe": "Sublime Text",
    "atom": "Atom", "atom.exe": "Atom",
    "notepad++": "Notepad++", "notepad++.exe": "Notepad++",
    "vim": "Vim", "nvim": "Neovim", "nvim.exe": "Neovim", "emacs": "Emacs",
    "emacs.exe": "Emacs", "notepad": "Notepad", "notepad.exe": "Notepad",
}

# Title aliases are matched as whole phrases.  Keep generic words such as
# "code" out of this list; "Visual Studio Code" / "VS Code" are unambiguous.
IDE_TITLE_ALIASES = (
    ("visual studio code", "VS Code"),
    ("vs code", "VS Code"),
    ("antigravity ide", "Antigravity IDE"),
    ("antigravity", "Antigravity IDE"),
    ("opencode", "OpenCode"),
    ("open code", "OpenCode"),
    ("cursor", "Cursor"),
    ("windsurf", "Windsurf"),
    ("vscodium", "VSCodium"),
    ("code - oss", "Code - OSS"),
    ("android studio", "Android Studio"),
    ("visual studio", "Visual Studio"),
    ("pycharm", "PyCharm"),
    ("intellij", "IntelliJ IDEA"),
    ("webstorm", "WebStorm"),
    ("sublime text", "Sublime Text"),
    ("notepad++", "Notepad++"),
    ("neovim", "Neovim"),
    ("positron", "Positron"),
    ("trae", "Trae"),
    ("kiro", "Kiro"),
    ("zed", "Zed"),
    ("xcode", "Xcode"),
)

# Editors/agents whose focused window is strong evidence that a filesystem
# change under a development root is related work, even when the window title
# is a chat/session name rather than the changed file name.
AI_EDITOR_NAMES = {
    "VS Code", "VS Code Insiders", "VSCodium", "Code - OSS", "Cursor",
    "Antigravity IDE", "OpenCode", "Windsurf", "Trae", "Kiro", "Void",
    "Positron", "Zed", "Fleet",
}

DEFAULT_IGNORED_DIRS = {
    ".git", ".svn", ".hg", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".nox", "node_modules", "bower_components",
    "venv", ".venv", "env", ".env", "dist", "build", "out", "target",
    "bin", "obj", ".next", ".nuxt", ".angular", ".svelte-kit", ".turbo",
    ".parcel-cache", ".cache", ".idea", ".vscode-test", ".history",
    "coverage", "htmlcov", ".gradle", ".terraform", ".serverless",
    ".aws-sam", "site-packages", "Library", "Temp", "tmp",
    ".dart_tool", ".pub-cache", ".expo", ".electron", ".node-gyp",
    ".npm", ".pnpm-store", ".bun", ".deno", ".rustup", ".stack-work",
    ".cabal", ".m2", ".ivy2", ".bloop", ".metals", ".bsp", ".scala-build",
    # NOTE: .vscode / .cursor / .opencode / .antigravity / .github are not
    # ignored.  Launch/tasks/rules/workflow files are related development
    # work and must appear in Work/Development.
}

DEFAULT_IGNORED_SUFFIXES = {
    ".tmp", ".temp", ".swp", ".swo", ".log", ".pyc", ".pyo",
    ".class", ".o", ".obj", ".so", ".dll", ".dylib", ".exe", ".pdb",
    ".crdownload", ".part", ".partial", ".download", ".bak", "~",
    ".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3",
}

DEFAULT_IGNORED_PREFIXES = ("~$", ".~lock.", ".#")


def _normalise_process(process_name: str) -> str:
    value = str(process_name or "").strip().lower()
    if not value:
        return ""
    # psutil / Win32 sometimes return a full executable path.
    value = value.replace("\\", "/").rstrip("/").split("/")[-1]
    return value.strip()


def get_language(file_path: str) -> Optional[str]:
    path = Path(file_path)
    name = path.name.lower()
    if name in TRACKED_FILENAMES:
        if name.endswith(".lock") or name == "bun.lockb":
            return "Lockfile"
        if name.startswith(".env"):
            return "Environment"
        return path.name.title()
    if name.startswith(".env."):
        return "Environment"
    if name.startswith(("dockerfile.", "containerfile.")):
        return "Dockerfile"
    ext = path.suffix.lower()
    if ext in EXT_LANG_MAP:
        return EXT_LANG_MAP[ext]
    # Compound names such as component.test.tsx / app.config.ts already end
    # in a tracked suffix; Path.suffix handles those.  ``.d.ts`` too.
    return None


def is_tracked_file(file_path: str, extra_extensions: Optional[Iterable[str]] = None) -> bool:
    path = Path(str(file_path or ""))
    name = path.name.lower()
    if not name:
        return False
    if name in TRACKED_FILENAMES:
        return True
    if name.startswith(TRACKED_FILENAME_PREFIXES):
        return True
    # Generic lock files are noise; named lockfiles above are tracked.
    if name.endswith(".lock"):
        return False
    ext = path.suffix.lower()
    if extra_extensions and ext in {str(e).lower() for e in extra_extensions}:
        return True
    return ext in TRACKED_EXTENSIONS


def detect_ide(process_name: str, window_title: str = "") -> Optional[str]:
    """Return the editor/agent name for a process and/or window title."""
    proc = _normalise_process(process_name)
    if proc:
        if proc in IDE_PROCESS_MAP:
            return IDE_PROCESS_MAP[proc]
        proc_no_exe = proc[:-4] if proc.endswith(".exe") else proc
        if proc_no_exe in IDE_PROCESS_MAP:
            return IDE_PROCESS_MAP[proc_no_exe]
        # Vendor-prefixed binaries such as pycharm64, antigravity-ide,
        # opencode-desktop.  Require a separator or a long key so ``code``
        # never matches unrelated processes such as ``codex``.
        for key, name in IDE_PROCESS_MAP.items():
            key_norm = key.lower()
            if len(key_norm) < 5:
                continue
            if proc == key_norm or proc_no_exe == key_norm:
                return name
            if proc_no_exe.startswith(key_norm) and proc_no_exe[len(key_norm):len(key_norm) + 1] in {"-", "_", " ", "."}:
                return name
            if len(key_norm) >= 8 and proc_no_exe.startswith(key_norm):
                return name

    title = str(window_title or "").lower()
    if title:
        for alias, name in IDE_TITLE_ALIASES:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", title):
                return name
    return None
